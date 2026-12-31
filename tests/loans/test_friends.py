"""Money lent to friends that the bank's rows alone can't settle. All people and amounts are made up."""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from chavanni.core.bank.book import FriendBalance, friend_balances, unnamed_loans
from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.bank.store import set_choice, set_payee_rules
from tests.bank.test_book import upi
from tests.bank.world import World
from tests.support.app import client_for

D = Decimal
ORIGIN = {"Origin": "https://localhost"}
# The bank prints nobody's name here, so it reads the words for the branch as one.
UNREADABLE = "RTGS DR-SAMP0000001-NETBANK, MUM-SAMPR00000000001"
NAMELESS = "50100000000000-TPT-HELP"
CASH_LOAN = [
    ("2025-04-03", UNREADABLE, "", "600000", ""),
    ("2025-07-01", upi("KIRAN RAO", "500000000001"), "", "", "50000"),
    ("2025-07-02", upi("KIRAN RAO", "500000000002"), "", "", "50000"),
]
FIRM_LOAN = [
    ("2025-05-01", "NEFT DR-SAMP0000001-MEERA IYER-NETBANK, MUM-SAMPN00000000001-HELP", "", "100000", ""),
    ("2025-05-02", "CHQ PAID-MICR CTS-MU-000124", "", "300000", ""),
    ("2025-05-03", NAMELESS, "", "350000", ""),
    ("2025-08-01", "NEFT CR-SAMP0000001-MEERA IYER-ASHA SHARMA-SAMPN00000000002", "", "", "500000"),
    ("2025-08-05", "NEFT CR-SAMP0000001-SAMPLE TRADERS-ASHA SHARMA-SAMPN00000000003", "", "", "250000"),
]
BOTH = sorted([*CASH_LOAN, *FIRM_LOAN])
FRIENDS = [
    {
        "name": "Kiran Rao",
        "lent": [{"date": "2025-04-03", "amount": "600000"}],
        "returned": [{"date": "2025-07-01", "amount": "50000"}, {"date": "2025-07-02", "amount": "50000"}],
        "cash": [{"amount": "500000", "date": None, "note": "Handed over at home"}],
    },
    {
        "name": "Meera Iyer",
        "lent": [
            {"date": "2025-05-01", "amount": "100000"}, {"date": "2025-05-02", "amount": "300000"},
            {"date": "2025-05-03", "amount": "350000"},
        ],
        "returned": [{"date": "2025-08-01", "amount": "500000"}, {"date": "2025-08-05", "amount": "250000"}],
    },
]


@pytest.fixture(autouse=True)
def _folders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    world.bank(BOTH)
    with client_for(world.cfg, world.conn) as c:
        c.headers.update(ORIGIN)
        yield c


def call_loans(world: World) -> None:
    for t in world.book().txns:
        set_choice(world.conn, t.id, "lent" if t.debit else "loan_returned")


def by_name(world: World) -> dict[str, FriendBalance]:
    return {f.name.upper(): f for f in friend_balances(world.book())}


def page(client: TestClient) -> dict[str, dict[str, Any]]:
    return {f["name"]: f for f in client.get("/api/loans").json()["friends"]}


def post(client: TestClient, url: str, status: int = 200, **body: object) -> dict[str, Any]:
    res = client.post(url, json=body)
    assert res.status_code == status, res.text
    return res.json()


def load(world: World, friends: list[dict[str, Any]], *more: str) -> int:
    file = world.cfg.data_dir.parent / "friends.json"
    file.write_text(json.dumps({"friends": friends}))
    try:
        return int(main(["loans", "load", str(file), *more]) or 0)
    except SystemExit as exc:
        return int(exc.code or 0)


def test_rows_that_name_nobody_or_somebody_else_leave_a_loan_open(world: World, client: TestClient) -> None:
    """What the bank's rows say by themselves, and why a person has to add to them."""
    call_loans(world)
    assert {n: f.open_balance for n, f in by_name(world).items()} == {
        "NETBANK, MUM": 600000, "KIRAN RAO": -100000, "000124": 300000, "MEERA IYER": -400000,
        "SAMPLE TRADERS": -250000,
    }
    # This one was in no balance at all.
    assert [t.debit for t in unnamed_loans(world.book())] == [350000]
    assert [p["amount"] for p in client.get("/api/loans").json()["unnamed"]] == ["350000.00"]


