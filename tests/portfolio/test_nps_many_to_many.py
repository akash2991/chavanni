"""NPS scheme changes with several debits and several credits sharing one change_id.

All PRANs, PANs, schemes and figures are made up.
"""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import replace
from datetime import date
from decimal import Decimal
from itertools import permutations
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from chavanni.core.analytics.returns import (
    portfolio_cashflows,
    returns_left_out,
    twr_and_series,
    xirr,
)
from chavanni.core.db.connect import connect_rw
from chavanni.core.ingest import statement_schema
from chavanni.core.ingest.models import IngestionError
from chavanni.core.ingest.parsers.chavanni_csv import parse_chavanni_csv
from chavanni.core.ingest.pipeline import commit, preview_import
from chavanni.core.ingest.pipeline.preview import preview_statement
from chavanni.core.ledger import moves
from chavanni.core.ledger.engine import load_ledger, replay_lots
from chavanni.core.ledger.models import Ledger
from chavanni.core.ledger.quality import event_facts_with_replay, event_quality
from chavanni.core.nps import validate_nps_scheme_change_events
from tests.portfolio.test_nps_undo_and_costs import (
    NPS_CSV_HEADER,
    ORIGIN,
    PAN,
    PRAN,
    _archive_roundtrip,
    _cfg,
    _contribute,
    _csv_import,
    _csv_row,
    _events,
    _holdings,
    _nps_direct_ledger,
    _pinned_clock,  # noqa: F401 - autouse clock for the API tests
    _set_nav,
)
from tests.support.app import client_with_own_connection as _client

D = Decimal
# Scheme, purchase date, units, cost and extra event fields.
Buy = tuple[int, date, str, str, dict[str, object]]
# Kind, scheme, date, units and change_amount.
Leg = tuple[str, int, date, str, str]
# Purchase date, units, cost and fees of an open lot; None where the ledger doesn't know it.
Lot = tuple[date | None, Decimal, Decimal | None, Decimal | None]


def _ledger(buys: list[Buy], legs: list[Leg], *, shuffled: bool = False) -> Ledger:
    """Purchases, then one scheme change; `shuffled` reverses the legs and all event IDs."""
    contributions = [(iid, day, D(qty), D(amount)) for iid, day, qty, amount, _ in buys]
    ledger, _ = _nps_direct_ledger(contributions, [], accounts=5)
    events = [replace(ev, **patch) for ev, (*_, patch) in zip(ledger.events, buys, strict=True)]
    for kind, iid, day, qty, rupees in reversed(legs) if shuffled else legs:
        detail = {"nps_scheme_change": True, "change_id": "nm", "change_amount": rupees}
        events.append(
            replace(
                events[0], event_type=kind, account_id=iid, instrument_id=iid, trade_date=day,
                quantity=D(qty), price=D("0"), amount=D("0"), fees=D("0"), detail=detail,
            )
        )  # fmt: skip
    ids = range(90, 90 - len(events), -1) if shuffled else range(1, len(events) + 1)
    events = [replace(ev, id=i, dedup_key=f"nm{i}") for ev, i in zip(events, ids, strict=True)]
    return replace(ledger, events=events)


def _sorted(lots: list[Lot]) -> list[Lot]:
    return sorted(lots, key=lambda t: (t[0] or date.min, t[1], t[2] is None, t[2] or 0, t[3] or 0))


def _lots(ledger: Ledger, as_of: date | None = None) -> dict[int, list[Lot]]:
    out: dict[int, list[Lot]] = {}
    for lot in replay_lots(ledger, as_of=as_of).open_lots:
        out.setdefault(lot.instrument_id, []).append((
            lot.acq_date if lot.acquired_known else None,
            lot.remaining_units,
            lot.remaining_cost if lot.cost_known else None,
            lot.remaining_fees if lot.cost_known else None,
        ))  # fmt: skip
    return {iid: _sorted(lots) for iid, lots in out.items()}


def test_one_debit_keeps_tiny_purchases_separate_in_both_credits() -> None:
    first, second = date(2025, 1, 1), date(2025, 1, 2)
    day = date(2025, 2, 1)
    ledger = _ledger(
        [(1, first, "0.00000001", "1", {}), (1, second, "0.00000002", "2", {})],
        [
            ("TRANSFER_OUT", 1, day, "0.00000003", "3.00"),
            ("TRANSFER_IN", 2, day, "3", "1.00"),
            ("TRANSFER_IN", 3, day, "6", "2.00"),
        ],
    )
    assert _lots(ledger) == {
        2: [(first, D("1"), D("0.33"), D("0")), (second, D("2"), D("0.67"), D("0"))],
        3: [(first, D("2"), D("0.67"), D("0")), (second, D("4"), D("1.33"), D("0"))],
    }


