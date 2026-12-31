"""What a person has fully sold, redeemed or let mature. All people, amounts and dates are made up."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from chavanni.core.db.connect import write_tx
from tests.support.corporate_action_world import PAN_A, PAN_B, World


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "chavanni.core.clock.now_utc", lambda: datetime.fromisoformat("2026-12-10T06:00:00+00:00")
    )
    w = World(tmp_path)
    yield w
    w.conn.close()


def _closed(world: World, **params: str) -> dict:
    return world.client().get("/api/closed-investments", params=params).json()


def test_a_sold_share_counts_its_dividend_and_charges(world: World) -> None:
    share = world.instrument()
    world.event(world.acc_a, share, "BUY", "2024-01-01", "10", "1000", fees="5")
    world.event(world.acc_a, share, "DIVIDEND", "2024-06-01", "0", "50")
    world.event(world.acc_a, share, "SELL", "2025-01-01", "10", "900", fees="5")
    (row,) = _closed(world)["rows"]
    assert (row["put_in"], row["came_back"], row["profit"]) == ("1005.00", "945.00", "-60.00")
    assert (row["group"], row["opened_on"], row["closed_on"]) == ("india_stocks", "2024-01-01", "2025-01-01")
    assert row["profit_pct"] == "-6.0"


def test_a_matured_deposit_counts_its_interest(world: World) -> None:
    deposit = world.instrument("fixed_deposit", "Sample Bank FD", "")
    world.event(world.acc_a, deposit, "CONTRIBUTION", "2024-01-01", "1", "10000")
    world.event(world.acc_a, deposit, "INTEREST", "2025-01-01", "1", "700")
    world.event(world.acc_a, deposit, "WITHDRAWAL", "2025-01-01", "1", "10700")
    answer = _closed(world, bucket="fixed")
    (row,) = answer["rows"]
    assert (row["put_in"], row["came_back"], row["profit"]) == ("10000.00", "10700.00", "700.00")
    assert [(g["id"], g["profit"], g["count"]) for g in answer["groups"]] == [("fixed_deposits", "700.00", 1)]


def test_only_what_a_person_no_longer_holds_is_closed(world: World) -> None:
    share = world.instrument()
    world.buy(world.acc_a, share, "2024-01-01", "10", "1000")
    world.sell(world.acc_a, share, "2025-01-01", "4", "600")
    world.buy(world.acc_b, share, "2024-01-01", "10", "1000")
    world.sell(world.acc_b, share, "2025-02-01", "10", "1500")
    answer = _closed(world)
    assert [(r["label"], r["profit"]) for r in answer["rows"]] == [("B", "500.00")]
    assert _closed(world, pan_id=world.pan_id(PAN_A))["rows"] == []
    assert len(_closed(world, pan_id=world.pan_id(PAN_B))["rows"]) == 1
    assert _closed(world, bucket="mutual_funds")["total"]["count"] == 0


def test_an_unknown_amount_is_said_and_left_out_of_the_totals(world: World) -> None:
    known, unknown, moved = (
        world.instrument(name=f"Sample {n} Ltd", isin=f"INE000{n}01011") for n in "ABC"
    )
    world.buy(world.acc_a, known, "2024-01-01", "1", "100")
    world.sell(world.acc_a, known, "2025-01-01", "1", "130")
    world.event(world.acc_a, unknown, "OPENING_LOT", "2024-01-01", "1", "0", detail={"cost_known": False})
    world.sell(world.acc_a, unknown, "2025-01-01", "1", "500")
    world.buy(world.acc_a, moved, "2024-01-01", "1", "100")
    world.event(world.acc_a, moved, "TRANSFER_OUT", "2025-01-01", "1", "0")
    answer = _closed(world)
    assert (answer["total"]["profit"], answer["total"]["count"], answer["total"]["unknown_count"]) == ("30.00", 3, 2)
    rows = {r["name"]: r for r in answer["rows"]}
    assert rows["Sample B Ltd"]["profit"] is None
    assert "cost isn't known" in rows["Sample B Ltd"]["reason"]
    assert "moved to another account" in rows["Sample C Ltd"]["reason"]


def test_the_profit_is_the_realized_profit(world: World) -> None:
    """Both screens read one calculation, for every kind of investment."""
    a = world.acc_a
    share, plot = world.instrument(), world.instrument("custom", "Sample Plot", "INE000A01029")
    deposit = world.instrument("fixed_deposit", "Sample Bank FD", "")
    world.event(a, share, "BUY", "2024-01-01", "10", "1000", fees="5")
    world.event(a, share, "DIVIDEND", "2024-06-01", "0", "50")
    world.sell(a, share, "2025-01-01", "10", "900")
    world.buy(a, plot, "2024-01-01", "1", "2000")
    world.event(a, plot, "INTEREST", "2024-06-01", "0", "900")
    world.sell(a, plot, "2025-01-01", "1", "1100")
    world.event(a, deposit, "CONTRIBUTION", "2024-01-01", "1", "10000")
    world.event(a, deposit, "INTEREST", "2025-01-01", "1", "700")
    world.event(a, deposit, "WITHDRAWAL", "2025-01-01", "1", "10700")
    realized = world.client().get("/api/realized-profit").json()
    closed = _closed(world)
    assert {c["key"]: c["row"]["lifetime"]["inr"]["gain"] for c in realized["classes"]} == {
        g["id"]: g["profit"] for g in closed["groups"]
    }
    assert realized["total"]["row"]["lifetime"]["inr"]["gain"] == closed["total"]["profit"] == "645.00"


def test_a_reversed_sale_is_still_held(world: World) -> None:
    share = world.instrument()
    world.buy(world.acc_a, share, "2024-01-01", "10", "1000")
    sale = world.sell(world.acc_a, share, "2025-01-01", "10", "1500")
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, "
            "price, amount, fees, source_kind, dedup_key, detail, created_at, currency, related_event_id) "
            "VALUES ('REVERSAL', ?, ?, '2025-01-01', '10', '0', '1500', '0', 'manual', 'undo', '{}', "
            "'2026-01-01', 'INR', ?)",
            (world.acc_a, share, sale),
        )
    assert _closed(world)["rows"] == []


def test_it_needs_a_session(world: World) -> None:
    client = world.client()
    client.cookies.clear()
    assert client.get("/api/closed-investments").status_code == 401
