"""Liquid money by person and account, each asset type's split, and the list of what needs attention."""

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


def test_the_parts_add_up_by_person_with_a_huf_on_its_own(world: UsWorld) -> None:
    yesterday = (today_ist() - timedelta(days=1)).isoformat()
    _bank(world, "2025-04-03", yesterday)
    _statement(world, HUF)
    _fund(world, world.acc_b, "10")
    save_broker_deposits(world.conn, [transfer("2026-06-01", "100")])
    client = world.client()
    got = client.get("/api/liquids").json()

    assert [o["label"] for o in got["owners"]] == ["A", "B", "Ravi Sharma HUF"]
    a, b, huf = got["owners"]
    assert (a["bank"]["value"], a["us_wallet"]["value"], a["us_wallet"]["native_value"]) == (
        "10005.00", "9000.00", "100.00",
    )
    # Having none of a part isn't the same as not knowing it.
    assert a["liquid_funds"] is None and b["bank"] is None
    assert b["liquid_funds"]["value"] == "500.00"
    assert huf["total"]["value"] == "10005.00"
    assert got["total"] == {
        "value": "29510.00", "complete": True, "native_value": None, "share_pct": None,
    }
    parts = ("bank", "us_wallet", "liquid_funds")
    assert [got[p]["share_pct"] for p in parts] == ["67.8", "30.5", "1.7"]
    assert sum(Decimal(o["total"]["value"]) for o in got["owners"]) == Decimal("29510.00")
    assert [(x["label"], x["as_of"], x["old"]) for x in got["bank_accounts"]] == [
        ("HDFC Bank ••1111", yesterday, False),
        ("Axis Bank " + got["bank_accounts"][1]["label"].split()[-1], "2026-03-31", True),
    ]
    assert (got["old_count"], got["oldest"], got["missing"]) == (1, "2026-03-31", [])

    one = client.get("/api/liquids", params={"pan_id": a["id"]}).json()
    assert [o["label"] for o in one["owners"]] == ["A"]
    assert one["total"]["value"] == "19005.00"
    assert client.get("/api/liquids", params={"pan_id": "nobody"}).status_code == 404
    client.cookies.clear()
    assert client.get("/api/liquids").status_code == 401


def test_the_newest_statement_gives_the_balance(world: UsWorld) -> None:
    _bank(world, "2025-04-03", "2025-06-30")
    later = hdfc_cells(
        [("2025-07-02", "SHOP", "", "1005", "")], holder="MR A", opening="10005",
        start="2025-07-01", end="2025-07-31",
    )
    _statement(world, later)
    (account,) = world.client().get("/api/liquids").json()["bank_accounts"]
    assert (account["balance"], account["as_of"]) == ("9000.00", "2025-07-31")


def test_what_isnt_known_is_named_and_never_zero(world: UsWorld) -> None:
    _bank(world, "2025-04-03", "2025-06-30")
    with write_tx(world.conn):
        world.conn.execute("DELETE FROM bank_transactions")
        world.conn.execute("DELETE FROM bank_statements")
    _fund(world, world.acc_b, "10", price=None)
    save_broker_deposits(world.conn, [transfer("2026-06-01", None)])
    got = world.client().get("/api/liquids").json()
    assert got["total"]["value"] is None and got["total"]["complete"] is False
    assert got["bank"] == {"value": None, "complete": False, "native_value": None, "share_pct": None}
    assert got["liquid_funds"]["share_pct"] is None
    assert got["us_wallet"]["value"] is None
    missing = " | ".join(got["missing"])
    assert "HDFC Bank ••1111 has no statement" in missing
    assert "US wallet of A" in missing
    assert "Sample Liquid Fund has no price" in missing


def test_an_empty_ledger_has_no_liquids(world: UsWorld) -> None:
    got = world.client().get("/api/liquids").json()
    assert (got["owners"], got["total"]["value"], got["missing"]) == ([], None, [])


def test_each_asset_type_splits_by_person_and_then_by_holding(world: UsWorld) -> None:
    world.buy(world.us_a, world.share, "2026-06-02", "3", "300")
    world.buy(world.us_b, world.share, "2026-06-02", "1", "100")
    nobody = world.account(None, "C1")
    alpha = world.instrument("equity", "Alpha Ltd", "INE000A01011")
    world.buy(nobody, alpha, "2024-05-02", "2", "80")
    world.price(alpha, "50")
    client = world.client()
    family = client.get("/api/overview").json()
    got = client.get("/api/summary-v2").json()["asset_type_splits"]
    assert set(got) == {r["label"] for r in family["allocation_rows"]}

    us = got["US Stocks & ETFs"]
    assert us["by"] == "person" and us["no_owner_value"] is None
    assert [(p["label"], p["share_pct"], p["native_market_value"]) for p in us["parts"]] == [
        ("A", "75.0", "390.00"), ("B", "25.0", "130.00"),
    ]
    whole = next(r for r in family["allocation_rows"] if r["label"] == "US Stocks & ETFs")
    for figure in ("market_value", "unrealized_gain"):
        assert sum(Decimal(p[figure]) for p in us["parts"]) == Decimal(whole[figure])
    assert got["Indian Stocks & ETFs"] == {"by": "person", "parts": [], "no_owner_value": "100.00"}

    a = us["parts"][0]
    own = client.get("/api/summary-v2", params={"pan_id": a["pan_id"]}).json()["asset_type_splits"]
    (held,) = own["US Stocks & ETFs"]["parts"]
    assert own["US Stocks & ETFs"]["by"] == "holding"
    assert (held["instrument_id"], held["share_pct"], held["market_value"], held["unrealized_gain"]) == (
        world.share, "100.0", a["market_value"], a["unrealized_gain"],
    )


def test_bank_money_splits_by_person_with_a_huf_on_its_own_and_then_by_account(world: UsWorld) -> None:
    yesterday = (today_ist() - timedelta(days=1)).isoformat()
    _bank(world, "2025-04-03", yesterday)
    _statement(world, HUF)
    client = world.client()
    got = client.get("/api/summary-v2").json()
    bank = got["asset_type_splits"]["Bank"]
    assert (bank["by"], bank["no_owner_value"], got["no_owner_net_worth"]) == ("person", None, None)
    assert [(p["label"], p["market_value"]) for p in bank["parts"]] == [
        ("A", "10005.00"), ("Ravi Sharma HUF", "10005.00"),
    ]
    assert [h["label"] for h in got["bank_holders"]] == ["Ravi Sharma HUF"]
    assert client.get("/api/overview").json()["net_worth"] == client.get("/api/liquids").json()["total"]["value"]

    own = client.get("/api/summary-v2", params={"pan_id": got["people"][0]["pan_id"]}).json()
    assert own["asset_type_splits"]["Bank"]["by"] == "account"
    assert [(p["label"], p["market_value"]) for p in own["asset_type_splits"]["Bank"]["parts"]] == [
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