def test_two_debits_to_three_credits_split_exactly_whatever_the_order() -> None:
    feb1, feb3 = date(2025, 2, 1), date(2025, 2, 3)
    buys: list[Buy] = [
        (1, date(2025, 1, 1), "1", "10.00", {"fees": D("0.01")}),
        (2, date(2025, 1, 2), "2", "10.01", {}),
    ]
    legs: list[Leg] = [
        ("TRANSFER_OUT", 1, feb1, "1", "33.34"),
        ("TRANSFER_OUT", 2, feb1, "2", "66.66"),
        ("TRANSFER_IN", 3, feb3, "1.11111111", "33.33"),
        ("TRANSFER_IN", 4, feb3, "1.11111111", "33.33"),
        ("TRANSFER_IN", 5, feb3, "1.11111112", "33.34"),
    ]
    ledger = _ledger(buys, legs)
    rep = replay_lots(ledger)
    lots = rep.open_lots
    assert len({lot.lot_id for lot in lots}) == len(lots)
    assert all(lot.cost_known and lot.acquired_known for lot in lots)
    # Units follow each debit's rupee share, rounded down to 8 places; the last debit takes the remainder.
    assert {(lot.instrument_id, lot.acq_date.day): lot.remaining_units for lot in lots} == {
        (3, 1): D("0.37044444"), (3, 2): D("0.74066667"),
        (4, 1): D("0.37044444"), (4, 2): D("0.74066667"),
        (5, 1): D("0.37044444"), (5, 2): D("0.74066668"),
    }  # fmt: skip
    # Each purchase's cost and fees split by credit rupees to the paisa and add up exactly.
    for day, cost, fees in ((1, D("10.00"), D("0.01")), (2, D("10.01"), D("0"))):
        parts = [lot for lot in lots if lot.acq_date.day == day]
        assert sum(lot.remaining_cost for lot in parts) == cost
        assert sum(lot.remaining_fees for lot in parts) == fees
        for lot in parts:
            share = D("33.34") if lot.instrument_id == 5 else D("33.33")
            assert lot.remaining_cost == lot.remaining_cost.quantize(D("0.01"))
            assert abs(lot.remaining_cost - cost * share / 100) <= D("0.01")
    for ev in ledger.events:
        if ev.detail.get("nps_scheme_change"):
            assert event_quality(ledger, ev, replay=rep).reasons == (), ev.id
    assert _lots(_ledger(buys, legs, shuffled=True)) == _lots(ledger)
    # Creating C before E changes their database IDs, not which purchase gets the remainder.
    swapped = _ledger(buys, legs)
    swapped.instruments[1], swapped.instruments[2] = (
        replace(swapped.instruments[2], id=1),
        replace(swapped.instruments[1], id=2),
    )
    swapped.events[:] = [
        replace(ev, instrument_id=3 - ev.instrument_id, account_id=3 - ev.account_id)
        if ev.instrument_id in (1, 2) else ev
        for ev in swapped.events
    ]
    assert _lots(swapped) == _lots(ledger)


def test_rounding_a_small_fee_never_gives_a_credit_negative_fees() -> None:
    day = date(2025, 2, 1)
    ledger = _ledger(
        [(1, date(2025, 1, 1), "1", "100", {"fees": D("0.02")})],
        [
            ("TRANSFER_OUT", 1, day, "1", "100"),
            ("TRANSFER_IN", 2, day, "1", "26"),
            ("TRANSFER_IN", 3, day, "1", "26"),
            ("TRANSFER_IN", 4, day, "1", "26"),
            ("TRANSFER_IN", 5, day, "1", "22"),
        ],
    )
    fees = [lot.remaining_fees for lot in replay_lots(ledger).open_lots]
    assert sorted(fees) == [D("0"), D("0"), D("0.01"), D("0.01")]


def test_repeated_rebalances_keep_one_lot_per_purchase_per_destination() -> None:
    ledger, paid = _nps_direct_ledger(
        [(iid, date(2025, 1, day), D("1"), D("100")) for iid in (1, 2, 3) for day in range(1, 13)],
        [], accounts=6,
    )
    ledger.events[:] = [replace(ev, fees=D("0.07")) for ev in ledger.events]
    origins = {ev.id for ev in ledger.events}
    sources, destinations = (1, 2, 3), (4, 5, 6)
    for day in range(1, 9):
        for iid in (*sources, *destinations):
            ledger.events.append(replace(
                ledger.events[0], id=len(ledger.events) + 1, account_id=iid, instrument_id=iid,
                event_type="TRANSFER_OUT" if iid in sources else "TRANSFER_IN",
                trade_date=date(2025, 2, day), quantity=D("12"), price=D(0), amount=D(0), fees=D(0),
                detail={"change_id": str(day), "nps_scheme_change": True, "change_amount": "1200"},
            ))
        sources, destinations = destinations, sources

    rep = replay_lots(ledger)
    lots = rep.open_lots
    assert not rep.unmatched_disposals
    assert len(lots) == len(origins) * len(sources)
    assert len({lot.lot_id for lot in lots}) == len(lots)
    assert sum(lot.remaining_cost for lot in lots) == paid
    for iid in sources:
        held = [lot for lot in lots if lot.instrument_id == iid]
        assert {lot.origin_event_id for lot in held} == origins
        assert sum(lot.remaining_units for lot in held) == D("12")
    for origin in origins:
        parts = [lot for lot in lots if lot.origin_event_id == origin]
        assert sum(lot.remaining_cost for lot in parts) == D("100")
        assert sum(lot.remaining_fees for lot in parts) == D("0.07")
        assert all(lot.original_units == lot.remaining_units for lot in parts)
        assert all(lot.unit_cost == lot.remaining_cost / lot.remaining_units for lot in parts)