def test_saying_who_and_adding_cash_settles_it_and_undo_takes_it_back(world: World, client: TestClient) -> None:
    call_loans(world)
    worth = client.get("/api/overview").json()["net_worth"]
    totals = client.get("/api/bank/overview").json()["totals"]
    kiran = page(client)["KIRAN RAO"]
    url = f"/api/friends/{kiran['id']}"
    (big,) = client.get(f"{url}/payments", params={"find": "6,00,000"}).json()["found"]
    post(client, "/api/friends/payments", txn_ids=[big["txn_id"]], friend_id=kiran["id"])
    done = post(client, f"{url}/cash", amount="500000", note="Handed over at home")
    kiran = page(client)["KIRAN RAO"]
    assert (kiran["lent"], kiran["returned_bank"], kiran["returned_cash"], kiran["open_balance"]) == (
        "600000.00", "100000.00", "500000.00", "0.00",
    )
    assert (kiran["returned_pct"], kiran["cash_pct"], kiran["last_day"]) == ("100.0", "83.3", "2025-07-02")
    assert [(c["amount"], c["paid_on"], c["note"]) for c in kiran["cash"]] == [
        ("500000.00", None, "Handed over at home")
    ]
    assert "NETBANK, MUM" not in page(client)
    linked = client.get(f"{url}/payments").json()["linked"]
    assert [(p["direction"], p["said"]) for p in linked] == [("in", False), ("in", False), ("out", True)]
    # Cash is nobody's bank money, and in no net worth.
    assert client.get("/api/overview").json()["net_worth"] == worth
    assert client.get("/api/bank/overview").json()["totals"] == totals
    why = client.get(f"/api/bank/transactions/{big['txn_id']}").json()["detail"]
    assert "loan to KIRAN RAO" in why
    assert "₹5,00,000.00 of it in cash as you said. Nothing is left to return." in why

    # Its cash would be left without a loan.
    post(client, "/api/bank/loans", 400, txn_id=big["txn_id"], is_loan=False)
    post(client, "/api/bank/undo", token=done["undo"])
    assert page(client)["KIRAN RAO"]["open_balance"] == "500000.00"
    post(client, "/api/bank/loans", txn_id=big["txn_id"], is_loan=False)
    assert "KIRAN RAO" not in page(client)


def test_a_new_friend_a_firm_and_taking_a_payment_off(world: World, client: TestClient) -> None:
    call_loans(world)
    rows = {t.amount: t.id for t in world.book().txns}
    # The name in another spelling is the same friend, and a masked one from the list too.
    post(client, "/api/friends/payments", txn_ids=[rows[D(300000)], rows[D(350000)]], name="meera  iyer")
    post(client, "/api/friends/payments", txn_ids=[rows[D(250000)]], name="MEERA IYER")
    meera = page(client)["MEERA IYER"]
    assert (meera["lent"], meera["returned"], meera["open_balance"], meera["cash"]) == (
        "750000.00", "750000.00", "0.00", [],
    )
    assert client.get("/api/loans").json()["unnamed"] == []
    post(client, "/api/friends/payments", txn_ids=[rows[D(250000)]])
    assert page(client)["MEERA IYER"]["open_balance"] == "250000.00"
    # Back to the automatic category, so the firm isn't a friend who is owed money.
    assert "SAMPLE TRADERS" not in page(client)
    # Another category for a payment takes it off the loan too.
    set_choice(world.conn, rows[D(300000)], "gifts")
    assert page(client)["MEERA IYER"]["lent"] == "450000.00"
    post(client, "/api/friends/payments", txn_ids=[rows[D(600000)]], name="New Friend")
    assert page(client)["New Friend"]["open_balance"] == "600000.00"
    post(client, "/api/friends/payments", 400, txn_ids=[rows[D(600000)]], name="--")
    post(client, "/api/friends/payments", 400, txn_ids=[rows[D(600000)]], name="A", friend_id="b")
    post(client, "/api/friends/payments", 404, txn_ids=[99], name="New Friend")


def test_cash_is_checked_and_can_be_removed(world: World, client: TestClient) -> None:
    call_loans(world)
    url = f"/api/friends/{page(client)['KIRAN RAO']['id']}/cash"
    for wrong in ({"amount": "0"}, {"amount": "-5"}, {"amount": "1.005"}):
        post(client, url, 422, **wrong)
    post(client, url, 400, amount="5", paid_on="2999-01-01")
    post(client, "/api/friends/nobody/cash", 404, amount="5")
    # Two that are the same are two.
    for _ in range(2):
        post(client, url, amount="100.50", paid_on="2025-09-01")
    kiran = page(client)["KIRAN RAO"]
    assert (kiran["returned_cash"], kiran["last_day"]) == ("201.00", "2025-09-01")
    post(client, f"{url}/{kiran['cash'][0]['id']}/remove")
    post(client, f"{url}/{kiran['cash'][0]['id']}/remove", 404)
    assert page(client)["KIRAN RAO"]["returned_cash"] == "100.50"


def test_cash_alone_is_still_shown(world: World) -> None:
    world.bank(CASH_LOAN)
    assert load(world, [{"name": "Rohan Verma", "cash": [{"amount": "700"}]}], "--apply") == 0
    (rohan,) = [f for f in friend_balances(world.book()) if f.confirmed]
    assert (rohan.name, rohan.returned, rohan.last_day, rohan.txn_ids) == ("Rohan Verma", 700, None, [])
    with client_for(world.cfg, world.conn) as c:
        assert page(c)["Rohan Verma"]["txn_id"] is None
        assert [f["name"] for f in c.get("/api/loans", params={"pan_id": world.ids["Ravi"]}).json()["friends"]] == [
            "Rohan Verma"
        ]


