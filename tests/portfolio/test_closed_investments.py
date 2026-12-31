"""What a person has fully sold, redeemed or let mature. All people, amounts and dates are made up."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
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


def _time(of: dict) -> tuple[int | None, str | None, bool]:
    return of["held_days"], of["xirr_pct"], of["no_growth"]


def test_a_type_has_one_rate_over_all_its_payments_together(world: World) -> None:
    """Money that went in by two routes and all came back by one of them: neither route's rate is what
    the money made, which is nothing in 19 months."""
    bank, cheque = (
        world.instrument("custom", f"Sample Plot ({n})", f"INE000A010{i}9") for i, n in ((2, "bank"), (3, "cheque"))
    )
    world.buy(world.acc_a, bank, "2024-08-29", "1", "5000")
    world.buy(world.acc_a, cheque, "2024-08-29", "1", "2000")
    world.sell(world.acc_a, bank, "2026-03-19", "1", "5600")
    world.sell(world.acc_a, cheque, "2026-03-19", "1", "1400")
    answer = _closed(world)
    rates = {r["name"]: (Decimal(r["xirr_pct"]), r["no_growth"]) for r in answer["rows"]}
    assert rates["Sample Plot (bank)"][0] > 7 and not rates["Sample Plot (bank)"][1]
    assert rates["Sample Plot (cheque)"][0] < -15 and rates["Sample Plot (cheque)"][1]
    (group,) = answer["groups"]
    for of in (group, answer["total"]):
        assert (of["profit"], of["profit_pct"], of["xirr_annualised"]) == ("0.00", "0.0", True)
        assert _time(of) == (567, "0.0", True)
    # Of only those that lost, or only those that didn't, it is of just their payments.
    assert [(g["count"], g["profit"]) for g in answer["profit_groups"]] == [(1, "600.00")]
    assert [(g["count"], g["profit"]) for g in answer["loss_groups"]] == [(1, "-600.00")]


def test_the_time_is_the_days_something_was_held(world: World) -> None:
    share, other, brief = (
        world.instrument(name=f"Sample {n} Ltd", isin=f"INE000{n}01011") for n in "ABC"
    )
    # A year, nothing for a year, then 31 days.
    for bought, sold in (("2022-01-01", "2023-01-01"), ("2024-01-01", "2024-02-01")):
        world.buy(world.acc_a, share, bought, "10", "1000")
        world.sell(world.acc_a, share, sold, "10", "1200")
    world.buy(world.acc_a, other, "2022-07-01", "1", "1000")
    world.sell(world.acc_a, other, "2023-07-01", "1", "1009")
    world.buy(world.acc_a, brief, "2024-01-01", "1", "1000")
    world.sell(world.acc_a, brief, "2024-03-01", "1", "1000")
    answer = _closed(world)
    rows = {r["name"]: r for r in answer["rows"]}
    assert rows["Sample A Ltd"]["held_days"] == 365 + 31
    assert _time(rows["Sample B Ltd"]) == (365, "0.9", True)
    # Under a year, no growth isn't a phase, and the rate isn't a yearly one.
    assert _time(rows["Sample C Ltd"]) == (60, "0.0", False)
    assert rows["Sample C Ltd"]["xirr_annualised"] is False
    # January 2022 to July 2023, and January to March 2024: each day once.
    assert answer["total"]["held_days"] == 546 + 60


def test_a_type_with_something_unknown_has_no_rate_and_names_it(world: World) -> None:
    known, unknown = (world.instrument(name=f"Sample {n} Ltd", isin=f"INE000{n}01011") for n in "AB")
    world.buy(world.acc_a, known, "2024-01-01", "1", "100")
    world.sell(world.acc_a, known, "2025-01-01", "1", "130")
    world.event(world.acc_a, unknown, "OPENING_LOT", "2024-01-01", "1", "100", detail={"acquired_known": False})
    world.sell(world.acc_a, unknown, "2025-01-01", "1", "500")
    answer = _closed(world)
    rows = {r["name"]: r for r in answer["rows"]}
    assert _time(rows["Sample A Ltd"]) == (366, "29.9", False)
    # Its profit is known, only not when it was bought.
    assert (rows["Sample B Ltd"]["profit"], rows["Sample B Ltd"]["reason"]) == ("400.00", None)
    assert "purchase date" in rows["Sample B Ltd"]["undated_reason"]
    assert _time(answer["total"]) == (None, None, False)
    assert (answer["total"]["profit"], answer["total"]["undated"]) == ("430.00", ["Sample B Ltd"])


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
