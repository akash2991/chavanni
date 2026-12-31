"""The US account in rupees, against figures worked out by hand."""

from __future__ import annotations

import random
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.returns import portfolio_cashflows, twr_and_series
from chavanni.core.analytics.us_account_returns import us_account_returns
from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import compute_holdings, replay_lots
from chavanni.core.ledger.us_account import rupee_wallets
from tests.portfolio.test_us_wallet import TODAY, UsWorld, _trade, transfer
from tests.support.corporate_action_world import PAN_A

D = Decimal


class RateWorld(UsWorld):
    def dollar_rate(self, on: str, rate: str) -> None:
        with write_tx(self.conn):
            self.conn.execute("DELETE FROM fx_rates WHERE as_of = ?", (on,))
        super().dollar_rate(on, rate)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[UsWorld]:
    w = RateWorld(tmp_path)
    for day in range(1, 31):
        w.dollar_rate(f"2026-06-{day:02d}", "90")
    yield w
    w.conn.close()


def sent(day: str, usd: str, inr: str, rate: str = "92", **extra: object) -> dict[str, object]:
    return transfer(day, usd, amount_inr=inr, rate=rate, **extra)


def account(w: UsWorld):
    ledger = w.ledger()
    found = us_account_returns(ledger, replay_lots(ledger), pan=PAN_A)
    assert found is not None
    parts = found.shares_gain + found.cash_gain + found.currency_gain
    assert abs(found.gain - parts) < D("1e-20")
    return found


def flows(w: UsWorld, value: str | None = None) -> list[tuple[str, Decimal]]:
    found = portfolio_cashflows(w.ledger(), current_value=None if value is None else D(value))
    return [(day.isoformat(), amount) for day, amount in found]


def test_a_transfer_trades_and_a_dividend(world: UsWorld) -> None:
    """$500 for ₹46,200 (₹92 each and ₹200 GST), so each dollar cost ₹92.40."""
    _trade(world, world.us_a)
    save_broker_deposits(world.conn, [sent("2026-06-01", "500", "46200")])
    (w,) = rupee_wallets(world.ledger())
    assert [(s.usd, s.cost, s.currency_gain) for s in w.steps] == [
        (D("500"), D("46200"), 0),
        # Spent $301.50 that cost ₹27,858.60; the ledger counts the shares at ₹92, for ₹27,738.
        (D("198.50"), D("18341.40"), D("-120.60")),
        # Received $119.75, worth ₹90 each that day; the ledger counts them at ₹92.
        (D("318.25"), D("29118.90"), D("-360.10")),
        (D("325.75"), D("29793.90"), D("-375.10")),
    ]
    # Holdings has the gain on the $325.75 still there, and beside it that on the dollars spent. The
    # two together are what the cash's own flows made, which its XIRR is worked out from.
    group = next(g for g in world.client().get("/api/holdings-v2").json()["groups"] if g["id"] == "cash")
    (cash,) = [h for h in compute_holdings(world.ledger()) if h.us_wallet]
    made = sum(a for _, a in portfolio_cashflows(world.ledger(), bucket="cash", current_value=cash.market_value))
    assert group["spent_dollars_gain"] == "-375.10"
    assert cash.unrealized_gain + D(group["spent_dollars_gain"]) == made == D("-851.50")
    # The trades aren't flows: one transfer in, and what it is worth now.
    assert flows(world, "52717.50") == [
        ("2026-06-01", D("-46200")), (TODAY.isoformat(), D("52717.50")),
    ]
    r = account(world)
    assert (r.shares_value, r.cash_value) == (D("23400"), D("29317.50"))
    assert (r.put_in, r.taken_out, r.gain) == (D("46200"), 0, D("6517.50"))
    assert (r.shares_gain, r.cash_gain, r.currency_gain) == (
        D("7369"), D("-476.40"), D("-375.10"),
    )
    t = world.totals()
    # Two of the three shares are left: ₹18,492 of ₹27,738.
    assert (t.invested, t.gain) == (D("48285.90"), D("4431.60"))
    # From the ₹45,000 the dollars were worth on the first day to ₹52,717.50.
    twr = twr_and_series(world.ledger(), date(2000, 1, 1), TODAY)
    assert abs(twr.twr_pct - D("17.15")) <= D("0.05")
    last = twr.points[-1]
    assert (last.portfolio_value, last.invested) == (D("52717.50"), D("48285.90"))


