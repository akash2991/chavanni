"""Realized profit and loss by asset class, person, holding and year, before tax."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.date_range import DateRange
from chavanni.core.analytics.realized import realized_profit
from chavanni.core.clock import current_fy_label
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import compute_holdings, load_ledger, replay_lots
from chavanni.core.tax.gains import realized_gains
from tests.support.corporate_action_world import PAN_A, PAN_B
from tests.support.corporate_action_world import World as ShareWorld

D = Decimal
AS_OF = date(2026, 12, 10)


class World(ShareWorld):
    def report(self, **scope):
        book = load_ledger(self.conn, as_of=AS_OF)
        native = load_ledger(self.conn, as_of=AS_OF, basis="native")
        return realized_profit(
            book, replay_lots(book), native_ledger=native, native_replay=replay_lots(native), **scope
        )

    def lifetime(self, **scope):
        return self.report(**scope).total.row.lifetime.inr


@pytest.fixture
def world(tmp_path: Path):
    w = World(tmp_path)
    yield w
    w.conn.close()


def test_realized_and_unrealized_add_up_to_the_money(world: World) -> None:
    """Realized + unrealized = value + proceeds - purchases, also across a split."""
    fund = world.instrument("mutual_fund", "Sample Flexi Cap Fund", "INF000A01012")
    share = world.instrument()
    us = world.us_holding()
    for day in ("2023-05-02", "2024-01-10", "2024-06-03", "2025-02-03"):
        world.dollar_rate(day, {"2023": "80", "2024": "84"}.get(day[:4], "88"))
    a = world.acc_a
    world.event(a, fund, "BUY", "2023-04-10", "100", "1000", "0.05")
    world.event(a, fund, "BUY", "2024-04-10", "33.333", "500.01", "0.03")
    world.event(a, fund, "REDEMPTION", "2024-05-10", "110.5", "1700.33", "1.70")
    world.event(a, share, "BUY", "2023-04-10", "10", "1000", "7.77")
    world.event(a, share, "BUY", "2023-08-10", "7", "910", "3.33")
    world.action(share, "SPLIT", "2024-02-01", "5", "1")
    world.event(a, share, "SELL", "2024-03-15", "61", "1830", "5.01")
    world.event(a, share, "SELL", "2025-04-15", "3", "120", "1.13")
    world.event(world.acc_a, us, "BUY", "2023-05-02", "3", "300", "1")
    world.event(world.acc_a, us, "BUY", "2024-01-10", "2", "250", "1")
    world.event(world.acc_a, us, "SELL", "2024-06-03", "4", "520", "2")
    for inst, price, source in (
        (fund, "17", "amfi_nav"), (share, "45", "nse_bhavcopy"), (us, "140", "yahoo_us"),
    ):
        world.price(inst, price, source=source)
    world.dollar_rate("2026-12-09", "90")

    report = world.report()
    ledger = load_ledger(world.conn, as_of=AS_OF)
    open_now = {h.instrument_id: h for h in compute_holdings(ledger)}
    for held in report.holdings:
        inst = held.instrument.id
        rows = [ev for ev in ledger.events if ev.instrument_id == inst]
        paid = sum(ev.amount + ev.fees for ev in rows if ev.event_type == "BUY")
        got = sum(ev.amount - ev.fees for ev in rows if ev.event_type != "BUY")
        now = open_now[inst]
        assert held.row.lifetime.inr.gain + now.paid_unrealized_gain == now.market_value + got - paid
    assert len(report.holdings) == 3
    # Every sum is the sum of what is listed under it.
    total = report.total.row
    assert total.lifetime.inr.gain == sum(c.row.lifetime.inr.gain for c in report.classes)
    assert total.lifetime.inr.gain == sum(p.inr.gain for p in total.by_fy.values())
    assert total.lifetime.inr.gain == sum(
        s.inr.sale_value - s.inr.cost for h in report.holdings for s in h.sales
    )
    assert report.fys == ["2025-26", "2024-25", "2023-24"]


def test_us_sales_in_dollars_and_rupees_though_the_tax_engine_leaves_them_out(world: World) -> None:
    us = world.us_holding()
    share = world.instrument()
    world.dollar_rate("2025-01-10", "80")
    world.dollar_rate("2025-06-10", "85")
    world.event(world.acc_a, us, "BUY", "2025-01-10", "2", "200", "1")
    world.event(world.acc_a, us, "SELL", "2025-06-10", "1", "130", "0.50")
    world.buy(world.acc_a, share, "2025-01-10", "1", "100")
    world.sell(world.acc_a, share, "2025-06-10", "1", "90")

    report = world.report()
    us_row, indian = (c.row for c in report.classes)
    assert [c.key for c in report.classes] == ["us_stocks", "india_stocks"]
    dollars = us_row.lifetime.native
    assert (us_row.native_currency, dollars.sale_value, dollars.cost, dollars.gain) == (
        "USD", D("129.50"), D("100.50"), D("29.00"),
    )
    # 129.50 at 85, less 100.50 at 80.
    assert us_row.lifetime.inr.gain == D("11007.50") - D("8040.00")
    assert (indian.native_currency, indian.lifetime.native) == (None, None)
    # A total over two currencies is in rupees only.
    assert (report.total.row.native_currency, report.total.row.lifetime.native) == (None, None)
    taxed = realized_gains(load_ledger(world.conn, as_of=AS_OF), "2025-26", PAN_A)
    assert [r.instrument_id for r in taxed.rows] == [share]


def test_a_missing_rate_leaves_only_the_rupee_figures_unknown(world: World) -> None:
    us = world.us_holding()
    world.event(world.acc_a, us, "BUY", "1999-01-04", "2", "200")
    world.event(world.acc_a, us, "SELL", "1999-06-10", "2", "260")
    row = world.report().total.row.lifetime
    assert (row.inr.sale_count, row.inr.unknown_count) == (0, 1)
    assert (row.native.gain, row.native.unknown_count) == (D("60.00"), 0)
    got = world.client().get("/api/realized-profit").json()
    assert got["total"]["row"]["lifetime"]["inr"]["gain"] is None
    assert "exchange rate" in got["holdings"][0]["sales"][0]["unknown_reason"]


def test_tax_rules_do_not_change_the_profit(world: World) -> None:
    """Bonus stripping moves a loss for tax, and the 31-Jan-2018 value replaces a cost for tax."""
    share = world.instrument()
    world.buy(world.acc_a, share, "2024-05-02", "100", "10000")
    world.action(share, "BONUS", "2024-06-03", "1", "1", allotment="2024-06-04")
    world.sell(world.acc_a, share, "2024-08-01", "100", "5500")
    world.sell(world.acc_a, share, "2025-09-01", "100", "6000")
    matches = world.replay().closed_matches
    assert any(m.bonus_stripping_adjustment for m in matches)
    report = world.report()
    assert [(p.inr.cost, p.inr.gain) for p in report.total.row.by_fy.values()] == [
        (D("0.00"), D("6000.00")), (D("10000.00"), D("-4500.00")),
    ]

    old = world.instrument(name="Beta Ltd", isin="INE000A01029")
    world.buy(world.acc_b, old, "2016-05-02", "10", "1000")
    world.sell(world.acc_b, old, "2024-05-02", "10", "3000")
    assert world.lifetime(pan=PAN_B).gain == D("2000.00")


def test_same_day_trades_count(world: World) -> None:
    share = world.instrument()
    world.buy(world.acc_a, share, "2024-01-02", "10", "1000")
    world.event(world.acc_a, share, "BUY", "2024-05-02", "5", "600", "1")
    world.event(world.acc_a, share, "SELL", "2024-05-02", "8", "1040", "2", {"stt": "1.04"})
    report = world.report()
    (held,) = report.holdings
    # 5 bought that day at 601 and 3 older ones at 300.
    assert [(s.units, s.inr.cost, s.inr.sale_value) for s in held.sales] == [
        (D(8), D("901.00"), D("1038.00"))
    ]
    assert report.stt == D("1.04")


def test_switch_is_a_sale_but_moves_are_not(world: World) -> None:
    old = world.instrument("mutual_fund", "Sample Flexi Cap Fund", "INF000A01012")
    new = world.instrument("mutual_fund", "Sample Index Fund", "INF000A01020")
    a = world.acc_a
    world.buy(a, old, "2023-05-02", "100", "1000")
    world.event(a, old, "SWITCH_OUT", "2024-05-02", "40", "600")
    world.event(a, new, "SWITCH_IN", "2024-05-02", "60", "600")
    world.event(a, old, "DIVIDEND", "2024-06-02", "60", "77")
    world.event(a, old, "SWITCH_OUT_MERGER", "2024-07-02", "30", "500")
    world.event(a, new, "SWITCH_IN_MERGER", "2024-07-02", "30", "500")
    # A gift inside the family. The sale by the one who got it counts, with the cost entered for it.
    share = world.instrument()
    world.buy(a, share, "2023-05-02", "10", "1000")
    world.event(a, share, "TRANSFER_OUT", "2024-05-02", "10", "0")
    entered = {"acquired_on": "2023-05-02", "cost_known": True, "acquired_known": True}
    world.event(world.acc_b, share, "TRANSFER_IN", "2024-05-02", "10", "1000", detail=entered)
    world.sell(world.acc_b, share, "2025-05-02", "10", "1500")
    report = world.report()
    assert [
        (h.owner_pan, s.event_type, s.inr.sale_value - s.inr.cost)
        for h in report.holdings
        for s in h.sales
        if s.inr.income is None
    ] == [(PAN_B, "SELL", D("500.00")), (PAN_A, "SWITCH_OUT", D("200.00"))]


def test_dividends_and_interest_count_once_they_are_paid_out(world: World) -> None:
    """A property that paid interest and gave back less than it took made nothing, not a loss."""
    plot = world.instrument("custom", "Sample Plot", "")
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE instruments SET metadata = ? WHERE id = ?", ('{"asset_type": "property"}', plot)
        )
    world.buy(world.acc_a, plot, "2024-01-02", "1", "2000")
    world.event(world.acc_a, plot, "INTEREST", "2025-01-02", "0", "900")
    world.sell(world.acc_a, plot, "2026-01-02", "1", "1100")
    assert (world.lifetime().gain, world.lifetime().income) == (D("0.00"), D("900.00"))
    # Nor in any one year, though it was paid in another year than the sale.
    report = world.report()
    assert report.fys == ["2025-26"]
    last_year = world.report(days=DateRange("1Y", date(2025, 6, 1), AS_OF))
    assert last_year.total.row.lifetime.inr.gain == D("0.00")
    assert [s.sold_on for h in report.holdings for s in h.sales] == [date(2026, 1, 2), date(2025, 1, 2)]

    fund = world.instrument("mutual_fund", "Sample Flexi Cap Fund", "INF000A01012")
    world.buy(world.acc_b, fund, "2024-01-02", "10", "1000")
    world.event(world.acc_b, fund, "DIVIDEND", "2024-06-02", "0", "50", "5")
    world.event(world.acc_b, fund, "DIVIDEND_REINVEST", "2024-07-02", "1", "100")
    world.sell(world.acc_b, fund, "2025-01-02", "11", "1300")
    # 1300 + 45 came back in money, for 1000.
    assert world.lifetime(pan=PAN_B).gain == D("345.00")
    assert [s.event_type for h in world.report(pan=PAN_B).holdings for s in h.sales] == [
        "SELL", "DIVIDEND_REINVEST", "DIVIDEND",
    ]


def test_a_deposit_makes_its_interest_as_it_is_withdrawn(world: World) -> None:
    deposit = world.instrument("fixed_deposit", "Sample Bank FD", "")
    world.event(world.acc_a, deposit, "CONTRIBUTION", "2024-01-01", "1", "10000")
    world.event(world.acc_a, deposit, "INTEREST", "2025-01-01", "1", "1000")
    assert world.report().total is None
    world.event(world.acc_a, deposit, "WITHDRAWAL", "2025-01-01", "1", "5500")
    assert (world.lifetime().gain, world.lifetime().cost) == (D("500.00"), D("5000.00"))
    world.event(world.acc_a, deposit, "WITHDRAWAL", "2025-02-01", "1", "5500")
    assert world.lifetime().gain == D("1000.00")
    # More than was in it: what it cost isn't known, so it isn't guessed.
    world.event(world.acc_a, deposit, "WITHDRAWAL", "2025-03-01", "1", "10")
    totals = world.lifetime()
    assert (totals.gain, totals.unknown_count) == (D("1000.00"), 1)


def test_a_sale_without_charges_on_record_is_named_as_in_the_fees(world: World) -> None:
    a = world.acc_a
    free, full, half, fund = (
        world.instrument(name="Sample A", isin="INE000A01011"),
        world.instrument(name="Sample B", isin="INE000B01019"),
        world.instrument(name="Sample C", isin="INE000C01017"),
        world.instrument("mutual_fund", "Sample Fund", "INF000A01011"),
    )
    for inst, bought, sold in ((free, "0", "0"), (full, "2", "3"), (half, "0", "3"), (fund, "0", "0")):
        world.event(a, inst, "BUY", "2024-01-02", "1", "100", fees=bought)
        world.event(a, inst, "SELL", "2025-01-02", "1", "150", fees=sold)
    client = world.client()
    got = client.get("/api/realized-profit").json()
    # A fund has no charges of a broker; a share whose purchase has none isn't after all of them.
    assert {c["key"]: c["row"]["lifetime"]["inr"]["before_charges_count"] for c in got["classes"]} == {
        "mutual_funds": 0, "india_stocks": 2,
    }
    fees = client.get("/api/trading-fees", params={"bucket": "india_stocks"}).json()
    assert fees["total"]["total"]["fees_unknown"] == 3
    closed = client.get("/api/closed-investments").json()
    assert {r["name"] for r in closed["rows"] if r["before_charges"]} == {"Sample A", "Sample C"}
    assert closed["total"]["before_charges_count"] == 2


def test_unknown_costs_are_counted_with_a_reason_and_never_zero(world: World) -> None:
    share = world.instrument()
    short = world.instrument(name="Beta Ltd", isin="INE000A01029")
    a = world.acc_a
    world.event(a, share, "OPENING_LOT", "2024-01-02", "10", "0")
    world.sell(a, share, "2024-05-02", "4", "400")
    world.buy(a, short, "2024-01-02", "6", "600")
    world.sell(a, short, "2024-05-03", "10", "1500")
    report = world.report()
    totals = report.total.row.lifetime.inr
    # Of the second sale, 6 units have a cost: 900 less 600.
    assert (totals.gain, totals.sale_count, totals.unknown_count) == (D("300.00"), 1, 2)

    got = world.client().get("/api/realized-profit").json()
    beta, alpha = got["holdings"]
    assert alpha["row"]["lifetime"]["inr"] == {
        "gain": None, "sale_value": None, "cost": None, "income": None,
        "sale_count": 0, "income_count": 0, "unknown_count": 1, "before_charges_count": 0,
    }
    (sale,) = alpha["sales"]
    assert (sale["unknown_units"], sale["inr"]["gain"]) == ("4", None)
    assert sale["unknown_reason"]
    (part,) = beta["sales"]
    assert (part["units"], part["unknown_units"], part["inr"]["gain"]) == ("10", "4", "300.00")
    assert part["unknown_reason"]


def test_sale_with_unknown_purchase_date_still_counts(world: World) -> None:
    share = world.instrument()
    world.event(world.acc_a, share, "OPENING_LOT", "2024-01-02", "10", "500", detail={"acquired_known": False})
    world.sell(world.acc_a, share, "2024-05-02", "10", "800")
    assert not world.replay().closed_matches[0].acquired_known
    assert world.lifetime().gain == D("300.00")


def test_route_by_person_asset_type_and_year(world: World) -> None:
    fund = world.instrument("mutual_fund", "Sample Flexi Cap Fund", "INF000A01012")
    share = world.instrument()
    for acc, bought in ((world.acc_a, "100"), (world.acc_b, "150")):
        world.buy(acc, fund, "2024-01-02", "10", bought)
        world.event(acc, fund, "REDEMPTION", "2024-03-31", "5", "90")
        world.event(acc, fund, "REDEMPTION", "2024-04-01", "5", "100")
    world.buy(world.acc_a, share, "2024-01-02", "1", "10")
    world.sell(world.acc_a, share, "2024-05-02", "1", "11")
    client = world.client()
    reply = client.get("/api/realized-profit")
    got = reply.json()
    assert PAN_A not in reply.text and PAN_B not in reply.text
    assert got["fys"] == ["2024-25", "2023-24"]
    shares, funds = got["classes"]
    assert (funds["label"], shares["label"]) == ("Mutual funds", "Indian stocks & ETFs")
    assert {fy: p["inr"]["gain"] for fy, p in funds["row"]["by_fy"].items()} == {
        "2024-25": "75.00", "2023-24": "55.00",
    }
    assert "2023-24" not in shares["row"]["by_fy"]
    assert [(m["label"], m["row"]["lifetime"]["inr"]["gain"]) for m in got["total"]["members"]] == [
        ("A", "91.00"), ("B", "40.00"),
    ]
    assert got["stt_inr"] is None

    only_b = client.get("/api/realized-profit", params={"pan_id": world.pan_id(PAN_B)}).json()
    assert only_b["total"]["row"]["lifetime"]["inr"]["gain"] == "40.00"
    stocks = client.get("/api/realized-profit", params={"bucket": "stocks"}).json()
    assert [c["key"] for c in stocks["classes"]] == ["india_stocks"]
    us = client.get("/api/realized-profit", params={"bucket": "us_stocks"}).json()
    assert us["total"] is None and us["current_fy"] == current_fy_label()
    nothing = client.get("/api/realized-profit", params={"bucket": "nps"}).json()
    assert (nothing["total"], nothing["classes"], nothing["holdings"]) == (None, [], [])

    assert client.get("/api/realized-profit", params={"pan_id": "nobody"}).status_code == 404
    client.cookies.clear()
    assert client.get("/api/realized-profit").status_code == 401


def test_rows_follow_an_edit(world: World) -> None:
    share = world.instrument()
    world.buy(world.acc_a, share, "2024-01-02", "10", "100")
    client = world.client()
    assert client.get("/api/realized-profit").json()["total"] is None
    world.event(world.acc_a, share, "SELL", "2024-05-02", "10", "130")
    assert client.get("/api/realized-profit").json()["total"]["row"]["lifetime"]["inr"]["gain"] == "30.00"


def test_principal_a_bond_repaid_counts_less_the_cost_it_took_out(world: World) -> None:
    bond = world.instrument("custom", "Sample Bond", "INE000A07018")
    world.event(world.acc_a, bond, "BUY", "2025-01-10", "10", "9500")
    faces = {"face_value_before": "1000", "face_value_after": "800"}
    world.event(world.acc_a, bond, "PRINCIPAL_REPAYMENT", "2025-06-10", "1", "2000", detail=faces)

    repaid = world.lifetime()
    assert (repaid.sale_value, repaid.cost, repaid.gain) == (D("2000"), D("1900"), D("100"))
    world.event(world.acc_a, bond, "SELL", "2025-09-10", "10", "8100")
    # Everything that came back, less everything paid.
    assert world.lifetime().gain == D("2000") + D("8100") - D("9500")


def test_a_repayment_that_does_not_match_the_units_is_left_out(world: World) -> None:
    bond = world.instrument("custom", "Sample Bond", "INE000A07018")
    world.event(world.acc_a, bond, "BUY", "2025-01-10", "10", "9500")
    faces = {"face_value_before": "1000", "face_value_after": "800"}
    world.event(world.acc_a, bond, "PRINCIPAL_REPAYMENT", "2025-06-10", "1", "500", detail=faces)

    total = world.lifetime()
    assert (total.sale_value, total.cost, total.unknown_count) == (D("0"), D("0"), 1)
