"""Monthly Cashflows with saved deposits to a US broker: deposits count, trades there don't."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from chavanni.core.analytics.overview import compute_overview
from chavanni.core.broker_deposits import BROKER_DEPOSITS_KEY, save_broker_deposits
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from tests.support.corporate_action_world import PAN_A, PAN_B, World

TODAY = date(2026, 12, 20)


def deposit(day: str, amount: str, owner: str = "A") -> dict[str, object]:
    return {
        "date": day, "owner_label": owner, "broker": "Sample Broker", "bank": None,
        "amount_inr": amount, "gst_inr": None, "tcs_inr": None, "bank_fee_inr": None,
        "usd": "100", "rate": "90", "kind": None, "source_file": "a.xlsx",
    }


class UsWorld(World):
    def overview(self, pan: str | None = None, bucket: str = "all"):
        ledger = load_ledger(self.conn, as_of=TODAY)
        return compute_overview(
            ledger, self.conn, self.cfg, pan=pan, bucket=bucket, period="ALL", today=TODAY
        )

    def flows(self, pan: str | None = None, bucket: str = "all"):
        ov = self.overview(pan, bucket)
        moved = {
            m.month_key: (m.inflow, m.outflow)
            for m in ov.monthly_cashflows
            if (m.inflow, m.outflow) != ("0.00", "0.00")
        }
        return moved, ov.us_cashflow_basis


@pytest.fixture
def world(tmp_path: Path):
    """A buys, sells and gets a dividend in dollars, and both buy an Indian share."""
    w = UsWorld(tmp_path)
    for day in ("2026-06-01", "2026-06-02", "2026-06-03"):
        w.dollar_rate(day, "90")
    us = w.us_holding("Sample US Co", "equity")
    indian = w.instrument()
    for acc in (w.acc_a, w.acc_b):
        w.event(acc, us, "BUY", "2026-06-01", "2", "200")
        w.event(acc, us, "SELL", "2026-06-02", "1", "150")
        w.event(acc, us, "DIVIDEND", "2026-06-03", "1", "10")
        w.buy(acc, indian, "2026-07-01", "1", "1000")
    yield w
    w.conn.close()


def test_without_deposits_nothing_changes(world: UsWorld) -> None:
    flows, basis = world.flows()
    assert flows == {"2026-06": ("36000.00", "28800.00"), "2026-07": ("2000.00", "0.00")}
    assert basis is None


def test_deposits_replace_only_their_owners_trades(world: UsWorld) -> None:
    for inst, source in ((1, "yahoo_us"), (2, "nse_bhavcopy")):
        world.price(inst, "130", "2026-12-18", source)
    world.dollar_rate("2026-12-18", "90")
    before = world.overview()
    save_broker_deposits(
        world.conn,
        [deposit("2026-05-04", "18100.50"), deposit("2026-05-20", "900"), deposit("2024-01-01", "5")],
    )
    alone = ({"2026-05": ("19000.50", "0.00"), "2026-07": ("1000.00", "0.00")}, "deposits")
    assert world.flows(PAN_A) == alone
    others = ({"2026-06": ("18000.00", "14400.00"), "2026-07": ("1000.00", "0.00")}, None)
    assert world.flows(PAN_B) == others
    assert world.flows() == (
        {
            "2026-05": ("19000.50", "0.00"),
            "2026-06": ("18000.00", "14400.00"),
            "2026-07": ("2000.00", "0.00"),
        },
        "deposits",
    )
    # Only the chart changes: these rates are at the same 90 either way.
    after = world.overview()
    assert (after.xirr_pct, after.twr_pct) == (before.xirr_pct, before.twr_pct)
    assert after.xirr_pct is not None and after.returns_left_out == []


def test_us_stocks_show_the_deposits(world: UsWorld) -> None:
    trades = ({"2026-06": ("18000.00", "14400.00")}, None)
    assert world.flows(PAN_A, "us_stocks") == trades
    save_broker_deposits(world.conn, [deposit("2026-05-04", "18100.50")])
    assert world.flows(PAN_A, "us_stocks") == ({"2026-05": ("18100.50", "0.00")}, "deposits")
    assert world.flows(PAN_B, "us_stocks") == trades
    assert world.flows(PAN_A, "india_stocks") == ({"2026-07": ("1000.00", "0.00")}, None)


def test_one_asset_type_leaves_both_out_and_says_so(world: UsWorld) -> None:
    save_broker_deposits(world.conn, [deposit("2026-05-04", "18100.50")])
    assert world.flows(PAN_A, "stocks") == ({"2026-07": ("1000.00", "0.00")}, "left_out")
    assert world.flows(PAN_A, "mutual_funds") == ({}, None)
    assert world.flows(PAN_B, "stocks")[1] is None


def test_years_follow_the_months_and_say_when_us_trades_are_missing(world: UsWorld) -> None:
    save_broker_deposits(world.conn, [deposit("2026-05-04", "18100.50"), deposit("2024-01-01", "5")])

    def years(bucket: str) -> list[tuple[str, str, str | None]]:
        return [(y.fy, y.inflow, y.note) for y in world.overview(PAN_A, bucket).annual_cashflows]

    assert years("all") == [
        ("2023-24", "5.00", None), ("2024-25", "0.00", None), ("2025-26", "0.00", None), ("2026-27", "19100.50", None),
    ]
    assert years("stocks") == [("2026-27", "1000.00", "US trades in this financial year are left out.")]


def test_dollar_cash_isnt_counted_beside_the_deposits(world: UsWorld) -> None:
    cash = world.us_holding("Broker USD cash", "custom")
    bond = world.us_holding("Sample US note", "custom")
    known = {"cost_known": True, "acquired_known": True}
    for kind in ("BUY", "TRANSFER_IN"):
        world.event(world.acc_a, cash, kind, "2026-08-03", "50", "50", detail=known)
    world.event(world.acc_a, bond, "TRANSFER_IN", "2026-09-01", "1", "10", detail=known)
    assert "2026-08" in world.flows(PAN_A)[0]
    save_broker_deposits(world.conn, [deposit("2026-05-04", "18100.50")])
    flows, _basis = world.flows(PAN_A)
    assert "2026-08" not in flows and flows["2026-05"] == ("18100.50", "0.00")
    # Something other than the broker's money came in, so this one stays.
    assert "2026-09" in flows


def test_damaged_list_is_reported_not_ignored(world: UsWorld) -> None:
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, '{', '2026-12-01')",
            (BROKER_DEPOSITS_KEY,),
        )
    assert world.flows() == ({"2026-07": ("2000.00", "0.00")}, "unknown")
    assert world.overview().us_cashflow_errors
    assert world.flows(bucket="stocks")[1] == "unknown"
    assert world.flows(bucket="us_stocks")[1] == "unknown"
    funds = world.overview(bucket="mutual_funds")
    assert (funds.us_cashflow_basis, funds.us_cashflow_errors) == (None, [])
    got = world.client().get("/api/overview").json()
    assert got["us_cashflow_basis"] == "unknown" and got["us_cashflow_errors"]