def test_us_shares_total_in_dollars_too(world: UsWorld) -> None:
    _trade(world, world.us_a)
    client = world.client()
    for path in ("/api/holdings/summary", "/api/holdings-v2"):
        totals = client.get(path, params={"bucket": "us_stocks"}).json()["totals"]
        (share,) = client.get("/api/holdings", params={"bucket": "us_stocks"}).json()
        assert totals["native_currency"] == "USD"
        assert (totals["native"]["value"], totals["native"]["invested"], totals["native"]["gain"]) == (
            share["native_market_value"], share["native_cost_basis"], share["native_unrealized_gain"],
        )
        assert D(totals["native"]["value"]) == 260


def test_cash_grows_in_rupees_when_the_dollar_does(world: UsWorld) -> None:
    world.dollar_rate(TODAY.isoformat(), "99")
    world.price(world.share, "100", "2026-06-01", "yahoo_us")
    save_broker_deposits(world.conn, [sent("2026-06-01", "100", "9000", "90")])
    t = world.totals()
    assert (t.net_worth, t.invested, t.gain, t.gain_pct) == (9900, 9000, 900, 10)
    ov = world.overview()
    assert (ov.total_gain, ov.twr_pct, ov.xirr_pct) == ("900.00", "10.0", "10.0")
    assert ov.top_gainers == []
    (native,) = compute_holdings(world.ledger("native"))
    assert native.market_value == 100 and native.unrealized_gain is None


def test_a_deposit_and_a_trade_on_one_day(world: UsWorld) -> None:
    save_broker_deposits(world.conn, [sent("2026-06-10", "100", "9200")])
    world.event(world.us_a, world.share, "BUY", "2026-06-10", "1", "100")
    assert flows(world) == [("2026-06-10", D("-9200"))]
    r = account(world)
    assert (r.cash_value, r.cash_cost, r.shares_gain) == (0, 0, D("11700") - D("9200"))


def test_all_sold_and_sent_back(world: UsWorld) -> None:
    world.event(world.us_a, world.share, "BUY", "2026-06-02", "1", "100")
    world.event(world.us_a, world.share, "SELL", "2026-06-05", "1", "150")
    save_broker_deposits(
        world.conn,
        [
            sent("2026-06-01", "100", "9200"),
            sent("2026-06-10", "150", "14100", "94", direction="out"),
        ],
    )
    assert flows(world) == [("2026-06-01", D("-9200")), ("2026-06-10", D("14100"))]
    r = account(world)
    assert (r.value, r.taken_out, r.gain) == (0, D("14100"), D("4900"))
    # $150 worth ₹13,500 when sold brought ₹14,100.
    assert (r.shares_gain, r.currency_gain) == (D("4600"), D("300"))
    assert not any(h.us_wallet for h in compute_holdings(world.ledger()))


def test_tax_collected_at_source_isnt_money_put_in(world: UsWorld) -> None:
    save_broker_deposits(world.conn, [sent("2026-06-01", "100", "9700", "92", tcs_inr="500")])
    assert flows(world) == [("2026-06-01", D("-9200"))]
    assert world.totals().invested == D("9200")


