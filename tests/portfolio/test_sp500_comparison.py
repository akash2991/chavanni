"""The S&P 500 in rupees: how it is stored, and which figures are compared with it."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from chavanni.core.analytics.overview import compute_overview
from chavanni.core.analytics.returns import compared_with
from chavanni.core.benchmark import SP500_SOURCE, TRI_SOURCE, indexes_for
from chavanni.core.db.connect import write_tx
from chavanni.core.feeds import sp500
from chavanni.core.feeds.sp500 import rupee_closes, sync_sp500_benchmark
from chavanni.core.jobs import failed_parts, run_job
from chavanni.core.ledger.engine import load_ledger
from tests.support.app import client_for, fresh_db

PAN = "ABCDE1234F"
TODAY = date(2026, 1, 1)


def _chart(currency: str, closes: dict[date, float]) -> dict:
    return {
        "chart": {
            "result": [
                {
                    "meta": {"currency": currency, "exchangeTimezoneName": "America/New_York"},
                    "timestamp": [
                        int(datetime(d.year, d.month, d.day, 15, tzinfo=UTC).timestamp()) for d in closes
                    ],
                    "indicators": {"quote": [{"close": list(closes.values())}]},
                }
            ],
            "error": None,
        }
    }


def _yahoo(index: dict, market: dict) -> httpx.Client:
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "query1.finance.yahoo.com"
        return httpx.Response(200, json=index if "SP500TR" in str(request.url) else market)

    return httpx.Client(transport=httpx.MockTransport(answer))


def _stored(conn: sqlite3.Connection) -> dict[str, str]:
    return {
        r["as_of"]: r["price"]
        for r in conn.execute(
            "SELECT as_of, price FROM prices WHERE source = ? ORDER BY as_of", (SP500_SOURCE,)
        )
    }


def _rate(conn: sqlite3.Connection, day: str, rate: str) -> None:
    conn.execute(
        "INSERT INTO fx_rates (base, quote, as_of, source, rate) "
        "VALUES ('USD', 'INR', ?, 'manual', ?)",
        (day, rate),
    )


def test_a_day_is_the_latest_close_times_the_latest_rate() -> None:
    index = [(date(2025, 12, 1), Decimal("100")), (date(2025, 12, 3), Decimal("110"))]
    rates = {date(2025, 12, 1): Decimal("90"), date(2025, 12, 2): Decimal("91")}
    # The rate moved while the US was shut, and the close while SBI had no new rate.
    rows = rupee_closes(index, lambda d: rates.get(d, Decimal("91")), [], date(2025, 12, 5))
    assert rows == [
        (date(2025, 12, 1), Decimal("9000.0000")),
        (date(2025, 12, 2), Decimal("9100.0000")),
        (date(2025, 12, 3), Decimal("10010.0000")),
    ]


def test_a_day_without_a_close_or_a_rate_within_a_week_has_no_price() -> None:
    index = [(date(2025, 12, 1), Decimal("100")), (date(2025, 12, 20), Decimal("110"))]
    own = {date(2025, 12, 1): Decimal("90")}
    market = [(date(2025, 12, 2), Decimal("92"))]
    rows = rupee_closes(index, own.get, market, date(2025, 12, 31))
    # 2 Dec takes the market rate. By 20 Dec that is too old, so nothing is stored.
    assert rows == [(date(2025, 12, 1), Decimal("9000.0000")), (date(2025, 12, 2), Decimal("9200.0000"))]


def test_sync_uses_your_rate_then_the_market_rate_and_can_run_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sp500, "today_ist", lambda: date(2020, 1, 7))
    _cfg, conn = fresh_db(tmp_path)
    with write_tx(conn):
        _rate(conn, "2020-01-07", "80")
    closes = {date(2019, 12, 31): 100.0, date(2020, 1, 7): 110.0}
    http = _yahoo(_chart("USD", closes), _chart("INR", {date(2019, 12, 31): 70.0}))
    for _run in range(2):
        assert sync_sp500_benchmark(conn, http=http)["data_date"] == "2020-01-07"
    stored = _stored(conn)
    assert stored["2019-12-31"] == "7000.0000"
    assert stored["2020-01-07"] == "8800.0000"
    rows = conn.execute("SELECT currency FROM instruments WHERE ticker = 'SP500'").fetchall()
    assert [r["currency"] for r in rows] == ["INR"]


def test_sync_refuses_another_currency_and_keeps_what_it_had(tmp_path: Path) -> None:
    _cfg, conn = fresh_db(tmp_path)
    closes = {date(2020, 1, 7): 110.0}
    sync_sp500_benchmark(conn, http=_yahoo(_chart("USD", closes), _chart("INR", closes)))
    before = _stored(conn)
    with pytest.raises(ValueError):
        sync_sp500_benchmark(conn, http=_yahoo(_chart("EUR", closes), _chart("INR", closes)))
    assert before and _stored(conn) == before


def test_a_failure_of_one_index_keeps_the_other(tmp_path: Path) -> None:
    cfg, _conn = fresh_db(tmp_path)
    ok = {"data_date": "2026-12-17"}
    with (
        patch("chavanni.core.jobs.sync_amfi_nav", return_value=ok),
        patch("chavanni.core.jobs.sync_nse_bhavcopy", return_value=ok),
        patch("chavanni.core.jobs.sync_nifty_benchmark", return_value=ok),
        patch("chavanni.core.jobs.sync_sp500_benchmark", side_effect=TimeoutError()),
    ):
        summary = run_job(cfg, "sync-all").summary
    assert summary["sync_benchmark"] == ok
    assert {"label": "S&P 500", "error": "TimeoutError"} in failed_parts(summary)


def test_what_each_asset_type_is_compared_with() -> None:
    def names(bucket: str | None, us_listed: bool = False) -> list[str]:
        return [index.name for index in indexes_for(bucket, us_listed=us_listed)]

    assert names(None) == names("all") == ["Nifty 50", "S&P 500"]
    assert names("us_stocks") == names("rsus", True) == names("esops", True) == ["S&P 500"]
    for bucket in ("mutual_funds", "india_stocks", "rsus", "esops", "gold"):
        assert names(bucket) == ["Nifty 50"]


def _instrument(conn: sqlite3.Connection, kind: str, ticker: str, exchange: str, currency: str) -> int:
    return int(
        conn.execute(
            "INSERT INTO instruments (kind, ticker, exchange, name, currency, metadata) "
            "VALUES (?, ?, ?, ?, ?, '{}')",
            (kind, ticker, exchange, f"{ticker} Example", currency),
        ).lastrowid
    )


def _price(conn: sqlite3.Connection, inst: int, day: str, price: str, source: str, currency: str) -> None:
    conn.execute(
        "INSERT INTO prices (instrument_id, as_of, source, price, currency) VALUES (?, ?, ?, ?, ?)",
        (inst, day, source, price, currency),
    )


def _event(
    conn: sqlite3.Connection, acc: int, inst: int, day: str, qty: str, amount: str, currency: str,
    kind: str = "BUY",
) -> None:
    conn.execute(
        """
        INSERT INTO ledger_events (
            event_type, account_id, instrument_id, trade_date, settle_date, quantity, price, amount,
            fees, currency, source_kind, dedup_key, occurrence_index, detail, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, '1', ?, '0', ?, 'manual', ?, 0,
                  '{"cost_known": true, "acquired_known": true}', ?)
        """,
        (kind, acc, inst, day, day, qty, amount, currency, f"{inst}-{day}", day),
    )


def _family(conn: sqlite3.Connection, *, index: dict[str, str]) -> None:
    """$1,000 on 1 Jan 2024 at ₹80 and $1,000 on 1 Jan 2025 at ₹90, worth $2,500 at ₹100 today,
    and ₹1,00,000 in an Indian share that is now worth ₹1,20,000."""
    with write_tx(conn):
        conn.execute("INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, 'Self', 1, '2020-01-01')", (PAN,))
        acc = int(
            conn.execute(
                "INSERT INTO accounts (kind, institution, external_id, owner_pan, created_at) "
                "VALUES ('demat', 'Broker', 'A1', ?, '2020-01-01')",
                (PAN,),
            ).lastrowid
        )
        for day, rate in (("2024-01-01", "80"), ("2025-01-01", "90"), ("2026-01-01", "100")):
            _rate(conn, day, rate)
        us = _instrument(conn, "equity", "EXUS", "NASDAQ", "USD")
        _event(conn, acc, us, "2024-01-01", "10", "1000", "USD")
        _event(conn, acc, us, "2025-01-01", "10", "1000", "USD")
        _price(conn, us, "2026-01-01", "125", "yahoo_us", "USD")
        india = _instrument(conn, "equity", "EXIN", "NSE", "INR")
        _event(conn, acc, india, "2024-01-01", "100", "100000", "INR")
        _price(conn, india, "2026-01-01", "1200", "nse_bhavcopy", "INR")
        nifty = _instrument(conn, "benchmark", "NIFTY50", "NSE", "INR")
        for day, price in (("2024-01-01", "100"), ("2025-01-01", "110"), ("2026-01-01", "120")):
            _price(conn, nifty, day, price, TRI_SOURCE, "INR")
        if index:
            spx = _instrument(conn, "benchmark", "SP500", "INDEX", "INR")
            for day, price in index.items():
                _price(conn, spx, day, price, SP500_SOURCE, "INR")


# $100, $125 and $150 at the rates above.
INDEX = {"2024-01-01": "8000", "2025-01-01": "11250", "2026-01-01": "15000"}


def _overview(cfg, conn: sqlite3.Connection, bucket: str):
    ledger = load_ledger(conn, as_of=TODAY)
    return compute_overview(ledger, conn, cfg, pan=None, bucket=bucket, period="ALL", today=TODAY)


def test_the_chart_draws_the_index_of_each_asset_type(tmp_path: Path) -> None:
    cfg, conn = fresh_db(tmp_path)
    _family(conn, index=INDEX)
    us = _overview(cfg, conn, "us_stocks")
    # From ₹8,000 to ₹15,000: the index's 50% and the dollar's 25%.
    assert us.twr_series[-1].benchmark_pct == "87.5"
    assert (us.benchmark_label, us.second_benchmark_label) == ("S&P 500 TRI in ₹", None)

    every = _overview(cfg, conn, "all")
    assert (every.benchmark_label, every.second_benchmark_label) == ("Nifty 50 TRI", "S&P 500 TRI in ₹")
    last = every.twr_series[-1]
    assert (last.benchmark_pct, last.second_benchmark_pct) == ("20.0", "87.5")
    # A year of 87.5% over 731 days.
    assert every.second_benchmark_twr_pct == us.benchmark_twr_pct == "36.9"

    india = _overview(cfg, conn, "india_stocks")
    assert (india.benchmark_label, india.second_benchmark_label) == ("Nifty 50 TRI", None)
    assert india.twr_series[-1].second_benchmark_pct is None


def test_the_api_gives_both_lines(tmp_path: Path) -> None:
    cfg, conn = fresh_db(tmp_path)
    _family(conn, index=INDEX)
    said = client_for(cfg, conn).get("/api/overview", params={"period": "ALL"}).json()
    assert said["second_benchmark_label"] == "S&P 500 TRI in ₹"
    assert "second_benchmark_pct" in said["twr_series"][-1]


@pytest.mark.parametrize(
    "index", [{}, {"2024-01-01": "8000", "2025-01-01": "11250"}], ids=["none stored", "too old"]
)
def test_a_missing_index_price_gives_no_figure(tmp_path: Path, index: dict[str, str]) -> None:
    cfg, conn = fresh_db(tmp_path)
    _family(conn, index=index)
    every = _overview(cfg, conn, "all")
    assert every.second_benchmark_twr_pct is every.twr_series[-1].second_benchmark_pct is None
    # The other index stays.
    assert every.benchmark_twr_pct is not None


def test_rsus_follow_where_their_shares_are_listed(tmp_path: Path) -> None:
    _cfg, conn = fresh_db(tmp_path)
    _family(conn, index=INDEX)

    def names(*tickers: str) -> list[str]:
        ledger = load_ledger(conn, as_of=TODAY)
        for key, inst in list(ledger.instruments.items()):
            ledger.instruments[key] = replace(inst, has_rsu_vest=inst.ticker in tickers)
        return [index.name for index in compared_with(ledger, "rsus")]

    assert names("EXUS") == ["S&P 500"]
    with write_tx(conn):
        conn.execute("UPDATE instruments SET exchange = 'LSE' WHERE ticker = 'EXUS'")
    assert names("EXUS") == ["Nifty 50"]
    assert names("EXUS", "EXIN") == names("EXIN") == names() == ["Nifty 50"]