def test_fifo_unknowns_and_missing_history_stay_with_their_own_share() -> None:
    day = date(2025, 2, 1)
    ledger = _ledger(
        [
            (1, date(2025, 1, 1), "4", "40", {}),
            (
                2,
                date(2025, 1, 2),
                "2",
                "0",
                {"detail": {"nps_contribution": True, "cost_known": False}},
            ),
            (
                2,
                date(2025, 1, 4),
                "2",
                "50",
                {"detail": {"nps_contribution": True, "acquired_known": False}},
            ),
        ],
        [
            # Scheme 1 sends 6 units but only 4 have a recorded purchase.
            ("TRANSFER_OUT", 1, day, "6", "60.00"),
            ("TRANSFER_OUT", 2, day, "4", "40.00"),
            ("TRANSFER_IN", 3, day, "3", "30.00"),
            ("TRANSFER_IN", 4, day, "7", "70.00"),
        ],
    )
    # Scheme 1's 60% splits 4 : 2 into its purchase and missing history; scheme 2's 40% splits
    # 2 : 2 into its unknown-cost and unknown-date purchases.
    assert _lots(ledger) == {
        3: _sorted([
            (date(2025, 1, 1), D("1.2"), D("12"), D("0")),
            (None, D("0.6"), None, None),
            (date(2025, 1, 2), D("0.6"), None, None),
            (None, D("0.6"), D("15"), D("0")),
        ]),
        4: _sorted([
            (date(2025, 1, 1), D("2.8"), D("28"), D("0")),
            (None, D("1.4"), None, None),
            (date(2025, 1, 2), D("1.4"), None, None),
            (None, D("1.4"), D("35"), D("0")),
        ]),
    }  # fmt: skip
    rep = replay_lots(ledger)
    short = next(ev for ev in ledger.events if ev.event_type == "TRANSFER_OUT")
    reasons = event_quality(ledger, short, replay=rep).reasons
    assert len(reasons) == 1
    assert "missing 2 units" in reasons[0].detail
    for credit in (ev for ev in ledger.events if ev.event_type == "TRANSFER_IN"):
        facts = event_facts_with_replay(ledger, credit, rep)
        assert not facts.cost_known and not facts.acquired_known


def _rows(**changes: dict[str, object]) -> list[dict[str, object]]:
    """Two debits followed by two credits exactly 30 days later."""
    base = {
        "d1": ("TRANSFER_OUT", 1, "2025-02-01", "6", "70.00"),
        "d2": ("TRANSFER_OUT", 2, "2025-02-01", "4", "30.00"),
        "c1": ("TRANSFER_IN", 3, "2025-03-03", "3.333", "33.33"),
        "c2": ("TRANSFER_IN", 4, "2025-03-03", "7", "66.67"),
    }
    rows = []
    for name, (kind, iid, day, qty, rupees) in base.items():
        extra = dict(changes.get(name, {}))
        detail = {"nps_scheme_change": True, "change_id": "nm", "change_amount": rupees}
        rows.append({
            "kind": "nps", "event_type": kind, "instrument_id": iid, "trade_date": day,
            "quantity": qty, "price": "0", "amount": "0", "fees": "0", "tier": "I",
            "pran": PRAN, "owner_pan": PAN, **extra,
            "detail": {**detail, **extra.get("detail", {})},  # type: ignore[dict-item]
        })  # fmt: skip
    return rows


def test_complete_change_is_accepted_within_a_paisa() -> None:
    validate_nps_scheme_change_events(_rows())
    validate_nps_scheme_change_events(_rows(c2={"detail": {"change_amount": "66.68"}}))


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"c2": {"detail": {"change_amount": "66.69"}}}, id="totals-differ"),
        pytest.param({"c2": {"detail": {"change_amount": None}}}, id="credit-without-amount"),
        pytest.param({"c2": {"instrument_id": 1}}, id="credit-to-a-debit-scheme"),
        pytest.param({"c2": {"instrument_id": 3}}, id="two-credits-to-one-scheme"),
        pytest.param({"d2": {"trade_date": "2025-02-02"}}, id="two-debit-dates"),
        pytest.param({"c1": {"trade_date": "2025-02-04"}}, id="two-credit-dates"),
        pytest.param(dict.fromkeys(("c1", "c2"), {"trade_date": "2025-01-31"}), id="early"),
        pytest.param(dict.fromkeys(("c1", "c2"), {"trade_date": "2025-03-04"}), id="day-31"),
        pytest.param({"c2": {"pran": "220000000087"}}, id="credit-to-another-pran"),
        pytest.param({"c1": {"owner_pan": "FGHIJ5678K"}}, id="other-pan"),
        pytest.param({"c2": {"tier": "II"}}, id="tier-i-to-tier-ii"),
        pytest.param(dict.fromkeys(("d1", "d2"), {"tier": "II"}), id="tier-ii-to-tier-i"),
        pytest.param({"d1": {"tier": "II"}}, id="mixed-debit-tiers"),
    ],
)
def test_unclear_change_is_refused(changes: dict[str, dict[str, object]]) -> None:
    with pytest.raises(ValueError):
        validate_nps_scheme_change_events(_rows(**changes))


SCHEMES = {
    "E": ("SM001003", "SBI NPS Scheme E Tier I"),
    "C": ("SM001004", "SBI NPS Scheme C Tier I"),
    "G": ("SM001005", "SBI NPS Scheme G Tier I"),
    "A": ("SM001006", "SBI NPS Scheme A Tier I"),
}


def _switch(cid: str, legs: dict[str, int], *, day: str = "2025-02-01") -> str:
    rows = []
    for asset, amount in legs.items():
        code, name = SCHEMES[asset]
        row = _csv_row(
            scheme_code=code, name=name, manager="SBI Pension Funds", asset_class=asset,
            event_type="TRANSFER_OUT" if amount < 0 else "TRANSFER_IN",
            day=day, qty=str(D(abs(amount)) / 10), price="0", amount="0",
        )
        rows.append(row.rstrip("\n") + f",{cid},{abs(amount)}\n")
    return "".join(rows)


