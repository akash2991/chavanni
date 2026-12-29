"""Tests for annual_cashflows, cashflow_notes, and monthly parity on Overview (issue #525)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from chavanni.core.analytics.overview import compute_overview
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx
from chavanni.core.db.migrate import migrate
from chavanni.core.ledger.engine import load_ledger
from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name

PAN_A = "ABCDE1234F"
PAN_B = "FGHIJ5678K"


def _setup(tmp_path: Path):
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    return cfg, conn


def _add_pan(conn, pan: str, label: str, primary: int = 0) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO pans (pan, label, is_primary, created_at) VALUES (?, ?, ?, '2020-01-01')",
        (pan, label, primary),
    )


def _add_account(
    conn,
    *,
    kind: str = "demat",
    institution: str = "Broker",
    external_id: str = "ACC1",
    pan: str = PAN_A,
    status: str = "active",
    superseded_by: int | None = None,
) -> int:
    return int(
        conn.execute(
            "INSERT INTO accounts (kind, institution, external_id, owner_pan, status, superseded_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, '2020-01-01')",
            (kind, institution, external_id, pan, status, superseded_by),
        ).lastrowid
    )


def _add_inst(
    conn,
    *,
    kind: str = "equity",
    isin: str | None = "INE002A01018",
    ticker: str | None = "SAMPLE",
    name: str = "Sample Share",
    currency: str = "INR",
    metadata: dict | None = None,
) -> int:
    return int(
        conn.execute(
            "INSERT INTO instruments (kind, isin, ticker, name, currency, metadata) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (kind, isin, ticker, name, currency, json.dumps(metadata or {})),
        ).lastrowid
    )


def _add_ev(
    conn,
    *,
    event_type: str,
    account_id: int,
    instrument_id: int,
    trade_date: str,
    quantity: str,
    price: str = "100",
    amount: str = "1000",
    fees: str = "0",
    currency: str = "INR",
    ref: str,
    detail: dict | None = None,
) -> int:
    return int(
        conn.execute(
            """
            INSERT INTO ledger_events (
                event_type, account_id, instrument_id, trade_date, settle_date,
                quantity, price, amount, fees, currency, source_kind, dedup_key,
                occurrence_index, detail, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', ?, 0, ?, '2020-01-01')
            """,
            (
                event_type,
                account_id,
                instrument_id,
                trade_date,
                trade_date,
                quantity,
                price,
                amount,
                fees,
                currency,
                ref,
                json.dumps(detail or {}),
            ),
        ).lastrowid
    )


def test_annual_cashflows_groups_indian_fys_continuously_and_matches_monthly_parity(
    tmp_path: Path,
) -> None:
    cfg, conn = _setup(tmp_path)
    try:
        with write_tx(conn):
            _add_pan(conn, PAN_A, "Primary", 1)
            acc = _add_account(conn)
            sup_target = _add_account(conn, external_id="ACC2")
            superseded_acc = _add_account(
                conn, external_id="ACC-OLD", status="active", superseded_by=sup_target
            )
            eq = _add_inst(conn)
            sgb = _add_inst(conn, kind="sgb", isin=None, ticker="SGB1", name="Sample SGB")
            us = _add_inst(
                conn,
                kind="equity",
                isin=None,
                ticker="ACME",
                name="ACME Corp",
                currency="USD",
                metadata={"indian_listed": False},
            )
            conn.execute(
                "INSERT INTO fx_rates (base, quote, as_of, source, rate) VALUES ('USD', 'INR', '2026-04-30', 'manual', '85.00')"
            )
            # FY 2023-24 boundary: 2024-03-31
            _add_ev(conn, event_type="BUY", account_id=acc, instrument_id=eq, trade_date="2024-03-31", quantity="10", amount="1000", fees="5", ref="b1")
            # FY 2024-25 boundary: 2024-04-01
            _add_ev(conn, event_type="BUY", account_id=acc, instrument_id=eq, trade_date="2024-04-01", quantity="5", amount="500", fees="0", ref="b2")
            # FY 2025-26 intentionally empty (gap FY must appear as 0.00).
            # FY 2026-27 (current as of 2026-12-20): DIVIDEND, SGB INTEREST, RSU_VEST
            _add_ev(conn, event_type="DIVIDEND", account_id=acc, instrument_id=eq, trade_date="2026-05-10", quantity="0", price="0", amount="100", fees="0", ref="d1")
            _add_ev(conn, event_type="INTEREST", account_id=acc, instrument_id=sgb, trade_date="2026-06-15", quantity="0", price="0", amount="250", fees="0", ref="i1")
            _add_ev(conn, event_type="RSU_VEST", account_id=acc, instrument_id=us, trade_date="2026-05-01", quantity="2", price="10", amount="20", fees="0", currency="USD", ref="r1")
            # Superseded account (status='active', superseded_by set) must be excluded.
            _add_ev(conn, event_type="BUY", account_id=superseded_acc, instrument_id=eq, trade_date="2026-07-01", quantity="100", amount="99999", fees="0", ref="sup1")

        today = date(2026, 12, 20)
        ledger = load_ledger(conn, as_of=today)
        ov = compute_overview(ledger, conn, cfg, pan=None, bucket="all", period="ALL", today=today)
        by_fy = {y.fy: y for y in ov.annual_cashflows}
        assert list(by_fy) == ["2023-24", "2024-25", "2025-26", "2026-27"]
        assert by_fy["2023-24"].inflow == "1005.00"
        assert by_fy["2023-24"].is_current is False
        assert by_fy["2024-25"].inflow == "500.00"
        assert (by_fy["2025-26"].inflow, by_fy["2025-26"].outflow, by_fy["2025-26"].net) == (
            "0.00",
            "0.00",
            "0.00",
        )
        assert by_fy["2026-27"].is_current is True
        # Exact parity: all events in FY 2026-27 (Apr–Dec 2026) are also in the last 12M window.
        fy26_months = [m for m in ov.monthly_cashflows if m.month_key >= "2026-04"]
        assert sum((Decimal(m.inflow) for m in fy26_months), Decimal("0")) == Decimal(
            by_fy["2026-27"].inflow
        )
        assert sum((Decimal(m.outflow) for m in fy26_months), Decimal("0")) == Decimal(
            by_fy["2026-27"].outflow
        )
        assert by_fy["2026-27"].outflow == "350.00"
        # RSU_VEST: 20 USD * 85 = 1700 INR; superseded BUY (99999) is excluded.
        assert by_fy["2026-27"].inflow == "1700.00"
    finally:
        conn.close()


def test_annual_cashflows_marks_unclear_fys_and_surfaces_scope_notes(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    try:
        with write_tx(conn):
            _add_pan(conn, PAN_A, "A", 1)
            _add_pan(conn, PAN_B, "B", 0)
            acc_a = _add_account(conn, external_id="ACCA", pan=PAN_A)
            acc_b = _add_account(conn, external_id="ACCB", pan=PAN_B)
            acc_c = _add_account(conn, external_id="ACCC", pan=PAN_B)
            eq_gift = _add_inst(conn, isin="INE002A01018", ticker="GIFT", name="Gift Share")
            eq_cost = _add_inst(conn, isin="INE009A01021", ticker="COST", name="Cost Share")
            eq_out = _add_inst(conn, isin="INE467B01029", ticker="OUT", name="Out Share")
            eq_fx = _add_inst(
                conn,
                isin=None,
                ticker="FXS",
                name="FX Share",
                currency="USD",
                metadata={"indian_listed": False},
            )
            fd_sum = _add_inst(
                conn,
                kind="fixed_deposit",
                isin=None,
                ticker="FD1",
                name="Summary FD",
                metadata={"fixed_deposit": {"tracking": "summary"}},
            )
            ppf = _add_inst(conn, kind="ppf", isin=None, ticker="PPF1", name="Sample PPF")
            acc_fi = _add_account(conn, kind="fixed_income", external_id="FI1", pan=PAN_A)

            # FY 2022-23: known purchase date, unknown cost inflow (cost_known=False, acquired_known=True)
            _add_ev(
                conn,
                event_type="OPENING_LOT",
                account_id=acc_a,
                instrument_id=eq_cost,
                trade_date="2022-07-01",
                quantity="10",
                price="0",
                amount="0",
                ref="kc1",
                detail={"acquired_known": True, "cost_known": False},
            )
            # FY 2023-24: unvalued TRANSFER_OUT (zero amount) + unpriced market sale
            _add_ev(
                conn,
                event_type="TRANSFER_OUT",
                account_id=acc_a,
                instrument_id=eq_out,
                trade_date="2023-08-15",
                quantity="-5",
                price="0",
                amount="0",
                ref="to1",
            )
            _add_ev(
                conn,
                event_type="TRANSFER_OUT",
                account_id=acc_a,
                instrument_id=eq_out,
                trade_date="2023-09-10",
                quantity="-2",
                price="0",
                amount="0",
                ref="ms1",
                detail={"depository_txn": True, "narration": "BY MARKET SALE ON NSE"},
            )
            # FY 2019-20: missing FX rate (before bundled rates start in 2020)
            _add_ev(
                conn,
                event_type="BUY",
                account_id=acc_a,
                instrument_id=eq_fx,
                trade_date="2019-11-05",
                quantity="1",
                price="100",
                amount="100",
                currency="USD",
                ref="fx1",
            )
            # FY 2025-26: ambiguous family transfer (two debits and two credits with unequal totals)
            _add_ev(conn, event_type="BUY", account_id=acc_a, instrument_id=eq_gift, trade_date="2025-01-10", quantity="200", price="100", amount="20000", ref="gb1")
            _add_ev(conn, event_type="TRANSFER_OUT", account_id=acc_a, instrument_id=eq_gift, trade_date="2026-03-10", quantity="120", price="100", amount="12000", ref="gt1")
            _add_ev(conn, event_type="TRANSFER_OUT", account_id=acc_b, instrument_id=eq_gift, trade_date="2026-03-10", quantity="80", price="100", amount="8000", ref="gt2")
            _add_ev(conn, event_type="TRANSFER_IN", account_id=acc_b, instrument_id=eq_gift, trade_date="2026-03-10", quantity="100", price="100", amount="10000", ref="gt3")
            _add_ev(conn, event_type="TRANSFER_IN", account_id=acc_c, instrument_id=eq_gift, trade_date="2026-03-10", quantity="70", price="100", amount="7000", ref="gt4")
            # Unknown purchase date OPENING_LOT in FY 2026-27: must NOT blame FY 2026-27!
            _add_ev(
                conn,
                event_type="OPENING_LOT",
                account_id=acc_a,
                instrument_id=eq_cost,
                trade_date="2026-10-01",
                quantity="5",
                price="0",
                amount="0",
                ref="ud1",
                detail={"acquired_known": False, "cost_known": False},
            )
            # Summary FD (tracking='summary'): must NOT add 50000 to FY 2026-27 inflows!
            _add_ev(
                conn,
                event_type="OPENING_LOT",
                account_id=acc_fi,
                instrument_id=fd_sum,
                trade_date="2026-10-01",
                quantity="1",
                price="50000",
                amount="50000",
                ref="fd1",
                detail={},
            )
            # Unplaced PPF stated balance via VALUATION exceeding recorded contributions
            _add_ev(
                conn,
                event_type="CONTRIBUTION",
                account_id=acc_fi,
                instrument_id=ppf,
                trade_date="2026-04-10",
                quantity="1",
                price="1000",
                amount="1000",
                ref="ppf1",
            )
            _add_ev(
                conn,
                event_type="VALUATION",
                account_id=acc_fi,
                instrument_id=ppf,
                trade_date="2026-10-01",
                quantity="1",
                price="5000",
                amount="5000",
                ref="ppf-val1",
            )

        sess = create_session(conn, scope="full")
        today = date(2026, 12, 20)
        ledger = load_ledger(conn, as_of=today)
        ov = compute_overview(ledger, conn, cfg, pan=None, bucket="all", period="ALL", today=today)
        by_fy = {y.fy: y for y in ov.annual_cashflows}

        assert by_fy["2019-20"].unclear is True
        assert "exchange rate is missing" in (by_fy["2019-20"].note or "")
        assert by_fy["2022-23"].unclear is True
        assert "no known cost" in (by_fy["2022-23"].note or "")
        assert by_fy["2023-24"].unclear is True
        assert "no known value" in (by_fy["2023-24"].note or "")
        assert by_fy["2025-26"].unclear is True
        assert "family members" in (by_fy["2025-26"].note or "")
        # Unknown purchase-date lot must NOT blame FY 2026-27; it surfaces in cashflow_notes instead.
        assert by_fy["2026-27"].unclear is False
        # Summary FD (50000) must NOT be counted as FY 2026-27 inflow; only PPF contribution (1000) counts.
        assert by_fy["2026-27"].inflow == "1000.00"

        notes_text = "\n".join(ov.cashflow_notes)
        assert "unknown purchase date" in notes_text
        assert "summary fixed deposit" in notes_text
        assert "provident fund" in notes_text

        # API exposes the same fields.
        app = create_app(cfg)
        client = TestClient(app, base_url="https://localhost")
        client.cookies.set(session_cookie_name(cfg), sess.session_id)
        api_ov = client.get("/api/overview").json()
        assert len(api_ov["annual_cashflows"]) >= 4
        assert api_ov["cashflow_notes"]
    finally:
        conn.close()