def test_a_share_left_out_of_returns_is_money_out_of_the_account(world: UsWorld) -> None:
    other = world.us_holding("Sample No Price", "equity")
    world.event(world.us_a, other, "BUY", "2026-06-02", "1", "40")
    save_broker_deposits(world.conn, [sent("2026-06-01", "100", "9200")])
    found = portfolio_cashflows(world.ledger(), exclude_instruments={other})
    assert found == [(date(2026, 6, 1), D("-9200")), (date(2026, 6, 2), D("3680"))]
    # Without the cash itself, trades are the flows again.
    (w,) = world.ledger().us_wallets
    found = portfolio_cashflows(world.ledger(), exclude_instruments={w.instrument_id})
    assert found == [(date(2026, 6, 2), D("-3680"))]
    assert us_account_returns(world.ledger(), replay_lots(world.ledger())) is None


def test_the_us_stocks_filter_keeps_the_shares_own_return(world: UsWorld) -> None:
    _trade(world, world.us_a)
    before = portfolio_cashflows(world.ledger(), bucket="us_stocks")
    save_broker_deposits(world.conn, [sent("2026-06-01", "500", "46200", "90")])
    assert portfolio_cashflows(world.ledger(), bucket="us_stocks") == before
    assert world.overview(bucket="us_stocks").us_wallet_value is None


def test_a_wallet_that_cant_be_relied_on_changes_no_return(world: UsWorld) -> None:
    world.event(world.us_a, world.share, "BUY", "2026-06-02", "1", "400")
    save_broker_deposits(world.conn, [sent("2026-06-01", "100", "9200")])
    assert not world.wallet().counted and rupee_wallets(world.ledger()) == []
    assert flows(world) == [("2026-06-02", D("-36800"))]


def test_no_rate_for_a_trade_leaves_the_cost_unknown(world: UsWorld) -> None:
    # No rate is saved for the transfer, so the ledger has none for a trade in May either.
    save_broker_deposits(world.conn, [sent("2015-05-01", "500", "46200") | {"rate": None}])
    world.event(world.us_a, world.share, "BUY", "2015-05-02", "1", "100")
    t = world.totals()
    assert t.us_wallet_cost_unknown == t.us_wallet_value == D("36000")
    assert "rupee cost of some cash at US brokers isn't known" in world.overview().lead_sentence
    assert world.overview().us_wallet_cost_unknown == "36000.00"


@pytest.mark.parametrize("seed", range(6))
def test_any_history_adds_up(world: UsWorld, seed: int) -> None:
    rng = random.Random(seed)
    day, usd, units = date(2026, 6, 1), D(0), 0
    transfers = []
    for _ in range(25):
        day += timedelta(days=rng.randint(0, 3))
        world.dollar_rate(day.isoformat(), str(rng.randint(80, 100)))
        what = rng.choice(("deposit", "BUY", "SELL", "DIVIDEND", "withdrawal"))
        amount = D(rng.randint(100, 90000)) / 100
        if what == "deposit" or usd < amount * 2:
            rate = D(rng.randint(8000, 10000)) / 100
            transfers.append(sent(day.isoformat(), f"{amount}", f"{amount * rate + 50:.2f}", f"{rate}"))
            usd += amount
        elif what == "withdrawal":
            back = f"{amount * rng.randint(80, 100):.2f}"
            transfers.append(sent(day.isoformat(), f"{amount}", back, direction="out"))
            usd -= amount
        elif what == "BUY":
            world.event(world.us_a, world.share, "BUY", day.isoformat(), "2", f"{amount}", fees="0.35")
            usd, units = usd - amount - D("0.35"), units + 2
        elif units:
            qty = "1" if what == "SELL" else str(units)
            units -= what == "SELL"
            world.event(world.us_a, world.share, what, day.isoformat(), qty, f"{amount}")
            usd += amount
    save_broker_deposits(world.conn, transfers)
    r = account(world)
    assert r.cash_value == world.wallet().balance * 90
    assert -sum(a for _, a in flows(world)) == r.put_in - r.taken_out
    series = twr_and_series(world.ledger(), date(2000, 1, 1), TODAY)
    assert abs(series.points[-1].portfolio_value - r.value) < D("0.01")
    assert abs(series.points[-1].portfolio_value - D(world.overview().net_worth or 0)) < D("0.01")