CHANGE_HEADER = NPS_CSV_HEADER.rstrip("\n") + ",change_id,change_amount\n"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "extra", ["none", "later_credit", "missing_purchase", "missing_source", "returned_to_source"],
)
def test_funded_same_day_splits_use_available_credits_before_breaking_cycles(
    tmp_path: Path, reverse: bool, extra: str,
) -> None:
    cfg = _cfg(tmp_path)
    client = _client(cfg)
    bought = 4 if extra in ("missing_source", "returned_to_source") else 10
    _contribute(client, day="2025-01-01", qty=str(bought), price="10")
    changes = [
        _switch("first", {"E": -50, "G": 20, "C": 30}),
        _switch("second", {"G": -20, "E": 10, "C": 10}),
        _switch("third", {"C": -40, "G": 30, "E": 10}),
    ]
    expected = {"E": 7, "G": 3}
    if extra == "later_credit":
        changes.append(_switch("later", {"E": -70}) + _switch("later", {"A": 70}, day="2025-02-03"))
        expected = {"A": 7, "G": 3}
    missing = {"missing_purchase": 1, "missing_source": 6, "returned_to_source": 6}.get(extra, 0)
    if missing:
        changes.append(_switch("missing", {"A": -10 * missing, "E": 10 * missing}))
        expected = {"E": bought + missing - 3, "G": 3}
    if extra == "returned_to_source":
        changes[2] = _switch("third", {"C": -40, "G": 20, "E": 10, "A": 10})
        expected = {"E": 7, "G": 2, "A": 1}
    if reverse:
        changes.reverse()
    _csv_import(client, CHANGE_HEADER + "".join(changes), "chain.csv")
    conn = connect_rw(cfg.db_path)
    try:
        ledger = load_ledger(conn)
    finally:
        conn.close()
    rep = replay_lots(ledger)
    assert [
        (ledger.instruments[row.instrument_id].ticker, row.units) for row in rep.unmatched_disposals
    ] == ([(SCHEMES["A"][0], missing)] if missing else [])
    assert sum(lot.remaining_units for lot in rep.open_lots if not lot.cost_known) == missing
    assert sum(lot.remaining_units for lot in rep.open_lots if not lot.acquired_known) == missing
    assert sum(lot.remaining_cost for lot in rep.open_lots if lot.cost_known) == bought * 10
    assert {h["ticker"]: D(h["units"]) for h in _holdings(client).values()} == {
        SCHEMES[asset][0]: qty for asset, qty in expected.items()
    }
    if extra == "later_credit":
        gap = replay_lots(ledger, as_of=date(2025, 2, 2))
        assert not gap.unmatched_disposals
        assert sum(lot.remaining_units for lot in gap.open_lots) == 3
        assert sum(lot.remaining_cost for lot in gap.open_lots if lot.cost_known) == 30


