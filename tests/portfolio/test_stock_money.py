"""Money sent to a US broker, dividends and trading fees. All people, amounts and dates are made up."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.date_range import date_range
from chavanni.core.analytics.stock_dividends import months_counted, stock_dividends
from chavanni.core.analytics.trading_fees import trading_fees
from chavanni.core.analytics.us_transfers import UsTransfers, us_transfers
from chavanni.core.bank.broker_funds import parse_broker_funds, save_broker_funds
from chavanni.core.bank.statement import parse_grid
from chavanni.core.bank.store import save_statement
from chavanni.core.broker_deposits import (
    BROKER_DEPOSITS_KEY,
    load_broker_deposits,
    save_broker_deposits,
)
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.rsu import STOCK_PLAN_KEY
from tests.bank.world import grid
from tests.support.bank_files import funds_cells, hdfc_cells
from tests.support.corporate_action_world import PAN_A, PAN_B, World

TODAY = date(2026, 12, 20)
ALL = date_range("ALL", TODAY)
BROKER = "Sample US Broker"


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "chavanni.core.clock.now_utc", lambda: datetime.fromisoformat("2026-12-20T06:00:00+00:00")
    )
    w = World(tmp_path)
    yield w
    w.conn.close()


def sent(day: str, inr: str, usd: str | None, owner: str = "A", **more: object) -> dict[str, object]:
    return {
        "date": day, "owner_label": owner, "broker": BROKER, "bank": "Federal Bank",
        "amount_inr": inr, "gst_inr": None, "tcs_inr": None, "bank_fee_inr": None, "usd": usd,
        "rate": None, "kind": None, "source_file": "made-up.xlsx", **more,
    }


def transfers(w: World, *rows: dict[str, object], days=ALL, pan: str | None = None) -> UsTransfers:
    save_broker_deposits(w.conn, rows)
    ids = {str(r[0]): str(r[1]) for r in w.conn.execute("SELECT pan_id, pan FROM pans")}
    return us_transfers(load_broker_deposits(w.conn), ids, days, pan=pan)


# --- Money sent to the US account ------------------------------------------------------------


def test_the_average_rate_is_weighted_by_dollars(world: World) -> None:
    got = transfers(world, sent("2026-05-01", "80000", "1000"), sent("2026-06-01", "900", "10"))
    # An average of the two rates, 80 and 90, would be 85.
    assert got.sent.total.rate == Decimal("80900") / Decimal("1010")
    assert (got.sent.total.count, got.sent.total.withdrawn, got.sent.total.dollars) == (2, 80900, 1010)


def test_gst_is_inside_one_banks_amount_and_on_top_of_the_others(world: World) -> None:
    got = transfers(
        world,
        sent("2026-05-01", "9045", "100", gst_inr="45", rate="90"),
        sent("2026-05-02", "9000", "100", gst_inr="45", rate="90", bank="HDFC Bank"),
    )
    assert [t.withdrawn for t in got.rows] == [Decimal(9045), Decimal(9045)]
    assert [t.before_gst for t in got.rows] == [Decimal(9000), Decimal(9000)]
    total = got.sent.total
    assert (total.rate, total.rate_before_gst, total.gst) == (Decimal("90.45"), Decimal(90), 90)


def test_an_hdfc_amount_that_has_its_gst_inside_isnt_charged_it_twice(world: World) -> None:
    row = sent("2026-05-01", "9045", "100", gst_inr="45", rate="90", bank="HDFC")
    assert transfers(world, row).rows[0].withdrawn == Decimal(9045)


def test_blank_taxes_fees_and_dollars_are_unknown(world: World) -> None:
    got = transfers(
        world,
        sent("2026-05-01", "9000", "100"),
        sent("2026-05-02", "5000", None, gst_inr="20"),
    ).sent.total
    assert (got.known("tcs"), got.known("bank_fee")) == (None, None)
    assert (got.known("gst"), got.gst_unknown) == (Decimal(20), 1)
    # The rate leaves out the transfer whose dollars aren't known; no transfer has both GST and dollars.
    assert (got.withdrawn, got.known("dollars"), got.dollars_unknown) == (14000, Decimal(100), 1)
    assert (got.rate, got.rate_before_gst) == (Decimal(90), None)


def test_known_tcs_isnt_part_of_the_rate(world: World) -> None:
    got = transfers(world, sent("2026-05-01", "9200", "100", tcs_inr="200")).sent.total
    assert (got.withdrawn, got.rate, got.known("tcs")) == (9200, Decimal(90), Decimal(200))


def test_what_was_received_is_the_withdrawal_less_tcs_gst_and_fee(world: World) -> None:
    recorded = sent("2026-05-01", "11275", "100", gst_inr="45", tcs_inr="2200", bank_fee_inr="30", rate="90")
    # Blank TCS, and the dollars at their rate leave only rounding: none was taken.
    none_left = sent("2026-05-02", "9045.60", "100", gst_inr="45", rate="90")
    got = transfers(world, recorded, none_left)
    assert [(t.tcs, t.received) for t in got.rows] == [(0, Decimal("9000.60")), (2200, Decimal(9000))]
    total = got.sent.total
    assert (total.withdrawn, total.known("tcs"), total.gst) == (Decimal("20320.60"), 2200, 90)
    assert (total.received, total.received_unknown) == (Decimal("18000.60"), 0)
    # GST is part of the rate, TCS isn't.
    assert got.rows[0].rate == Decimal("90.456")


@pytest.mark.parametrize(
    "more",
    [
        {"gst_inr": "45", "rate": "88"},  # 200 is left over and nothing says why
        {"gst_inr": "45"},
        {"rate": "90"},
    ],
)
def test_tcs_and_what_was_received_stay_unknown_without_proof(world: World, more: dict[str, str]) -> None:
    known = sent("2026-05-01", "9045", "100", gst_inr="45", rate="90")
    got = transfers(world, known, sent("2026-05-02", "9045", "100", **more))
    assert (got.rows[0].tcs, got.rows[0].received) == (None, None)
    total = got.sent.total
    assert (total.tcs_unknown, total.received, total.received_unknown) == (1, None, 1)


def test_sips_and_lump_sums_add_up_to_the_total(world: World) -> None:
    more = {"gst_inr": "45", "rate": "90"}
    sips = [sent(f"2026-{m:02d}-05", "9045", "100", **more) for m in (2, 3, 4, 5)]
    marked = sent("2026-05-09", "4545", "50", owner="B", kind="sip", **more)
    got = transfers(world, *sips, marked, sent("2026-06-01", "18045", "200", **more))
    assert list(got.kinds) == ["sip", "lump_sum"]
    assert {k: v.count for k, v in got.parts.items()} == {
        ("2025-26", PAN_A, "sip"): 2, ("2026-27", PAN_A, "sip"): 2,
        ("2026-27", PAN_B, "sip"): 1, ("2026-27", PAN_A, "lump_sum"): 1,
    }
    assert {p: s.count for p, s in got.kinds["sip"].people.items()} == {PAN_A: 4, PAN_B: 1}
    for name in ("withdrawn", "gst", "tcs", "received", "dollars"):
        whole = getattr(got.sent.total, name)
        assert sum(getattr(s, name) for s in got.parts.values()) == whole
        assert sum(getattr(k.total, name) for k in got.kinds.values()) == whole


def test_a_year_ends_on_31_march_and_years_without_a_transfer_stay(world: World) -> None:
    got = transfers(
        world,
        sent("2024-03-31", "800", "10"),
        sent("2024-04-01", "850", "10"),
        sent("2026-04-01", "900", "10", owner="B"),
    ).sent
    assert [(y.fy, y.total.count) for y in got.years] == [
        ("2026-27", 1), ("2025-26", 0), ("2024-25", 1), ("2023-24", 1),
    ]
    assert list(got.years[0].people) == [PAN_B]
    assert {p: s.withdrawn for p, s in got.people.items()} == {PAN_A: 1650, PAN_B: 900}


def test_money_sent_back_is_never_netted_off(world: World) -> None:
    got = transfers(
        world,
        sent("2026-05-01", "9000", "100"),
        sent("2026-06-01", "4600", "50", direction="out"),
    )
    assert (got.sent.total.withdrawn, got.sent.total.dollars) == (9000, 100)
    back = got.returned.total
    assert (back.count, back.withdrawn, back.dollars, back.rate) == (1, 4600, 50, Decimal(92))
    assert [(t.kind, t.received is None) for t in got.rows] == [(None, True), ("lump_sum", True)]
    assert [s.count for s in got.parts.values()] == [1]


def test_range_and_person_narrow_it_but_a_sip_is_still_known(world: World) -> None:
    rows = [sent(f"2026-{m:02d}-05", "9000", "100") for m in (9, 10, 11, 12)]
    got = transfers(
        world, *rows, sent("2026-12-06", "700", "7", owner="B"), days=date_range("1M", TODAY), pan=PAN_A
    )
    assert [(t.deposit.paid_on.month, t.how) for t in got.rows] == [(12, "sip_pattern")]
    assert got.data_from == date(2026, 9, 5)


# --- Dividends -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("period", "first", "months"),
    [
        ("ALL", date(2024, 11, 28), 26),  # both the first month and this one count
        ("1Y", date(2020, 1, 1), 12),  # touches thirteen months, but is twelve long
        ("1Y", date(2026, 10, 31), 3),
        ("1M", date(2020, 1, 1), 1),
        ("6M", date(2020, 1, 1), 6),
        ("5Y", date(2020, 1, 1), 60),
        ("FY", date(2020, 1, 1), 9),
        ("CY", date(2020, 1, 1), 12),
        ("ALL", None, None),
    ],
)
def test_what_an_average_divides_by(period: str, first: date | None, months: int | None) -> None:
    assert months_counted(date_range(period, TODAY), first) == months


def _dividends(w: World) -> int:
    us = w.account(PAN_A, "U1", BROKER)
    share = w.us_holding("Sample US Co", "equity")
    for day in ("2025-10-10", "2026-03-31", "2026-04-01"):
        w.dollar_rate(day, "90")
    w.event(us, share, "DIVIDEND", "2025-10-10", "1", "20", detail={"foreign_tax_withheld": "5"})
    w.event(us, share, "DIVIDEND", "2026-03-31", "1", "40", detail={"foreign_tax_withheld": "10"})
    w.event(us, share, "DIVIDEND", "2026-04-01", "1", "30")
    return share


def test_dividends_by_month_year_and_share(world: World) -> None:
    _dividends(world)
    got = stock_dividends(load_ledger(world.conn, as_of=TODAY), ALL, bucket="us_stocks")
    total = got.grouped.total
    assert (total.gross.native, total.gross.inr) == (Decimal(90), Decimal(8100))
    # One payment's record doesn't give the tax, so it is in neither the tax nor what arrived.
    assert (total.tax.native, total.net.native) == (Decimal(15), Decimal(45))
    assert (total.tax_unknown, total.tax_unknown_gross.native) == (1, Decimal(30))
    assert [(y.fy, y.total.gross.native) for y in got.grouped.years] == [("2026-27", 30), ("2025-26", 60)]
    # Every month from the first dividend to today, with those that had none.
    assert (len(got.months), got.months_counted) == (15, 15)
    assert [m.isoformat() for m, s in got.months if s.count] == ["2025-10-01", "2026-03-01", "2026-04-01"]


def test_a_share_is_added_up_across_people_largest_first(world: World) -> None:
    alpha, beta = world.instrument(), world.instrument(name="Beta Ltd", isin="INE000B01011")
    world.event(world.acc_a, beta, "DIVIDEND", "2026-05-01", "1", "400")
    world.event(world.acc_a, alpha, "DIVIDEND", "2026-05-02", "1", "250")
    world.event(world.acc_b, alpha, "DIVIDEND", "2026-06-02", "1", "350")
    got = stock_dividends(load_ledger(world.conn, as_of=TODAY), ALL, bucket="india_stocks")
    assert [(s.instrument.name, s.sums.gross.inr, s.share_pct) for s in got.stocks] == [
        ("Alpha Ltd", 600, 60), ("Beta Ltd", 400, 40),
    ]
    assert {p: s.gross.inr for p, s in got.stocks[0].people.items()} == {PAN_A: 250, PAN_B: 350}


def test_a_dividend_without_an_amount_is_counted_apart(world: World) -> None:
    world.event(world.acc_a, world.instrument(), "DIVIDEND", "2026-05-01", "1", "0")
    got = stock_dividends(load_ledger(world.conn, as_of=TODAY), ALL, bucket="india_stocks")
    assert (got.without_amount, got.grouped.total.count, got.months_counted) == (1, 0, None)


# --- Fees ------------------------------------------------------------------------------------


def _fees(w: World, bucket: str, days=ALL):
    return trading_fees(load_ledger(w.conn, as_of=TODAY), days, bucket=bucket)


def test_us_fees_by_side_and_year(world: World) -> None:
    us = world.account(PAN_A, "U1", BROKER)
    share = world.us_holding("Sample US Co", "equity")
    world.event(us, share, "BUY", "2026-03-31", "3", "300", fees="1.50")
    world.event(us, share, "SELL", "2026-04-01", "1", "100", fees="0.50")
    world.event(us, share, "BUY", "2026-04-02", "1", "100")
    world.event(us, share, "BUY", "2026-04-03", "1", "85", detail={STOCK_PLAN_KEY: "ESPP"})
    got = _fees(world, "us_stocks").grouped
    this, last = got.years
    assert (this.fy, this.total.buys.fees.native, this.total.sales.fees.native) == ("2026-27", 0, Decimal("0.50"))
    assert (last.fy, last.total.buys.fees.native) == ("2025-26", Decimal("1.50"))
    # A fee of 0 counts, as this account's other trades have one: 2 on 500 traded.
    assert (got.total.total.trades, got.total.total.fees_unknown) == (3, 0)
    assert got.total.total.pct("USD") == Decimal("0.4")


def test_a_fee_of_zero_can_mean_it_isnt_in_the_file(world: World) -> None:
    us, share = world.account(PAN_A, "U1", BROKER), world.us_holding("Sample US Co", "equity")
    world.event(us, share, "BUY", "2026-04-02", "1", "100")
    side = _fees(world, "us_stocks").grouped.total.total
    assert (side.fees_known, side.pct("USD"), side.traded.native) == (False, None, 100)

    alpha = world.instrument()
    world.event(world.acc_a, alpha, "BUY", "2026-04-02", "10", "1000", fees="2")
    world.event(world.acc_a, alpha, "BUY", "2026-04-03", "10", "5000")
    side = _fees(world, "india_stocks").grouped.total.total
    # No Indian trade is free, so the second one's fee isn't known, nor part of the percentage.
    assert (side.fees.inr, side.fees_unknown, side.pct("INR")) == (2, 1, Decimal("0.2"))


# --- The API ---------------------------------------------------------------------------------


def _bank_row(w: World) -> None:
    cells = hdfc_cells(
        [
            ("2026-05-06", "RFX 060526BTT00001 USD100.00@90", "", "9000", ""),
            ("2026-05-06", "060526BTT00001 DPO0000000000001 CGST", "", "22.50", ""),
            ("2026-05-06", "060526BTT00001 DPO0000000000001 SGST", "", "22.50", ""),
        ],
        start="2026-04-01", end="2026-11-30",
    )
    with write_tx(w.conn):
        w.conn.execute("UPDATE pans SET label = 'Asha' WHERE pan = ?", (PAN_B,))
    save_statement(w.conn, parse_grid(grid(cells)), raw=b"made-up", filename="made-up.xlsx")


def test_transfers_api_links_the_bank_payment(world: World) -> None:
    _bank_row(world)
    deposit = {"gst_inr": "45", "rate": "90", "bank": "HDFC"}
    save_broker_deposits(
        world.conn,
        [
            sent("2026-05-06", "9000", "100", owner="Asha", **deposit),
            sent("2026-07-06", "7000", "77", owner="Asha"),
        ],
    )
    client = world.client()
    body = client.get("/api/us-transfers?period=ALL").json()
    later, linked = body["transfers"]
    assert (linked["withdrawn"], linked["tcs"], linked["received"]) == ("9045.00", "0.00", "9000.00")
    assert linked["rate"] == "90.4500" and linked["fy"] == "2026-27"
    payment = client.get(f"/api/bank/transactions/{linked['bank_txn_id']}").json()
    assert (payment["amount"], payment["explained"]) == ("9000.00", True)
    assert later["bank_txn_id"] is None and "no payment of this amount" in later["bank_note"]
    assert body["sent"]["total"]["received"] is None and body["sent"]["total"]["tcs_unknown"] == 1
    assert [(p["fy"], p["kind"], p["sums"]["count"]) for p in body["parts"]] == [("2026-27", "lump_sum", 2)]
    assert [k["kind"] for k in body["kinds"]] == ["lump_sum"]
    assert body["returned"]["total"]["count"] == 0
    other = client.get(f"/api/us-transfers?pan_id={world.pan_id(PAN_A)}").json()
    assert other["transfers"] == [] and other["range"]["data_from"] is None


def test_a_damaged_list_is_named_not_shown_as_nothing(world: World) -> None:
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, '{', '2026-01-01')",
            (BROKER_DEPOSITS_KEY,),
        )
    assert world.client().get("/api/us-transfers").json()["errors"] == ["The saved list isn't valid JSON."]


def test_dividends_api_averages(world: World) -> None:
    _dividends(world)
    client = world.client()
    body = client.get("/api/stock-dividends?bucket=us_stocks&period=ALL").json()
    assert (body["currency"], body["months_counted"]) == ("USD", 15)
    assert body["average_month"]["gross"] == {"inr": "540.00", "native": "6.00"}
    assert body["average_year"]["gross"] == {"inr": "6480.00", "native": "72.00"}
    assert [(p["day"], p["fy"]) for p in body["payments"]] == [
        ("2026-04-01", "2026-27"), ("2026-03-31", "2025-26"), ("2025-10-10", "2025-26"),
    ]
    assert body["payments"][0]["tax"] is None
    this_year = client.get("/api/stock-dividends?bucket=us_stocks&period=FY").json()
    # Nine months aren't a year, and the only payment's tax isn't on record.
    assert this_year["months_counted"] == 9 and this_year["average_year"] is None
    assert this_year["total"]["tax"] is None and this_year["total"]["net"] is None
    assert client.get("/api/stock-dividends?bucket=all").status_code == 422


@pytest.mark.parametrize(("sale", "charges"), [("400", "3.50"), ("150", None)])
def test_fees_api_takes_indian_charges_from_the_funds_statement(
    world: World, sale: str, charges: str | None
) -> None:
    alpha = world.instrument()
    acc = world.account(PAN_B, "Z1", "Zerodha")
    world.event(acc, alpha, "BUY", "2025-05-06", "10", "1000")
    world.event(acc, alpha, "SELL", "2025-06-06", "2", sale)
    funds = parse_broker_funds(grid(funds_cells([
        ("Funds added using UPI with reference number 500000000077", "2025-05-05", "Bank Receipts", "0", "2000"),
        ("Net settlement for Equity with settlement number: 1", "2025-05-08", "Book Voucher", "1002", "0"),
        ("AMC charges", "2025-05-09", "Journal Entry", "10", "0"),
        ("Net settlement for Equity with settlement number: 2", "2025-06-08", "Book Voucher", "0", "398.5"),
    ])))
    save_broker_funds(world.conn, world.pan_id(PAN_B), funds, raw=b"1", filename="funds.xlsx")
    client = world.client()
    body = client.get("/api/trading-fees?bucket=india_stocks").json()
    assert body["total"]["total"]["fees"] is None and body["total"]["total"]["fees_unknown"] == 2
    (row,) = body["broker_charges"]
    # A gap too large for charges means that the two sides hold different trades.
    assert (row["trade_charges"], row["other_charges"]) == (charges, "10.00")
    assert (row["label"], row["period_from"], row["period_to"]) == ("B", "2025-04-01", "2026-03-31")
    assert body["broker_total"] == {
        "period_from": "2025-04-01", "period_to": "2026-03-31", "trade_charges": charges, "other_charges": "10.00",
    }
    assert client.get("/api/trading-fees?bucket=us_stocks").json()["broker_charges"] == []


def test_only_views_with_something_in_them_are_offered(world: World) -> None:
    _dividends(world)
    save_broker_deposits(world.conn, [sent("2026-05-01", "9000", "100")])
    client = world.client()

    def views(bucket: str, pan: str = "") -> dict[str, bool]:
        scope = f"&pan_id={world.pan_id(pan)}" if pan else ""
        return client.get(f"/api/stock-views?bucket={bucket}{scope}").json()

    nothing = {"sent": False, "dividends": False, "fees": False}
    assert views("us_stocks") == {"sent": True, "dividends": True, "fees": False}
    assert views("us_stocks", PAN_B) == nothing
    # Money sent to a US broker has nothing to do with Indian stocks.
    assert views("india_stocks") == nothing


def test_the_reports_need_a_session(world: World) -> None:
    client = world.client()
    client.cookies.clear()
    for path in ("stock-views?bucket=us_stocks", "us-transfers", "stock-dividends?bucket=us_stocks", "trading-fees?bucket=us_stocks"):
        assert client.get(f"/api/{path}").status_code == 401
