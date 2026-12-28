"""Cash in hand counts in net worth and nowhere else, and the Cash filter adds up all cash."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.ledger.engine import load_ledger
from chavanni.mcp.server import restrict_ledger
from tests.portfolio.test_summary_and_attention import HUF, _bank, _statement
from tests.portfolio.test_us_wallet import UsWorld, transfer
from tests.support.corporate_action_world import PAN_A, PAN_B

URL = "/api/cash-in-hand"


@pytest.fixture
def world(tmp_path: Path):
    w = UsWorld(tmp_path)
    yield w
    w.conn.close()


def _people(client) -> dict[str, str]:
    return {p["label"]: p["pan_id"] for p in client.get("/api/meta").json()["pans"]}


def _client(world: UsWorld):
    client = world.client()
    client.headers["Origin"] = str(client.base_url)
    return client


def _put(client, who: str, amount: str, day: str = "2026-06-01", **extra: object):
    return client.post(URL, json={"pan_id": _people(client)[who], "amount": amount, "day": day, **extra})


def _shares(world: UsWorld) -> None:
    alpha = world.instrument("equity", "Alpha Ltd", "INE000A01011")
    world.buy(world.acc_a, alpha, "2024-05-02", "2", "80")
    world.price(alpha, "50")


def test_it_is_net_worth_and_no_investment_income_or_tax_event(world: UsWorld) -> None:
    _shares(world)
    client = _client(world)
    same = (
        "total_invested", "total_gain", "total_gain_pct", "xirr_pct", "twr_pct", "gain_quality",
        "xirr_quality", "cost_unknown_count", "monthly_cashflows", "fd_snapshot_value", "unpriced_count",
    )
    before = client.get("/api/overview").json()
    others = ("/api/contributions", "/api/cashflows", "/api/realized-profit", "/api/lots")
    figures = {url: client.get(url).json() for url in others}
    assert _put(client, "A", "2500.50").status_code == 200

    after = client.get("/api/overview").json()
    assert (before["net_worth"], after["net_worth"]) == ("100.00", "2600.50")
    assert {k: after[k] for k in same} == {k: before[k] for k in same}
    assert {url: client.get(url).json() for url in others} == figures
    assert after["net_worth_quality"] == before["net_worth_quality"]
    # The chart ends at net worth, and has no cash before the day it was entered for.
    assert after["twr_series"][-1]["portfolio_value"] == "2600.50"
    assert next(p for p in after["twr_series"] if p["as_of"] < "2026-06-01")["portfolio_value"] == "100.00"
    (held,) = [h for h in client.get("/api/holdings").json() if h["name"] == "Cash in hand"]
    assert (held["cost_basis"], held["unrealized_gain"], held["xirr_pct"]) == (None, None, None)


def test_a_new_amount_is_a_new_entry_and_the_old_ones_stay(world: UsWorld) -> None:
    client = _client(world)
    for amount, day in (("500", "2026-06-01"), ("900", "2026-07-01"), ("800", "2026-07-01"), ("9000", "2026-05-01")):
        assert _put(client, "A", amount, day).status_code == 200
    rows = world.conn.execute("SELECT event_type, amount FROM ledger_events ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("VALUATION", a) for a in ("500", "900", "800", "9000")]
    # The newest day counts, and of two entries for it the last one.
    (part,) = client.get("/api/cash").json()["parts"]
    assert (part["label"], part["market_value"]) == ("Cash in hand", "800.00")
    assert part["holdings"][0]["as_of"] == "2026-07-01"
    assert len(client.get("/api/events").json()) == 4
    (cash,) = load_ledger(world.conn).cash_in_hand
    assert [str(a) for a in cash.amounts] == ["9000", "500", "800"]
    # Saying that it is all gone leaves nothing to show, and no ₹0 row.
    assert _put(client, "A", "0", "2026-08-01").status_code == 200
    assert client.get("/api/cash").json()["parts"] == []


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"amount": "-1"}, 400), ({"amount": "1.234"}, 400), ({"amount": "NaN"}, 400), ({"amount": ""}, 400),
        ({"day": "2999-01-01"}, 400), ({"pan_id": "nobody"}, 404), ({"instrument_id": 999}, 404),
    ],
)
def test_a_wrong_entry_saves_nothing(world: UsWorld, change: dict[str, object], status: int) -> None:
    client = _client(world)
    body = {"pan_id": _people(client)["A"], "amount": "10", "day": "2026-06-01", **change}
    assert client.post(URL, json=body).status_code == status
    assert world.conn.execute("SELECT count(*) FROM ledger_events").fetchone()[0] == 0
    assert world.conn.execute("SELECT count(*) FROM instruments WHERE kind = 'custom'").fetchone()[0] == 0


def test_only_a_signed_in_person_can_read_or_enter_it(world: UsWorld) -> None:
    client = _client(world)
    who = _people(client)["A"]
    client.cookies.clear()
    assert client.get("/api/cash").status_code == 401
    assert client.post(URL, json={"pan_id": who, "amount": "1", "day": "2026-06-01"}).status_code in (401, 403)


def test_cash_saved_as_a_purchase_before_is_cash_in_hand_too(world: UsWorld) -> None:
    """Named as cash, it needs no type. What was put in and taken out moves the amount."""
    home = world.instrument("custom", "Cash at home", "")
    world.conn.execute("UPDATE instruments SET isin = NULL WHERE id = ?", (home,))
    world.conn.commit()
    world.event(world.acc_a, home, "BUY", "2026-01-02", "1", "5000")
    world.event(world.acc_a, home, "BUY", "2026-02-02", "1", "2000")
    world.event(world.acc_a, home, "SELL", "2026-03-02", "1", "1500")
    client = _client(world)
    got = client.get("/api/overview").json()
    assert (got["net_worth"], got["total_invested"], got["xirr_pct"]) == ("5500.00", None, None)
    assert client.get("/api/overview?bucket=fixed").json()["holdings_count"] == 0
    # A new amount goes to the same asset, and nobody else's can.
    assert _put(client, "A", "4000", instrument_id=home).status_code == 200
    assert _put(client, "B", "4000", instrument_id=home).status_code == 404
    assert client.get("/api/overview").json()["net_worth"] == "4000.00"
    world.event(world.acc_a, home, "SELL", "2026-07-02", "1", "4001")
    got = world.client().get("/api/overview").json()
    assert got["net_worth"] is None
    assert "More was taken out" in str(got["net_worth_quality"]["reasons"])


def test_the_cash_filter_adds_up_banks_wallets_and_cash_in_hand(world: UsWorld) -> None:
    _shares(world)
    _bank(world, "2025-04-03", "2025-06-30")
    _statement(world, HUF)
    save_broker_deposits(world.conn, [transfer("2026-06-01", "100"), transfer("2026-06-01", "50", owner="B")])
    client = _client(world)
    _put(client, "A", "700")
    _put(client, "B", "300")
    got = client.get("/api/cash").json()
    assert got["market_value"] == "34510.00"
    assert {p["label"]: p["market_value"] for p in got["parts"]} == {
        "Bank accounts": "20010.00", "US wallet": "13500.00", "Cash in hand": "1000.00",
    }
    assert "bank_balance_old" in {r["code"] for r in got["quality"]["reasons"]}
    hand = next(p for p in got["parts"] if p["label"] == "Cash in hand")
    assert [(h["label"], h["market_value"]) for h in hand["holdings"]] == [
        ("A, Cash in hand", "700.00"), ("B, Cash in hand", "300.00"),
    ]
    assert [p["label"] for p in got["people"]] == ["A", "B"]

    # The same total and shares everywhere under the filter.
    view = client.get("/api/overview?bucket=cash").json()
    assert view["net_worth"] == view["total_assets"] == got["market_value"]
    assert view["twr_series"][-1]["portfolio_value"] == got["market_value"]
    for rows in (view["investment_rows"], view["asset_rows"], view["allocation_rows"]):
        assert sum(Decimal(r["market_value"]) for r in rows) == Decimal(got["market_value"])
        assert abs(sum(Decimal(r["pct"]) for r in rows) - 100) <= Decimal("0.2")
    people = _people(client)
    own = [Decimal(client.get("/api/cash", params={"pan_id": people[w]}).json()["market_value"]) for w in "AB"]
    assert own == [Decimal("19705.00"), Decimal("4800.00")]

    # And under All, where cash is one part of Liquid.
    everything = client.get("/api/overview").json()
    assert Decimal(everything["net_worth"]) == Decimal(got["market_value"]) + 100
    links = client.get("/api/summary-v2?filters=all,fixed,cash").json()
    assert links["investment_types"]["US wallet"]["filter"] == "cash"
    assert links["investment_types"]["Cash in hand"]["filter"] == "cash"
    assert links["assets"]["Liquid"]["group"] is None
    for bucket in ("fixed", "us_stocks", "mutual_funds"):
        assert client.get(f"/api/overview?bucket={bucket}").json()["bank"] is None
    assert client.get("/api/holdings-v2?bucket=cash").json()["groups"][0]["label"] == "Cash"


def test_liquid_has_a_total_for_its_cash_beside_its_funds(world: UsWorld) -> None:
    from tests.portfolio.test_summary_and_attention import _fund

    _fund(world, world.acc_a, "100")
    client = _client(world)
    _bank(world, "2025-04-03", "2025-06-30")
    _put(client, "A", "95")
    liquid = client.get("/api/summary-v2").json()["assets"]["Liquid"]
    # Cash first, however small it is.
    assert [p["label"] for p in liquid["parts"]] == ["Bank accounts", "Cash in hand", "Liquid mutual funds"]
    assert liquid["group"] == {
        "label": "Cash", "parts": ["Bank accounts", "Cash in hand"], "market_value": "10100.00", "share_pct": "66.9",
    }


def test_the_add_form_can_mark_an_asset_as_cash_and_an_assistant_sees_only_its_people(world: UsWorld) -> None:
    client = _client(world)
    body = {
        "kind": "custom", "asset_type": "cash", "name": "Locker money", "pan": PAN_A, "event_type": "VALUATION",
        "trade_date": "2026-06-01", "quantity": "1", "price": "", "amount": "750", "fees": "0",
    }
    assert client.post("/api/manual-events", json=body).status_code == 200
    _put(client, "B", "20")
    assert client.get("/api/cash").json()["market_value"] == "770.00"
    ledger = load_ledger(world.conn)
    only_b = restrict_ledger(ledger, {PAN_B}).cash_in_hand
    assert [c.owner_pan for c in only_b] == [PAN_B] and len(ledger.cash_in_hand) == 2
    ages = client.get("/api/data-age?bucket=cash").json()
    assert ages["investment_types"]["Cash in hand"]["up_to"] == "2026-06-01"
