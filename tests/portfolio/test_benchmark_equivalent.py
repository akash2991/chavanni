"""Tests for cashflow-matched Nifty 50 TRI comparison (issue #579)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from chavanni.core.analytics.overview import compute_overview
from chavanni.core.analytics.returns import benchmark_equivalent
from chavanni.core.benchmark import PRICE_INDEX_SOURCE, TRI_SOURCE
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.seed_demo import seed_demo_data
from tests.support.app import client_for, fresh_db, mcp_call

PAN_A = "ABCDE1234F"


def _seed_pan_and_account(conn, pan: str = PAN_A, ext: str = "ACC1") -> int:
    conn.execute(
        "INSERT OR IGNORE INTO pans (pan, label, is_primary, created_at) VALUES (?, 'Self', 1, '2020-01-01')",
        (pan,),
    )
    return int(
        conn.execute(
            "INSERT INTO accounts (kind, institution, external_id, owner_pan, created_at) "
            "VALUES ('demat', 'Broker', ?, ?, '2020-01-01')",
            (ext, pan),
        ).lastrowid
    )


def _add_inst(conn, kind: str, isin: str, ticker: str, name: str) -> int:
    return int(
        conn.execute(
            "INSERT INTO instruments (kind, isin, ticker, exchange, name, currency, metadata) "
            "VALUES (?, ?, ?, 'NSE', ?, 'INR', '{}')",
            (kind, isin, ticker, name),
        ).lastrowid
    )


def _add_price(conn, inst_id: int, as_of: str, price: str, source: str = "nse_bhavcopy") -> None:
    conn.execute(
        "INSERT OR REPLACE INTO prices (instrument_id, as_of, source, price, currency) "
        "VALUES (?, ?, ?, ?, 'INR')",
        (inst_id, as_of, source, price),
    )


def _add_ev(
    conn,
    acc_id: int,
    inst_id: int,
    event_type: str,
    trade_date: str,
    qty: str,
    price: str,
    amount: str,
    ref: str,
    detail: str = '{"cost_known": true, "acquired_known": true}',
) -> None:
    conn.execute(
        """
        INSERT INTO ledger_events (
            event_type, account_id, instrument_id, trade_date, settle_date,
            quantity, price, amount, fees, currency, source_kind, dedup_key,
            occurrence_index, detail, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '0', 'INR', 'manual', ?, 0, ?, ?)
        """,
        (event_type, acc_id, inst_id, trade_date, trade_date, qty, price, amount, ref, detail, trade_date),
    )


def test_worked_example_rest_mcp_period_independence_and_excluded_holdings(tmp_path: Path) -> None:
    """Worked example:
    - 2024-01-01: buy ₹1,00,000 when Nifty 50 TRI = 100.00 -> 1,000.0000 units
    - 2025-01-01: buy ₹50,000  when Nifty 50 TRI = 125.00 ->   400.0000 units (1,400 total)
    - 2026-01-01: Nifty 50 TRI = 150.00 -> simulated value = ₹2,10,000.00
    - Counted holding worth ₹2,25,000.00 -> ₹15,000.00 ahead of Nifty 50
    - Uncosted holding worth ₹50,000.00 is excluded from XIRR AND counted_value.
    """
    cfg, conn = fresh_db(tmp_path)
    try:
        today = date(2026, 1, 1)
        with write_tx(conn):
            acc = _seed_pan_and_account(conn)
            eq = _add_inst(conn, "equity", "INE000A01011", "ACME", "Acme Ltd")
            unk = _add_inst(conn, "equity", "INE000A01029", "UNKN", "Unknown Cost Ltd")
            bench = _add_inst(conn, "benchmark", "BENCHMARK:NIFTY50", "NIFTY50", "Nifty 50")

            _add_ev(conn, acc, eq, "BUY", "2024-01-01", "1000", "100", "100000", "b1")
            _add_ev(conn, acc, eq, "BUY", "2025-01-01", "500", "100", "50000", "b2")
            _add_price(conn, eq, "2026-01-01", "150.00")

            # Uncosted holding: in net worth, excluded from XIRR & If invested in Nifty 50.
            _add_ev(
                conn, acc, unk, "OPENING_LOT", "2024-06-01", "100", "0", "0", "u1",
                detail='{"cost_known": false, "acquired_known": false}',
            )
            _add_price(conn, unk, "2026-01-01", "500.00")

            _add_price(conn, bench, "2024-01-01", "100.00", source=TRI_SOURCE)
            _add_price(conn, bench, "2025-01-01", "125.00", source=TRI_SOURCE)
            _add_price(conn, bench, "2026-01-01", "150.00", source=TRI_SOURCE)

        ledger = load_ledger(conn, as_of=today)
        ov_all = compute_overview(ledger, conn, cfg, pan=None, bucket="all", period="ALL", today=today)
        ov_1y = compute_overview(ledger, conn, cfg, pan=None, bucket="all", period="1Y", today=today)

        assert ov_all.net_worth == "275000.00"
        be = ov_all.benchmark_equivalent
        assert be.simulated_value == "210000.00"
        assert be.counted_value == "225000.00"
        assert be.diff_amount == "15000.00"
        assert be.benchmark_annualised is True
        assert be.benchmark_xirr_pct is not None
        assert be.reason_code is None
        # Chart period does not alter all-history If invested in Nifty 50.
        assert ov_1y.benchmark_equivalent == be

        # MCP matches core at exact historical as_of.
        mcp_ov = mcp_call(cfg, "get_overview", {"as_of": today.isoformat()})
        assert mcp_ov["benchmark_equivalent"]["simulated_value"] == "210000.00"
        assert mcp_ov["benchmark_equivalent"]["counted_value"] == "225000.00"
        assert mcp_ov["benchmark_equivalent"]["diff_amount"] == "15000.00"
        assert mcp_ov["benchmark_equivalent"]["benchmark_xirr_pct"] == be.benchmark_xirr_pct

        # REST (/api/overview uses today_ist) matches simulated/counted/diff when today's prices exist.
        from chavanni.core.clock import today_ist

        live_today = today_ist().isoformat()
        with write_tx(conn):
            _add_price(conn, eq, live_today, "150.00")
            _add_price(conn, unk, live_today, "500.00")
            _add_price(conn, bench, live_today, "150.00", source=TRI_SOURCE)
        client = client_for(cfg, conn)
        api_ov = client.get("/api/overview?period=1Y").json()
        assert api_ov["benchmark_equivalent"]["simulated_value"] == "210000.00"
        assert api_ov["benchmark_equivalent"]["counted_value"] == "225000.00"
        assert api_ov["benchmark_equivalent"]["diff_amount"] == "15000.00"
    finally:
        conn.close()


def test_benchmark_equivalent_unknown_cases_and_same_day_ordering(tmp_path: Path) -> None:
    """Covers 15-day step-back, missing flow/end price, negative units recovery, price-index-only, same-day buy+sell."""
    _cfg, conn = fresh_db(tmp_path)
    try:
        with write_tx(conn):
            bench = _add_inst(conn, "benchmark", "BENCHMARK:NIFTY50", "NIFTY50", "Nifty 50")
            _add_price(conn, bench, "2024-01-01", "100.00", source=TRI_SOURCE)
            _add_price(conn, bench, "2024-06-01", "120.00", source=TRI_SOURCE)
            _add_price(conn, bench, "2024-06-16", "130.00", source=TRI_SOURCE)

        ledger = load_ledger(conn, as_of=date(2024, 6, 16))

        # 15-day step-back boundary: 2024-01-16 (15 days after 2024-01-01) works; 2024-01-17 fails.
        ok_15 = benchmark_equivalent(
            ledger,
            [(date(2024, 1, 16), Decimal("-10000"))],
            Decimal("13000"),
            cutoff=date(2024, 6, 16),
        )
        assert ok_15.simulated_value == Decimal("13000.00")
        assert ok_15.reason_code is None

        miss_16 = benchmark_equivalent(
            ledger,
            [(date(2024, 1, 17), Decimal("-10000"))],
            Decimal("13000"),
            cutoff=date(2024, 6, 16),
        )
        assert miss_16.simulated_value is None
        assert miss_16.reason_code == "missing_flow_price"
        assert "15 days" in (miss_16.reason or "")

        # Pre-history cashflow before 2024-01-01.
        pre = benchmark_equivalent(
            ledger,
            [(date(2023, 12, 1), Decimal("-10000"))],
            Decimal("13000"),
            cutoff=date(2024, 6, 16),
        )
        assert pre.simulated_value is None
        assert pre.reason_code == "missing_flow_price"

        # End date with no TRI price within 15 days.
        end_miss = benchmark_equivalent(
            ledger,
            [(date(2024, 1, 1), Decimal("-10000"))],
            Decimal("13000"),
            cutoff=date(2024, 7, 10),
        )
        assert end_miss.simulated_value is None
        assert end_miss.reason_code == "missing_end_price"

        # Simulated units dip below zero on 2024-06-01, even though a larger buy on 2024-06-16 recovers it.
        neg = benchmark_equivalent(
            ledger,
            [
                (date(2024, 1, 1), Decimal("-10000")),   # +100 units
                (date(2024, 6, 1), Decimal("15000")),    # -125 units -> -25 units!
                (date(2024, 6, 16), Decimal("-10000")),  # +76.92 units -> +51.92 units
            ],
            Decimal("10000"),
            cutoff=date(2024, 6, 16),
        )
        assert neg.simulated_value is None
        assert neg.reason_code == "negative_units"

        # Same-day buy + sell processes inflow first so units stay >= 0.
        same_day = benchmark_equivalent(
            ledger,
            [
                (date(2024, 1, 1), Decimal("5000")),
                (date(2024, 1, 1), Decimal("-10000")),
            ],
            Decimal("6500"),
            cutoff=date(2024, 6, 16),
        )
        assert same_day.simulated_value == Decimal("6500.00")
        assert same_day.diff_amount == Decimal("0.00")
        assert same_day.reason_code is None

        # Recent price index without dividends when TRI is stale > 15 days.
        with write_tx(conn):
            _add_price(conn, bench, "2024-07-10", "24000.00", source=PRICE_INDEX_SOURCE)
        ledger_pi = load_ledger(conn, as_of=date(2024, 7, 10))
        pi_stale = benchmark_equivalent(
            ledger_pi,
            [(date(2024, 1, 1), Decimal("-10000"))],
            Decimal("13000"),
            cutoff=date(2024, 7, 10),
        )
        assert pi_stale.simulated_value is None
        assert pi_stale.reason_code == "price_index_only"

        # Only price index exists (no TRI rows at all).
        with write_tx(conn):
            conn.execute("DELETE FROM prices WHERE instrument_id = ? AND source = ?", (bench, TRI_SOURCE))
        ledger_only_pi = load_ledger(conn, as_of=date(2024, 7, 10))
        only_pi = benchmark_equivalent(
            ledger_only_pi,
            [(date(2024, 1, 1), Decimal("-10000"))],
            Decimal("13000"),
            cutoff=date(2024, 7, 10),
        )
        assert only_pi.simulated_value is None
        assert only_pi.reason_code == "price_index_only"
    finally:
        conn.close()


def test_demo_seed_computes_benchmark_equivalent(tmp_path: Path) -> None:
    """Sample data extends Nifty 50 TRI back before 2017-06-15 so demo shows the comparison."""
    cfg, conn = fresh_db(tmp_path)
    try:
        seed_demo_data(conn)
        today = date(2026, 12, 30)
        ledger = load_ledger(conn, as_of=today)
        ov = compute_overview(ledger, conn, cfg, pan=None, bucket="all", period="ALL", today=today)
        be = ov.benchmark_equivalent
        assert be.reason_code is None, be.reason
        assert be.simulated_value is not None
        assert be.benchmark_xirr_pct is not None
        assert be.diff_amount is not None
    finally:
        conn.close()


def test_benchmark_equivalent_review_edge_cases(tmp_path: Path) -> None:
    """Covers PR #590 review cases: full-withdrawal rounding noise, zero-balance XIRR, and missing counted value."""
    cfg, conn = fresh_db(tmp_path)
    try:
        with write_tx(conn):
            acc = _seed_pan_and_account(conn)
            sold = _add_inst(conn, "equity", "INE000A01037", "SOLD", "Sold Ltd")
            unpriced = _add_inst(conn, "equity", "INE000A01045", "NOPX", "No Price Ltd")
            bench = _add_inst(conn, "benchmark", "BENCHMARK:NIFTY50", "NIFTY50", "Nifty 50")

            _add_price(conn, bench, "2024-01-01", "100.00", source=TRI_SOURCE)
            _add_price(conn, bench, "2025-01-01", "110.00", source=TRI_SOURCE)
            _add_price(conn, bench, "2025-01-02", "30010.00", source=TRI_SOURCE)
            _add_price(conn, bench, "2025-01-03", "30010.00", source=TRI_SOURCE)
            _add_price(conn, bench, "2025-01-04", "30010.00", source=TRI_SOURCE)

            # 1. Full withdrawal at TRI 30,010 (both same-day and cross-day) must not trigger negative_units,
            #    while a real ₹0.01 overdraft still does.
            ledger_round = load_ledger(conn, as_of=date(2025, 1, 4))
            same_day_full = benchmark_equivalent(
                ledger_round,
                [
                    (date(2025, 1, 2), Decimal("-10000")),
                    (date(2025, 1, 2), Decimal("-5000")),
                    (date(2025, 1, 2), Decimal("15000")),
                    (date(2025, 1, 3), Decimal("-10000")),
                ],
                Decimal("10000"),
                cutoff=date(2025, 1, 4),
            )
            assert same_day_full.reason_code is None
            assert same_day_full.simulated_value == Decimal("10000.00")

            cross_day_full = benchmark_equivalent(
                ledger_round,
                [
                    (date(2025, 1, 2), Decimal("-10000")),
                    (date(2025, 1, 2), Decimal("-5000")),
                    (date(2025, 1, 3), Decimal("15000")),
                    (date(2025, 1, 4), Decimal("-10000")),
                ],
                Decimal("10000"),
                cutoff=date(2025, 1, 4),
            )
            assert cross_day_full.reason_code is None
            assert cross_day_full.simulated_value == Decimal("10000.00")

            real_overdraft = benchmark_equivalent(
                ledger_round,
                [
                    (date(2025, 1, 2), Decimal("-10000")),
                    (date(2025, 1, 2), Decimal("-5000")),
                    (date(2025, 1, 3), Decimal("15000.01")),
                    (date(2025, 1, 4), Decimal("-10000")),
                ],
                Decimal("10000"),
                cutoff=date(2025, 1, 4),
            )
            assert real_overdraft.reason_code == "negative_units"
            assert real_overdraft.simulated_value is None

            # 2. Everything sold and simulated balance is 0 -> still computes benchmark XIRR from cashflows.
            _add_ev(conn, acc, sold, "BUY", "2024-01-01", "100", "100", "10000", "s1")
            _add_ev(conn, acc, sold, "SELL", "2025-01-01", "100", "110", "11000", "s2")
            ov_sold = compute_overview(
                load_ledger(conn, as_of=date(2025, 1, 1)),
                conn,
                cfg,
                pan=None,
                bucket="all",
                period="ALL",
                today=date(2025, 1, 1),
            )
            assert ov_sold.xirr_pct == "10.0"
            be_sold = ov_sold.benchmark_equivalent
            assert be_sold.reason_code is None
            assert be_sold.simulated_value == "0.00"
            assert be_sold.counted_value == "0.00"
            assert be_sold.diff_amount == "0.00"
            assert be_sold.benchmark_xirr_pct == "10.0"

            # 3. Cashflows exist, but another holding has no price (counted_value is None) ->
            #    must NOT return no_cashflows (which hides the line); show — with a reason instead.
            _add_ev(conn, acc, unpriced, "BUY", "2024-06-01", "10", "100", "1000", "u1")
            ov_missing = compute_overview(
                load_ledger(conn, as_of=date(2025, 1, 1)),
                conn,
                cfg,
                pan=None,
                bucket="all",
                period="ALL",
                today=date(2025, 1, 1),
            )
            assert ov_missing.xirr_pct == "10.0"
            be_missing = ov_missing.benchmark_equivalent
            assert be_missing.reason_code == "counted_value_missing"
            assert be_missing.reason_code != "no_cashflows"
            assert be_missing.simulated_value is None
            assert be_missing.reason

            # True empty cashflows still return no_cashflows (so UI hides the line).
            empty = benchmark_equivalent(ledger_round, [], None, cutoff=date(2025, 1, 4))
            assert empty.reason_code == "no_cashflows"
    finally:
        conn.close()
