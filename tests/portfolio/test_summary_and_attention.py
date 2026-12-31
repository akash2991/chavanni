"""What Liquid is made of, each investment type's split, and the list of what needs attention."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.bank.statement import parse_grid
from chavanni.core.bank.store import save_statement
from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from tests.bank.world import grid
from tests.portfolio.test_us_wallet import UsWorld, transfer
from tests.support.bank_files import Cells, axis_cells, hdfc_cells


@pytest.fixture
def world(tmp_path: Path):
    w = UsWorld(tmp_path)
    yield w
    w.conn.close()


def _statement(world: UsWorld, cells: Cells) -> None:
    raw = json.dumps(cells).encode()
    save_statement(world.conn, parse_grid(grid(cells)), raw=raw, filename="made-up.xlsx")


def _bank(world: UsWorld, start: str, end: str) -> None:
    # Opens with 10,000 and takes in 5.
    _statement(world, hdfc_cells([(start, "SHOP", "", "", "5")], holder="MR A", start=start, end=end))


HUF = axis_cells([]) + [["1", "01-04-2025", "-", "x", " ", "5", "10005.00", "1"]]


def _fund(world: UsWorld, account: int, units: str, price: str | None = "50") -> int:
    fund = world.instrument("mutual_fund", "Sample Liquid Fund", "INF000A01012")
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE instruments SET category = 'Debt Scheme', sub_category = 'Liquid Fund' WHERE id = ?",
            (fund,),
        )
    world.buy(account, fund, "2024-05-02", units, "400")
    if price:
        world.price(fund, price, source="amfi_nav")
    return fund


def _cash(client, **params: str) -> dict:
    """The Liquid row, with its parts by label."""
    row = {r["label"]: r for r in client.get("/api/overview", params=params).json()["asset_rows"]}["Liquid"]
    made = client.get("/api/summary-v2", params=params).json()["assets"]["Liquid"]
    return {"row": row, "parts": {p["label"]: p for p in made["parts"]}}


def test_cash_opens_to_each_account_wallet_and_fund_with_whose_it_is(world: UsWorld) -> None:
    yesterday = (today_ist() - timedelta(days=1)).isoformat()
    _bank(world, "2025-04-03", yesterday)
    _statement(world, HUF)
    _fund(world, world.acc_b, "10")
    save_broker_deposits(
        world.conn, [transfer("2026-06-01", "100"), transfer("2026-06-01", "50", owner="B")]
    )
    client = world.client()
    got = _cash(client)
    parts = got["parts"]
    assert {label: p["market_value"] for label, p in parts.items()} == {
        "Bank accounts": "20010.00", "US wallet": "13500.00", "Liquid mutual funds": "500.00",
    }
    assert got["row"]["market_value"] == "34010.00"

    bank, wallet = parts["Bank accounts"], parts["US wallet"]
    accounts = {h["label"].split(", ")[0]: h for h in bank["holdings"]}
    assert accounts["A"]["label"] == "A, HDFC Bank ••1111"
    assert (accounts["A"]["as_of"], accounts["A"]["old"]) == (yesterday, False)
    assert (accounts["Ravi Sharma HUF"]["as_of"], accounts["Ravi Sharma HUF"]["old"]) == ("2026-03-31", True)
    assert wallet["native_market_value"] == "150.00"
    assert [(h["label"].split(", ")[0], h["market_value"], h["native_market_value"]) for h in wallet["holdings"]] == [
        ("A", "9000.00", "100.00"), ("B", "4500.00", "50.00"),
    ]
    # Net worth depends on the old balance, so the card and the part both say so; the wallet has none.
    for quality in (got["row"]["quality"], bank["quality"]):
        assert "bank_balance_old" in {r["code"] for r in quality["reasons"]}
    assert "bank_balance_old" not in {r["code"] for r in wallet["quality"]["reasons"]}

    people = {p["label"]: p["pan_id"] for p in client.get("/api/meta").json()["pans"]}
    one = _cash(client, pan_id=people["A"])
    assert one["row"]["market_value"] == "19005.00"
    assert [h["label"] for h in one["parts"]["Bank accounts"]["holdings"]] == ["HDFC Bank ••1111"]
    links = client.get("/api/summary-v2?filters=all,us_stocks,fixed").json()
    # No filter but All shows a wallet, so nothing may link to one that would come up empty.
    assert links["investment_types"]["US wallet"]["filter"] is None
    assert links["assets"]["Liquid"]["filter"] is None
    assert not one["parts"]["US wallet"]["holdings"][0]["label"].startswith("A, ")


def test_the_newest_statement_gives_the_balance(world: UsWorld) -> None:
    _bank(world, "2025-04-03", "2025-06-30")
    later = hdfc_cells(
        [("2025-07-02", "SHOP", "", "1005", "")], holder="MR A", opening="10005",
        start="2025-07-01", end="2025-07-31",
    )
    _statement(world, later)
    (account,) = _cash(world.client())["parts"]["Bank accounts"]["holdings"]
    assert (account["market_value"], account["as_of"]) == ("9000.00", "2025-07-31")


def test_cash_that_isnt_known_is_named_and_never_zero(world: UsWorld) -> None:
    _bank(world, "2025-04-03", "2025-06-30")
    with write_tx(world.conn):
        world.conn.execute("DELETE FROM bank_transactions")
        world.conn.execute("DELETE FROM bank_statements")
    _fund(world, world.acc_b, "10", price=None)
    save_broker_deposits(world.conn, [transfer("2026-06-01", None)])
    client = world.client()
    got = _cash(client)
    assert got["row"]["market_value"] is None
    assert {label: p["market_value"] for label, p in got["parts"].items()} == {
        "Bank accounts": None, "US wallet": None, "Liquid mutual funds": None,
    }
    assert [len(p["holdings"]) for p in got["parts"].values()] == [1, 1, 1]
    notes = {label: p["holdings"][0]["note"] for label, p in got["parts"].items()}
    assert notes["Bank accounts"] == "No statement yet"
    assert notes["US wallet"].startswith("Not counted. ") and len(notes["US wallet"]) > 20
    assert "price" in notes["Liquid mutual funds"].lower()
    assert "us_wallet_incomplete" in {r["code"] for r in got["row"]["quality"]["reasons"]}
    assert "us_wallet_incomplete" in {r["code"] for r in got["parts"]["US wallet"]["quality"]["reasons"]}


def test_each_investment_type_splits_by_person_and_then_by_holding(world: UsWorld) -> None:
    world.buy(world.us_a, world.share, "2026-06-02", "3", "300")
    world.buy(world.us_b, world.share, "2026-06-02", "1", "100")
    nobody = world.account(None, "C1")
    alpha = world.instrument("equity", "Alpha Ltd", "INE000A01011")
    world.buy(nobody, alpha, "2024-05-02", "2", "80")
    world.price(alpha, "50")
    client = world.client()
    family = client.get("/api/overview").json()
    got = client.get("/api/summary-v2").json()["investment_types"]
    assert set(got) == {r["label"] for r in family["investment_rows"]}

    us = got["US stocks & ETFs"]["split"]
    assert us["by"] == "person" and us["no_owner_value"] is None
    assert [(p["label"], p["share_pct"], p["native_market_value"]) for p in us["parts"]] == [
        ("A", "75.0", "390.00"), ("B", "25.0", "130.00"),
    ]
    whole = next(r for r in family["investment_rows"] if r["label"] == "US stocks & ETFs")
    for figure in ("market_value", "unrealized_gain"):
        assert sum(Decimal(p[figure]) for p in us["parts"]) == Decimal(whole[figure])
    assert got["Indian stocks & ETFs"]["split"] == {"by": "person", "parts": [], "no_owner_value": "100.00"}

    a = us["parts"][0]
    own = client.get("/api/summary-v2", params={"pan_id": a["pan_id"]}).json()["investment_types"]
    (held,) = own["US stocks & ETFs"]["split"]["parts"]
    assert own["US stocks & ETFs"]["split"]["by"] == "holding"
    assert (held["instrument_id"], held["share_pct"], held["market_value"], held["unrealized_gain"]) == (
        world.share, "100.0", a["market_value"], a["unrealized_gain"],
    )


def test_bank_money_splits_by_person_with_a_huf_on_its_own_and_then_by_account(world: UsWorld) -> None:
    yesterday = (today_ist() - timedelta(days=1)).isoformat()
    _bank(world, "2025-04-03", yesterday)
    _statement(world, HUF)
    client = world.client()
    got = client.get("/api/summary-v2").json()
    bank = got["investment_types"]["Bank accounts"]["split"]
    assert (bank["by"], bank["no_owner_value"], got["no_owner_net_worth"]) == ("person", None, None)
    assert [(p["label"], p["market_value"]) for p in bank["parts"]] == [
        ("A", "10005.00"), ("Ravi Sharma HUF", "10005.00"),
    ]
    assert [h["label"] for h in got["bank_holders"]] == ["Ravi Sharma HUF"]
    assert client.get("/api/overview").json()["net_worth"] == "20010.00"

    own = client.get("/api/summary-v2", params={"pan_id": got["people"][0]["pan_id"]}).json()
    assert own["investment_types"]["Bank accounts"]["split"]["by"] == "account"
    assert [(p["label"], p["market_value"]) for p in own["investment_types"]["Bank accounts"]["split"]["parts"]] == [
        ("HDFC Bank ••1111", "10005.00"),
    ]


def test_attention_lists_what_to_act_on_and_where(world: UsWorld) -> None:
    _statement(world, HUF)
    unpriced = world.instrument("equity", "Beta Ltd", "INE000A01029")
    world.buy(world.acc_b, unpriced, "2024-05-02", "1", "100")
    save_broker_deposits(world.conn, [transfer("2026-06-01", None)])
    client = world.client()
    got = client.get("/api/attention").json()
    items = {i["key"]: i for i in got["items"]}
    assert items["price"]["text"] == "1 holding has no price, so net worth leaves them out"
    assert items["price"]["link_path"] == "/health"
    assert items["bank-statements"]["text"] == "1 bank account is missing statements"
    assert items["bank-statements"]["detail"].startswith("Axis Bank ••")
    (wallet,) = [i for key, i in items.items() if key.startswith("us-wallet-")]
    assert "US wallet of A" in wallet["text"]
    assert all(i["text"] and i["link_label"] and i["link_path"].startswith("/") for i in got["items"])

    people = {p["label"]: p["pan_id"] for p in client.get("/api/meta").json()["pans"]}
    b = {i["key"] for i in client.get("/api/attention", params={"pan_id": people["B"]}).json()["items"]}
    # The HUF's account and A's wallet aren't B's.
    assert "price" in b and not {k for k in b if k.startswith(("bank", "us-wallet"))}
    client.cookies.clear()
    assert client.get("/api/attention").status_code == 401


def test_deposits_due_within_ninety_days_are_listed_soonest_first(world: UsWorld) -> None:
    today = today_ist()

    def deposit(number: int, matures: int | None, projected: str | None = None) -> None:
        terms = {"reference": f"77700{number}"}
        if matures is not None:
            terms["maturity_date"] = (today + timedelta(days=matures)).isoformat()
        if projected:
            terms["projected_maturity_value"] = projected
        with write_tx(world.conn):
            inst = world.conn.execute(
                "INSERT INTO instruments (kind, name, metadata) VALUES ('fixed_deposit', ?, ?)",
                (f"Sample FD {number}", json.dumps({"fixed_deposit": terms})),
            ).lastrowid
        world.event(world.acc_a, inst, "CONTRIBUTION", "2026-06-02", "1", "5000")

    deposit(1, 90)
    deposit(2, 5)
    deposit(3, 91)
    deposit(4, None)
    deposit(5, -3)
    got = world.client().get("/api/attention").json()
    due = [i for i in got["items"] if i["key"].startswith("fd-")]
    assert [i["text"][:11] for i in due] == ["Sample FD 5", "Sample FD 2", "Sample FD 1"]
    assert "matured on" in due[0]["text"] and due[1]["text"].endswith("in 5 days")
    assert due[0]["amount"] == "5000.00"
    assert got["undated_deposits"] == 1
    # The Fixed page says the same of the same deposits.
    plan = world.client().get("/api/deposits").json()
    assert (plan["count"], plan["undated"], plan["overdue"], plan["at_balance"]) == (5, 1, 1, 3)
    assert (plan["next"]["name"], plan["next"]["days"], plan["next"]["amount_known"]) == ("Sample FD 2", 5, False)
    assert sum(Decimal(p["amount"]) for p in plan["periods"]) == Decimal(15000)
