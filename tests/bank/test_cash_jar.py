"""Cash in hand as one pool: what it adds up to, what is unknown, and what points to other records."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from chavanni.core.bank.friend_store import FriendCash, set_friend_cash
from chavanni.core.bank.schema import bank_tables_readable
from chavanni.core.bank.store import set_choice
from chavanni.core.cash_jar.jar import Jar, fill_jar, pooled
from chavanni.core.cash_jar.records import Sources
from chavanni.core.cash_jar.store import load_entries
from chavanni.core.clock import today_ist
from chavanni.core.ledger.cash_in_hand import set_cash_in_hand
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.ledger.mutations import delete_events
from chavanni.core.loans.properties import load_property
from tests.bank.world import World
from tests.support.app import client_for

D = Decimal
ORIGIN = {"Origin": "https://localhost"}
ATM = "NWD-512967XXXXXX4918-S1ANGU00-GURGAON"
WITHDRAWN = {"payment": {"bank": "HDFC Bank", "date": "2025-06-10", "amount": "60000"}}
PAID_IN = {"payment": {"bank": "HDFC Bank", "date": "2025-07-01", "amount": "15000"}}


@pytest.fixture(autouse=True)
def _folders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))


@pytest.fixture
def client(world: World) -> TestClient:
    return client_for(world.cfg, world.conn)


def bank(world: World) -> None:
    world.bank(
        [
            ("2025-05-02", ATM, "1", "10000", ""), ("2025-05-02", ATM, "2", "4000", ""),
            ("2025-06-10", ATM, "3", "60000", ""), ("2025-07-01", "CASH DEPOSIT BY - SELF", "4", "", "15000"),
            ("2025-08-01", ATM, "5", "25000", ""),
        ],
        opening="200000",
    )


def coins(world: World, *, fees: str = "0") -> int:
    """Asha buys silver coins on 5 Aug 2025 for 30,000."""
    instrument = world.conn.execute(
        "INSERT INTO instruments (kind, name) VALUES ('custom', 'Silver coins')"
    ).lastrowid
    return int(
        world.conn.execute(
            "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, price, amount, fees, "
            "currency, source_kind, dedup_key, occurrence_index, detail, created_at) "
            "VALUES ('BUY', ?, ?, '2025-08-05', '10', '3000', '30000', ?, 'INR', 'manual', 'coins', 0, '{}', '2025-08-05')",
            (world.accounts["Asha"], instrument, fees),
        ).lastrowid or 0
    )


COINS = {"transaction": {"asset": "Silver coins", "type": "BUY", "date": "2025-08-05"}}


def own(name: str, amount: str, day: str | None = None, **more: Any) -> dict[str, Any]:
    return {"id": name, "what": name.title(), "amount": amount, "date": day, "person": "Ravi", **more}


def load(world: World, came: list[Any], went: list[Any], *, apply: bool = True, **more: Any) -> int:
    file = world.cfg.data_dir.parent / "cash.json"
    file.write_text(json.dumps({"format": "chavanni-cash", "version": 1, "in": came, "out": went, **more}))
    try:
        main(["cash", "load", str(file), *(["--apply"] if apply else [])])
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


def jar(world: World) -> Jar:
    book = world.book() if bank_tables_readable(world.conn) else None
    return fill_jar(Sources(world.conn, load_ledger(world.conn, as_of=today_ist()), book), load_entries(world.conn))


def test_everything_in_less_everything_out_whatever_paid_for_what(world: World) -> None:
    bank(world)
    coins(world, fees="500")
    assert load(world, [{"id": "atm", "record": WITHDRAWN}], [{"id": "coins", "record": COINS}]) == 0
    found = jar(world)
    # The fees were paid in cash too.
    assert (found.balance, found.missing, found.closed) == (D("29500"), D("-29500"), True)
    assert load(
        world, [{"id": "atm", "record": WITHDRAWN}],
        [{"id": "coins", "record": COINS}, own("gift", "40000", "2025-06-01"), {"id": "back", "record": PAID_IN}],
    ) == 0
    found = jar(world)
    assert (found.balance, found.closed) == (D("-25500"), False)
    # The gift came before any cash did, which one entry says, not each of them.
    assert [x.balance for x in found.lines] == [D("-40000"), D("20000"), D("5000"), D("-25500")]
    assert found.below_zero is found.lines[0]


def test_an_entry_without_a_day_counts_in_the_total_and_on_no_day(world: World) -> None:
    assert load(world, [own("loan back", "5000")], [own("gift", "2000", "2025-06-01")]) == 0
    found = jar(world)
    assert found.balance == D("3000")
    assert [(x.what, x.day is None, x.balance) for x in found.lines] == [
        ("Gift", False, D("-2000")), ("Loan Back", True, None)
    ]


def test_what_was_counted_makes_the_rest_unknown_until_it_is_entered(world: World) -> None:
    came, went = [own("wages", "1000", "2025-06-01")], [own("gift", "5000", "2025-06-02")]
    count = {"in_hand": [{"person": "Ravi", "date": "2025-07-01", "amount": "300"}]}
    assert load(world, came, went, **count) == 0
    found = jar(world)
    assert (found.balance, found.missing, found.closed) == (D("300"), D("4300"), False)
    # Entered in the ledger as in the app, once.
    assert load(world, came, went, **count) == 0
    assert world.conn.execute("SELECT COUNT(*) FROM ledger_events WHERE event_type = 'VALUATION'").fetchone()[0] == 1

    assert load(world, [*came, own("found", "4300")], went) == 0
    found = jar(world)
    assert (found.balance, found.missing, found.closed) == (D("300"), D("0"), True)
    # More came in than went out: an unknown use.
    assert load(world, [*came, own("found", "5000")], went) == 0
    assert (jar(world).missing, jar(world).closed) == (D("-700"), False)
    # After the count, entries move it on and leave what is unknown alone.
    assert load(world, [*came, own("found", "4300"), own("later", "50", "2025-07-02")], went) == 0
    found = jar(world)
    assert (found.balance, found.missing, found.closed) == (D("350"), D("0"), True)
    assert [x.balance for x in found.lines][2] == D("350")


def test_a_count_entered_in_the_app_is_the_same_one(world: World) -> None:
    assert load(world, [own("wages", "1000", "2025-06-01")], [own("gift", "400", "2025-06-02")]) == 0
    assert jar(world).balance == D("600")
    set_cash_in_hand(world.conn, world.ids["Asha"], today_ist(), D("100"))
    assert (jar(world).balance, jar(world).missing) == (D("100"), D("-500"))


def test_a_record_is_read_each_time_and_says_when_it_is_gone(world: World, client: TestClient) -> None:
    event = coins(world)
    assert load(world, [own("wages", "90000", "2025-06-01")], [{"id": "coins", "record": COINS}]) == 0
    delete_events(world.conn, [event])
    found = jar(world)
    assert (found.unknown, found.closed) == (1, False)
    entry = next(e for e in client.get("/api/cash-jar").json()["entries"] if e["direction"] == "out")
    assert entry["amount"] is None
    assert entry["problems"] == ["The transaction it points to was changed or deleted."]


HOUSE: dict[str, Any] = {
    "name": "Sample House", "price": "900000", "owners": [{"person": "Asha", "share": "100"}],
    "parts": [{"date": "2025-06-01", "amount": "300000", "paid_by": "Cash"}, {"date": "2025-06-05", "amount": "600000"}],
    "costs": [{"kind": "Dealer", "amount": "9000"}],
}


def test_a_record_split_in_parts_adds_up_to_the_record_after_it_changes(world: World) -> None:
    def house(paid: str) -> None:
        parts = [{**HOUSE["parts"][0], "amount": paid}, HOUSE["parts"][1]]
        load_property(world.conn, {**HOUSE, "parts": parts}, lambda who: world.ids.get(str(who)))

    house("300000")
    cash = {"property": "Sample House", "part": {"date": "2025-06-01", "paid_by": "Cash"}}
    went = [
        {"id": "known", "record": cash, "part": "200000"},
        {"id": "rest", "record": cash, "part": "rest", "unsure": {"cash": "Maybe by cheque."}},
        {"id": "dealer", "record": {"property": "Sample House", "cost": "Dealer"}},
    ]
    assert load(world, [], went) == 0
    found = jar(world)
    assert [(x.entry.id, x.amount, x.day is None) for x in found.lines] == [
        ("known", D("200000"), False), ("rest", D("100000"), False), ("dealer", D("9000"), True)
    ]
    assert found.unconfirmed == D("100000")
    house("250000")
    found = jar(world)
    assert [x.amount for x in found.lines] == [D("200000"), D("50000"), D("9000")]
    assert found.lines[1].problems == ["The record was changed after it was linked. This is what it says now."]
    house("150000")
    assert [x.amount for x in jar(world).lines] == [None, None, D("9000")]


def test_cash_a_friend_gave_back_is_read_from_the_loan(world: World) -> None:
    def said(*cash: FriendCash) -> None:
        set_friend_cash(world.conn, "Kiran Rao", cash)

    loan = FriendCash(D("50000.00"), None, "", "Kiran Rao")
    said(loan, FriendCash(D("7000.00"), date(2025, 6, 1), "", "Kiran Rao"))
    entry = {
        "id": "kiran", "record": {"friend_cash": {"friend": "KIRAN RAO", "amount": "50000", "date": None}},
        "person": "Ravi", "only_said": True,
    }
    assert load(world, [entry], []) == 0
    line = jar(world).lines[0]
    assert (line.what, line.amount, line.day, line.owner_label, line.problems) == (
        "Kiran Rao, loan returned", D("50000"), None, "Ravi", []
    )
    # The day is found out later, in Loans.
    said(replace(loan, paid_on=date(2025, 7, 1)))
    line = jar(world).lines[0]
    assert (line.amount, line.day) == (D("50000"), date(2025, 7, 1))
    said(replace(loan, amount=D("40000.00")))
    line = jar(world).lines[0]
    assert (line.amount, line.problems) == (None, ["The cash this friend gave back was changed or deleted in Loans."])


@pytest.mark.parametrize(
    ("came", "went", "why"),
    [
        ([], [{"id": "coins", "record": COINS, "amount": "1"}], "can't have its own"),
        ([], [{"id": "coins", "record": {"transaction": {**COINS["transaction"], "date": "2025-08-06"}}}], "no such"),
        ([], [{"id": "a", "record": COINS}, {"id": "b", "record": COINS}], "counted by another entry"),
        ([{"id": "coins", "record": COINS}], [], "no such"),
        ([], [own("gift", "10"), own("gift", "20")], "used 2 times"),
        ([], [own("gift", "10", person="Nobody")], "the person it names"),
        ([], [own("gift", "10", form="typo")], "form"),
        ([], [own("gift", "10", unsure={"colour": "x"})], "unsure"),
        ([own("later", "10", "2999-01-01")], [], "future"),
        ([], [{"id": "gift", "what": "Gift", "person": "Ravi"}], "amount"),
    ],
)
def test_one_wrong_entry_saves_nothing(
    world: World, capsys: pytest.CaptureFixture[str], came: list[Any], went: list[Any], why: str
) -> None:
    coins(world)
    assert load(world, came, [own("fine", "5"), *went]) == 1
    assert why in capsys.readouterr().err
    assert jar(world).lines == ()


def test_an_exported_file_loads_as_it_was(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    bank(world)
    coins(world)
    came = [
        {"id": "atm", "record": WITHDRAWN, "less": [{"what": "Tip", "amount": "100"}], "note": "A note"},
        own("wages", "1000", unsure={"day": "Some time in June."}, group="Work"),
    ]
    count = {
        "in_hand": [{"person": "Asha", "date": "2025-09-01", "amount": "0"}],
        "not_tracked": [{"id": "handed-on", "record": PAID_IN | {"payment": PAID_IN["payment"] | {"direction": "in"}}, "note": "Why"}],
    }
    assert load(world, came, [{"id": "coins", "record": COINS, "only_said": True}], **count) == 0
    file = world.cfg.data_dir.parent / "out.json"
    main(["cash", "export", str(file)])
    assert "txn" not in file.read_text()
    capsys.readouterr()
    main(["cash", "load", str(file)])
    out = capsys.readouterr().out
    assert "Already here: 4" in out
    assert "would be" not in out
    # Without --apply, and with an entry left out of the file, it says what would go.
    assert load(world, came, [], apply=False) == 0
    assert "would be removed: coins" in capsys.readouterr().out
    assert len(jar(world).lines) == 3


def test_small_withdrawals_are_daily_spending_and_larger_ones_are_offered(world: World, client: TestClient) -> None:
    bank(world)
    assert load(world, [{"id": "atm", "record": WITHDRAWN}], []) == 0
    found = client.get("/api/cash-jar").json()
    assert found["daily"] == {"count": 2, "amount": "14000.00", "limit": "10000.00"}
    assert found["came"] == "60000.00"
    assert [(r["direction"], r["day"], r["amount"]) for r in found["bank_rows"]["rows"]] == [
        ("in", "2025-08-01", "25000.00"), ("out", "2025-07-01", "15000.00"),
    ]
    row = found["bank_rows"]["rows"][0]["txn_id"]

    def put(txn_id: int, where: str | None, note: str = "") -> tuple[int, dict[str, Any]]:
        body = {"txn_id": txn_id, "put": where, "note": note}
        answer = client.post("/api/cash-jar/bank-row", json=body, headers=ORIGIN)
        return answer.status_code, answer.json()

    assert put(row, "jar") == (200, {"balance": "85000.00"})
    assert put(row, "jar")[0] == 400
    assert put(row, None) == (200, {"balance": "60000.00"})
    # Left aside, it is in no figure and isn't offered again, but is still listed.
    assert put(row, "not_tracked", "Handed on") == (200, {"balance": "60000.00"})
    found = client.get("/api/cash-jar").json()
    assert [(e["txn_id"], e["note"], e["movable"]) for e in found["not_tracked"]] == [(row, "Handed on", True)]
    assert (len(found["bank_rows"]["rows"]), found["daily"]["count"], len(found["entries"])) == (1, 2, 1)
    assert put(row, None)[0] == 200
    # Filed as rent in Bank, it isn't cash: not offered, and one that is in the jar says so.
    assert put(row, "jar")[0] == 200
    set_choice(world.conn, row, "rent")
    entry = next(e for e in client.get("/api/cash-jar").json()["entries"] if e["txn_id"] == row)
    assert entry["problems"] == ["Bank files this payment as “Rent”, not as cash."]
    assert put(row, None)[0] == 200
    assert put(row, "jar")[0] == 400
    assert put(999999, "jar")[0] == 404


def test_the_view_filters_by_person_and_days_but_the_jar_is_everyones(world: World, client: TestClient) -> None:
    bank(world)
    came = [{"id": "atm", "record": WITHDRAWN}, own("wages", "1000", "2024-05-01")]
    assert load(world, came, [own("gift", "500"), own("food", "200", "2025-06-11", group="Home")]) == 0
    whole = client.get("/api/cash-jar").json()
    assert (whole["balance"], whole["years"], whole["financial_years"]) == (
        "60300.00", ["2025", "2024"], ["2025-26", "2024-25"]
    )
    assert [e["id"] for e in whole["entries"]] == ["gift", "food", "atm", "wages"]
    assert [(e["known"], e["owner_label"]) for e in whole["entries"]] == [
        ("said", "Ravi"), ("said", "Ravi"), ("bank", "Asha"), ("said", "Ravi")
    ]
    ravi = client.get("/api/cash-jar", params={"pan_id": world.ids["Ravi"], "period": "2025-01-01..2025-12-31"}).json()
    assert (ravi["balance"], ravi["came"], ravi["went"], ravi["without_day"]) == ("60300.00", "0.00", "200.00", 1)
    assert [(f["name"], f["amount"], f["entries"]) for f in ravi["flows_out"]] == [("Home", "200.00", ["food"])]
    assert client.get("/api/cash-jar", params={"period": "2025"}).status_code == 422


def test_many_small_flows_are_one(world: World, client: TestClient) -> None:
    assert load(world, [own(f"job {n}", str(n * 10)) for n in range(1, 12)], []) == 0
    found = client.get("/api/cash-jar").json()["flows_in"]
    assert [f["things"] for f in found] == [1] * 7 + [4]
    assert found[-1] == {"name": "Others", "amount": "100.00", "things": 4, "entries": ["job 4", "job 3", "job 2", "job 1"]}


def test_the_jar_never_changes_net_worth(world: World, client: TestClient) -> None:
    before = client.get("/api/overview").json()["net_worth"]
    assert load(world, [own("wages", "100000", "2025-06-01")], []) == 0
    assert client.get("/api/overview").json()["net_worth"] == before


def direct(to: str, amount: str | None = None) -> dict[str, str]:
    return {"to": to} | ({} if amount is None else {"amount": amount})


def test_cash_that_went_directly_passes_the_pool_by(world: World, client: TestClient, capsys: Any) -> None:
    went = [own("shop", "5000", "2025-06-02"), own("house", "9000", "2025-06-03"), own("food", "400", "2025-06-04")]
    owed, loan, wages = own("owed", "5000", "2025-06-02"), own("loan", "7000"), own("wages", "1000", "2025-06-01")
    count = {"in_hand": [{"person": "Ravi", "date": "2025-07-01", "amount": "100"}]}
    assert load(world, [owed, loan, wages], went, **count) == 0
    before = jar(world)
    assert (before.missing, before.balance) == (D("1500"), D("100"))
    came = [
        {**owed, "direct": [direct("shop")]}, {**loan, "direct": [direct("house", "6000"), direct("food")]}, wages
    ]
    assert load(world, came, went, **count) == 1
    assert "More cash is said to have gone directly to “Food” than that comes to." in capsys.readouterr().err
    came[1] = {**loan, "direct": [direct("house", "6000"), direct("food", "400")]}
    assert load(world, came, went, **count) == 0
    found = jar(world)
    assert (found.missing, found.balance, found.closed) == (before.missing, before.balance, before.closed)
    assert (pooled(found.lines, is_in=True), pooled(found.lines, is_in=False)) == (D("1600"), D("3000"))
    # Only the part of the house that came from the pool moves the balance.
    assert [(x.what, x.balance) for x in found.lines] == [
        ("Wages", D("1000")), ("Owed", D("1000")), ("Shop", D("1000")), ("House", D("-2000")), ("Food", D("-2000")),
        ("Loan", None),
    ]
    seen = client.get("/api/cash-jar").json()
    assert (seen["came"], seen["went"], seen["direct"]) == ("1600.00", "3000.00", "11400.00")
    assert [(f["name"], f["amount"]) for f in seen["flows_out"]] == [("House", "3000.00")]
    assert [(f["source"], f["use"], f["amount"], f["entries"]) for f in seen["flows_direct"]] == [
        ("Loan", "House", "6000.00", ["loan", "house"]), ("Owed", "Shop", "5000.00", ["owed", "shop"]),
        ("Loan", "Food", "400.00", ["loan", "food"]),
    ]
    house = next(e for e in seen["entries"] if e["id"] == "house")
    assert house["direct"] == [{"entry": "loan", "name": "Loan", "what": "Loan", "amount": "6000.00", "whole": False}]

    file = world.cfg.data_dir.parent / "out.json"
    main(["cash", "export", str(file)])
    capsys.readouterr()
    main(["cash", "load", str(file)])
    out = capsys.readouterr().out
    assert "Already here: 6" in out
    assert "would be" not in out


def test_cash_held_for_something_later_was_in_the_count(world: World) -> None:
    came = [own("loan", "7000", "2025-06-01", direct=[direct("house")]), own("wages", "50", "2025-07-05")]
    count = {"in_hand": [{"person": "Ravi", "date": "2025-07-01", "amount": "7100"}]}
    assert load(world, came, [own("house", "7000", "2025-07-02")], **count) == 0
    found = jar(world)
    assert (found.balance, found.missing) == (D("150"), D("100"))
    assert [x.balance for x in found.lines] == [D("0"), D("100"), D("150")]


@pytest.mark.parametrize(
    ("links", "why"),
    [
        ([direct("nothing")], "which is no cash out here"),
        ([direct("wages")], "which is no cash out here"),
        ([direct("house", "7001")], "than there is"),
        ([direct("house", "10"), direct("house", "20")], "says twice"),
        ([direct("house"), direct("food")], "only one part"),
        ([direct("food")], "than that comes to"),
    ],
)
def test_a_direct_link_that_cannot_be_saves_nothing(
    world: World, capsys: pytest.CaptureFixture[str], links: list[Any], why: str
) -> None:
    came = [own("loan", "7000", direct=links), own("wages", "10")]
    assert load(world, came, [own("house", "9000"), own("food", "400")]) == 1
    assert why in capsys.readouterr().err
    assert load(world, [own("wages", "10")], [own("food", "400", direct=[direct("wages")])]) == 1
    assert "only cash that came in" in capsys.readouterr().err


def test_a_direct_link_is_not_used_once_a_record_no_longer_fits_it(world: World, client: TestClient) -> None:
    event = coins(world)
    came = [own("gift", "30000", "2025-08-01", direct=[direct("coins")])]
    assert load(world, came, [{"id": "coins", "record": COINS}]) == 0
    assert jar(world).lines[0].pooled == 0
    delete_events(world.conn, [event])
    gift = next(e for e in client.get("/api/cash-jar").json()["entries"] if e["id"] == "gift")
    assert (gift["direct"], [x["entry"] for x in gift["not_direct"]], gift["balance"]) == ([], ["coins"], "30000.00")


def test_direct_links_are_made_changed_and_taken_away_on_the_page(world: World, client: TestClient) -> None:
    went = [own("house", "9000", "2025-06-03"), own("food", "400", "2025-06-04")]
    assert load(world, [own("loan", "7000", "2025-06-01"), own("wages", "10000")], went) == 0

    def put(link: tuple[str, str, str | None] | None, away: tuple[str, str] | None = None) -> tuple[int, str]:
        body = {
            "link": link and dict(zip(("source", "use", "amount"), link, strict=True)),
            "take_away": away and dict(zip(("source", "use"), away, strict=True)),
        }
        answer = client.post("/api/cash-jar/direct", json=body, headers=ORIGIN)
        return answer.status_code, str(answer.json().get("detail", ""))

    def links() -> dict[str, list[tuple[str, Decimal]]]:
        return {x.entry.id: [(o.entry.id, a) for o, a in x.direct] for x in jar(world).lines if x.is_in and x.direct}

    assert put(("loan", "house", None))[0] == 200
    assert links() == {"loan": [("house", D("7000"))]}
    # As much as fits both: the house has only 2,000 left.
    assert put(("wages", "house", None))[0] == 200
    assert links()["wages"] == [("house", D("2000.00"))]
    assert put(("loan", "food", None)) == (
        400, "One of the two has nothing left in the pool. Change what it is linked to first."
    )
    assert put(("loan", "food", "400"), ("loan", "house"))[0] == 200
    assert links()["loan"] == [("food", D("400.00"))]
    # A change that can't be leaves everything as it was.
    assert put(("loan", "food", "401"), ("loan", "food"))[0] == 400
    assert put(("loan", "nothing", None), ("loan", "food"))[0] == 400
    assert links()["loan"] == [("food", D("400.00"))]
    assert put(None, ("loan", "food"))[0] == 200
    assert set(links()) == {"wages"}
    assert put(("loan", "house", "0"))[0] == 422


def test_a_bank_row_something_went_to_directly_stays_in_the_jar(world: World, client: TestClient) -> None:
    bank(world)
    assert load(world, [own("gift", "15000")], []) == 0
    row = next(r for r in client.get("/api/cash-jar").json()["bank_rows"]["rows"] if r["direction"] == "out")["txn_id"]

    def put(where: str | None) -> int:
        return client.post("/api/cash-jar/bank-row", json={"txn_id": row, "put": where}, headers=ORIGIN).status_code

    assert put("jar") == 200
    pair = {"source": "gift", "use": f"bank-2025-07-01-{row}"}
    link = {"link": {**pair, "amount": None}}
    assert client.post("/api/cash-jar/direct", json=link, headers=ORIGIN).status_code == 200
    assert put(None) == 400
    assert client.post("/api/cash-jar/direct", json={"take_away": pair}, headers=ORIGIN).status_code == 200
    assert put(None) == 200
