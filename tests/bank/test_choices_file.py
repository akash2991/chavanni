"""What a person decided survives a rebuild from the same statements."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.cli.main import main
from chavanni.core.analytics.returns import portfolio_totals
from chavanni.core.bank.choices_file import (
    CATEGORIES,
    FAMILY_NAMES,
    HUF_PANS,
    LINKS,
    RULES,
    ChoicesFileError,
    export_choices,
    read_choices,
    restore_choices,
    restore_loans,
)
from chavanni.core.bank.family_rent import add_rent_rule, rent_payments
from chavanni.core.bank.huf_links import link_huf
from chavanni.core.bank.store import (
    NOT_RECURRING,
    PAYING,
    RecurringAnswer,
    dismiss_loan,
    save_links,
    set_choice,
    set_family_name,
    set_payee_rules,
    set_recurring,
    set_rent_choice,
    set_small_amount,
)
from chavanni.core.clock import today_ist
from chavanni.core.ledger.engine import compute_holdings, load_ledger, replay_lots
from tests.bank.test_book import upi
from tests.bank.test_huf_links import RAVI_HUF, add_pan
from tests.bank.world import FUND_HOUSE, World
from tests.support.bank_files import axis_cells

SHOP = upi("CORNER SHOP", "500000000001")
ROWS = [
    # Two equal payments and their refund: only their order tells them apart.
    ("2025-04-03", SHOP, "", "5000", ""),
    ("2025-04-03", SHOP, "", "", "5000"),
    ("2025-04-03", SHOP, "", "5000", ""),
    ("2025-05-06", FUND_HOUSE, "", "3000", ""),
    ("2025-05-09", upi("RAVINDRA SAMPLE", "500000000004"), "", "1500", ""),
]


def build(path: Path, *, extra_first: bool = False, pan: bool = True) -> World:
    """The same statements and records. `extra_first` gives every row other ids."""
    path.mkdir()
    world = World(path)
    if extra_first:
        world.bank([("2025-04-02", upi("NOISE", "500000000099"), "", "1", "")], who="Ravi")
    if pan:
        add_pan(world)
    world.bank(ROWS, opening="20000")
    world.save(axis_cells([("2025-05-01", "INTEREST PAID", "", "", "40")]))
    world.event("2025-08-06", "3000")
    return world


@pytest.fixture
def decided(tmp_path: Path) -> Iterator[World]:
    world = build(tmp_path / "first")
    conn, book = world.conn, world.book()
    huf_pan = conn.execute("SELECT pan_id FROM pans WHERE label = 'Ravi Sharma HUF'").fetchone()[0]
    set_family_name(conn, "RAVINDRA SAMPLE", world.ids["Ravi"])
    link_huf(conn, RAVI_HUF, huf_pan)
    shop = [t for t in book.txns if t.party.payee == "CORNER SHOP" and t.debit]
    set_choice(conn, shop[1].id, "shopping")
    set_payee_rules(conn, "CORNER SHOP", {"out": "food"})
    dismiss_loan(conn, "SOMEBODY ELSE")
    set_small_amount(conn, Decimal(750))
    fund = next(t for t in book.txns if t.narration == FUND_HOUSE)
    (record,) = [m for i in world.items() for m in i.movements]
    save_links(conn, [(fund.id, record.key)], group="g", linked=True)
    yield world
    conn.close()


def view(world: World) -> list[tuple[object, ...]]:
    snapshot = world.snapshot()
    labels = dict(world.conn.execute("SELECT pan_id, label FROM pans").fetchall())
    return [
        (t.account.last4, t.posted, t.amount, t.balance, t.category, t.source, t.reason, labels.get(t.account.owner_id))
        for t in snapshot.book.txns if "NOISE" not in t.narration
    ] + sorted((i.status, i.source, i.day) for i in snapshot.reconciliation.items)


def test_a_rebuild_gets_every_answer_back(decided: World, tmp_path: Path) -> None:
    data = read_choices(json.dumps(export_choices(decided.conn)).encode())
    text = json.dumps(data)
    for hidden in ("50100000001111", *decided.ids.values()):
        assert hidden not in text
    again = build(tmp_path / "again", extra_first=True)
    before = view(again)
    trial = restore_choices(again.conn, data, apply=False)
    assert view(again) == before != view(decided)
    done = restore_choices(again.conn, data, apply=True)
    assert (trial.saved, trial.unmatched) == (done.saved, []) == (done.saved, done.unmatched)
    assert view(again) == view(decided)
    second = restore_choices(again.conn, data, apply=True)
    assert (sum(second.saved.values()), second.already) == (0, done.saved)
    again.conn.close()


def test_what_fits_nothing_is_reported_and_the_rest_is_saved(decided: World, tmp_path: Path) -> None:
    data = export_choices(decided.conn)
    data[CATEGORIES][0]["payment"]["balance"] = "1.00"
    data[RULES].append({"payee": "SOMEBODY", "direction": "out", "category": "no_such"})
    data[LINKS][0]["pairs"].append({"payment": {}, "record": {}})
    again = build(tmp_path / "again", pan=False)
    done = restore_choices(again.conn, data, apply=True)
    assert [(u.kind, u.number) for u in done.unmatched] == [
        (HUF_PANS, 1), (RULES, 2), (CATEGORIES, 1), (LINKS, 1),
    ]
    assert done.unmatched[2].about == "HDFC Bank ••1111, 2025-04-03"
    # A link is all or nothing.
    assert again.conn.execute("SELECT count(*) FROM bank_links").fetchone()[0] == 0
    assert (done.saved[RULES], done.saved[FAMILY_NAMES]) == (1, 1)
    again.conn.close()


def test_a_different_answer_is_replaced_and_counted(decided: World) -> None:
    data = export_choices(decided.conn)
    set_payee_rules(decided.conn, "CORNER SHOP", {"out": "gifts", "in": "refund"})
    done = restore_choices(decided.conn, data, apply=True)
    assert (done.saved[RULES], done.replaced[RULES]) == (1, 1)
    assert dict(decided.conn.execute("SELECT direction, category FROM bank_rules").fetchall()) == {
        "out": "food", "in": "refund",
    }


@pytest.mark.parametrize("raw", [b"\xff", b"[]", b'{"format": "other"}', b'{"format": "chavanni-bank-choices", "version": 9}'])
def test_another_file_is_refused(raw: bytes) -> None:
    with pytest.raises(ChoicesFileError):
        read_choices(raw)


def test_the_command_saves_nothing_until_told_to(
    decided: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(decided.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(decided.cfg.config_dir))
    file = tmp_path / "choices.json"

    def run(*args: str) -> int:
        monkeypatch.setattr("sys.argv", ["chavanni", "bank-choices", *args])
        try:
            main()
        except SystemExit as exc:
            return int(exc.code or 0)
        return 0

    def rules() -> int:
        return decided.conn.execute("SELECT count(*) FROM bank_rules").fetchone()[0]

    assert run("export", str(file)) == 0
    assert file.stat().st_mode & 0o777 == 0o600
    assert run("export", str(file)) == 1
    set_payee_rules(decided.conn, "CORNER SHOP", {"out": None})
    assert run("restore", str(file)) == 0
    assert rules() == 0
    assert "Nothing was changed" in capsys.readouterr().out
    assert run("restore", str(file), "--apply") == 0
    assert rules() == 1


def test_a_rebuild_also_gets_loans_recurring_and_rent_back(tmp_path: Path) -> None:
    """All of them in one file, into a new database with only the statements and the family."""
    day = (today_ist() - timedelta(days=60)).isoformat()
    owners = [{"person": "Asha", "share": "60"}, {"person": "Ravi", "share": "40"}]
    flat = {
        "name": "Sample Flat", "price": "1000000", "owners": owners,
        "parts": [{"date": day, "amount": "1000000", "paid_by": "Asha"}],
        "costs": [{"kind": "Stamp duty", "amount": "60000", "paid_by": "Sample Uncle"}],
        "values": [{"date": day, "value": "1200000"}],
    }
    loan = {
        "lender": "Sample Bank", "kind": "home", "amount": "500000", "start_date": day, "borrowers": owners,
        "property": "Sample Flat", "balances": [{"as_of": day, "balance": "480000"}],
    }

    def net(world: World) -> Decimal:
        ledger = load_ledger(world.conn)
        lots = replay_lots(ledger)
        return portfolio_totals(ledger, compute_holdings(ledger, lots), replay=lots).net_worth or Decimal(0)

    first = build(tmp_path / "first")
    first_before = net(first)
    done = restore_loans(first.conn, [flat], [loan], [], apply=True)
    assert done.unmatched == []
    ids = [t.id for t in first.book().txns if t.debit]
    said = RecurringAnswer("insurance", "yearly", PAYING, Decimal("10500.50"), "2026-01")
    set_recurring(first.conn, ids[0], said)
    set_recurring(first.conn, ids[2], RecurringAnswer(NOT_RECURRING))
    # From Asha to the relative who has the name on the last payment.
    set_family_name(first.conn, "RAVINDRA SAMPLE", first.ids["Ravi"])
    rent = next(t for t in first.book().txns if t.debit == Decimal(1500))
    set_rent_choice(first.conn, rent.id, True)
    add_rent_rule(first.conn, payer="Ravi", receiver="Asha", start=date(2025, 4, 1), amount=Decimal(700))

    raw = json.dumps(export_choices(first.conn)).encode()
    again = build(tmp_path / "again", extra_first=True)
    again_before = net(again)
    trial = restore_choices(again.conn, read_choices(raw), apply=False)
    done = restore_choices(again.conn, read_choices(raw), apply=True)
    assert (trial.saved, done.unmatched) == (done.saved, [])

    def kept(world: World, before: Decimal) -> dict[str, object]:
        found = export_choices(world.conn)
        del found["saved_at"]
        # In the order of their ids, which every database makes for itself.
        for entry in found["properties"]:
            entry["owners"].sort(key=lambda o: o["person"]["label"])
        return {"file": found, "net": net(world) - before, "rent": [(p.day, p.amount) for p in rent_payments(world.book())]}

    assert kept(again, again_before) == kept(first, first_before)
    second = restore_choices(again.conn, read_choices(raw), apply=True)
    assert (sum(second.saved.values()), second.already) == (0, done.saved)
    for world in (first, again):
        world.conn.close()
