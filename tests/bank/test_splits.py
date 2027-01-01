"""One bank payment told apart into parts. All people, amounts and notes are made up."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from chavanni.core.analytics.date_range import DateRange
from chavanni.core.bank.book import friend_balances
from chavanni.core.bank.cards import card_bills
from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.bank.review import review_groups
from chavanni.core.bank.search import search
from chavanni.core.bank.splits import SplitError, SplitPart, checked_split, load_splits
from chavanni.core.bank.store import set_choice
from chavanni.core.bank.summary import summarize
from chavanni.core.loans.from_bank import loans_in_bank
from tests.bank.test_book import upi
from tests.bank.test_family_rent import got, sent
from tests.bank.world import FUND_HOUSE, World
from tests.support.app import client_for

D = Decimal
PAY = "NEFT CR-SAMP0000001-SAMPLE SOFTWARE PVT LTD-ASHA SHARMA-SAMPN00000000001-SALARY"
ROWS = [
    ("2025-04-30", PAY, "", "", "90000"),
    ("2025-05-05", "50100000000000-TPT-HOME", "", "42000", ""),
    ("2025-05-06", upi("CORNER SHOP", "500000000001"), "", "3000", ""),
]
SALARY = [("salary", "65000.40", ""), ("borrowed", "24999.60", "Lent by Kiran until June")]
HOME = [("rent", "30000", ""), ("bills", "9000", "Upkeep"), ("lent", "3000", "")]


def parts(given: list[tuple[str, str, str]]) -> list[dict[str, str]]:
    return [{"category": c, "amount": a, "note": n} for c, a, n in given]


@pytest.fixture(autouse=True)
def _folders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))
    world.bank(ROWS)


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers.update({"Origin": "https://localhost"})
        yield c


def ids(world: World) -> dict[int, int]:
    return {int(t.amount): t.id for t in world.book().txns}


def split(client: TestClient, txn_id: int, given: list[tuple[str, str, str]], status: int = 200) -> dict[str, Any]:
    res = client.post("/api/bank/splits", json={"txn_id": txn_id, "parts": parts(given)})
    assert res.status_code == status, res.text
    return res.json()


def by_category(world: World) -> dict[str, Decimal]:
    return {c.category: c.amount for c in summarize(world.book().txns).categories}


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ([("salary", "90000")], "two parts"),
        ([("salary", "65000"), ("borrowed", "24999.60")], "₹0.40 less than the payment"),
        ([("salary", "65000.41"), ("borrowed", "24999.60")], "₹0.01 more than the payment"),
        ([("salary", "65000"), ("salary", "25000")], "same category"),
        ([("salary", "90000"), ("borrowed", "0")], "above zero"),
        ([("salary", "65000.004"), ("borrowed", "24999.996")], "rupees and paise"),
        ([("salary", "65000"), ("food", "25000")], "doesn't fit"),
        ([("salary", "65000"), ("family_transfer", "25000")], "doesn't fit"),
        ([("salary", "65000"), ("split", "25000")], "doesn't fit"),
    ],
)
def test_parts_that_cant_be_saved(given: list[tuple[str, str]], why: str) -> None:
    with pytest.raises(SplitError, match=why):
        checked_split([SplitPart(c, D(a)) for c, a in given], D(90000), "in")


def test_figures_count_the_parts_and_the_banks_row_stays(world: World, client: TestClient) -> None:
    rows = ids(world)
    set_choice(world.conn, rows[90000], "other_in")
    before = (by_category(world), client.get("/api/bank/overview").json())
    printed = [tuple(r) for r in world.conn.execute("SELECT * FROM bank_transactions ORDER BY id")]
    done = split(client, rows[90000], SALARY)
    split(client, rows[42000], HOME)

    assert by_category(world) == {
        "salary": D("65000.40"), "borrowed": D("24999.60"), "rent": D(30000), "bills": D(9000), "lent": D(3000),
        "needs_review": D(3000),
    }
    after = client.get("/api/bank/overview").json()
    assert (after["totals"]["income"], after["totals"]["spending"]) == ("65000.40", "45000.00")
    # A payment is one payment, however many parts it has; the balance and the money itself stay.
    for same in ("count", "money_in", "money_out", "balance_change"):
        assert after["totals"][same] == before[1]["totals"][same]
    assert after["accounts"] == before[1]["accounts"]
    assert [tuple(r) for r in world.conn.execute("SELECT * FROM bank_transactions ORDER BY id")] == printed

    shown = client.get(f"/api/bank/transactions/{rows[90000]}").json()
    assert (shown["title"], shown["transaction"]["category"], shown["transaction"]["amount"]) == (
        "Split into 2 parts", "split", "90000.00",
    )
    assert [(p["label"], p["amount"], p["note"]) for p in shown["transaction"]["parts"]] == [
        ("Salary", "65000.40", ""), ("Borrowed", "24999.60", "Lent by Kiran until June"),
    ]
    listed = client.get("/api/bank/transactions?category=salary").json()
    assert (listed["total"], listed["amount_in"]) == (1, "65000.40")

    # Taking it away brings back what was chosen before; so does Undo.
    split(client, rows[90000], [])
    assert by_category(world)["other_in"] == D(90000)
    split(client, rows[90000], SALARY)
    split(client, rows[42000], [])
    assert client.post("/api/bank/undo", json={"token": done["undo"]}).status_code == 200
    assert by_category(world) == before[0]


def test_what_each_screen_has_of_a_split_payment(world: World, client: TestClient) -> None:
    rows = ids(world)
    split(client, rows[90000], SALARY)
    split(client, rows[42000], [("card_payment", "30000", "For Meera's card"), ("lent", "12000", "")])
    book = world.book()
    assert [(one.borrowed, one.repaid) for one in loans_in_bank(book.txns, ())] == [(D("24999.60"), D(0))]
    assert card_bills(book, None, DateRange("", None, date(2026, 3, 31))).total == D(30000)
    # No rule changes it, and nobody is asked about it again.
    assert [g.amount for g in review_groups(book)] == [D(3000)]
    assert client.get("/api/bank/review").json()["count"] == 1
    found = world.snapshot()
    (hit,) = search(found, "borrowed")
    assert (hit.txn.id, hit.counted) == (rows[90000], D("24999.60"))
    assert [h.counted for h in search(found, "meera")] == [D(30000)]
    assert [h.counted for h in search(found, "24999.60")] == [D("24999.60")]
    assert [h.counted for h in search(found, "sample software")] == [D(90000)]

    # The loan to a friend is the part, once they are named.
    res = client.post("/api/friends/payments", json={"txn_ids": [rows[42000]], "name": "Kiran Rao"})
    assert res.status_code == 200, res.text
    (friend,) = [f for f in friend_balances(world.book()) if f.confirmed]
    assert (friend.name, friend.lent) == ("Kiran Rao", D(12000))
    res = client.post("/api/friends/payments", json={"txn_ids": [rows[90000]], "name": "Kiran Rao"})
    assert res.status_code == 400


def test_what_cant_be_split_or_filed_as_one(tmp_path: Path) -> None:
    other = World(tmp_path / "other")
    other.event("2025-06-10", "5000")
    other.bank([*ROWS, ("2025-06-10", FUND_HOUSE, "", "5000", ""), sent("2025-07-01", "700", 1)])
    other.bank([got("2025-07-01", "700", 1)], who="Ravi", start="2025-07-01", end="2025-07-31")
    assert other.statuses() == ["matched"]
    rows = {(int(t.amount), t.direction): t.id for t in other.book().txns}
    with client_for(other.cfg, other.conn) as client:
        client.headers.update({"Origin": "https://localhost"})
        split(client, rows[90000, "in"], SALARY)
        # One category for all of it would hide the parts.
        decision = {"txn_ids": [rows[90000, "in"]], "category": "salary", "always": False}
        assert client.post("/api/bank/decisions", json=decision).status_code == 400
        for amount, why in ((5000, "matched with an investment"), (700, "other side of this payment")):
            txn_id = rows[amount, "out"]
            assert not client.get(f"/api/bank/transactions/{txn_id}").json()["transaction"]["can_split"]
            given = [("food", str(amount - 100), ""), ("travel", "100", "")]
            assert why in split(client, txn_id, given, 400)["detail"]
        assert client.get(f"/api/bank/transactions/{rows[3000, 'out']}").json()["transaction"]["can_split"]


def test_splits_are_kept_in_the_choices_file(world: World, client: TestClient, tmp_path: Path) -> None:
    rows = ids(world)
    split(client, rows[90000], SALARY)
    saved = export_choices(world.conn)
    assert [[p["amount"] for p in e["parts"]] for e in saved["splits"]] == [["65000.40", "24999.60"]]
    again = restore_choices(world.conn, read_choices(json.dumps(saved).encode()), apply=True)
    assert (again.saved.total(), again.already["splits"], again.unmatched) == (0, 1, [])

    other = World(tmp_path / "rebuilt")
    other.bank(ROWS)
    done = restore_choices(other.conn, read_choices(json.dumps(saved).encode()), apply=True)
    assert (done.saved["splits"], done.unmatched) == (1, [])
    assert by_category(other) == by_category(world)


def test_a_file_written_by_hand(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "said.json"
    payment = {"date": "2025-04-30", "amount": "90000"}
    path.write_text(json.dumps({
        "categories": [{"date": "2025-05-06", "amount": "3000", "category": "shopping"}],
        "splits": [{**payment, "parts": parts(SALARY)}],
        "notes": [{**payment, "note": "Came with the salary"}],
    }))
    before = by_category(world)
    main(["bank-choices", "load", str(path)])
    assert "Nothing was changed" in capsys.readouterr().out
    assert by_category(world) == before
    main(["bank-choices", "load", str(path), "--apply"])
    assert "Payments split into parts: saved 1, 0 already here" in capsys.readouterr().out
    assert by_category(world)["borrowed"] == D("24999.60")
    assert by_category(world)["shopping"] == D(3000)
    main(["bank-choices", "load", str(path), "--apply"])
    out = capsys.readouterr().out
    assert out.count("saved 0") == 3
    assert "Categories you chose: saved 0, 1 already here" in out

    path.write_text(json.dumps({
        "categories": [{**payment, "category": "salary"}],
        "splits": [{"date": "2025-05-06", "amount": "3000", "parts": parts([("food", "1000", ""), ("gifts", "1999", "")])}],
    }))
    with pytest.raises(SystemExit):
        main(["bank-choices", "load", str(path), "--apply"])
    out = capsys.readouterr().out
    assert "this payment is split" in out
    assert "less than the payment" in out
    path.write_text(json.dumps({"splits": [{**payment, "parts": []}]}))
    main(["bank-choices", "load", str(path), "--apply"])
    assert load_splits(world.conn) == {}
