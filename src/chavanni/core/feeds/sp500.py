"""The S&P 500 with dividends, in rupees, for the growth chart.

Each day's figure is Yahoo's total return index (`^SP500TR`) times that day's rupee rate, stored
like the Nifty 50's prices. The rate is the one holdings are valued at: SBI's TT buying rate or
yours, up to 7 days back. SBI's record starts on 6 Jan 2020 and has a few longer gaps, so those
days take the market rate from Yahoo (`INR=X`), about half a percent higher.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_right
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

import httpx

from chavanni.core.benchmark import SP500, SP500_SOURCE
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.feeds.historical_equity import HEADERS, YAHOO_CHART_URL, _parse_yahoo_us_chart
from chavanni.core.fx import MAX_FX_LOOKBACK_DAYS, load_fx_store

INDEX_SYMBOL = "%5ESP500TR"
RATE_SYMBOL = "INR=X"
FIRST_DAY = date(2013, 1, 1)  # As far back as the fund that stands in for the Nifty 50.

Close = tuple[date, Decimal]


def _closes(client: httpx.Client, symbol: str, currency: str) -> list[Close]:
    url = YAHOO_CHART_URL.format(
        symbol=symbol,
        period1=int(datetime.combine(FIRST_DAY, time(), UTC).timestamp()),
        period2=int(datetime.now(UTC).timestamp()),
    )
    resp = client.get(url)
    resp.raise_for_status()
    rows, _splits, problem = _parse_yahoo_us_chart(resp.json(), {}, expected_currency=currency)
    if problem or not rows:
        raise ValueError(problem or f"Yahoo has no prices for {symbol}")
    return [(day, price) for day, price, _previous in rows]


def _on(series: Sequence[Close], days: Sequence[date], target: date) -> Decimal | None:
    """The latest close on or up to 7 days before `target`."""
    i = bisect_right(days, target) - 1
    if i < 0 or (target - days[i]).days > MAX_FX_LOOKBACK_DAYS:
        return None
    return series[i][1]


def rupee_closes(
    index: Sequence[Close],
    own_rate: Callable[[date], Decimal | None],
    market: Sequence[Close],
    until: date,
) -> list[Close]:
    """The index in rupees on each day its close or the rate changes. A day without both has none."""
    index_days = [day for day, _ in index]
    market_days = [day for day, _ in market]
    out: list[Close] = []
    before: tuple[Decimal, Decimal] | None = None
    day = index_days[0]
    while day <= until:
        close = _on(index, index_days, day)
        rate = own_rate(day) or _on(market, market_days, day)
        if close is None or rate is None:
            before = None
        elif (close, rate) != before:
            before = (close, rate)
            out.append((day, (close * rate).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)))
        day += timedelta(days=1)
    return out


def sync_sp500_benchmark(
    conn: sqlite3.Connection, http: httpx.Client | None = None
) -> dict[str, object]:
    """Download the index and save it in rupees. Every run works out all days again."""
    client = http or httpx.Client(timeout=30.0, follow_redirects=True, headers=HEADERS)
    try:
        index = _closes(client, INDEX_SYMBOL, "USD")
        market = _closes(client, RATE_SYMBOL, "INR")
    finally:
        if http is None:
            client.close()

    store = load_fx_store(conn)

    def own_rate(day: date) -> Decimal | None:
        found = store.lookup("USD", day)
        return found.rate if found is not None else None

    rows = rupee_closes(index, own_rate, market, today_ist())
    if not rows:
        raise ValueError("No day has both an S&P 500 close and an exchange rate")
    with write_tx(conn):
        found = conn.execute(
            "SELECT id FROM instruments WHERE kind = 'benchmark' AND ticker = ?", (SP500.ticker,)
        ).fetchone()
        bench_id = int(
            found["id"]
            if found is not None
            else conn.execute(
                "INSERT INTO instruments (kind, ticker, exchange, name, currency) "
                "VALUES ('benchmark', ?, 'INDEX', 'S&P 500 TRI in rupees', 'INR')",
                (SP500.ticker,),
            ).lastrowid
        )
        conn.execute(
            "DELETE FROM prices WHERE instrument_id = ? AND as_of >= ?",
            (bench_id, rows[0][0].isoformat()),
        )
        conn.executemany(
            "INSERT OR REPLACE INTO prices (instrument_id, as_of, source, price, currency) "
            "VALUES (?, ?, ?, ?, 'INR')",
            [(bench_id, day.isoformat(), SP500_SOURCE, str(price)) for day, price in rows],
        )
    return {
        "prices_upserted": len(rows),
        "source": SP500_SOURCE,
        "data_date": index[-1][0].isoformat(),
    }