def test_a_file_settles_both_loans_and_can_be_repeated(
    world: World, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    assert load(world, FRIENDS) == 0
    assert "would save 2" in capsys.readouterr().out
    assert not any(f.confirmed for f in by_name(world).values())
    assert load(world, FRIENDS, "--apply") == 0
    settled = {
        n: (f.lent, f.returned_bank, f.returned_cash, f.open_balance) for n, f in by_name(world).items() if f.confirmed
    }
    assert settled == {"KIRAN RAO": (600000, 100000, 500000, 0), "MEERA IYER": (750000, 750000, 0, 0)}
    capsys.readouterr()
    assert load(world, FRIENDS, "--apply") == 0
    assert "saved 0, 2 already here" in capsys.readouterr().out
    # A corrected amount replaces the old one; an entry without "cash" leaves it.
    fixed = {**FRIENDS[0], "cash": [{"amount": "400000", "date": "2025-10-01"}]}
    assert load(world, [fixed], "--apply") == 0
    assert "replacing 1 different" in capsys.readouterr().out
    assert load(world, [{k: v for k, v in fixed.items() if k != "cash"}], "--apply") == 0
    assert by_name(world)["KIRAN RAO"].open_balance == 100000


@pytest.mark.parametrize(("change", "why"), [
    ({"lent": [{"date": "2025-04-04", "amount": "600000"}]}, "it isn't here"),
    ({"returned": [{"date": "2025-04-03", "amount": "600000"}]}, "it isn't here"),
    ({"name": "Meera Iyer", "lent": FRIENDS[0]["lent"] * 2}, "in the file twice"),
    ({"cash": [{"amount": 5.5}]}, "must be a number in quotes"),
    ({"cash": [{"amount": "5", "date": "2999-01-01"}]}, "can't be in the future"),
    ({"cash": [{"amount": "0"}]}, "more than zero"),
    ({"name": ""}, "“name” is missing"),
])
def test_an_entry_that_does_not_fit_changes_nothing(
    world: World, client: TestClient, capsys: pytest.CaptureFixture[str], change: dict[str, Any], why: str
) -> None:
    before = {**export_choices(world.conn), "saved_at": ""}
    assert load(world, [{**FRIENDS[0], **change}], "--apply") == 1
    assert why in capsys.readouterr().out
    assert {**export_choices(world.conn), "saved_at": ""} == before


def test_a_rebuild_keeps_it(world: World, client: TestClient, tmp_path: Path) -> None:
    assert load(world, FRIENDS, "--apply") == 0
    set_payee_rules(world.conn, "SAMPLE TRADERS", {"in": "refund"})
    raw = json.dumps(export_choices(world.conn)).encode()
    (tmp_path / "again").mkdir()
    again = World(tmp_path / "again")
    # Other ids than before.
    again.bank([("2025-04-01", NAMELESS, "", "10", ""), *BOTH])
    lost = restore_choices(again.conn, read_choices(raw), apply=True)
    assert {u.kind for u in lost.unmatched} == {"categories", "friends"}  # The balances differ by the extra row.
    (tmp_path / "same").mkdir()
    same = World(tmp_path / "same")
    same.bank(BOTH)
    done = restore_choices(same.conn, read_choices(raw), apply=True)
    assert (done.saved["friends"], done.unmatched) == (2, [])
    assert {n: f.open_balance for n, f in by_name(same).items()} == {"KIRAN RAO": 0, "MEERA IYER": 0}
    assert export_choices(same.conn)["friends"] == json.loads(raw)["friends"]
    old = json.loads(raw)
    del old["friends"]
    assert restore_choices(same.conn, read_choices(json.dumps(old).encode()), apply=True).unmatched == []
    for w in (again, same):
        w.conn.close()


@pytest.mark.parametrize(
    ("back", "settled", "said"),
    [
        ("90000", True, "Nothing is left to return."), ("89998", True, "₹2.00 less, so it counts as settled"),
        ("90009.99", True, "₹9.99 more, so it counts as settled"), ("89990", False, "₹10.00 is still to come back"),
        ("90010", False, "You owe ₹10.00"), (None, False, "₹90,000.00 is still to come back"),
    ],
)
def test_a_few_rupees_dont_keep_a_loan_open(world: World, back: str | None, settled: bool, said: str) -> None:
    rows = [("2025-04-03", upi("KIRAN RAO", "500000000001"), "", "90000", "")]
    if back:
        rows.append(("2025-07-01", upi("KIRAN RAO", "500000000002"), "", "", back))
    world.bank(rows)
    call_loans(world)
    friend = by_name(world)["KIRAN RAO"]
    assert (friend.settled, friend.open_balance) == (settled, D(90000) - D(back or 0))
    with client_for(world.cfg, world.conn) as c:
        assert page(c)["KIRAN RAO"]["settled"] is settled
        assert said in c.get(f"/api/bank/transactions/{friend.txn_ids[0]}").json()["detail"]


def test_a_small_loan_is_open_until_something_comes_back(world: World) -> None:
    world.bank([("2025-04-03", upi("KIRAN RAO", "500000000001"), "", "8", "")])
    call_loans(world)
    assert not by_name(world)["KIRAN RAO"].settled
