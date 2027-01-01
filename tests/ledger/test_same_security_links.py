"""Linking a holding saved without an ISIN to the same security saved with one.

The files and prices here are made up. SGBFEB24 and SGBNOV23 are real gold bond symbols, because the
link checks them against the built-in tranche table.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from casparser.enums import FileType

from chavanni.core import clock
from chavanni.core.change_sets import ChangeSetValidationError, validate_change_set_payload
from chavanni.core.db.connect import write_tx
from chavanni.core.ingest.models import IngestionError
from chavanni.core.ingest.pipeline import commit_import, preview_import, reverse_import
from chavanni.core.ledger.corporate_actions import (
    CorporateActionConflict,
    CorporateActionError,
    CorporateActionNotFound,
    create_action,
    parse_draft,
)
from chavanni.core.ledger.engine import (
    compute_holdings,
    compute_reconcile,
    load_ledger,
    replay_lots,
)
from chavanni.core.ledger.fmv_2018 import listed_fmv_for_isin
from chavanni.core.ledger.listing import set_company_share_batch, set_indian_listed
from chavanni.core.ledger.same_security import (
    create_same_security_link,
    describe_same_security,
    same_security_links,
    same_security_options,
    same_security_warnings,
    undo_same_security_link,
)
from chavanni.core.ledger_export import export_ledger_archive
from chavanni.core.review_queue import (
    ReviewQueueError,
    approve_review_item,
    enqueue_change_set,
    get_review_item,
    list_review_items,
    preview_review_item,
    propose_same_security,
    reject_review_item,
    undo_review_item,
)
from chavanni.core.tax.foreign import is_foreign_company_share
from chavanni.core.tax.gains import realized_gains
from tests.support.app import client_for, fresh_db, mcp_call
from tests.support.statement_import_helpers import (
    PAN,
    demat_cas_model,
    import_file,
    udiff_credit_file,
    zerodha_file,
)

D = Decimal
TODAY = date(2026, 12, 10)
HDRS = {"Origin": "https://localhost"}
SGB_ISIN = "IN0020150101"
OTHER_SGB_ISIN = "IN0020150085"
GSEC_ISIN = "IN0020220011"
SHARE_ISIN = "INE000A01011"
BO = "1208160012345678"
SGB_BUY = ("SGBFEB24-GB", "", "2020-01-02", "buy", "5", "3800", "T1")
GSEC_BUY = ("710GS2029-GS", "", "2022-05-02", "buy", "100", "101", "T2")


@pytest.fixture(autouse=True)
def _pinned_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
    monkeypatch.setattr(clock, "now_utc", lambda: fixed)


@pytest.fixture
def db(tmp_path: Path):
    cfg, conn = fresh_db(tmp_path / "app")
    with write_tx(conn):
        conn.execute(
            "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, 'A', 1, '2026-01-01')",
            (PAN,),
        )
    yield cfg, conn
    conn.close()


def _trades(*rows, name: str = "tradebook.csv") -> dict:
    return {"raw": zerodha_file(list(rows)), "name": name}


def _cas(day: str = "2023-10-31", *, sgb: int = 5, gsec: int = 100) -> dict:
    model = demat_cas_model(
        day,
        [
            {
                "client_id": BO,
                "type": "CDSL Demat Account",
                "bonds": [
                    (SGB_ISIN, "SGB 2.75% FEB 2024 TR-V", sgb, 6000),
                    (GSEC_ISIN, "7.10% GS 2029", gsec, 100),
                ],
            }
        ],
        file_type=FileType.CDSL,
    )
    return {"raw": f"%PDF-1.4 {day} {sgb} {gsec}".encode(), "name": f"cas-{day}.pdf", "cas": model}


def _instrument(conn, *, kind="equity", name="Alpha", isin=None, ticker=None, currency="INR") -> int:
    with write_tx(conn):
        return int(
            conn.execute(
                "INSERT INTO instruments (kind, name, isin, ticker, currency) VALUES (?, ?, ?, ?, ?)",
                (kind, name, isin, ticker, currency),
            ).lastrowid
        )


def _account(conn, ext: str = "A1", institution: str = "Example Broking") -> int:
    with write_tx(conn):
        return int(
            conn.execute(
                "INSERT INTO accounts (kind, institution, external_id, owner_pan, created_at) "
                "VALUES ('demat', ?, ?, ?, '2026-01-01')",
                (institution, ext, PAN),
            ).lastrowid
        )


def _event(conn, acc: int, inst: int, kind: str, on: str, qty: str, amount: str, **detail) -> int:
    with write_tx(conn):
        n = conn.execute("SELECT count(*) FROM ledger_events").fetchone()[0]
        return int(
            conn.execute(
                "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, "
                "quantity, price, amount, fees, source_kind, dedup_key, detail, created_at, "
                "currency) SELECT ?, ?, id, ?, ?, '0', ?, '0', 'manual', ?, ?, '2026-01-01', "
                "currency FROM instruments WHERE id = ?",
                (kind, acc, on, qty, amount, f"e{n}", json.dumps(detail), inst),
            ).lastrowid
        )


def _action(conn, inst: int, kind: str, ex: str, num: str, den: str, **extra) -> int:
    return create_action(
        conn,
        parse_draft(
            instrument_id=inst, action_kind=kind, ex_date=ex, ratio_num=num, ratio_den=den, **extra
        ),
    )


def _held(conn) -> dict[str, tuple[str | None, Decimal, Decimal | None]]:
    return {
        h.name: (h.isin, h.units, h.cost_basis)
        for h in compute_holdings(load_ledger(conn, as_of=TODAY))
    }


def _events(conn) -> list[tuple]:
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT id, event_type, instrument_id, account_id, quantity, amount, detail "
            "FROM ledger_events ORDER BY id"
        )
    ]


def _id_of(conn, name: str) -> int:
    return int(conn.execute("SELECT id FROM instruments WHERE name = ?", (name,)).fetchone()[0])


def _approve(cfg, conn, item_id: int) -> dict:
    preview = preview_review_item(conn, cfg, item_id)
    assert preview["change_set_preview"]["blocking_errors"] == []
    approve_review_item(conn, cfg, item_id, preview_revision=preview["preview_revision"])
    return preview["change_set_preview"]


def _link_bonds(cfg, conn) -> list[int]:
    items = [
        propose_same_security(conn, _id_of(conn, "SGBFEB24-GB"), SGB_ISIN),
        propose_same_security(conn, _id_of(conn, "710GS2029-GS"), GSEC_ISIN),
    ]
    for item in items:
        _approve(cfg, conn, item)
    return items


LINKED = {
    "SGB 2.75% FEB 2024 TR-V": (SGB_ISIN, D("5"), D("19000")),
    "7.10% GS 2029": (GSEC_ISIN, D("100"), D("10100")),
}


# ---------------------------------------------------------------------------------------
# Broker file without ISINs, and a CAS with them
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("broker_first", [True, False])
def test_linked_bonds_show_once_with_their_cost_and_undo_brings_both_back(db, broker_first) -> None:
    cfg, conn = db
    files = [_trades(SGB_BUY, GSEC_BUY), _cas()]
    for spec in files if broker_first else reversed(files):
        import_file(conn, cfg, spec)
    before, events = _held(conn), _events(conn)
    assert before["SGBFEB24-GB"] == (None, D("5"), D("19000"))
    assert before["SGB 2.75% FEB 2024 TR-V"] == (SGB_ISIN, D("5"), None)
    assert len(before) == 4

    items = _link_bonds(cfg, conn)

    assert _held(conn) == LINKED
    assert {(r.isin, r.status) for r in compute_reconcile(load_ledger(conn, as_of=TODAY))} == {
        (SGB_ISIN, "match"),
        (GSEC_ISIN, "match"),
    }
    assert _events(conn) == events

    for item in reversed(items):
        undo_review_item(conn, item)
    assert _held(conn) == before
    assert _events(conn) == events


def test_later_imports_of_either_file_keep_the_link(db) -> None:
    cfg, conn = db
    import_file(conn, cfg, _trades(SGB_BUY, GSEC_BUY))
    import_file(conn, cfg, _cas())
    _link_bonds(cfg, conn)

    more = ("SGBFEB24-GB", "", "2023-11-06", "buy", "2", "6100", "T9")
    import_file(conn, cfg, _trades(SGB_BUY, GSEC_BUY, more, name="again.csv"))
    import_file(conn, cfg, _cas("2023-11-30", sgb=7))

    assert _held(conn) == {**LINKED, "SGB 2.75% FEB 2024 TR-V": (SGB_ISIN, D("7"), D("31200"))}
    assert all(r.status == "match" for r in compute_reconcile(load_ledger(conn, as_of=TODAY)))


def test_the_brokers_file_downloaded_again_with_isins_adds_nothing(db) -> None:
    cfg, conn = db
    import_file(conn, cfg, _trades(SGB_BUY, GSEC_BUY))
    import_file(conn, cfg, _cas())
    _link_bonds(cfg, conn)
    rows = [(SGB_BUY[0], SGB_ISIN, *SGB_BUY[2:]), (GSEC_BUY[0], GSEC_ISIN, *GSEC_BUY[2:])]
    preview = preview_import(conn, zerodha_file(rows), "with-isins.csv")
    assert (preview.new_count, preview.duplicate_count) == (0, 2)


def test_a_depository_delivery_settles_the_brokers_purchase_after_linking(db) -> None:
    cfg, conn = db
    import_file(conn, cfg, _trades(GSEC_BUY))
    credit = udiff_credit_file(
        BO, "04-05-2022", 100, "Market Purchase", isin=GSEC_ISIN, name="7.10% GS 2029", closing=100
    )
    import_file(conn, cfg, {"raw": credit, "name": "cdsl.csv"})
    target = conn.execute("SELECT id FROM instruments WHERE isin = ?", (GSEC_ISIN,)).fetchone()[0]
    create_same_security_link(conn, _id_of(conn, "710GS2029-GS"), GSEC_ISIN)

    (holding,) = compute_holdings(load_ledger(conn, as_of=TODAY))
    assert (holding.instrument_id, holding.units, holding.cost_basis) == (target, D("100"), D("10100"))


# ---------------------------------------------------------------------------------------
# What can be linked
# ---------------------------------------------------------------------------------------


def _pair(conn, source: dict, target: dict) -> tuple[int, str]:
    acc = _account(conn)
    src, dst = _instrument(conn, **source), _instrument(conn, **target)
    _event(conn, acc, src, "BUY", "2022-01-10", "10", "1000")
    _event(conn, acc, dst, "BUY", "2023-01-10", "3", "330")
    return src, target["isin"]


@pytest.mark.parametrize(
    ("source", "target", "words"),
    [
        ({"currency": "USD"}, {"isin": SHARE_ISIN}, "is in USD and"),
        ({"kind": "mutual_fund"}, {"isin": SHARE_ISIN}, "different kinds"),
        ({"kind": "epf"}, {"isin": SHARE_ISIN}, "different kinds"),
        ({}, {"kind": "custom", "isin": SHARE_ISIN}, "different kinds"),
        ({"ticker": "GOLDBOND"}, {"kind": "sgb", "isin": SGB_ISIN}, "different kinds"),
        (
            {"kind": "sgb", "ticker": "SGBNOV23-GB"},
            {"kind": "sgb", "isin": SGB_ISIN},
            f"SGBNOV23-GB is the gold bond .* with ISIN {OTHER_SGB_ISIN}, not {SGB_ISIN}",
        ),
        ({"ticker": "SGBFEB24"}, {"isin": SHARE_ISIN}, f"with ISIN {SGB_ISIN}, not {SHARE_ISIN}"),
    ],
)
def test_two_different_securities_cannot_be_linked_or_offered(db, source, target, words) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, source, target)
    with pytest.raises(CorporateActionError, match=words):
        create_same_security_link(conn, src, isin)
    assert same_security_options(conn, src) == []


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ({"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA"}),
        ({"ticker": "SGBFEB24"}, {"kind": "sgb", "isin": SGB_ISIN}),
        ({"kind": "sgb", "ticker": "SGBFEB24-GB"}, {"kind": "sgb", "isin": SGB_ISIN}),
    ],
)
def test_a_matching_symbol_is_offered_first_and_needs_no_warning(db, source, target) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, source, {**target, "name": "Zeta"})
    decoy = _instrument(conn, name="Aardvark", isin="INE000A01029")
    _event(conn, 1, decoy, "BUY", "2022-01-10", "1", "1")
    assert [o.isin for o in same_security_options(conn, src) if o.symbol_matches] == [isin]
    assert same_security_options(conn, src)[0].isin == isin
    assert same_security_warnings(conn, src, isin) == []
    create_same_security_link(conn, src, isin)
    assert _held(conn) == {
        "Zeta": (isin, D("13"), D("1330")),
        "Aardvark": ("INE000A01029", D("1"), D("1")),
    }


def test_a_match_the_files_cannot_confirm_is_flagged(db) -> None:
    _cfg, conn = db
    src, isin = _pair(
        conn,
        {"ticker": "710GS2029-GS", "name": "710GS2029-GS"},
        {"kind": "custom", "name": "7.10% GS 2029", "isin": GSEC_ISIN},
    )
    (warning,) = same_security_warnings(conn, src, isin)
    assert "can't confirm the match" in warning and "maturity" in warning
    gold = _instrument(conn, kind="sgb", name="My gold bond")
    _instrument(conn, kind="sgb", name="SGB 2016-I", isin=SGB_ISIN)
    (warning,) = same_security_warnings(conn, gold, SGB_ISIN)
    assert "SGBFEB24" in warning and "2024-02-08" in warning


def test_only_a_holding_without_an_isin_can_be_linked_and_only_once(db) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, {"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA"})
    other = _instrument(conn, name="Beta", isin="INE000A01029")
    with pytest.raises(CorporateActionError, match="record an ISIN change instead"):
        create_same_security_link(conn, other, isin)
    with pytest.raises(CorporateActionNotFound, match="No holding with ISIN INE000A01037"):
        create_same_security_link(conn, src, "INE000A01037")
    link = create_same_security_link(conn, src, isin)
    with pytest.raises(CorporateActionError, match="already linked"):
        create_same_security_link(conn, src, "INE000A01029")
    undo_same_security_link(conn, link)
    with pytest.raises(CorporateActionError, match="already undone"):
        undo_same_security_link(conn, link)
    assert same_security_links(conn, src) == []


def test_companies_joined_by_a_merger_are_not_one_security(db) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, {}, {"isin": SHARE_ISIN, "name": "Merged Ltd"})
    target = _id_of(conn, "Merged Ltd")
    _action(conn, src, "MERGER", "2024-01-10", "1", "2", new_instrument_id=target)
    with pytest.raises(CorporateActionError, match="already joined by a link, merger"):
        create_same_security_link(conn, src, isin)


# ---------------------------------------------------------------------------------------
# The same trade or action on both sides
# ---------------------------------------------------------------------------------------


def test_the_same_trade_on_both_sides_is_refused_and_a_lookalike_is_flagged(db) -> None:
    _cfg, conn = db
    acc, second = _account(conn), _account(conn, "B1", "Other Broking")
    src = _instrument(conn, ticker="ALPHA")
    dst = _instrument(conn, isin=SHARE_ISIN, ticker="ALPHA")
    _event(conn, acc, src, "BUY", "2022-01-10", "10", "1000")
    copy = _event(conn, acc, dst, "BUY", "2022-01-10", "10", "1000")
    with pytest.raises(CorporateActionError, match="same trade in the same account: buy of 10 on"):
        create_same_security_link(conn, src, SHARE_ISIN)

    with write_tx(conn):
        conn.execute(
            "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, "
            "price, amount, fees, related_event_id, source_kind, dedup_key, created_at) "
            "VALUES ('REVERSAL', ?, ?, '2022-01-10', '10', '0', '1000', '0', ?, 'manual', 'rev', "
            "'2026-01-02')",
            (acc, dst, copy),
        )
    assert same_security_warnings(conn, src, SHARE_ISIN) == []

    _event(conn, second, dst, "BUY", "2022-01-11", "10", "1000.50")
    (warning,) = same_security_warnings(conn, src, SHARE_ISIN)
    assert "looks alike: buy of 10 on 2022-01-10" in warning
    create_same_security_link(conn, src, SHARE_ISIN)


def test_different_trade_ids_are_different_trades(db) -> None:
    _cfg, conn = db
    acc = _account(conn)
    src = _instrument(conn, ticker="ALPHA")
    dst = _instrument(conn, isin=SHARE_ISIN, ticker="ALPHA")
    _event(conn, acc, src, "BUY", "2022-01-10", "10", "1000", trade_id="T1")
    _event(conn, acc, dst, "BUY", "2022-01-10", "10", "1000", trade_id="T2")
    assert same_security_warnings(conn, src, SHARE_ISIN) == []
    create_same_security_link(conn, src, SHARE_ISIN)
    assert _held(conn)["Alpha"][1] == D("20")


def test_a_split_recorded_on_both_is_refused_and_a_later_one_blocks_undo(db) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, {"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA", "name": "Z"})
    for inst in (src, _id_of(conn, "Z")):
        _action(conn, inst, "SPLIT", "2024-01-10", "2", "1")
    with pytest.raises(CorporateActionConflict, match="Both shares have a split on 2024-01-10"):
        create_same_security_link(conn, src, isin)
    with write_tx(conn):
        conn.execute(
            "UPDATE corporate_actions SET retired_at = '2026-01-02', retired_reason = 'deleted' "
            "WHERE instrument_id = ?",
            (src,),
        )
        conn.execute("UPDATE corporate_actions SET created_at = '2026-01-01'")
    link = create_same_security_link(conn, src, isin)
    assert _held(conn) == {"Z": (isin, D("26"), D("1330"))}, "one split covers both sides' units"
    with write_tx(conn):
        conn.execute("UPDATE corporate_actions SET created_at = '2026-12-31' WHERE retired_at IS NULL")
    with pytest.raises(CorporateActionError, match="undo this same-security link"):
        undo_same_security_link(conn, link)


# ---------------------------------------------------------------------------------------
# Together with dated ISIN changes, 31-Jan-2018 values and tax
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("value_on", ["source", "old"])
def test_a_2018_value_and_a_sale_follow_the_isin_of_their_day(db, value_on) -> None:
    _cfg, conn = db
    acc = _account(conn)
    old = _instrument(conn, name="Alpha old", isin="INE000A01029")
    new = _instrument(conn, name="Alpha", isin=SHARE_ISIN, ticker="ALPHA")
    src = _instrument(conn, name="ALPHA", ticker="ALPHA")
    _event(conn, acc, src, "BUY", "2016-01-10", "10", "1000")
    _event(conn, acc, src, "SELL", "2023-06-10", "2", "1000")
    _event(conn, acc, src, "SELL", "2024-06-10", "2", "1000")
    _action(conn, old, "ISIN_CHANGE", "2024-01-10", "1", "1", new_instrument_id=new)
    with write_tx(conn):
        conn.execute(
            "INSERT INTO nav_2018_01_31 (instrument_id, fmv, source) VALUES (?, '300', 'user')",
            (src if value_on == "source" else old,),
        )
    create_same_security_link(conn, src, SHARE_ISIN)
    ledger = load_ledger(conn, as_of=TODAY)
    (lot,) = replay_lots(ledger).open_lots
    assert (lot.instrument_id, lot.remaining_units) == (new, D("6"))
    for fy, isin in (("2023-24", "INE000A01029"), ("2024-25", SHARE_ISIN)):
        (row,) = realized_gains(ledger, fy, PAN).rows
        assert (row.isin, row.fmv_2018_total) == (isin, D("600.00"))


def test_two_different_2018_values_are_flagged(db) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, {"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA", "name": "Z"})
    with write_tx(conn):
        conn.executemany(
            "INSERT INTO nav_2018_01_31 (instrument_id, fmv, source) VALUES (?, ?, 'user')",
            [(src, "300"), (_id_of(conn, "Z"), "310")],
        )
    (warning,) = same_security_warnings(conn, src, isin)
    assert "300 for Alpha and 310 for Z. 310 will be used for both" in warning


@pytest.mark.parametrize(("kind", "flagged"), [("equity", True), ("mutual_fund", False)])
def test_the_exchange_list_is_compared_only_where_tax_uses_it(db, kind, flagged) -> None:
    _cfg, conn = db
    listed_isin = "INE040A01026"
    assert listed_fmv_for_isin(listed_isin) is not None
    same = {"kind": kind, "ticker": "ALPHA"}
    src, isin = _pair(conn, same, {**same, "isin": listed_isin, "name": "Z"})
    with write_tx(conn):
        conn.execute(
            "INSERT INTO nav_2018_01_31 (instrument_id, fmv, source) VALUES (?, '1', 'user')", (src,)
        )
    warnings = same_security_warnings(conn, src, isin)
    assert any("31-Jan-2018 values differ" in w for w in warnings) is flagged


def test_values_entered_on_two_linked_holdings_do_not_depend_on_the_link_order(db) -> None:
    _cfg, conn = db
    acc = _account(conn)
    dst = _instrument(conn, name="Z", isin=SHARE_ISIN, ticker="ALPHA")
    _event(conn, acc, dst, "BUY", "2023-01-10", "3", "330")
    first, second = (_instrument(conn, name=n, ticker="ALPHA") for n in ("One", "Two"))
    for inst, fmv in ((first, "300"), (second, "400")):
        _event(conn, acc, inst, "BUY", "2016-01-10", "10", "1000" if inst == first else "1100")
        with write_tx(conn):
            conn.execute(
                "INSERT INTO nav_2018_01_31 (instrument_id, fmv, source) VALUES (?, ?, 'user')",
                (inst, fmv),
            )

    _event(conn, acc, dst, "SELL", "2024-06-10", "20", "10000")

    def values() -> set[Decimal | None]:
        rows = realized_gains(load_ledger(conn, as_of=TODAY), "2024-25", PAN).rows
        assert len(rows) == 2
        return {row.fmv_2018_total for row in rows}

    link = create_same_security_link(conn, first, SHARE_ISIN)
    (warning,) = same_security_warnings(conn, second, SHARE_ISIN)
    assert "400 for Two and 300 for Z. 300 will be used for both" in warning
    create_same_security_link(conn, second, SHARE_ISIN)
    assert values() == {D("3000.00")}
    undo_same_security_link(conn, link)
    (warning,) = same_security_warnings(conn, first, SHARE_ISIN)
    assert "300 for One and 400 for Z. 300 will be used for both" in warning
    create_same_security_link(conn, first, SHARE_ISIN)
    assert values() == {D("3000.00")}


@pytest.mark.parametrize("link_first", [True, False])
def test_a_split_that_changed_the_isin_leaves_later_units_as_the_file_gave_them(
    db, link_first
) -> None:
    _cfg, conn = db
    acc = _account(conn)
    old = _instrument(conn, name="Old", isin="INE000A01029", ticker="ALPHA")
    new = _instrument(conn, name="New", isin=SHARE_ISIN, ticker="ALPHA")
    src = _instrument(conn, name="No ISIN", ticker="ALPHA")
    _event(conn, acc, old, "BUY", "2022-01-10", "10", "1000")
    _event(conn, acc, src, "OPENING_LOT", "2025-01-10", "3", "300")
    if link_first:
        create_same_security_link(conn, src, "INE000A01029")
    _action(conn, old, "SPLIT", "2024-01-10", "2", "1")
    _action(conn, old, "ISIN_CHANGE", "2024-01-10", "1", "1", new_instrument_id=new)
    if not link_first:
        create_same_security_link(conn, src, SHARE_ISIN)
    (holding,) = compute_holdings(load_ledger(conn, as_of=TODAY))
    assert (holding.instrument_id, holding.units) == (new, D("23"))


def test_principal_repaid_on_the_isin_comes_out_of_the_linked_cost_until_undone(db) -> None:
    _cfg, conn = db
    acc = _account(conn)
    src = _instrument(conn, name="10ACME29", ticker="10ACME29")
    bond = _instrument(conn, kind="custom", name="Acme 10% 2029", isin="INE001A07AB1")
    _event(conn, acc, src, "BUY", "2022-01-10", "10", "10000")
    _event(
        conn, acc, bond, "PRINCIPAL_REPAYMENT", "2024-01-10", "0", "2500",
        face_value_before="1000", face_value_after="750",
    )  # fmt: skip
    link = create_same_security_link(conn, src, "INE001A07AB1")
    assert _held(conn) == {"Acme 10% 2029": ("INE001A07AB1", D("10"), D("7500"))}
    undo_same_security_link(conn, link)
    assert _held(conn)["10ACME29"] == (None, D("10"), D("10000"))


def test_the_new_isin_is_offered_when_every_row_names_the_old_one(db) -> None:
    _cfg, conn = db
    acc = _account(conn)
    old = _instrument(conn, name="Old", isin="INE000A01029", ticker="ALPHA")
    src = _instrument(conn, name="No ISIN", ticker="ALPHA")
    _event(conn, acc, old, "BUY", "2022-01-10", "3", "300")
    _event(conn, acc, src, "BUY", "2023-01-10", "1", "100")
    _action(conn, old, "ISIN_CHANGE", "2024-01-10", "1", "1", new_isin=SHARE_ISIN)
    assert [o.isin for o in same_security_options(conn, src)] == [SHARE_ISIN]


@pytest.mark.parametrize(("source_says", "target_says"), [(False, None), (True, False)])
def test_opposite_answers_about_an_indian_listing_are_refused(db, source_says, target_says) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, {"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA", "name": "Z"})
    set_indian_listed(conn, src, source_says)
    if target_says is not None:
        set_indian_listed(conn, _id_of(conn, "Z"), target_says)
    with pytest.raises(CorporateActionError, match="Tax is worked out differently"):
        create_same_security_link(conn, src, isin)
    set_indian_listed(conn, src, True if target_says is None else target_says)
    create_same_security_link(conn, src, isin)


@pytest.mark.parametrize("source_says", [True, False])
@pytest.mark.parametrize("target_answered", [False, True])
def test_a_company_share_answer_the_other_holding_lacks_is_refused(
    db, source_says, target_answered
) -> None:
    _cfg, conn = db
    share = {"currency": "USD", "ticker": "ACME"}
    src, isin = _pair(conn, share, {**share, "name": "Z", "isin": "US0378331005"})
    dst = _id_of(conn, "Z")
    set_company_share_batch(conn, [(src, source_says)])
    if target_answered:
        set_company_share_batch(conn, [(dst, not source_says)])
    with pytest.raises(CorporateActionError, match="give both the same answer"):
        create_same_security_link(conn, src, isin)
    set_company_share_batch(conn, [(dst, source_says)])
    create_same_security_link(conn, src, isin)
    ledger = load_ledger(conn, as_of=TODAY)
    assert is_foreign_company_share(ledger, ledger.instruments[dst]) is source_says


def test_a_replaced_isin_is_checked_and_shown_as_the_one_that_replaced_it(db) -> None:
    _cfg, conn = db
    acc = _account(conn)
    old = _instrument(conn, name="Old", isin="INE000A01029", ticker="OLDCO")
    new = _instrument(conn, name="New", isin=SHARE_ISIN, ticker="ALPHA")
    src = _instrument(conn, name="No ISIN", ticker="ALPHA")
    _event(conn, acc, old, "BUY", "2022-01-10", "3", "300")
    _event(conn, acc, src, "BUY", "2023-01-10", "1", "100")
    set_indian_listed(conn, new, False)
    _action(conn, old, "ISIN_CHANGE", "2024-01-10", "1", "1", new_instrument_id=new)
    set_indian_listed(conn, src, True)
    with pytest.raises(CorporateActionError, match=rf"New \({SHARE_ISIN}\) is not"):
        create_same_security_link(conn, src, "INE000A01029")
    set_indian_listed(conn, src, False)
    assert same_security_warnings(conn, src, "INE000A01029") == []
    assert describe_same_security(conn, src, "INE000A01029") == (
        f"No ISIN is the same security as New ({SHARE_ISIN})"
    )
    create_same_security_link(conn, src, "INE000A01029")
    (link,) = conn.execute(
        "SELECT new_instrument_id, new_isin FROM instrument_links WHERE changed_on IS NULL"
    ).fetchall()
    assert tuple(link) == (new, SHARE_ISIN)


# ---------------------------------------------------------------------------------------
# Imports that would change what a link was approved for
# ---------------------------------------------------------------------------------------


def _import_as_same_share(conn, cfg, spec: dict) -> int:
    """Import a file and answer that its ISIN belongs to the holding saved without one."""
    raw, name = spec["raw"], spec["name"]
    given = {"pan_confirmations": {}, "instrument_answers": {}}
    asked = preview_import(conn, raw, name)
    given["pan_confirmations"] = {u.account_key: PAN for u in asked.unconfirmed_accounts}
    given["instrument_answers"] = {
        q.instrument_key: f"use_existing:{q.candidate_instrument_id}"
        for q in asked.instrument_questions
    }
    assert given["instrument_answers"]
    return commit_import(conn, cfg, preview_import(conn, raw, name, **given), raw, **given).import_file_id


def test_a_file_cannot_give_a_linked_holding_another_isin(db) -> None:
    cfg, conn = db
    import_file(conn, cfg, _trades(("ALPHA", "", "2022-01-10", "buy", "10", "100", "T1")))
    src = _id_of(conn, "ALPHA")
    dst = _instrument(conn, name="Alpha Ltd", isin=SHARE_ISIN)
    _event(conn, _account(conn), dst, "BUY", "2023-01-10", "3", "330")
    link = create_same_security_link(conn, src, SHARE_ISIN)
    other = _trades(("ALPHA", "INE000A01029", "2024-01-10", "buy", "1", "100", "T2"), name="b.csv")
    before = _held(conn)
    with pytest.raises(IngestionError, match="linked to another holding as the same security"):
        _import_as_same_share(conn, cfg, other)
    assert _held(conn) == before

    undo_same_security_link(conn, link)
    _import_as_same_share(conn, cfg, other)
    assert _held(conn)["ALPHA"] == ("INE000A01029", D("11"), D("1100"))


def test_an_import_that_gave_the_isin_is_undone_only_after_the_link(db) -> None:
    cfg, conn = db
    import_file(conn, cfg, _trades(("ALPHA", "", "2022-01-10", "buy", "10", "100", "T1")))
    file_id = _import_as_same_share(
        conn, cfg, _trades(("ALPHA", SHARE_ISIN, "2023-01-10", "buy", "1", "100", "T2"), name="b.csv")
    )
    import_file(
        conn, cfg, _trades(("ALPHA-T", "", "2021-01-10", "buy", "4", "100", "T3"), name="c.csv")
    )
    link = create_same_security_link(conn, _id_of(conn, "ALPHA-T"), SHARE_ISIN)
    before = _held(conn)
    with pytest.raises(IngestionError, match="Undo that link"):
        reverse_import(conn, file_id)
    assert _held(conn) == before == {"ALPHA": (SHARE_ISIN, D("15"), D("1500"))}
    undo_same_security_link(conn, link)
    reverse_import(conn, file_id)
    assert _held(conn)["ALPHA"] == (None, D("10"), D("1000"))


def test_a_linked_isin_is_not_released_to_another_currency(db) -> None:
    cfg, conn = db
    us_isin = "US0000000001"
    header = "account,pan,kind,isin,ticker,name,currency,event_type,trade_date,quantity,price,amount,fees"
    files = [
        f"{header}\nA1,{PAN},equity,{isin},ACME,{name},{ccy},BUY,2024-01-1{day},1,10,10,0\n".encode()
        for day, (isin, name, ccy) in enumerate(
            [("", "Acme no ISIN", "INR"), (us_isin, "Acme", "INR"), (us_isin, "Acme", "USD")]
        )
    ]

    def add(raw: bytes) -> int:
        asked = preview_import(conn, raw, "file.csv")
        pans = {u.account_key: PAN for u in asked.unconfirmed_accounts}
        ready = preview_import(conn, raw, "file.csv", pan_confirmations=pans)
        return commit_import(
            conn, cfg, ready, raw, pan_confirmations=pans, confirm_foreign_isin_rupees=True
        ).import_file_id

    added = [add(raw) for raw in files[:2]]
    link = create_same_security_link(conn, _id_of(conn, "Acme no ISIN"), us_isin)
    for file_id in added:
        reverse_import(conn, file_id)
    with pytest.raises(IngestionError, match="active same-security links"):
        add(files[2])
    undo_same_security_link(conn, link)
    add(files[2])
    export_ledger_archive(conn)


# ---------------------------------------------------------------------------------------
# Ledger export and restore
# ---------------------------------------------------------------------------------------


def _restore(tmp_path: Path, archive: bytes, name: str):
    cfg, conn = fresh_db(tmp_path / name)
    commit_import(conn, cfg, preview_import(conn, archive, "ledger.zip"), archive)
    return conn


def _edit_links(archive: bytes, **values: str) -> bytes:
    return _edit_rows(archive, "instrument_links.csv", **values)


def _edit_rows(archive: bytes, filename: str, **values: str) -> bytes:
    src, out = zipfile.ZipFile(io.BytesIO(archive)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == filename:
                rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
                buf = io.StringIO()
                writer = csv.DictWriter(buf, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows({**row, **values} for row in rows)
                data = buf.getvalue().encode()
            zf.writestr(info, data)
    return out.getvalue()


@pytest.mark.parametrize("undone", [False, True])
def test_a_link_and_its_undo_survive_export_and_restore(db, tmp_path, undone) -> None:
    cfg, conn = db
    import_file(conn, cfg, _trades(SGB_BUY, GSEC_BUY))
    import_file(conn, cfg, _cas())
    items = _link_bonds(cfg, conn)
    if undone:
        for item in items:
            undo_review_item(conn, item)
    copy = _restore(tmp_path, export_ledger_archive(conn), "copy")
    assert _held(copy) == _held(conn)
    assert (_held(copy) == LINKED) is not undone
    if not undone:
        gold = copy.execute("SELECT id FROM instruments WHERE isin = ?", (SGB_ISIN,)).fetchone()[0]
        (link,) = same_security_links(copy, gold)
        undo_same_security_link(copy, link.link_id)
        assert _held(copy)["SGBFEB24-GB"] == (None, D("5"), D("19000"))
    copy.close()


@pytest.mark.parametrize("values", [{"changed_on": "2024-01-10"}, {"old_isin": "INE000A01029"}])
def test_an_archive_link_with_half_of_an_isin_change_is_refused(db, tmp_path, values) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, {"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA"})
    create_same_security_link(conn, src, isin)
    with pytest.raises(IngestionError, match="instrument_links.csv line"):
        _restore(tmp_path, _edit_links(export_ledger_archive(conn), **values), "copy")


def test_an_archive_link_between_two_provident_funds_is_refused(db, tmp_path) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, {"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA"})
    create_same_security_link(conn, src, isin)
    archive = _edit_rows(export_ledger_archive(conn), "instruments.csv", kind="epf")
    with pytest.raises(IngestionError, match="joins different kinds"):
        _restore(tmp_path, archive, "copy")


def test_an_archive_link_between_two_currencies_is_refused(db, tmp_path) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, {"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA"})
    dollars = _instrument(conn, name="Acme", isin="US0000000001", currency="USD")
    create_same_security_link(conn, src, isin)
    archive = _edit_links(
        export_ledger_archive(conn), new_instrument_id=str(dollars), new_isin="US0000000001"
    )
    with pytest.raises(IngestionError, match="joins two currencies"):
        _restore(tmp_path, archive, "copy")


# ---------------------------------------------------------------------------------------
# Proposals: the holding's page, REST and MCP
# ---------------------------------------------------------------------------------------


def _op(instrument_id: int, isin: str) -> dict:
    return {"op": "same_security", "instrument_id": instrument_id, "same_as_isin": isin}


def test_a_link_is_proposed_alone_and_only_with_an_isin(db) -> None:
    ok = _op(1, " ine000a01011 ")
    assert validate_change_set_payload(operations=[ok])["operations"] == [_op(1, SHARE_ISIN)]
    split = {
        "op": "corporate_action", "action_kind": "SPLIT", "instrument_id": 1,
        "ex_date": "2024-01-10", "ratio_num": "2", "ratio_den": "1",
    }  # fmt: skip
    for operations, words in (
        ([ok, _op(2, SHARE_ISIN)], "only one"),
        ([ok, split], "only one"),
        ([_op(1, "ALPHA")], "12-character ISIN"),
        ([_op(0, SHARE_ISIN)], "positive integer"),
        ([{**ok, "ex_date": "2024-01-10"}], "unknown field"),
    ):
        with pytest.raises(ChangeSetValidationError, match=words):
            validate_change_set_payload(operations=operations)
    for first, other in ((ok, split), (split, ok), (ok, _op(2, SHARE_ISIN))):
        with pytest.raises(ChangeSetValidationError, match="every choice of a same_security"):
            validate_change_set_payload(
                operations=[first], choices=[{"label": "Other", "operations": [other]}]
            )


def test_the_owners_pick_wins_over_an_agents_and_can_be_proposed_again(db) -> None:
    cfg, conn = db
    src, isin = _pair(conn, {"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA", "name": "Z"})
    other = _instrument(conn, name="Other", isin="INE000A01029")
    _event(conn, 1, other, "BUY", "2022-02-10", "1", "10")
    guess = _op(src, "INE000A01029")
    enqueue_change_set(
        conn,
        operations=[guess],
        choices=[{"id": "option-2", "label": "Other", "operations": [guess]}],
        producer="mcp",
        producer_label="Agent",
    )
    item = propose_same_security(conn, src, isin)
    assert [i["id"] for i in list_review_items(conn)["items"]] == [item], "one item per holding"
    reject_review_item(conn, item)
    assert propose_same_security(conn, src, isin) == item
    assert get_review_item(conn, item)["state"] == "pending"
    _approve(cfg, conn, item)
    assert _held(conn)["Z"] == (isin, D("13"), D("1330"))
    undo_review_item(conn, item)

    again = propose_same_security(conn, src, isin)
    preview = _approve(cfg, conn, again)
    assert preview["operations"][0]["description"] == f"Alpha is the same security as Z ({isin})"
    assert _held(conn)["Z"] == (isin, D("13"), D("1330"))


def test_a_refused_pick_is_explained_at_once_and_queues_nothing(db) -> None:
    _cfg, conn = db
    src, isin = _pair(conn, {"kind": "mutual_fund"}, {"isin": SHARE_ISIN})
    with pytest.raises(ReviewQueueError, match="different kinds"):
        propose_same_security(conn, src, isin)
    assert list_review_items(conn)["items"] == []


def test_a_holding_is_linked_from_its_page_and_unlinked_from_the_other(db) -> None:
    cfg, conn = db
    import_file(conn, cfg, _trades(SGB_BUY))
    import_file(conn, cfg, _cas())
    src = _id_of(conn, "SGBFEB24-GB")
    gold = _id_of(conn, "SGB 2.75% FEB 2024 TR-V")
    client = client_for(cfg, conn)
    options = client.get(f"/api/holdings/{src}").json()["same_security_options"]
    assert options == [{"isin": SGB_ISIN, "name": "SGB 2.75% FEB 2024 TR-V", "symbol_matches": True}]
    url = f"/api/holdings/{src}/same-security"
    refused = client.post(url, json={"same_as_isin": GSEC_ISIN}, headers=HDRS)
    assert refused.status_code == 400 and SGB_ISIN in refused.json()["detail"]

    made = client.post(url, json={"same_as_isin": SGB_ISIN}, headers=HDRS)
    assert made.status_code == 200, made.text
    item = made.json()["review_item_id"]
    shown = client.get(f"/api/review-items/{item}").json()
    assert shown["change_set_kind"] == "same_security"
    assert _id_of(conn, "SGBFEB24-GB") in {
        h["instrument_id"] for h in client.get("/api/holdings").json()
    }, "nothing changes before approval"
    _approve(cfg, conn, item)

    detail = client.get(f"/api/holdings/{gold}").json()
    assert (detail["holding"]["units"], detail["holding"]["cost_basis"]) == ("5.0000", "19000.00")
    (link,) = detail["same_security_links"]
    assert (link["name"], link["ticker"]) == ("SGBFEB24-GB", "SGBFEB24-GB")
    assert detail["same_security_options"] == []
    path = f"/api/same-security-links/{link['link_id']}"
    assert client.delete(path, headers=HDRS).status_code == 200
    assert client.delete(path, headers=HDRS).status_code == 400
    assert client.get(f"/api/holdings/{gold}").json()["same_security_links"] == []
    assert client.get(f"/api/holdings/{src}").json()["same_security_options"] == options

    again = client.post(url, json={"same_as_isin": SGB_ISIN}, headers=HDRS).json()["review_item_id"]
    _approve(cfg, conn, again)
    assert "SGBFEB24-GB" not in _held(conn)


def test_an_agent_can_propose_a_link_for_the_user_to_approve(db) -> None:
    cfg, conn = db
    src, isin = _pair(conn, {"ticker": "ALPHA"}, {"isin": SHARE_ISIN, "ticker": "ALPHA", "name": "Z"})
    mcp_call(cfg, "propose_corporate_action", {"operations": [_op(src, isin)]})
    (item,) = list_review_items(conn)["items"]
    assert item["change_set_kind"] == "same_security"
    assert item["title"] == f"Alpha is the same security as Z ({isin})"
    assert len(_held(conn)) == 2
    _approve(cfg, conn, item["id"])
    assert _held(conn) == {"Z": (isin, D("13"), D("1330"))}