def test_shortfall_search_cannot_crowd_out_a_fully_funded_order(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    client = _client(cfg)
    _contribute(client, day="2025-01-01", qty="27", price="10")
    changes = [
        {"C": -10, "E": 10},
        {"C": -20, "E": 10, "G": 10},
        {"C": -170, "G": 30, "E": 140},
        {"E": -190, "A": 170, "G": 20},
        {"E": -80, "C": 80},
        {"G": -30, "A": 10, "E": 20},
        {"E": -180, "C": 110, "A": 70},
        {"G": -10, "E": 10},
        {"G": -10, "E": 10},
        {"E": -10, "C": 10},
        {"C": -10, "E": 10},
        {"E": -20, "A": 10, "C": 10},
        {"G": -10, "E": 10},
        {"E": -10, "G": 10},
    ]
    text = CHANGE_HEADER + "".join(_switch(f"move-{i:02}", legs) for i, legs in enumerate(changes))
    _csv_import(client, text, "busy-day.csv")
    conn = connect_rw(cfg.db_path)
    try:
        ledger = load_ledger(conn)
    finally:
        conn.close()
    rep = replay_lots(ledger)
    assert not rep.unmatched_disposals
    assert sum(lot.remaining_cost for lot in rep.open_lots if lot.cost_known) == 270
    assert sum(lot.remaining_units for lot in rep.open_lots if lot.cost_known) == 27


def test_missing_split_can_fund_a_second_debit_from_the_returned_units(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    client = _client(cfg)
    _contribute(client, day="2025-01-01", qty="10", price="10")
    text = (
        CHANGE_HEADER
        + _switch("split", {"C": -40, "A": 20, "G": 20})
        + _switch("second", {"C": -10, "E": 10})
        + _switch("return", {"G": -20, "C": 20})
    )
    _csv_import(client, text, "missing-split.csv")
    conn = connect_rw(cfg.db_path)
    try:
        ledger = load_ledger(conn)
    finally:
        conn.close()
    rep = replay_lots(ledger)
    assert [
        (ledger.instruments[row.instrument_id].ticker, row.units) for row in rep.unmatched_disposals
    ] == [(SCHEMES["C"][0], 4)]
    assert sum(lot.remaining_units for lot in rep.open_lots if not lot.cost_known) == 4
    assert sum(lot.remaining_cost for lot in rep.open_lots if lot.cost_known) == 100
    assert {h["ticker"]: D(h["units"]) for h in _holdings(client).values()} == {
        SCHEMES["E"][0]: 11, SCHEMES["A"][0]: 2, SCHEMES["C"][0]: 1,
    }


@pytest.mark.parametrize("action", ["replace_existing", "keep_both", "replace_with_pair"])
def test_balanced_subset_cannot_split_a_change(tmp_path: Path, action: str) -> None:
    client = _client(_cfg(tmp_path))
    _setup(client)
    original = _switch("original", {"E": -60, "G": 60, "C": -40, "A": 40})
    _csv_import(client, CHANGE_HEADER + original, "original.csv")
    before = {e["id"] for e in _events(client)}
    legs = {"E": -65, "G": 65}
    if action != "replace_with_pair":
        legs.update(C=-35, A=35)
    revised = CHANGE_HEADER + _switch("revised", legs)
    preview = client.post(
        "/api/imports/preview", files={"file": ("revised.csv", revised.encode(), "text/csv")},
        headers=ORIGIN,
    ).json()
    assert [d["status"] for d in preview["diff_events"]] == ["conflict"] * len(legs)
    answer = "keep_both" if action == "keep_both" else "replace_existing"
    result = client.post(
        "/api/imports/commit",
        json={
            "preview_token": preview["preview_token"],
            "conflict_resolutions": {
                str(d["row_index"]): answer if i < 2 else "skip"
                for i, d in enumerate(preview["diff_events"])
            },
        },
        headers=ORIGIN,
    )
    assert result.status_code == 400, result.text
    assert "whole change" in result.json()["detail"]
    assert {e["id"] for e in _events(client)} == before
    if action == "replace_existing":
        _csv_import(client, revised, "revised.csv", resolution="replace_existing")
        active = [e["nps_change_id"] for e in _events(client) if e.get("nps_scheme_change")]
        assert active == ["revised"] * 4


@pytest.mark.parametrize("order", list(permutations(range(3))))
@pytest.mark.parametrize("extra", ["none", "later_credit", "unfunded"])
def test_same_day_debits_competing_for_the_same_purchase(
    tmp_path: Path, order: tuple[int, ...], extra: str,
) -> None:
    cfg = _cfg(tmp_path)
    client = _client(cfg)
    _contribute(client, day="2025-01-01", qty="4", price="10")
    changes = [
        _switch("to-a", {"E": -20, "A": 20}),
        _switch("back", {"A": -20, "E": 10, "G": 10}),
        _switch("last", {"E": -30}) + _switch(
            "last", {"C": 20, "G": 10}, day="2025-02-02" if extra == "later_credit" else "2025-02-01",
        ),
    ]
    text = CHANGE_HEADER + "".join(changes[i] for i in order)
    if extra == "unfunded":
        source = _csv_row(
            scheme_code="SM008002", name="HDFC NPS Scheme G Tier I", manager="HDFC Pension",
            asset_class="G", event_type="TRANSFER_OUT", day="2025-02-01", qty="1", price="0", amount="0",
        )
        text += source.rstrip("\n") + ",other,10\n" + _switch("other", {"C": 10})
    _csv_import(client, text, "competing.csv")
    holdings = {h["ticker"]: h for h in _holdings(client).values()}
    assert set(holdings) == {SCHEMES[asset][0] for asset in ("G", "C")}
    assert holdings[SCHEMES["G"][0]]["cost_basis"] == "20.00"
    assert D(holdings[SCHEMES["G"][0]]["units"]) == 2
    assert D(holdings[SCHEMES["C"][0]]["units"]) == (3 if extra == "unfunded" else 2)
    conn = connect_rw(cfg.db_path)
    try:
        ledger = load_ledger(conn)
    finally:
        conn.close()
    rep = replay_lots(ledger)
    assert sum(lot.remaining_cost for lot in rep.open_lots if lot.cost_known) == 40
    assert [
        (ledger.instruments[row.instrument_id].ticker, row.units) for row in rep.unmatched_disposals
    ] == ([("SM008002", 1)] if extra == "unfunded" else [])


def test_random_id_for_unkeyed_pair_cannot_change_fifo_costs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = (
        CHANGE_HEADER
        + _switch("1", {"E": -40, "C": 40})
        + _switch("8", {"E": -30, "G": 20, "A": 10})
        + _switch("9", {"G": -20, "E": 20})
        + _switch("", {"E": -10, "A": 10}).replace(",,10\n", ",,\n")
    )
    costs = []
    for digit in ("0", "f"):
        uid = UUID(hex=digit * 32)
        monkeypatch.setattr(statement_schema, "uuid", SimpleNamespace(uuid4=lambda uid=uid: uid))
        client = _client(_cfg(tmp_path, digit))
        _contribute(client, day="2025-01-01", qty="1", price="10")
        _contribute(client, day="2025-01-02", qty="5", price="20")
        _csv_import(client, text, "same.csv")
        costs.append({h["ticker"]: D(h["cost_basis"]) for h in _holdings(client).values()})
    assert costs[0] == costs[1]
    assert sum(costs[0].values()) == 110


def test_pair_loop_can_draw_on_an_earlier_split_without_losing_cost(tmp_path: Path) -> None:
    client = _client(_cfg(tmp_path))
    _contribute(client, day="2025-01-01", qty="11", price="10")
    # The two E debits need 12 units. G can supply the extra unit before
    # E sends 5 to C; those 5 must not depend on the 4 C sends back.
    text = (
        CHANGE_HEADER
        + _switch("first", {"E": -70, "A": 50, "G": 20})
        + _switch("second", {"G": -20, "A": 10, "E": 10})
        + _switch("third", {"E": -50, "C": 50})
        + _switch("fourth", {"C": -40, "E": 40})
    )
    _csv_import(client, text, "split-and-pairs.csv")
    assert {h["ticker"]: h["cost_basis"] for h in _holdings(client).values()} == {
        SCHEMES["E"][0]: "40.00", SCHEMES["A"][0]: "60.00", SCHEMES["C"][0]: "10.00",
    }


def test_pair_loop_with_later_settling_split_keeps_known_cost(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    client = _client(cfg)
    _contribute(client, day="2025-01-01", qty="6", price="10")
    text = (
        CHANGE_HEADER
        + _switch("first", {"E": -30, "A": 30})
        + _switch("second", {"A": -10, "E": 10})
        + _switch("split", {"E": -40})
        + _switch("split", {"C": 30, "G": 10}, day="2025-02-02")
    )
    _csv_import(client, text, "delayed-split-and-pairs.csv")
    assert {
        h["ticker"]: (D(h["units"]), h["cost_basis"]) for h in _holdings(client).values()
    } == {
        SCHEMES["A"][0]: (2, "20.00"),
        SCHEMES["C"][0]: (3, "30.00"),
        SCHEMES["G"][0]: (1, "10.00"),
    }
    conn = connect_rw(cfg.db_path)
    try:
        ledger = load_ledger(conn)
    finally:
        conn.close()
    rep = replay_lots(ledger)
    assert not rep.unmatched_disposals
    assert sum(lot.remaining_cost for lot in rep.open_lots if lot.cost_known) == 60


@pytest.mark.parametrize("multiple_debits", [False, True])
def test_legacy_change_corrected_in_another_file_survives_archive_and_undo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, multiple_debits: bool,
) -> None:
    client = _client(_cfg(tmp_path))
    _contribute(client, day="2025-01-01", qty="10", price="10")
    if multiple_debits:
        _contribute(
            client, day="2025-01-02", qty="2", price="10", scheme_code=SCHEMES["G"][0],
            asset_class="G", name=SCHEMES["G"][1],
        )
    purchase = _csv_row(
        scheme_code=SCHEMES["E"][0], name=SCHEMES["E"][1], manager="SBI Pension Funds",
        asset_class="E", event_type="BUY", day="2025-03-01", qty="2", price="10", amount="20",
    )
    extra, _ = _csv_import(client, NPS_CSV_HEADER + purchase, "extra.csv")
    legs = {"E": -40, "G": -20, "C": 60} if multiple_debits else {"E": -60, "C": 60}
    pair = CHANGE_HEADER + _switch("pair", legs)
    _csv_import(client, pair, "pair.csv")
    corrected = pair.replace("TRANSFER_IN,2025-02-01,6,", "TRANSFER_IN,2025-02-01,5,")
    preview = client.post(
        "/api/imports/preview",
        files={"file": ("corrected.csv", corrected.encode(), "text/csv")}, headers=ORIGIN,
    ).json()
    # Simulate a commit saved by an older release, before atomic replacement was required.
    with monkeypatch.context() as old:
        old.setattr(commit, "_validate_committed_nps", lambda *args, **kwargs: None)
        saved = client.post(
            "/api/imports/commit",
            json={
                "preview_token": preview["preview_token"],
                "conflict_resolutions": {
                    str(row["row_index"]): "replace_existing" if i == len(legs) - 1 else "skip"
                    for i, row in enumerate(preview["diff_events"]) if row["status"] == "conflict"
                },
            },
            headers=ORIGIN,
        )
    assert saved.status_code == 200, saved.text
    credit = next(h for h in _holdings(client).values() if h["ticker"] == SCHEMES["C"][0])
    assert (D(credit["units"]), credit["cost_basis"]) == (5, "60.00")
    _archive_roundtrip(client, tmp_path, "legacy")
    undo = client.post(f"/api/imports/{extra['import_file_id']}/reverse", json={}, headers=ORIGIN)
    assert undo.status_code == 200, undo.text
    assert sum(D(h["cost_basis"]) for h in _holdings(client).values()) == (120 if multiple_debits else 100)


@pytest.mark.parametrize("opening", [False, True])
def test_preview_reused_legacy_id_does_not_join_debits_across_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opening: bool,
) -> None:
    cfg = _cfg(tmp_path)
    client = _client(cfg)
    _setup(client)
    legacy = _switch("shared", {"E": -60, "C": 60})
    if not opening:
        legacy = legacy.replace(",shared,60", ",shared,")
    _contribute(
        client, day="2025-01-03", qty="4", price="10", scheme_code=SCHEMES["G"][0],
        asset_class="G", name=SCHEMES["G"][1],
    )
    other = _switch("other", {"G": -40, "A": 40})
    _csv_import(client, CHANGE_HEADER + legacy + other, "legacy.csv")
    revised = _switch("shared", {"E": -60}, day="2025-01-31")
    revised += _switch("shared", {"C": 30, "A": 30})
    if opening:
        # Statement balances trigger replay inside load_ledger, before it returns.
        balance = _csv_row(
            scheme_code=SCHEMES["E"][0], name=SCHEMES["E"][1], manager="SBI Pension Funds",
            asset_class="E", event_type="OPENING_LOT", day="2025-01-10", qty="10", price="0", amount="0",
        )
        data = (CHANGE_HEADER + balance.rstrip("\n") + ",,\n" + revised).encode()
        parsed = parse_chavanni_csv(data)
        parsed.events[0].detail["opening_balance_only"] = True
        match = moves.match_nps_scheme_changes
        pooled = []

        def observe(ledger, cutoff=None):
            result = match(ledger, cutoff)
            group = [ev for ev in ledger.events if ev.detail.get("change_id") == "shared"]
            if len({ev.import_file_id for ev in group}) > 1:
                pooled.append(any(ev.id in result.out_to_ins for ev in group))
            return result

        monkeypatch.setattr(moves, "match_nps_scheme_changes", observe)
        conn = connect_rw(cfg.db_path)
        try:
            preview_statement(conn, parsed, hashlib.sha256(data).hexdigest(), "revised.csv")
        finally:
            conn.close()
        assert pooled and not any(pooled)
        return
    response = client.post(
        "/api/imports/preview",
        files={"file": ("revised.csv", (CHANGE_HEADER + revised).encode(), "text/csv")},
        headers=ORIGIN,
    )
    assert response.status_code == 200, response.text
    assert [row["status"] for row in response.json()["diff_events"]] == [
        "new", "conflict", "conflict",
    ]


@pytest.mark.parametrize("purchases", [{}, {"E": 1}, {"E": 10}, {"G": 5, "A": 5}])
def test_same_day_round_trip_cannot_supply_its_own_missing_units(
    tmp_path: Path, purchases: dict[str, int],
) -> None:
    cfg = _cfg(tmp_path)
    client = _client(cfg)
    recorded = sum(purchases.values())
    for asset, qty in purchases.items():
        code, name = SCHEMES[asset]
        _contribute(
            client, day="2025-01-01", qty=str(qty), price="10", scheme_code=code,
            asset_class=asset, name=name,
        )
    text = CHANGE_HEADER + _switch("split", {"E": -100, "G": 50, "A": 50})
    text += _switch("return", {"E": 100, "G": -50, "A": -50})
    _csv_import(client, text, "round-trip.csv")
    conn = connect_rw(cfg.db_path)
    try:
        ledger = load_ledger(conn)
    finally:
        conn.close()
    rep = replay_lots(ledger)
    lots = rep.open_lots
    assert sum(lot.remaining_units for lot in lots) == 10
    assert sum(lot.remaining_cost for lot in lots if lot.cost_known) == recorded * 10
    assert sum(lot.remaining_units for lot in lots if not lot.cost_known) == 10 - recorded
    assert sum(row.units for row in rep.unmatched_disposals) == 10 - recorded
    assert len(lots) <= 4  # At most two purchases in each destination.
    held = {ledger.instruments[lot.instrument_id].ticker for lot in lots}
    assert held == {SCHEMES[asset][0] for asset in purchases or {"E"}}


def _change_csv(change_id: str = "move", *, multi_manager: bool = False) -> str:
    """E and C send ₹100 on 1 Feb. The new schemes receive it on 5 Feb."""
    legs = [
        ("E", "TRANSFER_OUT", "2025-02-01", "6", "60.00"),
        ("C", "TRANSFER_OUT", "2025-02-01", "4", "40.00"),
        ("G", "TRANSFER_IN", "2025-02-05", "3", "30.00"),
        ("A", "TRANSFER_IN", "2025-02-05", "7", "70.00"),
    ]
    if multi_manager:
        legs[-1:] = [
            ("A", "TRANSFER_IN", "2025-02-05", "5", "50.00"),
            ("E", "TRANSFER_IN", "2025-02-05", "2", "20.00"),
        ]
    text = NPS_CSV_HEADER.rstrip("\n") + ",change_id,change_amount\n"
    for asset, kind, day, units, rupees in legs:
        code, name = SCHEMES[asset]
        manager = "SBI Pension Funds"
        if asset == "E" and kind == "TRANSFER_IN":
            code, name, manager = "SM008003", "HDFC NPS Scheme E Tier I", "HDFC Pension"
        row = _csv_row(
            scheme_code=code, name=name, manager=manager, asset_class=asset,
            event_type=kind, day=day, qty=units, price="0", amount="0",
        )  # fmt: skip
        text += row.rstrip("\n") + f",{change_id},{rupees}\n"
    return text


def _setup(client) -> dict[str, int]:
    e = _contribute(client, day="2025-01-01", qty="3", price="10")["instrument_id"]
    _contribute(client, day="2025-01-05", qty="7", price="11")
    c = _contribute(
        client, day="2025-01-03", qty="4", price="25", scheme_code=SCHEMES["C"][0],
        asset_class="C", name=SCHEMES["C"][1],
    )["instrument_id"]  # fmt: skip
    for iid in (e, c):
        _set_nav(client, iid, "10", "2025-01-31")
    return {"E": e, "C": c}


def test_csv_change_carries_purchases_and_returns_across_the_gap(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    client = _client(cfg)
    ids = _setup(client)
    _csv_import(client, _change_csv(multi_manager=True), "change.csv")
    by_code = {h["ticker"]: iid for iid, h in _holdings(client).items()}
    ids.update(G=by_code[SCHEMES["G"][0]], A=by_code[SCHEMES["A"][0]], H=by_code["SM008003"])
    for key in ("G", "A", "H"):
        _set_nav(client, ids[key], "10", "2025-02-05")
    conn = connect_rw(cfg.db_path)
    gap, settlement = date(2025, 2, 4), date(2025, 2, 5)
    try:
        ledger = load_ledger(conn)
        before = load_ledger(conn, as_of=gap)
        settled = load_ledger(conn, as_of=settlement)
        scoped = load_ledger(conn, instrument_ids=[ids["G"]])
        source = load_ledger(conn, instrument_ids=[ids["E"]])
    finally:
        conn.close()
    # E's ₹60 is split 3 : 3 between its two purchases; C's ₹40 is its one purchase.
    assert _lots(ledger) == {
        ids["E"]: [(date(2025, 1, 5), D("4"), D("44.00"), D("0"))],
        ids["G"]: _sorted([
            (date(2025, 1, 1), D("0.9"), D("9.00"), D("0")),
            (date(2025, 1, 3), D("1.2"), D("30.00"), D("0")),
            (date(2025, 1, 5), D("0.9"), D("9.90"), D("0")),
        ]),
        ids["A"]: _sorted([
            (date(2025, 1, 1), D("1.5"), D("15.00"), D("0")),
            (date(2025, 1, 3), D("2"), D("50.00"), D("0")),
            (date(2025, 1, 5), D("1.5"), D("16.50"), D("0")),
        ]),
        ids["H"]: _sorted([
            (date(2025, 1, 1), D("0.6"), D("6.00"), D("0")),
            (date(2025, 1, 3), D("0.8"), D("20.00"), D("0")),
            (date(2025, 1, 5), D("0.6"), D("6.60"), D("0")),
        ]),
    }  # fmt: skip
    expected = _lots(ledger)
    assert _lots(ledger, gap) == _lots(before) == {ids["E"]: expected[ids["E"]]}
    assert _lots(ledger, settlement) == _lots(settled) == expected
    assert _lots(scoped)[ids["G"]] == expected[ids["G"]]
    assert _lots(source) == expected
    holdings = _holdings(client).values()
    assert sum(D(h["cost_basis"]) for h in holdings) == D("207")
    assert not any(D(h["cost_unknown_units"] or "0") for h in holdings)

    # Both debits leave together. No destination is in the portfolio until settlement.
    for end, value in ((gap, D("40")), (settlement, D("140")), (date(2025, 2, 6), D("140"))):
        series = twr_and_series(ledger, date(2025, 1, 31), end)
        values = {p.as_of: p.portfolio_value for p in series.points}
        assert values[date(2025, 2, 1)] == D("40")
        assert values[end] == value
        assert all(p.twr_pct == 0 for p in series.points)
    assert returns_left_out(before).xirr_ids == {ids["E"], ids["C"]}
    assert not returns_left_out(settled).xirr_ids
    flows = portfolio_cashflows(settled, current_value=D("140"))
    assert [(day, value) for day, value in flows if day.month == 2] == [(settlement, D("140"))]
    assert xirr(flows).rate_pct == D("-32.4")  # ₹140 on ₹207 invested; no external transfer.

    exported = csv.DictReader(io.StringIO(client.get("/api/export/ledger.csv").text))
    assert sorted(r["change_amount"] for r in exported if r["change_id"]) == [
        "20.00",
        "30.00",
        "40.00",
        "50.00",
        "60.00",
    ]
    _archive_roundtrip(client, tmp_path, "restored")


@pytest.mark.parametrize("how", ["delete_one_credit", "undo_import"])
def test_removing_the_change_reverses_every_row(tmp_path: Path, how: str) -> None:
    client = _client(_cfg(tmp_path))
    _setup(client)
    before = {iid: (h["units"], h["cost_basis"]) for iid, h in _holdings(client).items()}
    result, _ = _csv_import(client, _change_csv(), "change.csv")
    if how == "undo_import":
        r = client.post(f"/api/imports/{result['import_file_id']}/reverse", json={}, headers=ORIGIN)
    else:
        credit = next(
            e
            for e in _events(client)
            if e["nps_scheme_change"] and e["event_type"] == "TRANSFER_IN"
        )
        r = client.request("DELETE", f"/api/events/{credit['id']}", json={}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    if how == "delete_one_credit":
        assert r.json()["reversed_events"] == 4
    assert not [e for e in _events(client) if e["nps_scheme_change"]]
    assert {iid: (h["units"], h["cost_basis"]) for iid, h in _holdings(client).items()} == before


def test_csv_rows_without_a_change_id_never_form_a_change(tmp_path: Path) -> None:
    conn = connect_rw(_cfg(tmp_path).db_path)
    try:
        with pytest.raises(IngestionError):
            preview_import(conn, _change_csv(change_id="").encode(), "change.csv")
    finally:
        conn.close()


def test_reused_change_id_cannot_pool_unrelated_files(tmp_path: Path) -> None:
    client = _client(_cfg(tmp_path))
    _setup(client)
    header, debit_e, debit_c, credit_g, credit_a = _change_csv().splitlines(keepends=True)
    first = header + debit_e + credit_g.replace(",30.00", ",60.00")
    second = header + debit_c + credit_a.replace(",70.00", ",40.00")
    _csv_import(client, first, "first.csv")
    before = _holdings(client)
    preview = client.post(
        "/api/imports/preview",
        files={"file": ("second.csv", second.encode(), "text/csv")},
        headers=ORIGIN,
    )
    assert preview.status_code == 200, preview.text
    result = client.post(
        "/api/imports/commit",
        json={"preview_token": preview.json()["preview_token"]},
        headers=ORIGIN,
    )
    assert result.status_code == 400, result.text
    assert "change_id" in result.json()["detail"]
    assert _holdings(client) == before
    _csv_import(client, second.replace(",move,", ",other,"), "second.csv")
    costs = {h["ticker"]: D(h["cost_basis"]) for h in _holdings(client).values()}
    assert costs[SCHEMES["G"][0]] == D("63")
    assert costs[SCHEMES["A"][0]] == D("100")
