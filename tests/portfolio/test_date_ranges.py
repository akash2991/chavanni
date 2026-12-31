"""Each panel's own date range, by the rules of the net worth chart."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.date_range import date_range
from chavanni.core.broker_deposits import save_broker_deposits
from tests.support.corporate_action_world import PAN_A, World

TODAY = date(2026, 12, 20)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "chavanni.core.clock.now_utc", lambda: datetime(2026, 12, 20, 6, tzinfo=UTC)
    )
    w = World(tmp_path)
    yield w
    w.conn.close()


@pytest.mark.parametrize(
    ("period", "start"),
    [
        ("1M", date(2026, 11, 20)), ("1Y", date(2025, 12, 20)), ("FY", date(2026, 4, 1)),
        ("CY", date(2026, 1, 1)), ("ALL", None),
    ],
)
def test_both_ends_are_included(period: str, start: date | None) -> None:
    days = date_range(period, TODAY)
    assert (days.start, days.end) == (start, TODAY)
    assert days.has(start or date(1990, 1, 1)) and days.has(TODAY)
    assert not days.has(date(2026, 12, 21))


def test_sold_profit_counts_the_sales_of_the_period(world: World) -> None:
    share = world.instrument()
    world.buy(world.acc_a, share, "2023-05-02", "10", "1000")
    world.sell(world.acc_a, share, "2024-05-02", "1", "150")
    world.sell(world.acc_a, share, "2025-06-02", "1", "300")
    world.sell(world.acc_a, share, "2026-01-05", "1", "200")
    world.sell(world.acc_a, share, "2026-06-01", "1", "110")

    def sold(period: str) -> dict:
        return world.client().get("/api/realized-profit", params={"period": period}).json()

    year = sold("1Y")
    assert year["range"] == {
        "period": "1Y", "start": "2025-12-20", "end": "2026-12-20", "data_from": "2024-05-02",
    }
    assert year["total"]["row"]["lifetime"]["inr"]["gain"] == "110.00"
    # April to 19 December 2025 is left out, so the bar for that year isn't the whole year.
    assert (year["fys"], year["partial_fy"]) == (["2026-27", "2025-26"], "2025-26")
    assert year["total"]["row"]["by_fy"]["2025-26"]["inr"]["gain"] == "100.00"
    assert len(year["holdings"][0]["sales"]) == 2
    assert sold("FY")["partial_fy"] is None
    # Nothing sold is not the same as never sold.
    month = sold("1M")
    assert month["total"] is None and month["range"]["data_from"] == "2024-05-02"
    everything = sold("ALL")
    assert everything["range"]["start"] is None
    assert everything["total"]["row"]["lifetime"]["inr"]["gain"] == "360.00"


def test_money_put_in_still_sees_a_sip_that_began_before(world: World) -> None:
    fund = world.instrument("mutual_fund", "Sample Flexi Cap Fund", "INF000A01012")
    for day in ("2026-09-25", "2026-10-25", "2026-11-25"):
        world.buy(world.acc_a, fund, day, "1", "5000")
    world.buy(world.acc_a, fund, "2025-01-10", "1", "700")
    client = world.client()
    month = client.get("/api/contributions", params={"period": "1M"}).json()
    assert month["total"]["split"]["sip"] == "5000.00"
    assert month["total"]["split"]["total"] == "5000.00"
    assert month["range"]["data_from"] == "2025-01-10"
    assert client.get("/api/contributions").json()["total"]["split"]["total"] == "15700.00"
    assert client.get("/api/contributions", params={"period": "2Y"}).status_code == 422


def test_cash_flows_cut_the_first_month_and_go_back_to_the_first_one(world: World) -> None:
    share = world.instrument()
    world.buy(world.acc_a, share, "2024-02-01", "1", "10")
    world.buy(world.acc_a, share, "2026-11-19", "1", "100")
    world.buy(world.acc_a, share, "2026-11-20", "1", "200")
    world.sell(world.acc_a, share, "2026-12-01", "1", "50")
    client = world.client()
    month = client.get("/api/cashflows", params={"period": "1M"}).json()
    assert [(m["month_key"], m["inflow"], m["outflow"]) for m in month["months"]] == [
        ("2026-11", "200.00", "0.00"), ("2026-12", "0.00", "50.00"),
    ]
    everything = client.get("/api/cashflows", params={"period": "ALL"}).json()
    assert everything["range"]["data_from"] == "2024-02-01"
    assert (len(everything["months"]), everything["months"][0]["inflow"]) == (35, "10.00")
    # The overview still has its twelve whole months.
    twelve = client.get("/api/overview").json()["monthly_cashflows"]
    assert (len(twelve), twelve[-2]["inflow"]) == (12, "300.00")


def test_money_in_less_switches_is_the_money_put_in(world: World) -> None:
    old, new = (world.instrument("mutual_fund", f"Sample Fund {n}", f"INF000A0101{n}") for n in (1, 2))
    world.buy(world.acc_a, old, "2023-05-02", "10", "1000")
    for on, units, amount in (("2024-05-02", "4", "600"), ("2026-06-01", "2", "300")):
        world.event(world.acc_a, old, "SWITCH_OUT", on, units, amount)
        world.event(world.acc_a, new, "SWITCH_IN", on, units, amount)
    client = world.client()

    def get(path: str, period: str) -> dict:
        return client.get(path, params={"period": period, "bucket": "funds"}).json()

    for period, moved, put_in in (("ALL", "900.00", "1000.00"), ("1Y", "300.00", "0")):
        flows = get("/api/cashflows", period)
        assert flows["switched_between_funds"] == moved
        came_in = sum(Decimal(m["inflow"]) for m in flows["months"])
        assert came_in - Decimal(moved) == Decimal(put_in)
        # The switches are money out of the other fund alike.
        assert sum(Decimal(m["outflow"]) for m in flows["months"]) == Decimal(moved)
    assert get("/api/contributions", "ALL")["total"]["split"]["total"] == "1000.00"
    # The years are always all of them.
    assert get("/api/overview", "1Y")["switched_between_funds"] == "900.00"


def test_no_cash_flow_has_no_first_month(world: World) -> None:
    got = world.client().get("/api/cashflows", params={"period": "ALL"}).json()
    assert (got["months"], got["range"]["data_from"]) == ([], None)


def test_prices_follow_the_period(world: World) -> None:
    share = world.instrument()
    world.buy(world.acc_a, share, "2024-02-01", "10", "1000")
    for day, price in (("2024-02-01", "100"), ("2026-02-02", "120"), ("2026-12-18", "150")):
        world.price(share, price, day)
    client = world.client()

    def prices(period: str) -> dict:
        return client.get(f"/api/price-history/{share}", params={"period": period}).json()

    assert [p["price"] for p in prices("1Y")["prices"]] == ["120.00", "150.00"]
    assert prices("1Y")["range"]["data_from"] == "2024-02-01"
    assert len(prices("ALL")["prices"]) == 3
    assert client.get("/api/price-history/999999").status_code == 404


def test_a_wallets_parts_add_up_from_the_balance_before(world: World) -> None:
    broker = "Sample US Broker"
    account = world.account(PAN_A, "U1", broker)
    share = world.us_holding("Sample US Co", "equity")
    for day in ("2024-01-10", "2026-12-05", "2026-12-18"):
        world.dollar_rate(day, "90")
    save_broker_deposits(
        world.conn,
        [
            {
                "date": day, "owner_label": "A", "broker": broker, "bank": None,
                "amount_inr": "90000", "gst_inr": None, "tcs_inr": None, "bank_fee_inr": None,
                "usd": usd, "rate": "90", "kind": None, "source_file": "a.xlsx",
            }
            for day, usd in (("2024-01-10", "1000"), ("2026-12-01", "500"))
        ],
    )
    world.event(account, share, "BUY", "2026-12-05", "2", "300", "1.50")
    client = world.client()
    wallet, = client.get("/api/us-wallet").json()["wallets"]
    asked = {"pan_id": wallet["pan_id"], "instrument_id": wallet["instrument_id"]}
    month = client.get("/api/us-wallet/statement", params={**asked, "period": "1M"}).json()
    parts = {k: Decimal(v) for k, v in month["parts"].items()}
    assert (month["opening"], month["total_count"]) == ("1000.00", 2)
    assert (parts["deposited"], parts["bought"], parts["fees"]) == (500, 300, Decimal("1.50"))
    assert Decimal(month["opening"]) + 500 - 300 - Decimal("1.50") == Decimal(wallet["balance"])
    everything = client.get("/api/us-wallet/statement", params=asked).json()
    assert everything["opening"] is None
    assert everything["parts"]["deposited"] == wallet["deposited"] == "1500.00"
