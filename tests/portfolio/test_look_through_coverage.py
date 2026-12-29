"""Issue #19: look-through coverage, ETF look-through and single-stock warning.

All PANs, names and numbers here are made up.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from chavanni.core import clock
from chavanni.core.analytics.lookthrough import compute_look_through, lookthrough_payload
from chavanni.core.analytics.risk_notes import compute_risk_notes
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.pans import pan_ids
from tests.support.app import client_for as _client
from tests.support.app import fresh_db as _setup
from tests.support.app import mcp_call as _mcp

PAN_A = "QQQQQ1111Q"  # allow-listed made-up sample PAN
PAN_B = "WWWWW1234W"  # allow-listed made-up sample PAN
TODAY = date(2026, 12, 15)

HDFC = "INE040A01034"
INFY = "INE009A01021"
RELIANCE = "INE002A01018"
TCS = "INE467B01029"
ITC = "INE154A01025"


@pytest.fixture(autouse=True)
def _pinned_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = datetime.combine(TODAY, datetime.min.time(), tzinfo=UTC).replace(hour=6)
    monkeypatch.setattr(clock, "now_utc", lambda: fixed)


def _pan(conn: sqlite3.Connection, pan: str = PAN_A, label: str = "Sample") -> None:
    with write_tx(conn):
        conn.execute(
            "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, ?, ?, ?)",
            (pan, label, 1 if pan == PAN_A else 0, TODAY.isoformat()),
        )


def _account(
    conn: sqlite3.Connection,
    pan: str = PAN_A,
    external_id: str = "ACC-1",
    *,
    kind: str = "broker",
    institution: str = "Sample Broker",
) -> int:
    with write_tx(conn):
        return int(
            conn.execute(
                "INSERT INTO accounts (kind, institution, external_id, owner_pan, holding_pattern, status, created_at) "
                "VALUES (?, ?, ?, ?, 'single', 'active', ?)",
                (kind, institution, external_id, pan, TODAY.isoformat()),
            ).lastrowid
        )


def _inst(
    conn: sqlite3.Connection,
    *,
    kind: str = "equity",
    isin: str | None = "INE000A01001",
    name: str = "Sample Share",
    ticker: str | None = None,
    amfi_code: str | None = None,
    category: str | None = None,
    sub_category: str | None = None,
) -> int:
    with write_tx(conn):
        return int(
            conn.execute(
                "INSERT INTO instruments (kind, isin, amfi_code, ticker, name, category, sub_category, currency) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'INR')",
                (kind, isin, amfi_code, ticker, name, category, sub_category),
            ).lastrowid
        )


_DEDUP = 0


def _event(
    conn: sqlite3.Connection,
    acc: int,
    inst: int,
    qty: str,
    price: str | None = None,
    *,
    event_type: str = "BUY",
    on: str = "2025-01-10",
    amount: str | None = None,
) -> None:
    global _DEDUP
    _DEDUP += 1
    px = price or "0"
    amt = amount or str(Decimal(qty) * Decimal(px))
    with write_tx(conn):
        conn.execute(
            "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, price, amount, fees, currency, source_kind, dedup_key, occurrence_index, detail, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, '0', 'INR', 'manual', ?, 0, '{}', ?)",
            (event_type, acc, inst, on, qty, px, amt, f"k-{_DEDUP}", f"{TODAY.isoformat()}T00:00:00+00:00"),
        )


def _price(conn: sqlite3.Connection, inst: int, px: str, on: date = TODAY) -> None:
    with write_tx(conn):
        conn.execute(
            "INSERT OR REPLACE INTO prices (instrument_id, as_of, source, price, prev_close, currency) "
            "VALUES (?, ?, ?, ?, NULL, 'INR')",
            (inst, on.isoformat(), "nse_bhavcopy", px),
        )


def _disclosure(
    conn: sqlite3.Connection,
    scheme_id: int,
    rows: list[tuple[str, str, str] | tuple[str, str, str, str]],
    *,
    month: str = "2026-12",
    source: str = "test",
    asset_type: str = "equity",
    hedged: bool = False,
) -> None:
    with write_tx(conn):
        for item in rows:
            if len(item) == 4:
                isin, name, weight, row_asset_type = item
            else:
                isin, name, weight = item
                row_asset_type = asset_type
            conn.execute(
                "INSERT INTO mf_portfolio_holdings "
                "(scheme_id, month, holding_isin, holding_name, weight, asset_type, sector, market_cap, is_hedged, source) "
                "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)",
                (scheme_id, month, isin, name, weight, row_asset_type, 1 if hedged else 0, source),
            )


def _sync_feed(tmp_path: Path, schemes: list[tuple[str, str, str, str]], rows: list[tuple[object, ...]]) -> Path:
    """Write a captn3m0-schema portfolio db.zst and return its path (local feed for sync tests)."""
    import zstandard as zstd

    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "ext_port.db"
    zst_path = tmp_path / "portfolio.db.zst"
    ext = sqlite3.connect(str(db_path))
    ext.execute("CREATE TABLE schemes (scheme_id TEXT PRIMARY KEY, amc TEXT, name TEXT, isin TEXT)")
    ext.execute(
        "CREATE TABLE holdings (scheme_id TEXT, period TEXT, as_on TEXT, section TEXT, subsection TEXT, "
        "name TEXT, isin TEXT, industry_rating TEXT, quantity REAL, market_value_lakh REAL, pct_nav, ytm REAL)"
    )
    ext.executemany("INSERT INTO schemes VALUES (?, ?, ?, ?)", schemes)
    ext.executemany("INSERT INTO holdings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    ext.commit()
    ext.close()
    zst_path.write_bytes(zstd.ZstdCompressor().compress(db_path.read_bytes()))
    return zst_path


def _report(conn: sqlite3.Connection, pan: str | None = PAN_A, bucket: str | None = None):
    ledger = load_ledger(conn, as_of=TODAY)
    if pan is None:
        return compute_look_through(ledger, bucket=bucket)
    return compute_look_through(ledger, pan=pan, bucket=bucket)


def _uncovered_by_name(lt) -> dict[str, Any]:
    return {u.name: u for u in lt.uncovered_holdings}


# ----------------------------------------------------------------------------------------------
# Done when: coverage adds up, uncovered reasons listed, API/MCP/page same numbers
# ----------------------------------------------------------------------------------------------


def test_coverage_adds_up_with_every_uncovered_reason_and_pan_scope(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    stock_acc = _account(conn, external_id="STK-1", kind="demat")
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")

    hdfc = _inst(conn, isin=HDFC, name="HDFC Bank Ltd", ticker="HDFCBANK")
    _event(conn, stock_acc, hdfc, "10")
    _price(conn, hdfc, "100")  # 1000 covered

    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A01001", name="Sample Flexi Cap Fund - Direct Growth",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, fund, "10")
    _price(conn, fund, "100")  # 1000 covered: 60% HDFC, 30% INFY, 10% listed debt
    _disclosure(
        conn,
        fund,
        [(HDFC, "HDFC Bank Ltd", "60"), (INFY, "Infosys Ltd", "30"), ("", "Listed Cash", "10", "debt")],
    )

    gold = _inst(
        conn, kind="etf", isin="INF000A01002", name="Sample Gold ETF", ticker="GOLDBEES",
        category="Exchange Traded Funds (ETFs)", sub_category="Gold ETF",
    )
    _event(conn, stock_acc, gold, "10")
    _price(conn, gold, "50")  # 500 uncovered not equity (gold)

    debt = _inst(
        conn, kind="etf", isin="INF000A01003", name="Sample Debt ETF", ticker="LIQUIDBEES",
        category="Exchange Traded Funds (ETFs)", sub_category="Debt ETF",
    )
    _event(conn, stock_acc, debt, "10")
    _price(conn, debt, "50")  # 500 uncovered not equity (debt)

    nifty = _inst(
        conn, kind="etf", isin="INF000A01004", name="Sample Nifty BeES", ticker="NIFTYBEES",
        category="Exchange Traded Funds (ETFs)", sub_category="Equity ETF",
    )
    _event(conn, stock_acc, nifty, "10")
    _price(conn, nifty, "100")  # 1000 uncovered no disclosure

    mystery = _inst(
        conn, kind="mutual_fund", isin="INF000A01005", name="Mystery Opportunities Fund",
        category=None, sub_category=None,
    )
    _event(conn, mf_acc, mystery, "10")
    _price(conn, mystery, "100")  # 1000 uncovered unknown class

    stale = _inst(
        conn, kind="mutual_fund", isin="INF000A01006", name="Old Disclosure Fund",
        category="Equity Scheme", sub_category="Large Cap Fund",
    )
    _event(conn, mf_acc, stale, "10")
    _price(conn, stale, "100")  # 1000 uncovered disclosure too old
    _disclosure(conn, stale, [(HDFC, "HDFC Bank Ltd", "80")], month="2026-09")

    bad = _inst(
        conn, kind="mutual_fund", isin="INF000A01007", name="Broken Weights Fund",
        category="Equity Scheme", sub_category="Mid Cap Fund",
    )
    _event(conn, mf_acc, bad, "10")
    _price(conn, bad, "100")  # 1000 uncovered disclosure untrusted
    _disclosure(conn, bad, [(HDFC, "HDFC Bank Ltd", "90"), (INFY, "Infosys Ltd", "30")])

    unpriced = _inst(conn, isin=TCS, name="TCS Ltd", ticker="TCS")
    _event(conn, stock_acc, unpriced, "5")  # no price

    sgb = _inst(conn, kind="sgb", isin="IN0020200153", name="Sovereign Gold Bond", ticker="SGB")
    _event(conn, stock_acc, sgb, "2")
    _price(conn, sgb, "5000")  # outside the look-through base

    lt = _report(conn)
    assert lt.total_value == Decimal("7000.00")
    assert lt.covered_value == Decimal("2000.00")
    assert lt.uncovered_value == Decimal("5000.00")
    assert lt.covered_value + lt.uncovered_value == lt.total_value
    assert lt.coverage_pct == Decimal("28.6")
    assert lt.not_in_shares_value == Decimal("100.00")

    stocks = {u.isin: u for u in lt.underlying_stocks}
    assert set(stocks) == {HDFC, INFY}
    assert stocks[HDFC].direct_value == Decimal("1000.00")
    assert stocks[HDFC].fund_value == Decimal("600.00")
    assert stocks[HDFC].total_value == Decimal("1600.00")
    assert stocks[INFY].fund_value == Decimal("300.00")
    assert sum(u.total_value for u in lt.underlying_stocks) + lt.not_in_shares_value == lt.covered_value

    unc = _uncovered_by_name(lt)
    assert unc["Sample Gold ETF"].reason_code == "not_equity"
    assert unc["Sample Gold ETF"].asset_class == "gold"
    assert unc["Sample Debt ETF"].reason_code == "not_equity"
    assert unc["Sample Debt ETF"].asset_class == "debt"
    assert unc["Sample Nifty BeES"].reason_code == "no_disclosure"
    assert unc["Sample Nifty BeES"].value == Decimal("1000.00")
    assert unc["Mystery Opportunities Fund"].reason_code == "unknown_class"
    assert unc["Old Disclosure Fund"].reason_code == "disclosure_stale"
    assert unc["Old Disclosure Fund"].disclosure_month == "2026-09"
    assert unc["Broken Weights Fund"].reason_code == "disclosure_invalid"
    assert unc["TCS Ltd"].reason_code == "price_missing"
    assert unc["TCS Ltd"].value is None
    assert "Sovereign Gold Bond" not in unc

    assert lt.coverage_quality.state == "incomplete"
    codes = {r.code for r in lt.coverage_quality.reasons}
    assert {"not_equity", "no_disclosure", "unknown_class", "disclosure_stale", "disclosure_invalid", "price_missing"} <= codes
    assert all(u.total_pct <= Decimal("100.0") for u in lt.underlying_stocks)
    assert lt.coverage_pct <= Decimal("100.0")

    with _client(cfg, conn) as client:
        pid = pan_ids(conn)[PAN_A]
        api = client.get(f"/api/analytics/look-through?pan_id={pid}").json()
        assert api["total_value"] == "7000.00"
        assert api["covered_value"] == "2000.00"
        assert api["uncovered_value"] == "5000.00"
        assert api["coverage_pct"] == "28.6"
        assert api["not_in_shares_value"] == "100.00"
        assert api["coverage_quality"]["state"] == "incomplete"
        api_unc = {u["name"]: u for u in api["uncovered_holdings"]}
        assert api_unc["TCS Ltd"]["value"] is None
        assert api_unc["TCS Ltd"]["reason_code"] == "price_missing"
        assert api["base_description"]
        assert "shares" in api["base_description"].lower()
        assert "funds" in api["base_description"].lower()

        mcp = _mcp(cfg, "get_look_through", {"pan": PAN_A})
        for key in (
            "total_value", "covered_value", "uncovered_value", "coverage_pct",
            "not_in_shares_value", "base_description", "coverage_quality",
        ):
            assert mcp[key] == api[key], key
        assert all("top_holdings" not in f and "sector_breakdown" not in f for f in mcp["funds"])
        assert mcp["funds"] == [
            {k: v for k, v in f.items() if k not in ("top_holdings", "sector_breakdown")}
            for f in api["funds"]
        ]
        assert mcp["uncovered_holdings"] == api["uncovered_holdings"]
        assert mcp["underlying_stocks"] == api["underlying_stocks"]

        ov = client.get(f"/api/overview?pan_id={pid}").json()
        notes = [n for n in ov["risk_notes"] if n["note_key"].startswith("coverage:")]
        assert notes, "coverage warning must appear on Overview notes"
        body = notes[0]["body"]
        assert "₹2,000" in body and "₹2,000.00" not in body and "₹7,000" in body and "28.6%" in body

        # Every scope: bucket filters and as_of.
        stocks = client.get(
            f"/api/analytics/look-through?pan_id={pid}&bucket=stocks"
        ).json()
        assert stocks["total_value"] == "1000.00"
        assert stocks["covered_value"] == "1000.00"
        assert {u["name"] for u in stocks["uncovered_holdings"]} == {"TCS Ltd"}
        mfs = client.get(
            f"/api/analytics/look-through?pan_id={pid}&bucket=mutual_funds"
        ).json()
        assert mfs["total_value"] == "4000.00"
        assert mfs["covered_value"] == "1000.00"
        assert mfs["uncovered_value"] == "3000.00"
        prior = client.get(
            f"/api/analytics/look-through?pan_id={pid}&as_of=2026-12-14"
        ).json()
        assert prior["total_value"] is None
        assert prior["coverage_quality"]["state"] == "unknown"
        assert all(u["value"] is None for u in prior["uncovered_holdings"])
        mcp_prior = _mcp(
            cfg, "get_look_through", {"pan": PAN_A, "as_of": "2026-12-14"}
        )
        assert mcp_prior["total_value"] is None
        assert mcp_prior["coverage_quality"] == prior["coverage_quality"]
    conn.close()


# ----------------------------------------------------------------------------------------------
# Done when: NIFTYBEES alone never triggers a single-stock warning
# ----------------------------------------------------------------------------------------------


def test_niftybees_alone_never_triggers_single_stock_warning(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="ACC-1")
    etf = _inst(
        conn, kind="etf", isin="INF204KB14I2", name="Nippon India ETF Nifty 50 BeES",
        ticker="NIFTYBEES", category="Exchange Traded Funds (ETFs)", sub_category="Equity ETF",
    )
    _event(conn, acc, etf, "1000")
    _price(conn, etf, "250")  # 2,50,000

    lt = _report(conn)
    assert lt.underlying_stocks == []
    assert lt.covered_value == Decimal("0.00")
    assert lt.uncovered_value == Decimal("250000.00")
    unc = _uncovered_by_name(lt)
    assert unc["Nippon India ETF Nifty 50 BeES"].reason_code == "no_disclosure"

    notes = compute_risk_notes(
        load_ledger(conn, as_of=TODAY), cfg, dismissed={}, pan_ids=pan_ids(conn), pan=PAN_A
    )
    assert not any(n.note_key.startswith("concentration:") for n in notes)

    # With a disclosure that spreads across many companies, each is a real company below 10%.
    many = [(f"INE000A01{i:03d}", f"Sample Company {i}", "5") for i in range(12)]
    many.append(("", "Listed Cash", "40", "debt"))
    _disclosure(conn, etf, many)
    lt2 = _report(conn)
    assert lt2.covered_value == Decimal("250000.00")
    assert lt2.not_in_shares_value == Decimal("100000.00")
    assert len(lt2.underlying_stocks) == 12
    assert all(u.total_pct < Decimal("10") for u in lt2.underlying_stocks)
    notes2 = compute_risk_notes(
        load_ledger(conn, as_of=TODAY), cfg, dismissed={}, pan_ids=pan_ids(conn), pan=PAN_A
    )
    assert not any(n.note_key.startswith("concentration:") for n in notes2)
    conn.close()


# ----------------------------------------------------------------------------------------------
# Done when: a stock held directly, through an ETF and through a fund is added together
# ----------------------------------------------------------------------------------------------


def test_stock_direct_through_etf_and_fund_added_by_isin_and_no_isin_not_merged(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    stock_acc = _account(conn, external_id="STK-1", kind="demat")
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")

    hdfc = _inst(conn, isin=HDFC, name="HDFC Bank Ltd", ticker="HDFCBANK")
    _event(conn, stock_acc, hdfc, "100")
    _price(conn, hdfc, "10")  # 1000 direct
    infy = _inst(conn, isin=INFY, name="Infosys Ltd", ticker="INFY")
    _event(conn, stock_acc, infy, "11")
    _price(conn, infy, "100")  # 1100 direct, so company exposure is 3000

    etf = _inst(
        conn, kind="etf", isin="INF000A02001", name="Sample Bank ETF", ticker="BANKBEES",
        category="Exchange Traded Funds (ETFs)", sub_category="Equity ETF",
    )
    _event(conn, stock_acc, etf, "10")
    _price(conn, etf, "100")  # 1000; 50% HDFC, 50% listed debt
    _disclosure(conn, etf, [(HDFC, "HDFC Bank Ltd", "50"), ("", "Listed Cash", "50", "debt")])

    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A02002", name="Sample Flexi Cap Fund - Direct Growth",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, fund, "10")
    _price(conn, fund, "100")  # 1000; 40% HDFC, 60% listed debt
    _disclosure(conn, fund, [(HDFC, "HDFC Bank Ltd", "40"), ("", "Listed Debt", "60", "debt")])

    lt = _report(conn)
    assert lt.covered_value == Decimal("4100.00")
    assert len(lt.underlying_stocks) == 2
    row = next(u for u in lt.underlying_stocks if u.isin == HDFC)
    assert row.direct_value == Decimal("1000.00")
    assert row.fund_value == Decimal("900.00")
    assert row.total_value == Decimal("1900.00")
    assert set(row.via_names) == {"Sample Bank ETF", "Sample Flexi Cap Fund - Direct Growth"}
    assert row.total_pct == Decimal("63.3")
    assert sum(u.total_value for u in lt.underlying_stocks) + lt.not_in_shares_value == lt.covered_value

    # The warning and the page use the same percentage and say which base it uses.
    ledger = load_ledger(conn, as_of=TODAY)
    lt2 = compute_look_through(ledger, pan=PAN_A)
    notes = compute_risk_notes(ledger, cfg, dismissed={}, pan_ids=pan_ids(conn), pan=PAN_A)
    conc = next(n for n in notes if n.note_key.startswith("concentration:"))
    assert f"{row.total_pct}%" in conc.title and f"{row.total_pct}%" in conc.body
    assert lt2.underlying_stocks[0].total_pct == row.total_pct

    # Two disclosure rows without an ISIN, even with the same name, stay separate rows.
    f1 = _inst(
        conn, kind="mutual_fund", isin="INF000A02003", name="No Isin Fund One",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    f2 = _inst(
        conn, kind="mutual_fund", isin="INF000A02004", name="No Isin Fund Two",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    for fid in (f1, f2):
        _event(conn, mf_acc, fid, "10")
        _price(conn, fid, "100")
        _disclosure(conn, fid, [("", "No Isin Labs Ltd", "100")])
    lt3 = _report(conn)
    missing = [u for u in lt3.underlying_stocks if u.no_isin]
    assert len(missing) == 2
    assert all(u.isin is None and u.name == "No Isin Labs Ltd" for u in missing)
    assert all(u.note and "not merged" in u.note.lower() for u in missing)
    # Same-name rows without ISIN are never combined.
    assert {u.total_value for u in missing} == {Decimal("1000.00")}
    assert sum(u.total_value for u in lt3.underlying_stocks) + lt3.not_in_shares_value == lt3.covered_value
    conn.close()


# ----------------------------------------------------------------------------------------------
# Done when: gold and debt ETFs are not counted as equity
# ----------------------------------------------------------------------------------------------


def test_gold_debt_and_hybrid_funds_not_counted_as_equity(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="ACC-1")

    specs = [
        ("Sample Gold ETF", "INF000A03001", "etf", "Exchange Traded Funds (ETFs)", "Gold ETF", "gold", "not_equity"),
        ("Sample Debt ETF", "INF000A03002", "etf", "Exchange Traded Funds (ETFs)", "Debt ETF", "debt", "not_equity"),
        ("Sample Mystery Fund", "INF000A03004", "mutual_fund", None, None, "unknown", "unknown_class"),
    ]
    for name, isin, kind, cat, sub, _, _ in specs:
        inst = _inst(conn, kind=kind, isin=isin, name=name, category=cat, sub_category=sub)
        _event(conn, acc, inst, "100")
        _price(conn, inst, "100")
        # Pure gold/debt and unknown class are not opened into stocks even with rows present.
        _disclosure(conn, inst, [(HDFC, "HDFC Bank Ltd", "60")])
    hybrid = _inst(
        conn, kind="mutual_fund", isin="INF000A03003", name="Sample Balanced Advantage",
        category="Hybrid Scheme", sub_category="Dynamic Asset Allocation or Balanced Advantage",
    )
    _event(conn, acc, hybrid, "100")
    _price(conn, hybrid, "100")
    _disclosure(
        conn,
        hybrid,
        [(HDFC, "HDFC Bank Ltd", "60"), ("", "Listed Debt", "40", "debt")],
    )

    lt = _report(conn)
    by_isin = {u.isin: u for u in lt.underlying_stocks}
    assert set(by_isin) == {HDFC}
    assert by_isin[HDFC].fund_value == Decimal("6000.00")
    assert lt.covered_value == Decimal("10000.00")
    assert lt.total_value == Decimal("40000.00")
    assert lt.uncovered_value == Decimal("30000.00")
    unc = _uncovered_by_name(lt)
    for name, _, _, _, _, asset_class, reason in specs:
        assert unc[name].asset_class == asset_class, name
        assert unc[name].reason_code == reason, name
    frow = next(f for f in lt.funds if f.instrument_id == hybrid)
    assert frow.status == "covered" and frow.asset_class == "hybrid"
    assert frow.not_in_shares_value == Decimal("4000.00")

    notes = compute_risk_notes(
        load_ledger(conn, as_of=TODAY), cfg, dismissed={}, pan_ids=pan_ids(conn), pan=PAN_A
    )
    # Only the real HDFC company can be in the warning, never the gold/debt/hybrid funds.
    for n in notes:
        if n.note_key.startswith("concentration:"):
            assert "HDFC Bank" in n.body
            assert "Sample Gold ETF" not in n.body and "Sample Debt ETF" not in n.body
    conn.close()


# ----------------------------------------------------------------------------------------------
# Decisions 3, 4 and 6: weights, missing ISIN, unpriced never zero
# ----------------------------------------------------------------------------------------------


def test_disclosure_weights_remainder_and_over_100_rounding(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")

    good = _inst(
        conn, kind="mutual_fund", isin="INF000A04001", name="Good Weights Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, good, "10")
    _price(conn, good, "100")  # 1000
    _disclosure(
        conn,
        good,
        [(HDFC, "HDFC Bank Ltd", "60"), (INFY, "Infosys Ltd", "30"), ("", "Listed Debt", "10", "debt")],
    )

    rounding = _inst(
        conn, kind="mutual_fund", isin="INF000A04002", name="Rounding Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, rounding, "10")
    _price(conn, rounding, "100")
    _disclosure(conn, rounding, [(HDFC, "HDFC Bank Ltd", "50.1"), (INFY, "Infosys Ltd", "50.1")])

    broken = _inst(
        conn, kind="mutual_fund", isin="INF000A04003", name="Over 100 Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, broken, "10")
    _price(conn, broken, "100")
    _disclosure(conn, broken, [(HDFC, "HDFC Bank Ltd", "70"), (INFY, "Infosys Ltd", "40.5")])

    lt = _report(conn)
    funds = {f.name: f for f in lt.funds}
    assert funds["Good Weights Fund"].status == "covered"
    assert funds["Good Weights Fund"].disclosure_month == "2026-12"
    assert funds["Good Weights Fund"].listed_weight_pct == Decimal("100.0")
    assert funds["Good Weights Fund"].share_weight_pct == Decimal("90.0")
    assert funds["Good Weights Fund"].not_in_shares_weight_pct == Decimal("10.0")
    assert funds["Good Weights Fund"].not_in_shares_value == Decimal("100.00")
    assert funds["Rounding Fund"].status == "covered"
    assert funds["Rounding Fund"].listed_weight_pct == Decimal("100.0")
    assert funds["Over 100 Fund"].status == "uncovered"
    assert funds["Over 100 Fund"].reason_code == "disclosure_invalid"
    unc = _uncovered_by_name(lt)
    assert unc["Over 100 Fund"].value == Decimal("1000.00")
    assert lt.covered_value == Decimal("2000.00")
    assert lt.uncovered_value == Decimal("1000.00")
    assert lt.total_value == Decimal("3000.00")
    assert sum(u.total_value for u in lt.underlying_stocks) + lt.not_in_shares_value == lt.covered_value
    assert all(p <= Decimal("100.0") for p in [u.total_pct for u in lt.underlying_stocks] + [lt.coverage_pct])
    conn.close()


def test_unpriced_holding_never_counted_as_zero_and_quality_marks_incomplete(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="ACC-1")
    priced = _inst(conn, isin=HDFC, name="HDFC Bank Ltd")
    unpriced = _inst(conn, isin=TCS, name="TCS Ltd")
    _event(conn, acc, priced, "10")
    _price(conn, priced, "100")  # 1000
    _event(conn, acc, unpriced, "5")  # no price, cost 250ish

    lt = _report(conn)
    assert lt.total_value == Decimal("1000.00")
    assert lt.covered_value == Decimal("1000.00")
    assert lt.uncovered_value == Decimal("0.00")
    assert lt.covered_value + lt.uncovered_value == lt.total_value
    unc = _uncovered_by_name(lt)
    assert unc["TCS Ltd"].value is None
    assert unc["TCS Ltd"].reason_code == "price_missing"
    assert lt.coverage_quality.state == "incomplete"
    price_reason = next(r for r in lt.coverage_quality.reasons if r.code == "price_missing")
    assert price_reason.count == 1 and price_reason.value is None

    with _client(cfg, conn) as client:
        pid = pan_ids(conn)[PAN_A]
        api = client.get(f"/api/analytics/look-through?pan_id={pid}").json()
        assert api["total_value"] == "1000.00"
        assert api["coverage_quality"]["state"] == "incomplete"
        api_unc = {u["name"]: u for u in api["uncovered_holdings"]}
        assert api_unc["TCS Ltd"]["value"] is None
        reason = next(r for r in api["coverage_quality"]["reasons"] if r["code"] == "price_missing")
        assert reason["value"] is None and reason["value_unknown"] is True
        mcp = _mcp(cfg, "get_look_through", {"pan": PAN_A})
        assert mcp["total_value"] == api["total_value"]
        assert mcp["coverage_quality"] == api["coverage_quality"]

    # All base holdings unpriced: total is unknown (not ₹0).
    conn.execute("DELETE FROM prices")
    lt2 = _report(conn)
    assert lt2.total_value is None
    assert lt2.coverage_pct is None
    assert lt2.coverage_quality.state == "unknown"
    assert all(u.value is None for u in lt2.uncovered_holdings)
    conn.close()


# ----------------------------------------------------------------------------------------------
# Seeded random portfolios and disclosures: invariants, no percentage above 100%, PAN sums
# ----------------------------------------------------------------------------------------------


def test_seeded_random_portfolios_keep_invariants_and_pan_sums(tmp_path: Path) -> None:
    rng = random.Random(190319)
    cfg, conn = _setup(tmp_path)
    _pan(conn, PAN_A, "A")
    _pan(conn, PAN_B, "B")
    accs = {
        (PAN_A, "stk"): _account(conn, PAN_A, "A-STK", kind="demat"),
        (PAN_A, "mf"): _account(conn, PAN_A, "A-MF", kind="mf_folio"),
        (PAN_B, "stk"): _account(conn, PAN_B, "B-STK", kind="demat"),
        (PAN_B, "mf"): _account(conn, PAN_B, "B-MF", kind="mf_folio"),
    }
    next_isin = 5000

    def new_fund(kind: str, category: str | None, sub: str | None, name: str) -> int:
        nonlocal next_isin
        next_isin += 1
        return _inst(
            conn, kind=kind, isin=f"INF000A{next_isin:05d}", name=name,
            category=category, sub_category=sub,
        )

    for iteration in range(8):
        # One instrument per made-up company for this iteration, shared by both PANs so the
        # PAN views and the household view split the same position.
        companies = [
            (f"INE{iteration:02d}{idx:02d}01{idx:02d}0", f"Company {iteration}-{idx}")
            for idx in range(7)
        ]
        company_inst = {
            isin: _inst(conn, isin=isin, name=name, ticker=f"C{iteration}{idx}")
            for idx, (isin, name) in enumerate(companies)
        }
        company_name = dict(companies)
        company_isins = [isin for isin, _ in companies]
        for pan in (PAN_A, PAN_B):
            stock_acc = accs[(pan, "stk")]
            mf_acc = accs[(pan, "mf")]
            # Direct shares, one of them unpriced by chance (the first is always priced).
            for j in range(rng.randint(2, 4)):
                isin = rng.choice(company_isins)
                inst = company_inst[isin]
                qty = Decimal(rng.randint(1, 500)) / Decimal("100")
                px = Decimal(rng.randint(50, 5000)) / Decimal("100")
                _event(conn, stock_acc, inst, str(qty), str(px))
                if j == 0 or rng.random() > 0.15:
                    _price(conn, inst, str(px))
            # Funds and ETFs with different coverage states.
            for j in range(rng.randint(1, 3)):
                kind = rng.choice(["mutual_fund", "etf"])
                state = rng.choice([
                    "equity_fresh", "equity_fresh", "equity_fresh",
                    "equity_stale", "no_disclosure", "bad_weights",
                    "gold", "debt", "unknown", "unpriced",
                ])
                if state == "gold":
                    cat, sub = ("Exchange Traded Funds (ETFs)", "Gold ETF") if kind == "etf" else (
                        "Equity Scheme", "Gold ETF"
                    )
                    inst = new_fund(kind, cat, sub, f"Gold {iteration}-{j}")
                elif state == "debt":
                    cat, sub = ("Exchange Traded Funds (ETFs)", "Debt ETF") if kind == "etf" else (
                        "Debt Scheme", "Liquid Fund"
                    )
                    inst = new_fund(kind, cat, sub, f"Debt {iteration}-{j}")
                elif state == "unknown":
                    inst = new_fund(kind, None, None, f"Unknown {iteration}-{j}")
                else:
                    cat, sub = ("Exchange Traded Funds (ETFs)", "Equity ETF") if kind == "etf" else (
                        "Equity Scheme", "Flexi Cap Fund"
                    )
                    inst = new_fund(kind, cat, sub, f"Equity {iteration}-{j}")
                qty = Decimal(rng.randint(1, 100))
                px = Decimal(rng.randint(500, 5000)) / Decimal("100")
                _event(conn, mf_acc, inst, str(qty), str(px))
                if state != "unpriced":
                    _price(conn, inst, str(px))
                if state in ("equity_fresh", "equity_stale", "bad_weights"):
                    rows = []
                    total_w = Decimal("0")
                    for _k in range(rng.randint(1, 5)):
                        w = Decimal(rng.randint(5, 22))
                        if state == "bad_weights":
                            w = Decimal(rng.randint(25, 45))
                        chosen_isin = rng.choice(company_isins)
                        rows.append((chosen_isin, company_name[chosen_isin], str(w)))
                        total_w += w
                    if state == "bad_weights" and total_w <= Decimal("101"):
                        extra_isin = rng.choice(company_isins)
                        rows.append((extra_isin, company_name[extra_isin], "30"))
                    month = "2025-06" if state == "equity_stale" else "2026-12"
                    _disclosure(conn, inst, rows, month=month)
                    if rng.random() < 0.25:
                        # A row without an ISIN must stay separate, never merged by name.
                        _disclosure(conn, inst, [("", f"No ISIN {iteration}-{j}", "5")], month=month)
                if state == "no_disclosure" and rng.random() < 0.5:
                    # Same fund also creates debt/cash rows in a later stale month? no rows remain.
                    pass

        ledger = load_ledger(conn, as_of=TODAY)
        reports = {
            "A": compute_look_through(ledger, pan=PAN_A),
            "B": compute_look_through(ledger, pan=PAN_B),
            "all": compute_look_through(ledger),
        }
        for label, lt in reports.items():
            assert lt.total_value is not None, label
            assert lt.covered_value + lt.uncovered_value == lt.total_value, label
            assert (
                sum(u.total_value for u in lt.underlying_stocks) + lt.not_in_shares_value
                == lt.covered_value
            ), label
            assert lt.coverage_pct is not None and Decimal("0") <= lt.coverage_pct <= Decimal("100.0")
            for u in lt.underlying_stocks:
                assert Decimal("0") <= u.total_pct <= Decimal("100.0")
                assert Decimal("0") <= u.direct_pct <= Decimal("100.0")
                assert Decimal("0") <= u.fund_pct <= Decimal("100.0")
            for f in lt.funds:
                if f.not_in_shares_weight_pct is not None:
                    assert Decimal("0") <= f.not_in_shares_weight_pct <= Decimal("100")
                    assert Decimal("0") <= (f.share_weight_pct or Decimal("0")) <= Decimal("100")
            if lt.uncovered_holdings:
                assert lt.coverage_quality.state != "exact", label
            for u in lt.uncovered_holdings:
                assert u.value is None or u.value >= Decimal("0")

        # Household values are exactly the sum of the PAN views, to the paisa.
        for field in ("total_value", "covered_value", "uncovered_value", "not_in_shares_value"):
            assert getattr(reports["all"], field) == (
                getattr(reports["A"], field) + getattr(reports["B"], field)
            ), field
        def by_key(lt):
            return {(u.isin, u.no_isin, u.name): u.total_value for u in lt.underlying_stocks}

        a_rows, b_rows, all_rows = by_key(reports["A"]), by_key(reports["B"]), by_key(reports["all"])
        for key in set(a_rows) | set(b_rows):
            assert all_rows.get(key, Decimal("0")) == a_rows.get(key, Decimal("0")) + b_rows.get(key, Decimal("0")), key
        assert set(all_rows) == set(a_rows) | set(b_rows)
    conn.close()


# ----------------------------------------------------------------------------------------------
# Fix round for PR #126: ISIN security type, partial disclosure, real ETF sync, as_of,
# trusts, stale prices, hybrids, Overview title, Indian grouping
# ----------------------------------------------------------------------------------------------


def test_isin_security_type_rule_and_foreign_and_in9_shares(tmp_path: Path) -> None:
    from chavanni.core.analytics.lookthrough import isin_security_kind

    # Indian security type is characters 8-9 (1-based): 01 share (INE and IN9), 23/25 trust,
    # anything else (debenture 02, government 00, fund units B1) is not a share.
    assert isin_security_kind("INE040A01034") == "share"
    assert isin_security_kind("IN9397D01014") == "share"  # partly paid
    assert isin_security_kind("IN9155A01020") == "share"  # DVR
    assert isin_security_kind("INE219X23014") == "trust"  # InvIT
    assert isin_security_kind("INE000A25010") == "trust"  # REIT
    assert isin_security_kind("INE000A02010") == "not_share"  # debenture
    assert isin_security_kind("IN0020200153") == "not_share"  # government security
    assert isin_security_kind("INF204KB17I5") == "not_share"  # fund units
    assert isin_security_kind("INF179K01VX0") == "not_share"  # fund units despite 01 type
    assert isin_security_kind("US02079K3059") == "foreign"
    assert isin_security_kind("") == "missing"

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    f = _inst(
        conn, kind="mutual_fund", isin="INF000A90001", name="Global Flexi Cap Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    g = _inst(
        conn, kind="mutual_fund", isin="INF000A90002", name="Second Global Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    for inst in (f, g):
        _event(conn, mf_acc, inst, "100")
        _price(conn, inst, "1000")  # 1,00,000 each
    _disclosure(
        conn,
        f,
        [
            (HDFC, "HDFC Bank Ltd", "60"),
            ("US02079K3059", "Alphabet Inc", "20"),
            ("IN9397D01014", "Bharti Airtel partly paid", "10"),
            ("", "Company With No Isin", "7"),
            ("IN0020200153", "Government of India 2030", "3", "debt"),
        ],
    )
    _disclosure(
        conn,
        g,
        [
            (INFY, "Infosys Ltd", "75"),
            ("US02079K3059", "Alphabet Inc", "25"),
        ],
    )
    lt = _report(conn)
    by_isin = {u.isin: u for u in lt.underlying_stocks}
    assert by_isin["US02079K3059"].total_value == Decimal("45000.00")
    assert by_isin["IN9397D01014"].total_value == Decimal("10000.00")
    no_isin_row = next(u for u in lt.underlying_stocks if u.no_isin)
    assert no_isin_row.total_value == Decimal("7000.00")
    assert by_isin["INE040A01034"].total_value == Decimal("60000.00")
    assert by_isin["INE009A01021"].total_value == Decimal("75000.00")
    assert "IN0020200153" not in by_isin
    # F and G share Alphabet only: 20% overlap.
    pair = next(c for c in lt.overlap_matrix if {c.scheme_a_id, c.scheme_b_id} == {f, g})
    assert pair.overlap_pct == Decimal("20.0")
    assert pair.common_stocks == 1
    # Not in shares is only the listed government/debt row (3%), not the 7% no-ISIN company.
    ff = next(x for x in lt.funds if x.instrument_id == f)
    assert ff.listed_weight_pct == Decimal("100.0")
    assert ff.not_in_shares_weight_pct == Decimal("3.0")
    assert ff.not_in_shares_value == Decimal("3000.00")
    assert ff.share_weight_pct == Decimal("97.0")
    assert ff.status == "covered"
    conn.close()


def test_real_sync_opens_etf_and_adds_direct_etf_fund_by_isin(tmp_path: Path) -> None:
    from chavanni.core.feeds.mf_portfolios import sync_mf_portfolios

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    stock_acc = _account(conn, external_id="STK-1", kind="demat")
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    direct = _inst(conn, isin=HDFC, name="HDFC Bank Ltd")
    _event(conn, stock_acc, direct, "10")
    _price(conn, direct, "100")  # 1000 direct
    etf = _inst(
        conn, kind="etf", isin="INF000A91001", name="Sample Equity ETF", ticker="SMPETF",
        category="Exchange Traded Funds (ETFs)", sub_category="Equity ETF",
    )
    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A91002", name="Sample Flexi Cap Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    for inst in (etf, fund):
        _event(conn, mf_acc, inst, "10")
        _price(conn, inst, "100")  # 1000 each
    zst = _sync_feed(
        tmp_path,
        [
            ("ETF1", "Sample AMC", "Sample Equity ETF", "INF000A91001"),
            ("MF1", "Sample AMC", "Sample Flexi Cap Fund", "INF000A91002"),
        ],
        [
            ("ETF1", "2026-12", "2026-12-31", "Equity & Equity Related", "Listed", "HDFC Bank Ltd", HDFC, "Banks", 1, 1, 50, None),
            ("ETF1", "2026-12", "2026-12-31", "Equity & Equity Related", "Listed", "Infosys Ltd", INFY, "IT", 1, 1, 50, None),
            ("MF1", "2026-12", "2026-12-31", "Equity & Equity Related", "Listed", "HDFC Bank Ltd", HDFC, "Banks", 1, 1, 40, None),
            ("MF1", "2026-12", "2026-12-31", "Equity & Equity Related", "Listed", "Infosys Ltd", INFY, "IT", 1, 1, 40, None),
            ("MF1", "2026-12", "2026-12-31", "Debt", "TREPS", "Cash & equivalents", "TREPS0001", "Sovereign", 1, 1, 20, None),
        ],
    )
    res = sync_mf_portfolios(conn, local_zst_path=zst)
    assert res["held_schemes"] == 2 and res["matched_schemes"] == 2
    lt = _report(conn)
    by_isin = {u.isin: u for u in lt.underlying_stocks}
    assert by_isin[HDFC].direct_value == Decimal("1000.00")
    assert by_isin[HDFC].fund_value == Decimal("900.00")
    assert by_isin[HDFC].total_value == Decimal("1900.00")
    assert by_isin[INFY].fund_value == Decimal("900.00")
    assert lt.covered_value == Decimal("3000.00")
    assert lt.not_in_shares_value == Decimal("200.00")
    assert sum(u.total_value for u in lt.underlying_stocks) + lt.not_in_shares_value == lt.covered_value
    eth = next(f for f in lt.funds if f.instrument_id == etf)
    assert eth.status == "covered" and eth.disclosure_month == "2026-12"
    conn.close()


def test_sync_stores_no_isin_rows_and_unreadable_weights_fall_uncovered(tmp_path: Path) -> None:
    from chavanni.core.feeds.mf_portfolios import sync_mf_portfolios

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A92001", name="Damaged Feed Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, fund, "10")
    _price(conn, fund, "100")
    zst = _sync_feed(
        tmp_path,
        [("MF1", "Sample AMC", "Damaged Feed Fund", "INF000A92001")],
        [
            ("MF1", "2026-12", "2026-12-31", "Equity & Equity Related", "Listed", "HDFC Bank Ltd", HDFC, "Banks", 1, 1, 40, None),
            ("MF1", "2026-12", "2026-12-31", "Equity & Equity Related", "Listed", "Infosys Ltd", INFY, "IT", 1, 1, "n/a", None),
            ("MF1", "2026-12", "2026-12-31", "Equity & Equity Related", "Listed", "TCS Ltd", "", "IT", 1, 1, 30, None),
            ("MF1", "2026-12", "2026-12-31", "Equity & Equity Related", "Listed", "ITC Ltd", ITC, "FMCG", 1, 1, "n/a", None),
        ],
    )
    res = sync_mf_portfolios(conn, local_zst_path=zst)
    assert res["holdings_upserted"] == 2  # HDFC 40 + the no-ISIN TCS row 30
    stored = conn.execute(
        "SELECT holding_isin, weight FROM mf_portfolio_holdings WHERE scheme_id = ?", (fund,)
    ).fetchall()
    assert {r["holding_isin"] for r in stored} == {HDFC, ""}
    lt = _report(conn)
    by_name = {u.name: u for u in lt.underlying_stocks}
    assert by_name["HDFC Bank Ltd"].total_value == Decimal("400.00")
    assert by_name["TCS Ltd"].total_value == Decimal("300.00")
    assert by_name["TCS Ltd"].no_isin is True
    assert "Infosys Ltd" not in by_name and "ITC Ltd" not in by_name
    # The 40 + 30 stored rows are listed; the unreadable weights make 30% uncovered partial.
    assert lt.covered_value == Decimal("700.00")
    assert lt.uncovered_value == Decimal("300.00")
    assert lt.not_in_shares_value == Decimal("0.00")
    unc = _uncovered_by_name(lt)
    assert unc["Damaged Feed Fund"].reason_code == "partial_disclosure"
    assert unc["Damaged Feed Fund"].value == Decimal("300.00")
    assert lt.coverage_quality.state == "incomplete"
    frow = next(f for f in lt.funds if f.instrument_id == fund)
    assert frow.status == "partial" and frow.reason_code == "partial_disclosure"
    assert frow.covered_value == Decimal("700.00") and frow.uncovered_value == Decimal("300.00")
    conn.close()


def test_partial_disclosure_is_uncovered_and_not_in_shares_only_listed_nonshares(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A93001", name="Partly Listed Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, fund, "100")
    _price(conn, fund, "100")  # 10,000
    _disclosure(
        conn,
        fund,
        [
            (HDFC, "HDFC Bank Ltd", "60"),
            ("INE219X23014", "India Grid Trust", "15"),
            ("", "Listed Cash Row", "5", "debt"),
        ],
    )
    lt = _report(conn)
    frow = next(f for f in lt.funds if f.instrument_id == fund)
    assert frow.status == "partial"
    assert frow.reason_code == "partial_disclosure"
    assert frow.listed_weight_pct == Decimal("80.0")
    assert frow.share_weight_pct == Decimal("60.0")
    assert frow.not_in_shares_weight_pct == Decimal("20.0")
    assert frow.trust_units_weight_pct == Decimal("15.0")
    assert frow.trust_units_value == Decimal("1500.00")
    assert frow.not_in_shares_value == Decimal("2000.00")
    assert frow.covered_value == Decimal("8000.00")
    assert frow.uncovered_value == Decimal("2000.00")
    assert frow.market_value == Decimal("10000.00")
    assert lt.covered_value == Decimal("8000.00")
    assert lt.uncovered_value == Decimal("2000.00")
    assert lt.total_value == Decimal("10000.00")
    assert lt.not_in_shares_value == Decimal("2000.00")
    by_isin = {u.isin: u for u in lt.underlying_stocks}
    assert set(by_isin) == {HDFC}  # trust units are not a company
    assert by_isin[HDFC].total_value == Decimal("6000.00")
    assert sum(u.total_value for u in lt.underlying_stocks) + lt.not_in_shares_value == lt.covered_value
    unc = _uncovered_by_name(lt)
    assert unc["Partly Listed Fund"].reason_code == "partial_disclosure"
    assert unc["Partly Listed Fund"].value == Decimal("2000.00")
    assert "80.0%" in (unc["Partly Listed Fund"].reason_detail or "")
    assert lt.coverage_quality.state == "incomplete"
    assert any(r.code == "partial_disclosure" for r in lt.coverage_quality.reasons)

    # A fully listed fund with listed debt/cash is covered and not in shares, exact.
    full = _inst(
        conn, kind="mutual_fund", isin="INF000A93002", name="Fully Listed Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, full, "100")
    _price(conn, full, "100")
    _disclosure(
        conn,
        full,
        [
            (INFY, "Infosys Ltd", "60"),
            ("", "Listed Debt Row", "40", "debt"),
        ],
    )
    lt2 = _report(conn)
    full_row = next(f for f in lt2.funds if f.instrument_id == full)
    assert full_row.status == "covered" and full_row.reason_code is None
    assert full_row.listed_weight_pct == Decimal("100.0")
    assert full_row.share_weight_pct == Decimal("60.0")
    assert full_row.not_in_shares_weight_pct == Decimal("40.0")
    assert full_row.not_in_shares_value == Decimal("4000.00")
    assert full_row.uncovered_value == Decimal("0.00")
    assert full_row.trust_units_value == Decimal("0.00")
    # A fresh portfolio with only the fully listed fund is exact.
    cfg2, conn2 = _setup(tmp_path / "exact")
    _pan(conn2)
    mf_acc2 = _account(conn2, external_id="MF-1", kind="mf_folio")
    only = _inst(
        conn2, kind="mutual_fund", isin="INF000A93003", name="Only Full Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn2, mf_acc2, only, "100")
    _price(conn2, only, "100")
    _disclosure(conn2, only, [(INFY, "Infosys Ltd", "60"), ("", "Listed Debt", "40", "debt")])
    lt3 = _report(conn2)
    assert lt3.covered_value == Decimal("10000.00")
    assert lt3.uncovered_value == Decimal("0.00")
    assert lt3.not_in_shares_value == Decimal("4000.00")
    assert lt3.coverage_quality.state == "exact"
    conn2.close()
    conn.close()


def test_as_of_uses_latest_month_not_after_date_and_ignores_damaged_month(tmp_path: Path) -> None:
    from chavanni.core.feeds.mf_portfolios import _normalize_month

    assert _normalize_month("2026-12") == "2026-12"
    assert _normalize_month("2026-12-31") == "2026-12"
    assert _normalize_month("2026-13") is None
    assert _normalize_month("2026-00") is None
    assert _normalize_month("not-a-month") is None

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A94001", name="Two Month Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, fund, "10")
    _price(conn, fund, "100", on=date(2026, 6, 14))
    _disclosure(conn, fund, [(HDFC, "HDFC Bank Ltd", "90")], month="2026-05")
    _disclosure(conn, fund, [(RELIANCE, "Reliance Industries Ltd", "90")], month="2026-11")
    _disclosure(conn, fund, [(INFY, "Infosys Ltd", "90")], month="2099-12")

    ledger_may = load_ledger(conn, as_of=date(2026, 6, 15))
    lt_may = compute_look_through(ledger_may, pan=PAN_A)
    by_isin = {u.isin: u for u in lt_may.underlying_stocks}
    assert set(by_isin) == {HDFC}
    assert by_isin[HDFC].total_value == Decimal("900.00")
    frow = next(f for f in lt_may.funds if f.instrument_id == fund)
    assert frow.disclosure_month == "2026-05"
    assert frow.status == "partial"  # 90% listed, 10% uncovered
    assert lt_may.uncovered_value == Decimal("100.00")
    assert any(r.code == "partial_disclosure" for r in lt_may.coverage_quality.reasons)

    # With only a later disclosure stored, the fund has no disclosure for 2026-06-15.
    conn.execute("DELETE FROM mf_portfolio_holdings WHERE month = '2026-05'")
    lt_later_only = compute_look_through(load_ledger(conn, as_of=date(2026, 6, 15)), pan=PAN_A)
    assert lt_later_only.underlying_stocks == []
    unc = _uncovered_by_name(lt_later_only)
    assert unc["Two Month Fund"].reason_code == "no_disclosure"
    assert lt_later_only.covered_value == Decimal("0.00")
    # A damaged future month (2099-12) never wins either.
    conn.execute("DELETE FROM mf_portfolio_holdings WHERE month = '2026-11'")
    lt_future = compute_look_through(load_ledger(conn, as_of=date(2026, 6, 15)), pan=PAN_A)
    assert lt_future.underlying_stocks == []
    assert _uncovered_by_name(lt_future)["Two Month Fund"].reason_code == "no_disclosure"
    conn.close()


def test_direct_reit_invit_by_isin_never_company_and_trust_units_in_disclosure(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    stock_acc = _account(conn, external_id="STK-1", kind="demat")
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    trusts = [
        ("INE219X23014", "India Grid Trust"),
        ("INE000A25010", "Nexus Select Trust"),
        ("INE000A25011", "Brookfield India Real Estate Trust"),
        ("INE000A25012", "Embassy Office Parks REIT"),
    ]
    for isin, name in trusts:
        inst = _inst(conn, isin=isin, name=name)
        _event(conn, stock_acc, inst, "1000")
        _price(conn, inst, "1000")  # 10 lakh each, would dominate if counted
    company = _inst(conn, isin=HDFC, name="HDFC Bank Ltd")
    _event(conn, stock_acc, company, "10")
    _price(conn, company, "100")
    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A95001", name="Trust Holder Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, fund, "100")
    _price(conn, fund, "100")
    _disclosure(
        conn,
        fund,
        [
            (HDFC, "HDFC Bank Ltd", "60"),
            ("INE219X23014", "India Grid Trust", "40"),
        ],
    )
    lt = _report(conn)
    by_isin = {u.isin: u for u in lt.underlying_stocks}
    assert set(by_isin) == {HDFC}
    assert by_isin[HDFC].total_value == Decimal("7000.00")  # direct 1000 + fund 6000
    # Direct trust units are uncovered not-equity, never companies.
    unc = _uncovered_by_name(lt)
    for _, name in trusts:
        assert unc[name].reason_code == "not_equity"
        assert "trust" in unc[name].asset_class.lower()
    frow = next(f for f in lt.funds if f.instrument_id == fund)
    assert frow.trust_units_weight_pct == Decimal("40.0")
    assert frow.trust_units_value == Decimal("4000.00")
    assert frow.not_in_shares_value == Decimal("4000.00")
    notes = compute_risk_notes(
        load_ledger(conn, as_of=TODAY), cfg, dismissed={}, pan_ids=pan_ids(conn), pan=PAN_A
    )
    for note in notes:
        if note.note_key.startswith("concentration:"):
            assert "HDFC Bank" in note.body
            for _, trust_name in trusts:
                assert trust_name not in note.body
    conn.close()


def test_a_bond_listed_as_a_share_is_outside_the_base(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="STK-1", kind="demat")
    for isin, name, px in (
        (HDFC, "HDFC Bank Ltd", "101.01"),
        ("INE000A07018", "Sample Finance Ltd 9% 2030", "630"),
        ("INE000A07026", "Sample Finance Ltd 8% 2031", None),
        ("INE000A25012", "Embassy Office Parks REIT", "50"),
        ("INF000A01010", "Sample Overseas Fund of Fund", "10"),
    ):
        inst = _inst(conn, isin=isin, name=name)
        _event(conn, acc, inst, "100")
        if px is not None:
            _price(conn, inst, px)
    lt = _report(conn)
    assert lt.total_value == Decimal("16101.00")
    assert lt.covered_value == Decimal("10101.00")
    assert set(_uncovered_by_name(lt)) == {"Embassy Office Parks REIT", "Sample Overseas Fund of Fund"}
    conn.close()


def test_top_ten_share_is_not_a_sum_of_rounded_ones(tmp_path: Path) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="STK-1", kind="demat")
    for n in range(9):
        inst = _inst(conn, isin=f"INE00{n}A01010", name=f"Sample Company {n}")
        _event(conn, acc, inst, "10")
        _price(conn, inst, "100")
    assert _report(conn).top_10_concentration_pct == Decimal("100.0")
    conn.close()


def test_price_stale_in_lookthrough_quality(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="ACC-1")
    inst = _inst(conn, isin=HDFC, name="HDFC Bank Ltd")
    _event(conn, acc, inst, "10")
    _price(conn, inst, "100", on=date(2025, 1, 1))  # 18+ months old
    lt = _report(conn)
    assert lt.covered_value == Decimal("1000.00")
    assert lt.coverage_quality.state == "estimated"
    stale = next(r for r in lt.coverage_quality.reasons if r.code == "price_stale")
    assert stale.value == Decimal("1000.00")
    conn.close()


def test_hybrid_funds_open_and_pure_gold_debt_stay_uncovered(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="ACC-1")
    specs = [
        ("Aggressive Hybrid", "INF000A96001", "Hybrid Scheme", "Aggressive Hybrid Fund", "covered"),
        ("Balanced Advantage", "INF000A96002", "Hybrid Scheme", "Dynamic Asset Allocation or Balanced Advantage", "covered"),
        ("Pure Debt", "INF000A96003", "Debt Scheme", "Liquid Fund", "uncovered"),
        ("Pure Gold", "INF000A96004", "Equity Scheme", "Gold ETF", "uncovered"),
    ]
    ids = {}
    for name, isin, cat, sub, _ in specs:
        inst = _inst(conn, kind="mutual_fund", isin=isin, name=name, category=cat, sub_category=sub)
        ids[name] = inst
        _event(conn, acc, inst, "100")
        _price(conn, inst, "100")  # 10,000 each
        if cat == "Hybrid Scheme":
            _disclosure(
                conn,
                inst,
                [
                    (HDFC, "HDFC Bank Ltd", "60"),
                    ("", "Listed Debt Part", "40", "debt"),
                ],
            )
        else:
            _disclosure(conn, inst, [(HDFC, "HDFC Bank Ltd", "100")])
    lt = _report(conn)
    funds = {f.name: f for f in lt.funds}
    for name in ("Aggressive Hybrid", "Balanced Advantage"):
        assert funds[name].status == "covered", name
        assert funds[name].not_in_shares_value == Decimal("4000.00"), name
    assert lt.covered_value == Decimal("20000.00")
    assert lt.uncovered_value == Decimal("20000.00")
    assert lt.total_value == Decimal("40000.00")
    assert lt.not_in_shares_value == Decimal("8000.00")
    by_isin = {u.isin: u for u in lt.underlying_stocks}
    assert by_isin[HDFC].fund_value == Decimal("12000.00")  # 6000 each hybrid
    unc = _uncovered_by_name(lt)
    assert unc["Pure Debt"].reason_code == "not_equity"
    assert unc["Pure Gold"].reason_code == "not_equity"
    assert "Aggressive Hybrid" not in unc and "Balanced Advantage" not in unc
    conn.close()


def test_overview_title_caps_at_99_9_when_something_is_uncovered_and_indian_grouping(
    tmp_path: Path,
) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="ACC-1")
    big = _inst(conn, isin=HDFC, name="HDFC Bank Ltd")
    _event(conn, acc, big, "10000", "4939.81152")  # 4,93,98,115.20
    _price(conn, big, "4939.81152")
    unpriced = _inst(conn, isin=TCS, name="TCS Ltd")
    _event(conn, acc, unpriced, "5", amount="250.00")
    lt = _report(conn)
    assert lt.covered_value + lt.uncovered_value == lt.total_value
    # The unpriced holding is left out, so coverage is shown as at most 99.9%, never 100.0.
    assert lt.coverage_pct is not None and lt.coverage_pct <= Decimal("99.9")
    ledger = load_ledger(conn, as_of=TODAY)
    notes = compute_risk_notes(ledger, cfg, dismissed={}, pan_ids=pan_ids(conn), pan=PAN_A)
    cov = next(n for n in notes if n.note_key.startswith("coverage:"))
    assert "99.9%" in cov.title and "100.0%" not in cov.title
    # Compact Indian formatting, not full paise or Western grouping.
    assert "₹4.94 Cr" in cov.body
    assert "₹4,93,98,115.20" not in cov.body
    assert "₹49,398,115.20" not in cov.body
    conc = next(n for n in notes if n.note_key.startswith("concentration:"))
    assert "₹4.94 Cr" in conc.body
    assert "₹4,93,98,115.20" not in conc.body
    assert "₹49,398,115.20" not in conc.body
    conn.close()


# ----------------------------------------------------------------------------------------------
# Second fix round: real feed row shapes, replacement, duplicates and negative rows
# ----------------------------------------------------------------------------------------------


def test_sync_replaces_old_rows_for_same_fund_month_source(tmp_path: Path) -> None:
    from chavanni.core.feeds.mf_portfolios import sync_mf_portfolios

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A97001", name="Corrected File Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, fund, "100")
    _price(conn, fund, "10")  # 1000
    schemes = [("MF1", "Sample AMC", "Corrected File Fund", "INF000A97001")]

    def row(name: str, isin: str, weight: object, section: str = "Equity & Equity and Related") -> tuple[object, ...]:
        return ("MF1", "2026-12", "2026-12-31", section, "Listed", name, isin, None, 1, 1, weight, None)

    # a. HDFC 50, TCS 20 with no ISIN, Infosys unreadable.
    zst_a = _sync_feed(tmp_path / "a", schemes, [
        row("HDFC Bank Ltd", HDFC, 50),
        row("TCS Ltd", "", 20),
        row("Infosys Ltd", INFY, "n/a"),
    ])
    sync_mf_portfolios(conn, local_zst_path=zst_a)
    lt = _report(conn)
    assert lt.covered_value == Decimal("700.00")
    assert lt.uncovered_value == Decimal("300.00")
    tcs_rows = [u for u in lt.underlying_stocks if u.name == "TCS Ltd"]
    assert len(tcs_rows) == 1 and tcs_rows[0].total_value == Decimal("200.00")

    # b. TCS now has its ISIN: old blank row is replaced, not added to.
    zst_b = _sync_feed(tmp_path / "b", schemes, [
        row("HDFC Bank Ltd", HDFC, 50),
        row("TCS Ltd", TCS, 20),
        row("Infosys Ltd", INFY, "n/a"),
    ])
    sync_mf_portfolios(conn, local_zst_path=zst_b)
    lt = _report(conn)
    assert lt.covered_value == Decimal("700.00")
    assert lt.uncovered_value == Decimal("300.00")
    tcs_rows = [u for u in lt.underlying_stocks if u.name == "TCS Ltd"]
    assert len(tcs_rows) == 1 and tcs_rows[0].total_value == Decimal("200.00")
    assert {u.isin for u in lt.underlying_stocks} == {HDFC, TCS}

    # c. Infosys 30 now readable: all three stored, fully covered and exact.
    zst_c = _sync_feed(tmp_path / "c", schemes, [
        row("HDFC Bank Ltd", HDFC, 50),
        row("TCS Ltd", TCS, 20),
        row("Infosys Ltd", INFY, 30),
    ])
    sync_mf_portfolios(conn, local_zst_path=zst_c)
    lt = _report(conn)
    assert lt.covered_value == Decimal("1000.00")
    assert lt.uncovered_value == Decimal("0.00")
    assert lt.coverage_quality.state == "exact"
    by_isin = {u.isin: u for u in lt.underlying_stocks}
    assert set(by_isin) == {HDFC, TCS, INFY}
    assert by_isin[HDFC].total_value == Decimal("500.00")
    assert by_isin[TCS].total_value == Decimal("200.00")
    assert by_isin[INFY].total_value == Decimal("300.00")

    # d. Infosys dropped from corrected file disappears; remaining 70% is covered.
    zst_d = _sync_feed(tmp_path / "d", schemes, [
        row("HDFC Bank Ltd", HDFC, 50),
        row("TCS Ltd", TCS, 20),
    ])
    sync_mf_portfolios(conn, local_zst_path=zst_d)
    lt = _report(conn)
    assert {u.isin for u in lt.underlying_stocks} == {HDFC, TCS}
    assert lt.covered_value == Decimal("700.00")
    assert lt.uncovered_value == Decimal("300.00")
    assert any(r.code == "partial_disclosure" for r in lt.coverage_quality.reasons)

    # e. An empty/unusable sync for the month leaves the old rows alone.
    zst_e = _sync_feed(tmp_path / "e", schemes, [
        row("Infosys Ltd", INFY, "n/a"),
        row("ITC Ltd", ITC, ""),
    ])
    sync_mf_portfolios(conn, local_zst_path=zst_e)
    lt = _report(conn)
    assert {u.isin for u in lt.underlying_stocks} == {HDFC, TCS}
    assert lt.covered_value == Decimal("700.00")
    conn.close()


def test_real_feed_row_shapes_classified_and_duplicates_negative_rows(tmp_path: Path) -> None:
    from chavanni.core.feeds.mf_portfolios import sync_mf_portfolios

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    specs = [
        ("F1", "INF000A98001", "Equity Scheme", "Flexi Cap Fund", "Shape One"),
        ("F2", "INF000A98002", "Equity Scheme", "Flexi Cap Fund", "Shape Two"),
        ("F3", "INF000A98003", "Equity Scheme", "Flexi Cap Fund", "Shape Three"),
        ("F4", "INF000A98004", "Equity Scheme", "Flexi Cap Fund", "Shape Four"),
        ("F5", "INF000A98005", "Equity Scheme", "Flexi Cap Fund", "Shape Five"),
    ]
    inst_ids = {}
    for key, isin, cat, sub, name in specs:
        inst = _inst(conn, kind="mutual_fund", isin=isin, name=name, category=cat, sub_category=sub)
        inst_ids[key] = inst
        _event(conn, mf_acc, inst, "100")
        _price(conn, inst, "10")  # 1000 each
    # Make one ETF too, matched by ISIN from the feed.
    etf = _inst(
        conn, kind="etf", isin="INF000A98006", name="Shape ETF",
        category="Exchange Traded Funds (ETFs)", sub_category="Equity ETF",
    )
    _event(conn, mf_acc, etf, "100")
    _price(conn, etf, "10")
    schemes = [
        ("F1", "AMC", "Shape One", "INF000A98001"),
        ("F2", "AMC", "Shape Two", "INF000A98002"),
        ("F3", "AMC", "Shape Three", "INF000A98003"),
        ("F4", "AMC", "Shape Four", "INF000A98004"),
        ("F5", "AMC", "Shape Five", "INF000A98005"),
        ("F6", "AMC", "Shape ETF", "INF000A98006"),
    ]

    def h(scheme: str, section: str, sub: str, name: str, isin: str, weight: object) -> tuple[object, ...]:
        return (scheme, "2026-12", "2026-12-31", section, sub, name, isin, None, 1, 1, weight, None)

    rows = [
        # F1: Indian shares (INE 01, IN9 01), foreign shares under Foreign Securities headings,
        # mutual fund unit INF... (even with type 01), ETF units, trust units, debenture, government
        # security and a negative share row.
        h("F1", "Equity & Equity related", "(a) Listed / awaiting listing on Stock Exchanges", "HDFC Bank Ltd", HDFC, 30),
        h("F1", "Equity Shares", "", "Bharti Airtel partly paid", "IN9397D01014", 5),
        h("F1", "Foreign Securities and /or overseas ETF", "", "Alphabet Inc.", "US02079K3059", 10),
        h("F1", "Foreign Securities", "", "Nvidia Corporation", "US67066G1040", 5),
        h("F1", "International Exchange Traded Funds", "", "iShares NASDAQ 100 UCITS ETF", "IE00B53SZB19", 5),
        h("F1", "Mutual Fund Units", "", "HDFC Liquid Fund", "INF179K01VX0", 5),
        h("F1", "Equity & Equity related", "Listed", "India Grid Trust", "INE219X23014", 5),
        h("F1", "Non-Convertible debentures / Bonds", "", "Sample Debentures", "INE000A02010", 5),
        h("F1", "Government Securities", "", "Government of India 2030", "IN0020200153", 5),
        h("F1", "Equity & Equity related", "Listed", "Negative Share Co", "INE000A01098", -5),
        # F2: duplicate same ISIN added together (55 + 5 = 60), negative payable no ISIN, and a
        # listed government security 45 -> total listed 100, covered 1000.
        h("F2", "Equity & Equity related", "Listed", "HDFC Bank Ltd", HDFC, 55),
        h("F2", "Equity & Equity related", "Listed", "HDFC Bank Ltd", HDFC, 5),
        h("F2", "Other Current Assets / (Liabilities)", "", "Net Receivables / (Payables)", "", -5),
        h("F2", "Government Securities", "", "Government of India 2030", "IN0020200153", 45),
        # F3: no-ISIN cash-like name under an equity heading is cash, not a company.
        h("F3", "Equity & Equity related", "Listed", "HDFC Bank Ltd", HDFC, 50),
        h("F3", "Equity & Equity related", "Listed", "Call, Cash & Other Assets", "", 50),
        # F4: no-ISIN company under an equity heading is a company.
        h("F4", "Equity & Equity related", "Listed", "HDFC Bank Ltd", HDFC, 60),
        h("F4", "Equity & Equity related", "Listed", "Unlisted Company With No Isin", "", 40),
        # F5: no-ISIN row with no equity section and a non-cash name is unidentified: its weight is
        # uncovered, never a company.
        h("F5", "", "", "Mystery Holding", "", 40),
        h("F5", "Equity & Equity related", "Listed", "HDFC Bank Ltd", HDFC, 60),
        # F6 ETF: opens up with an ordinary share row.
        h("F6", "Equity & Equity related", "Listed", "Infosys Ltd", INFY, 100),
    ]
    zst = _sync_feed(tmp_path / "shapes", schemes, rows)
    res = sync_mf_portfolios(conn, local_zst_path=zst)
    assert res["matched_schemes"] == 6
    lt = _report(conn)
    by_isin = {u.isin: u for u in lt.underlying_stocks}
    # F1: HDFC300 + Bharti50 + Alphabet100 + Nvidia50 = 500 company value; positive non-shares
    # 25% minus negative share 5% = 20%, covered 70% = 700.
    assert by_isin[HDFC].total_value == (
        Decimal("300.00") + Decimal("600.00") + Decimal("500.00") + Decimal("600.00") + Decimal("600.00")
    )
    assert by_isin["IN9397D01014"].total_value == Decimal("50.00")
    assert by_isin["US02079K3059"].total_value == Decimal("100.00")
    assert by_isin["US67066G1040"].total_value == Decimal("50.00")
    assert by_isin[INFY].total_value == Decimal("1000.00")
    assert "INF179K01VX0" not in by_isin
    assert "IE00B53SZB19" not in by_isin
    assert "INE219X23014" not in by_isin
    assert "INE000A02010" not in by_isin
    assert "IN0020200153" not in by_isin
    assert "INE000A01098" not in by_isin
    names = {u.name for u in lt.underlying_stocks}
    assert "HDFC Liquid Fund" not in names
    assert "Call, Cash & Other Assets" not in names
    assert "Net Receivables / (Payables)" not in names
    assert "Mystery Holding" not in names
    assert "Unlisted Company With No Isin" in names
    f1 = next(f for f in lt.funds if f.instrument_id == inst_ids["F1"])
    assert f1.status == "partial"
    assert f1.covered_value == Decimal("700.00")
    assert f1.uncovered_value == Decimal("300.00")
    assert f1.not_in_shares_value == Decimal("200.00")  # +25% -5% of 1000
    assert f1.trust_units_value == Decimal("50.00")
    f2 = next(f for f in lt.funds if f.instrument_id == inst_ids["F2"])
    assert f2.status == "covered"
    assert f2.covered_value == Decimal("1000.00")
    assert f2.share_weight_pct == Decimal("60.0")
    assert f2.not_in_shares_weight_pct == Decimal("40.0")
    assert f2.not_in_shares_value == Decimal("400.00")
    f3 = next(f for f in lt.funds if f.instrument_id == inst_ids["F3"])
    assert f3.share_weight_pct == Decimal("50.0")
    assert f3.not_in_shares_weight_pct == Decimal("50.0")
    f4 = next(f for f in lt.funds if f.instrument_id == inst_ids["F4"])
    assert f4.share_weight_pct == Decimal("100.0")
    assert "Unlisted Company With No Isin" in names
    f5 = next(f for f in lt.funds if f.instrument_id == inst_ids["F5"])
    assert f5.status == "partial"
    assert f5.covered_value == Decimal("600.00")
    assert f5.uncovered_value == Decimal("400.00")
    assert f5.share_weight_pct == Decimal("60.0")
    f6 = next(f for f in lt.funds if f.instrument_id == etf)
    assert f6.status == "covered"
    assert f6.covered_value == Decimal("1000.00")
    conn.close()


# ----------------------------------------------------------------------------------------------
# Every disclosed row is kept as published (schema v4)
# ----------------------------------------------------------------------------------------------


def _synced_fund(tmp_path: Path, rows: list[tuple[str, str, str, str | None, object]]):
    """Hold ₹1,000 of one fund, sync these (section, name, isin, industry, weight) rows, report."""
    from chavanni.core.feeds.mf_portfolios import sync_mf_portfolios

    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="MF-1", kind="mf_folio")
    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A97001", name="Row Shape Fund",
        category="Equity Scheme", sub_category="Flexi Cap Fund",
    )
    _event(conn, acc, fund, "10")
    _price(conn, fund, "100")
    feed = [
        ("F1", "2026-12", "2026-12-31", section, "", name, isin, industry, 1, 1, weight, None)
        for section, name, isin, industry, weight in rows
    ]
    zst = _sync_feed(tmp_path / "feed", [("F1", "AMC", "Row Shape Fund", "INF000A97001")], feed)
    sync_mf_portfolios(conn, local_zst_path=zst)
    lt = _report(conn)
    conn.close()
    return lt, next(f for f in lt.funds if f.name == "Row Shape Fund")


EQ = "Equity & Equity related"


def test_every_row_without_an_isin_counts_so_a_full_disclosure_is_trusted(tmp_path: Path) -> None:
    lt, fund = _synced_fund(
        tmp_path,
        [
            (EQ, "HDFC Bank Ltd", HDFC, "Banks", 98),
            ("TREPS / Reverse Repo", "Clearing Corporation of India", "", None, 3),
            ("Others", "Net Receivables / (Payables)", "", None, -1),
        ],
    )
    assert fund.status == "covered" and fund.covered_value == Decimal("1000.00")
    assert fund.not_in_shares_value == Decimal("20.00")
    assert {u.name: u.total_value for u in lt.underlying_stocks} == {"HDFC Bank Ltd": Decimal("980.00")}


@pytest.mark.parametrize(
    ("long", "short"), [([70], Decimal("-69.5")), ([70, 30], Decimal("-99"))]
)
def test_short_futures_do_not_turn_percent_weights_into_fractions(
    tmp_path: Path, long: list[int], short: Decimal
) -> None:
    shares = [("HDFC Bank Ltd", HDFC), ("Infosys Ltd", INFY)]
    rows = [(EQ, name, isin, None, w) for (name, isin), w in zip(shares, long, strict=False)]
    lt, fund = _synced_fund(tmp_path, [*rows, ("Derivatives", "HDFC Futures", "", None, float(short))])
    assert all(u.total_value <= Decimal("1000") for u in lt.underlying_stocks)
    assert fund.status != "covered"


def test_fraction_weights_are_still_read_as_percent(tmp_path: Path) -> None:
    lt, fund = _synced_fund(
        tmp_path, [(EQ, "HDFC Bank Ltd", HDFC, None, 0.6), (EQ, "Infosys Ltd", INFY, None, 0.4)]
    )
    assert fund.status == "covered"
    assert {u.name: u.total_value for u in lt.underlying_stocks} == {
        "HDFC Bank Ltd": Decimal("600.00"), "Infosys Ltd": Decimal("400.00"),
    }


@pytest.mark.parametrize("flip", [False, True])
def test_share_and_future_with_one_isin_stay_apart_in_any_order(tmp_path: Path, flip: bool) -> None:
    rows: list[tuple[str, str, str, str | None, object]] = [
        ("Derivatives", "HDFC Bank Ltd", HDFC, None, -10),
        (EQ, "HDFC Bank Ltd", HDFC, "Banks", 60),
        (EQ, "Infosys Ltd", INFY, "IT", 50),
    ]
    lt, fund = _synced_fund(tmp_path, rows[::-1] if flip else rows)
    assert {u.name: u.total_value for u in lt.underlying_stocks} == {
        "HDFC Bank Ltd": Decimal("600.00"), "Infosys Ltd": Decimal("500.00"),
    }
    assert fund.not_in_shares_value == Decimal("-100.00")


@pytest.mark.parametrize("placeholder", ["N/A", "-", "nil", ""])
def test_placeholder_isins_do_not_join_different_rows(tmp_path: Path, placeholder: str) -> None:
    lt, fund = _synced_fund(
        tmp_path,
        [
            (EQ, "HDFC Bank Ltd", HDFC, "Banks", 50),
            (EQ, "Unlisted Co", placeholder, None, 10),
            (EQ, "TREPS", placeholder, None, 40),
        ],
    )
    by_name = {u.name: u for u in lt.underlying_stocks}
    assert by_name["Unlisted Co"].total_value == Decimal("100.00")
    assert by_name["Unlisted Co"].no_isin is True
    assert "TREPS" not in by_name
    assert fund.not_in_shares_value == Decimal("400.00")


def test_a_foreign_fund_named_only_by_its_industry_is_not_a_company(tmp_path: Path) -> None:
    lt, fund = _synced_fund(
        tmp_path,
        [
            ("Privately placed / Unlisted", "Sample Global Innovation S USD ACC", "LU1547288214",
             "Overseas Mutual Fund", 80),
            ("Foreign Securities", "Royal Gold Inc", "US7802871084", "Metals & Mining", 15),
            ("Foreign Securities", "SPDR Gold Shares", "US78463V1070", None, 2),
            ("", "ISHARES MSCI INTERNATIONAL", "US46434V4564", "Financial Services", 3),
        ],
    )
    assert {u.name for u in lt.underlying_stocks} == {"Royal Gold Inc"}
    assert fund.not_in_shares_value == Decimal("850.00")


def test_a_company_with_future_in_its_name_is_a_company(tmp_path: Path) -> None:
    lt, _fund = _synced_fund(
        tmp_path,
        [
            (EQ, "Sample Future Tek Ltd", "INE000A01012", None, 60),
            (EQ, "HDFC Bank Ltd Future 31-Dec-2026", HDFC, None, 40),
        ],
    )
    assert {u.name for u in lt.underlying_stocks} == {"Sample Future Tek Ltd"}


def test_metal_and_repo_rows_are_never_companies(tmp_path: Path) -> None:
    """Real row shapes: metal under an equity heading, and house codes that look like ISINs."""
    lt, fund = _synced_fund(
        tmp_path,
        [
            (EQ, "SILVER PHYSICAL -PURITY 999", "", "Precious Metals", 30),
            ("Others", "GOLD 995 Finnese", "IDIA00190068", "OTHERS", 15),
            ("", "SILVER", "IDIA00269689", None, 5),
            ("", "Silver", "IDIA00500002", None, 5),  # this house code passes the check digit
            ("", "Gold - Mumbai", "IDIA00500001", None, 5),
            ("TREPS / Reverse Repo Investments", "Reverse Repo", "GSECREPO1222", "Sovereign", 10),
            ("Reverse Repo / TREPS", "Clearing Corporation of India Ltd", "GSECREPO1179", None, 5),
            (EQ, "Bank Central Asia Tbk PT", "ID1000109507", "Banks", 10),
            (EQ, "Gold Circuit Electronics Ltd", "TW0002368008", "Electronic Components", 5),
            (EQ, "Sample Finance Ltd", "DUMMY2697584", "Finance", 5),
            (EQ, "Gold Sample Jewellers Ltd", "", None, 5),
        ],
    )
    assert {u.name for u in lt.underlying_stocks} == {
        "Bank Central Asia Tbk PT", "Gold Circuit Electronics Ltd", "Sample Finance Ltd",
        "Gold Sample Jewellers Ltd",
    }
    assert fund.status == "covered"
    assert fund.not_in_shares_value == Decimal("750.00")


# --- matching a held fund to the feed's entries (one fund, several entries after a rename) ---


def test_scheme_name_drops_notes_and_descriptions_however_they_are_written() -> None:
    from chavanni.core.feeds.mf_portfolios import _normalize_scheme_name

    same_fund = [
        "360 ONE Focused Fund - Regular Plan - GROWTH Option",
        "360 ONE Focused Fund - An Open-Ended Equity Scheme investing in maximum 30 stocks",
        "360 ONE Focused Fund(Formerly Known as 360 ONE Focused Equity Fund) - An Open Ended Equity",
        "360 ONE Focused Fund An open ended equity scheme investing in maximum 30 stocks",
        "360 ONE Focused Fund (An open ended scheme (multicap) of at most 30 stocks)",
        "360 ONE Focused Fund (erstwhile known as IIFL Focused Fund ; renamed w.e.f. May 16, 2023",
    ]
    assert {_normalize_scheme_name(name)[0] for name in same_fund} == {"360 one focused"}
    # A name that only mentions the words is left alone.
    assert _normalize_scheme_name("Sample Open Ended Opportunities Fund")[0] == (
        "sample open ended opportunities"
    )


def _matched_entry(held: list[Any], feed: list[Any], *, latest_month: dict[str, str] | None = None, **maps: Any) -> dict[int, str]:
    """The feed entry each held fund is read from, picked in the two steps the sync uses."""
    from chavanni.core.feeds.mf_portfolios import _candidate_scheme_ids, _newest_entry

    candidates = _candidate_scheme_ids(held, feed, **maps)
    return {held_id: _newest_entry(entries, latest_month or {}) for held_id, entries in candidates.items()}


def test_a_renamed_fund_is_matched_to_the_entry_that_still_gets_disclosures() -> None:
    from chavanni.core.feeds.mf_portfolios import _candidate_scheme_ids

    held: list[Any] = [
        {
            "id": 1, "isin": None, "amfi_code": None, "amc": "",
            "name": "Sample Large Cap Fund (erstwhile Bluechip Fund) - Regular Plan - Growth",
        }
    ]
    feed: list[Any] = [
        {"scheme_id": "OLD", "amc": "Sample AMC", "name": "Sample Bluechip Fund"},
        {"scheme_id": "MID", "amc": "Sample AMC", "name": "Sample Large Cap Fund (erstwhile Bluechip Fund)"},
        {"scheme_id": "NEW", "amc": "Sample AMC", "name": "Sample Large Cap Fund"},
    ]
    assert _candidate_scheme_ids(held, feed, isin_map={}, amfi_map={}) == {1: ["MID", "NEW"]}
    months = {"OLD": "2025-05", "MID": "2025-06", "NEW": "2026-11"}
    assert _matched_entry(held, feed, isin_map={}, amfi_map={}, latest_month=months) == {
        1: "NEW"
    }
    # Level months, or months not known: the first entry listed, as before.
    level = {"MID": "2026-11", "NEW": "2026-11"}
    assert _matched_entry(held, feed, isin_map={}, amfi_map={}, latest_month=level) == {
        1: "MID"
    }
    assert _matched_entry(held, feed, isin_map={}, amfi_map={}) == {1: "MID"}
    # An entry with no readable month never wins over one that has a month.
    assert _matched_entry(
        held, feed, isin_map={}, amfi_map={}, latest_month={"NEW": "2019-01"}
    ) == {1: "NEW"}


def test_a_plan_word_that_is_part_of_another_funds_name_does_not_merge_the_two() -> None:
    feed: list[Any] = [
        {"scheme_id": "REGSAV", "amc": "Sample AMC", "name": "Sample Regular Savings Fund"},
        {"scheme_id": "SAV", "amc": "Sample AMC", "name": "Sample Savings Fund"},
        {"scheme_id": "MONTHLY", "amc": "Sample AMC", "name": "Sample Interval Fund - Monthly Interval Plan I"},
        {"scheme_id": "ANNUAL", "amc": "Sample AMC", "name": "Sample Interval Fund - Annual Interval Plan I"},
    ]
    held: list[Any] = [
        {"id": 1, "isin": None, "amfi_code": None, "amc": "", "name": "Sample Savings Fund - Regular Plan - Growth"},
        {"id": 2, "isin": None, "amfi_code": None, "amc": "", "name": "Sample Regular Savings Fund - Direct Plan - Growth"},
        {"id": 3, "isin": None, "amfi_code": None, "amc": "", "name": "Sample Interval Fund - Annual Interval Plan - I - Direct Plan"},
    ]
    # The other fund has the newer month each time; the name still decides.
    months = {"REGSAV": "2026-11", "SAV": "2026-10", "MONTHLY": "2026-11", "ANNUAL": "2026-10"}
    assert _matched_entry(held, feed, isin_map={}, amfi_map={}, latest_month=months) == {
        1: "SAV",
        2: "REGSAV",
        3: "ANNUAL",
    }


def test_sync_reads_a_renamed_fund_from_its_newest_entry(tmp_path: Path) -> None:
    from chavanni.core.feeds.mf_portfolios import sync_mf_portfolios

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    renamed = _inst(
        conn, kind="mutual_fund", isin="INF000A93001",
        name="Sample Large Cap Fund (erstwhile Bluechip Fund) - Regular Plan - Growth",
        category="Equity Scheme", sub_category="Large Cap Fund",
    )
    described = _inst(
        conn, kind="mutual_fund", isin="INF000A93002",
        name="Sample Focused Fund - Regular Plan - GROWTH Option",
        category="Equity Scheme", sub_category="Focused Fund",
    )
    for fund in (renamed, described):
        _event(conn, mf_acc, fund, "10")
        _price(conn, fund, "100")

    def row(sid: str, month: str, name: str, isin: str, pct: int) -> tuple[object, ...]:
        return (sid, month, f"{month}-28", "Equity & Equity Related", "Listed", name, isin, "Banks", 1, 1, pct, None)

    zst = _sync_feed(
        tmp_path,
        [
            # Listed oldest first, as the feed does: each rename started a new entry.
            ("LC1", "Sample AMC", "Sample Large Cap Fund (erstwhile Bluechip Fund)", ""),
            ("LC2", "Sample AMC", "Sample Large Cap Fund", ""),
            ("FO1", "Sample AMC", "Sample Focused Equity Fund (Formerly known as Old Focused Equity Fund)", ""),
            ("FO2", "Sample AMC", "Sample Focused Fund - An Open-Ended Equity Scheme investing in maximum 30 stocks", ""),
        ],
        [
            row("LC1", "2025-06", "HDFC Bank Ltd", HDFC, 60),
            row("LC2", "2026-10", "HDFC Bank Ltd", HDFC, 50),
            row("LC2", "2026-11", "Infosys Ltd", INFY, 55),
            row("FO1", "2023-07", "ITC Ltd", ITC, 40),
            row("FO2", "2026-11", "TCS Ltd", TCS, 45),
        ],
    )
    res = sync_mf_portfolios(conn, local_zst_path=zst)
    assert res["held_schemes"] == 2 and res["matched_schemes"] == 2
    assert res["holdings_upserted"] == 2  # only the newest month of the entry chosen for each fund
    stored = {
        (int(r["scheme_id"]), r["month"], r["holding_isin"])
        for r in conn.execute("SELECT scheme_id, month, holding_isin FROM mf_portfolio_holdings")
    }
    assert stored == {(renamed, "2026-11", INFY), (described, "2026-11", TCS)}
    conn.close()


@pytest.mark.parametrize("no_weight", [None, "", "N/A", 0])
def test_a_newer_month_with_no_weights_does_not_hide_an_older_usable_one(
    tmp_path: Path, no_weight: object
) -> None:
    from chavanni.core.feeds.mf_portfolios import sync_mf_portfolios

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    renamed = _inst(
        conn, kind="mutual_fund", isin="INF000A93001", name="Sample Large Cap Fund - Growth",
        category="Equity Scheme", sub_category="Large Cap Fund",
    )
    same_entry = _inst(
        conn, kind="mutual_fund", isin="INF000A93002", name="Sample Focused Fund - Growth",
        category="Equity Scheme", sub_category="Focused Fund",
    )
    for fund in (renamed, same_entry):
        _event(conn, mf_acc, fund, "10")
        _price(conn, fund, "100")

    def row(sid: str, month: str, name: str, isin: str, pct: object) -> tuple[object, ...]:
        return (sid, month, f"{month}-28", "Equity & Equity Related", "Listed", name, isin, "Banks", 1, 1, pct, None)

    zst = _sync_feed(
        tmp_path,
        [
            ("LC1", "Sample AMC", "Sample Large Cap Fund (erstwhile Bluechip Fund)", ""),
            ("LC2", "Sample AMC", "Sample Large Cap Fund", ""),
            ("FO1", "Sample AMC", "Sample Focused Fund", ""),
        ],
        [
            row("LC1", "2026-10", "HDFC Bank Ltd", HDFC, 60),
            row("LC2", "2026-11", "Infosys Ltd", INFY, no_weight),
            row("FO1", "2026-10", "ITC Ltd", ITC, 40),
            row("FO1", "2026-11", "TCS Ltd", TCS, no_weight),
        ],
    )
    sync_mf_portfolios(conn, local_zst_path=zst)
    stored = {
        (int(r["scheme_id"]), r["month"], r["holding_isin"])
        for r in conn.execute("SELECT scheme_id, month, holding_isin FROM mf_portfolio_holdings")
    }
    assert stored == {(renamed, "2026-10", HDFC), (same_entry, "2026-10", ITC)}
    conn.close()


def test_scheme_name_drops_the_fund_houses_own_code_before_it() -> None:
    from chavanni.core.feeds.mf_portfolios import _normalize_scheme_name

    for name in ("IB01-Sample Large Cap Fund", "ib01 - Sample Large Cap Fund", "Sample Large Cap Fund"):
        assert _normalize_scheme_name(name)[0] == "sample largecap", name
    # Numbers that are part of the name, and codes that say which series it is, stay.
    assert _normalize_scheme_name("360 ONE Focused Fund")[0] == "360 one focused"
    assert _normalize_scheme_name("FMP95-12M Sample Fund")[0] == "fmp95 12m sample"
    assert _normalize_scheme_name("CP3SR2 - Sample Capital Protection Fund")[0] == (
        "cp3sr2 sample capital protection"
    )


def test_entries_with_one_house_code_are_one_fund_even_when_the_name_is_shortened() -> None:
    feed: list[Any] = [
        {"scheme_id": "FULL", "amc": "Sample AMC", "name": "IB21-Sample Non-Cyclical Consumer Fund"},
        {"scheme_id": "SHORT", "amc": "Sample AMC", "name": "IB21-Sample Non-Cycl Consumer Fund"},
        {"scheme_id": "OTHER_CODE", "amc": "Sample AMC", "name": "IB22-Sample Value Fund"},
        {"scheme_id": "OTHER_HOUSE", "amc": "Second AMC", "name": "IB21-Second Value Fund"},
    ]
    held: list[Any] = [
        {
            "id": 1, "isin": None, "amfi_code": None, "amc": "",
            "name": "Sample Non-Cyclical Consumer Fund - Direct Plan - Growth",
        }
    ]
    months = {"FULL": "2026-10", "SHORT": "2026-11", "OTHER_CODE": "2026-12", "OTHER_HOUSE": "2026-12"}
    assert _matched_entry(held, feed, isin_map={}, amfi_map={}, latest_month=months) == {
        1: "SHORT"
    }
    # With no fund house given, the same code could be another house's fund: only the name counts.
    no_house = [{**entry, "amc": ""} for entry in feed]
    assert _matched_entry(held, no_house, isin_map={}, amfi_map={}, latest_month=months) == {
        1: "FULL"
    }


def test_sync_reads_the_entry_that_has_a_code_before_the_funds_name(tmp_path: Path) -> None:
    from chavanni.core.feeds.mf_portfolios import sync_mf_portfolios

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    mf_acc = _account(conn, external_id="MF-1", kind="mf_folio")
    fund = _inst(
        conn, kind="mutual_fund", isin="INF000A93001", name="Sample Large Cap Fund - Direct Plan - Growth",
        category="Equity Scheme", sub_category="Large Cap Fund",
    )
    _event(conn, mf_acc, fund, "10")
    _price(conn, fund, "100")

    def row(sid: str, month: str, name: str, isin: str) -> tuple[object, ...]:
        return (sid, month, f"{month}-28", "Equity & Equity Related", "Listed", name, isin, "Banks", 1, 1, 60, None)

    zst = _sync_feed(
        tmp_path,
        [
            ("PLAIN", "Sample AMC", "Sample Large Cap Fund", ""),
            ("CODED", "Sample AMC", "IB01-Sample Large Cap Fund", ""),
        ],
        [row("PLAIN", "2024-11", "HDFC Bank Ltd", HDFC), row("CODED", "2026-11", "Infosys Ltd", INFY)],
    )
    sync_mf_portfolios(conn, local_zst_path=zst)
    stored = [
        (int(r["scheme_id"]), r["month"], r["holding_isin"])
        for r in conn.execute("SELECT scheme_id, month, holding_isin FROM mf_portfolio_holdings")
    ]
    assert stored == [(fund, "2026-11", INFY)]
    conn.close()


def test_sync_matches_on_the_amfi_name_and_falls_back_to_the_saved_name(tmp_path: Path) -> None:
    from chavanni.core.feeds.mf_portfolios import sync_mf_portfolios

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, external_id="STK-1", kind="demat")

    def held(isin: str, name: str, amfi_name: str) -> int:
        inst = _inst(conn, kind="etf", isin=isin, name=name)
        _event(conn, acc, inst, "10")
        with write_tx(conn):
            conn.execute(
                "UPDATE instruments SET amc = 'SMP Mutual Fund', metadata = json_object('amfi_name', ?) WHERE id = ?",
                (amfi_name, inst),
            )
        return inst

    # Saved under NSE's short name, which matches nothing in the feed.
    midcap = held("INF000A94001", "SMPAMC - SMPMID150ETF", "Sample Nifty Midcap 150 ETF")
    # NSE's short name is closer to another fund of the same house than to this one.
    gold = held("INF000A94002", "SMP MF - SMP GOLD ETF", "Sample MF Gold Exchange Traded Fund")
    renamed = held("INF000A94003", "Sample Bank ETF", "Sample Nifty Bank Index Exchange Traded Scheme")
    # Neither name is in the feed, so it stays unmatched instead of taking a namesake's holdings.
    held("INF000A94004", "SMP MF - SMP LIQUID ETF", "Unlisted Overnight Liquid Scheme")

    def row(sid: str, isin: str) -> tuple[object, ...]:
        return (sid, "2026-11", "2026-11-30", "Equity & Equity Related", "Listed", "Company", isin, "Banks", 1, 1, 90, None)

    zst = _sync_feed(
        tmp_path,
        [
            ("MID", "Sample AMC", "Sample Nifty Midcap 150 ETF", ""),
            ("GROWTH", "SMP Mutual Fund", "SMP MF GROWTH FUND", ""),
            ("GOLD", "Sample AMC", "Sample MF Gold Exchange Traded Fund", ""),
            ("BANK", "Sample AMC", "Sample Bank ETF", ""),
        ],
        [row("MID", HDFC), row("GROWTH", INFY), row("GOLD", RELIANCE), row("BANK", TCS)],
    )
    sync_mf_portfolios(conn, local_zst_path=zst)
    stored = {
        int(r["scheme_id"]): r["holding_isin"]
        for r in conn.execute("SELECT scheme_id, holding_isin FROM mf_portfolio_holdings")
    }
    assert stored == {midcap: HDFC, gold: RELIANCE, renamed: TCS}
    conn.close()


@pytest.mark.parametrize(
    "option",
    [
        "Growth",
        "IDCW",
        "Income Distribution cum capital withdrawal",
        "IDCW (Income Distribution CUM Capital Withdrawal)",
        "Half Yearly -Income Distribution cum capital withdrawal",
        "Fortnightly - Income Distribution cum capital withdrawal",
        "Standard Income Distribution cum capital withdrawal option",
        "Monthly Payout of Income Distribution cum capital withdrawal option",
        "IDCW - Payout & Re-investment of Income Distribution cum capital withdrawal option",
        "Payout of Income Distribution cum capital withdrawal option- Direct",
    ],
)
def test_every_option_of_a_fund_is_matched_to_the_same_entry(option: str) -> None:
    # The second fund's name shares words with the option, and must not be taken for it.
    feed: list[Any] = [
        {"scheme_id": "INCOME", "amc": "Sample AMC", "name": "Sample Large Cap Income Fund"},
        {"scheme_id": "LARGE", "amc": "Sample AMC", "name": "Sample Large Cap Fund"},
    ]
    held: list[Any] = [
        {"id": 1, "isin": None, "amfi_code": None, "amc": "", "name": f"Sample Large Cap Fund - Direct Plan - {option}"},
        {"id": 2, "isin": None, "amfi_code": None, "amc": "", "name": f"Sample Large Cap Income Fund - Direct Plan - {option}"},
    ]
    assert _matched_entry(held, feed, isin_map={}, amfi_map={}) == {1: "LARGE", 2: "INCOME"}


def test_plan_audit_reads_a_direct_plan_with_a_regular_payout_as_direct(tmp_path: Path) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="mf_folio")
    names = {
        "INF000A02011": "Sample Arbitrage Fund - Direct Plan - Regular IDCW Payout",
        "INF000A02012": "Sample Arbitrage Fund - Regular Plan - Growth",
    }
    for isin, name in names.items():
        fund = _inst(conn, kind="mutual_fund", isin=isin, name=name, category="Equity Scheme")
        _event(conn, acc, fund, "10")
        _price(conn, fund, "100")

    lt = _report(conn)
    assert {p.isin: (p.plan_type, p.estimated_annual_drag) for p in lt.plan_audit} == {
        "INF000A02011": ("direct", None),
        "INF000A02012": ("regular", None),
    }
    conn.close()


def _fund(
    conn: sqlite3.Connection,
    acc: int,
    isin: str,
    name: str,
    *,
    price: str | None = "100",
    saved_plan: str | None = None,
    amfi_plan: str | None = None,
) -> int:
    fund = _inst(conn, kind="mutual_fund", isin=isin, name=name, category="Equity Scheme")
    with write_tx(conn):
        conn.execute("UPDATE instruments SET plan_type = ? WHERE id = ?", (saved_plan, fund))
        if amfi_plan:
            conn.execute(
                "UPDATE instruments SET metadata = json_object("
                "'amfi_plan', json_object('isin', isin, 'plan', ?)) WHERE id = ?",
                (amfi_plan, fund),
            )
    _event(conn, acc, fund, "10")
    if price is not None:
        _price(conn, fund, price)
    return fund


@pytest.mark.parametrize(
    ("name", "saved_plan", "amfi_plan", "plan"),
    [
        # A saved plan alone may be the statement parser's guess, or another ISIN's.
        ("Sample Fund - Growth", "direct", None, "unknown"),
        ("Sample Fund - Growth", None, None, "unknown"),
        ("Sample Fund - Growth", "direct", "direct", "direct"),
        ("Sample Fund - Growth", "regular", None, "unknown"),
        ("Sample Fund - Growth", "direct", "regular", "regular"),
        ("Sample Fund - Dir - Growth", None, None, "direct"),
        ("Sample Fund - Reg - Growth", "direct", None, "regular"),
        ("Sample Regular Savings Fund - Growth", "regular", None, "unknown"),
        ("Sample Regular Saving Fund - Direct Plan", None, None, "direct"),
        ("Sample Regular Savings Fund - Regular Plan", None, None, "regular"),
        ("Sample Fund - Regular IDCW", "regular", None, "unknown"),
        ("Sample Fund - Regular Dividend", None, None, "unknown"),
        ("Sample Regular Income Fund", None, None, "unknown"),
        ("Sample Fund - Regular - IDCW Payout", None, None, "regular"),
        ("Sample Fund - Direct Plan - Regular IDCW Payout", None, None, "direct"),
        ("Sample Fund - Regular Plan - Payout - Direct", "regular", None, "unknown"),
        ("Sample Fund - Regular Plan - Payout - Direct", None, "direct", "unknown"),
        # AMFI's plan and a name that clearly says the other one.
        ("Sample Fund - Regular Plan - Growth", None, "direct", "unknown"),
        ("Sample Fund - Direct Growth", "direct", "regular", "unknown"),
    ],
)
def test_plan_audit_reads_the_plan_from_amfi_and_the_name(
    tmp_path: Path, name: str, saved_plan: str | None, amfi_plan: str | None, plan: str
) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="mf_folio")
    _fund(conn, acc, "INF000A02011", name, saved_plan=saved_plan, amfi_plan=amfi_plan)

    assert [p.plan_type for p in _report(conn).plan_audit] == [plan]
    conn.close()


def test_plan_audit_ignores_amfis_plan_for_an_isin_the_fund_no_longer_has(tmp_path: Path) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="mf_folio")
    fund = _fund(conn, acc, "INF000A02011", "Sample Fund - Growth", amfi_plan="direct")
    assert _report(conn).all_direct is True
    with write_tx(conn):
        conn.execute("UPDATE instruments SET isin = 'INF000A02012' WHERE id = ?", (fund,))

    lt = _report(conn)
    assert ([p.plan_type for p in lt.plan_audit], lt.all_direct) == (["unknown"], False)
    conn.close()


def test_plan_audit_says_what_it_cannot_tell(tmp_path: Path) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="mf_folio")
    _fund(conn, acc, "INF000A02011", "Small Fund - Regular Plan", price="50")
    _fund(conn, acc, "INF000A02012", "Unpriced Fund - Regular Plan", price=None)
    _fund(conn, acc, "INF000A02013", "Big Fund - Regular Plan", price="100")
    _fund(conn, acc, "INF000A02014", "Plain Fund - Growth", saved_plan="direct")
    _fund(conn, acc, "INF000A02015", "Sure Fund - Direct Plan", price="900")

    lt = _report(conn)
    assert [(p.scheme_name, p.plan_type, p.market_value) for p in lt.plan_audit] == [
        ("Big Fund - Regular Plan", "regular", Decimal("1000")),
        ("Small Fund - Regular Plan", "regular", Decimal("500")),
        ("Unpriced Fund - Regular Plan", "regular", None),
        ("Plain Fund - Growth", "unknown", Decimal("1000")),
        ("Sure Fund - Direct Plan", "direct", Decimal("9000")),
    ]
    assert lt.regular_plan_value == Decimal("1500")
    assert lt.estimated_annual_commission_drag is None
    assert lt.all_direct is False
    assert lt.plan_audit_notes == [
        "Expense ratios are missing, so the yearly extra cost isn't known.",
        "The Regular total leaves out 1 fund with no price.",
        "1 fund doesn't say whether it is Regular or Direct, so the Regular total may be incomplete.",
    ]
    payload = lookthrough_payload(lt)
    assert payload["regular_plan_value"] == "1500.00"
    assert payload["estimated_annual_commission_drag"] is None
    assert payload["plan_audit"][2]["market_value"] is None
    conn.close()


def test_plan_audit_gives_no_regular_total_when_no_regular_fund_has_a_price(tmp_path: Path) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="mf_folio")
    _fund(conn, acc, "INF000A02012", "Unpriced Fund - Regular Plan", price=None)

    lt = _report(conn)
    assert [p.market_value for p in lt.plan_audit] == [None]
    assert lt.regular_plan_value is None
    assert lt.estimated_annual_commission_drag is None
    assert lt.all_direct is False
    conn.close()


def test_plan_audit_says_all_direct_only_when_every_fund_is_known_direct(tmp_path: Path) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    lt = _report(conn)
    assert (lt.all_direct, lt.estimated_annual_commission_drag, lt.plan_audit_notes) == (False, None, [])
    assert lt.regular_plan_value == Decimal("0")

    acc = _account(conn, kind="mf_folio")
    _fund(conn, acc, "INF000A02011", "Sample Fund - Direct Plan")
    _fund(conn, acc, "INF000A02012", "Unpriced Fund - Direct Plan", price=None)
    lt = _report(conn)
    assert (lt.all_direct, lt.estimated_annual_commission_drag, lt.plan_audit_notes) == (
        True,
        Decimal("0"),
        [],
    )
    assert lt.regular_plan_value == Decimal("0")
    conn.close()


def _ratios(
    conn: sqlite3.Connection,
    code: str,
    isin: str | None,
    regular: str | None = "1.20",
    direct: str | None = "0.60",
    *,
    on: str | None = "2026-12-10",
    isin2: str | None = None,
) -> None:
    with write_tx(conn):
        conn.execute(
            "INSERT INTO fund_expense_ratios (scheme_code, isin, isin2, ter_regular, ter_direct, "
            "ter_date, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (code, isin, isin2, regular, direct, on, TODAY.isoformat()),
        )


def _plan_rows(lt) -> dict[str, Any]:
    return {p.isin: p for p in lt.plan_audit}


def test_plan_audit_uses_published_ratios_for_the_yearly_extra_cost(tmp_path: Path) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="mf_folio")
    _fund(conn, acc, "INF000A02011", "Sample Fund - Regular Plan", price="10000")
    _fund(conn, acc, "INF000A02012", "Fine Fund - Regular Plan", price="10000")
    _fund(conn, acc, "INF000A02013", "Level Fund - Regular Plan", price="10000")
    _fund(conn, acc, "INF000A02014", "Sure Fund - Direct Plan", price="10000")
    _ratios(conn, "1", "INF000A02011")
    _ratios(conn, "2", "INF000A02012", "1.2345", "0.5", on="2026-10-31")  # exactly 45 days old
    _ratios(conn, "3", "INF000A02013", "0.50", "0.50")
    _ratios(conn, "4", "INF000A02014", "0.90", "0.40", on="2026-12-15")

    _fund(conn, acc, "INF000A02015", "Lone Fund - Direct Plan", price="10000")
    _ratios(conn, "5", "INF000A02015", None, "0.37", on="2026-12-15")

    lt = _report(conn)
    rows = _plan_rows(lt)
    assert {isin: (p.estimated_annual_drag, p.ter, p.cost_note) for isin, p in rows.items()} == {
        "INF000A02015": (None, Decimal("0.37"), "Already a Direct plan."),
        "INF000A02011": (Decimal("600.00"), Decimal("1.20"), None),
        "INF000A02012": (Decimal("734.50"), Decimal("1.2345"), None),
        "INF000A02013": (Decimal("0.00"), Decimal("0.50"), None),
        "INF000A02014": (None, Decimal("0.40"), "Already a Direct plan."),
    }
    assert lt.estimated_annual_commission_drag == Decimal("1334.50")
    assert lt.all_direct is False
    assert lt.plan_audit_notes == []

    payload = lookthrough_payload(lt)
    assert payload["expense_ratio_source"] == {
        "name": "TigZig, from AMFI filings",
        "url": "https://www.tigzig.com/apis/mf-nav",
        "oldest_date": "2026-10-31",
        "newest_date": "2026-12-15",
    }
    first = next(p for p in payload["plan_audit"] if p["isin"] == "INF000A02011")
    assert (first["regular_ter"], first["direct_ter"], first["ter_date"], first["ter"]) == (
        "1.20",
        "0.60",
        "2026-12-10",
        "1.20",
    )
    conn.close()


@pytest.mark.parametrize(
    ("published", "shown", "note"),
    [
        ([], None, "No published expense ratio."),
        ([("1.20", None, "2026-12-10")], "1.20", "Only the Regular ratio is published."),
        ([(None, "0.60", "2026-12-10")], None, "Only the Direct ratio is published."),
        ([(None, None, "2026-12-10")], None, "No published expense ratio."),
        ([("1.20", "0.60", None)], None, "The published ratio has no date."),
        (
            [("1.20", "0.60", "2026-10-30")],
            None,
            "The published ratio is from 30 Oct 2026, over 45 days old.",
        ),
        (
            [("1.20", "0.60", "2026-12-16")],
            None,
            "The published ratio is from 16 Dec 2026, after this report's date.",
        ),
        ([("0.60", "1.20", "2026-12-10")], "0.60", "The published Regular ratio is below the Direct ratio."),
        (
            [("1.20", "0.60", "2026-12-10"), ("1.30", "0.60", "2026-12-10")],
            None,
            "Published ratios for this ISIN disagree.",
        ),
        (
            [("1.20", "0.60", "2026-12-10"), ("1.20", "0.60", "2026-12-09")],
            None,
            "Published ratios for this ISIN disagree.",
        ),
    ],
)
def test_plan_audit_says_why_a_yearly_extra_cost_is_unknown(
    tmp_path: Path, published: list[tuple[str | None, ...]], shown: str | None, note: str
) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="mf_folio")
    _fund(conn, acc, "INF000A02011", "Sample Fund - Regular Plan")
    for code, (regular, direct, on) in enumerate(published):
        _ratios(conn, str(code), "INF000A02011", regular, direct, on=on)

    lt = _report(conn)
    row = lt.plan_audit[0]
    assert (row.cost_note, row.estimated_annual_drag) == (note, None)
    assert row.ter == (Decimal(shown) if shown else None)
    assert lt.estimated_annual_commission_drag is None
    conn.close()


@pytest.mark.parametrize(
    ("isin", "amfi_code", "published", "cost"),
    [
        # Every scheme listing the ISIN agrees; one without ratios says nothing.
        (
            "INF000A02011",
            None,
            [("1", "INF000A02011", None, "1.20"), ("2", None, "INF000A02011", "1.20"), ("3", "INF000A02011", None, None)],
            Decimal("6.00"),
        ),
        ("INF000A02011", None, [("1", "INF000A09999", "INF000A02011", "1.20")], Decimal("6.00")),
        (None, "100123", [("100123", "INF000A09999", None, "1.20")], Decimal("6.00")),
        # A fund with an ISIN is never matched by its AMFI code.
        ("INF000A02011", "100123", [("100123", "INF000A09999", None, "1.20")], None),
    ],
)
def test_plan_audit_matches_published_ratios_by_isin_then_amfi_code(
    tmp_path: Path,
    isin: str | None,
    amfi_code: str | None,
    published: list[tuple[str, str | None, str | None, str | None]],
    cost: Decimal | None,
) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="mf_folio")
    fund = _inst(
        conn, kind="mutual_fund", isin=isin, amfi_code=amfi_code, name="Sample Fund - Regular Plan"
    )
    _event(conn, acc, fund, "10")
    _price(conn, fund, "100")
    for code, first, second, regular in published:
        _ratios(conn, code, first, regular, "0.60" if regular else None, isin2=second)

    assert _report(conn).plan_audit[0].estimated_annual_drag == cost
    conn.close()


def test_plan_audit_names_what_a_partial_total_leaves_out(tmp_path: Path) -> None:
    _cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="mf_folio")
    _fund(conn, acc, "INF000A02011", "Sample Fund - Regular Plan", price="10000")
    _fund(conn, acc, "INF000A02012", "Unlisted Fund - Regular Plan")
    _fund(conn, acc, "INF000A02013", "Unpriced Fund - Regular Plan", price=None)
    _ratios(conn, "1", "INF000A02011")
    _ratios(conn, "3", "INF000A02013")

    lt = _report(conn)
    assert lt.estimated_annual_commission_drag == Decimal("600.00")
    assert _plan_rows(lt)["INF000A02013"].cost_note == "No price."
    assert lt.plan_audit_notes == [
        "The yearly extra cost leaves out 2 Regular funds. The table says why.",
        "The Regular total leaves out 1 fund with no price.",
    ]
    # A report for an earlier date can't use a ratio filed after it.
    earlier = compute_look_through(load_ledger(conn, as_of=date(2026, 12, 9)), pan=PAN_A)
    assert earlier.estimated_annual_commission_drag is None
    assert earlier.expense_ratio_source is None
    conn.close()


def test_etf_overlap_in_matrix_mcp_and_risk_notes(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn, PAN_A, "Primary")
    mf_acc = _account(conn, PAN_A, external_id="MF-1", kind="mf_folio")
    demat_acc = _account(conn, PAN_A, external_id="DM-1", kind="demat")

    fund = _inst(
        conn,
        kind="mutual_fund",
        isin="INF000A09001",
        name="Alpha Flexi Cap - Direct Growth",
        category="Equity Scheme",
        sub_category="Flexi Cap Fund",
    )
    etf = _inst(
        conn,
        kind="etf",
        isin="INF000A09002",
        name="Beta Nifty ETF",
        category="Exchange Traded Funds (ETFs)",
        sub_category="Equity ETF",
    )
    _event(conn, mf_acc, fund, "100", "100")
    _price(conn, fund, "100")
    _event(conn, demat_acc, etf, "50", "100")
    _price(conn, etf, "100")

    # Shared: HDFC min(30, 25)=25 + INFY min(20, 25)=20 => 45.0% overlap across 2 common stocks.
    # Hedged/non-share rows must not enter overlap.
    _disclosure(conn, fund, [(HDFC, "HDFC Bank Ltd", "30"), (INFY, "Infosys Ltd", "20"), (TCS, "TCS Ltd", "50")])
    _disclosure(conn, etf, [(HDFC, "HDFC Bank Ltd", "25"), (INFY, "Infosys Ltd", "25"), (RELIANCE, "Reliance Industries", "40")])
    _disclosure(conn, etf, [(TCS, "TCS Ltd Future", "10")], hedged=True)

    ledger = load_ledger(conn, as_of=TODAY)
    lt = compute_look_through(ledger, pan=PAN_A)
    by_pair = {(c.scheme_a_id, c.scheme_b_id): c for c in lt.overlap_matrix}
    pair = by_pair[(fund, etf)]
    mirror = by_pair[(etf, fund)]
    assert (pair.overlap_pct, pair.common_stocks) == (Decimal("45.0"), 2)
    assert (mirror.overlap_pct, mirror.common_stocks) == (pair.overlap_pct, pair.common_stocks)
    from chavanni.core.analytics.lookthrough import overlap

    assert (by_pair[(fund, fund)].overlap_pct, by_pair[(fund, fund)].common_stocks) == overlap(
        ledger.mf_holdings[fund], ledger.mf_holdings[fund]
    )
    assert (by_pair[(etf, etf)].overlap_pct, by_pair[(etf, etf)].common_stocks) == overlap(
        ledger.mf_holdings[etf], ledger.mf_holdings[etf]
    )

    # REST API and MCP agree verbatim, including high_overlap_pairs.
    with _client(cfg, conn) as client:
        api = client.get("/api/analytics/look-through").json()
    mcp = _mcp(cfg, "get_look_through", {"min_overlap_pct": 40.0})
    assert api["overlap_matrix"] == mcp["overlap_matrix"]
    assert mcp["high_overlap_pairs"] == [
        {
            "scheme_a": "Alpha Flexi Cap - Direct Growth",
            "scheme_b": "Beta Nifty ETF",
            "overlap_pct": "45.0",
            "common_stocks": 2,
        }
    ]

    # Summary risk note warns on >=40% MF/ETF overlap and stays dismissed inside the same 10-point band.
    ids = pan_ids(conn)
    notes = compute_risk_notes(ledger, cfg, dismissed={}, pan_ids=ids, pan=PAN_A, lookthrough=lt)
    overlap_note = next(n for n in notes if n.note_key.startswith("overlap:high:"))
    assert overlap_note.severity == "warning"
    assert overlap_note.title == "High fund/ETF overlap (45.0%)"
    assert overlap_note.body == "Alpha Flexi Cap - Direct Growth and Beta Nifty ETF share 2 stocks."
    assert overlap_note.link_path == "/overlap"
    assert overlap_note.link_label == "Inspect overlap"

    hidden = compute_risk_notes(
        ledger,
        cfg,
        dismissed={overlap_note.note_key: ("dismiss", None)},
        pan_ids=ids,
        pan=PAN_A,
        lookthrough=lt,
    )
    assert not any(n.note_key.startswith("overlap:high:") for n in hidden)

    # Shift overlap slightly within 40-49.9% band: dismissal remains effective.
    with write_tx(conn):
        conn.execute(
            "UPDATE mf_portfolio_holdings SET weight = '28' WHERE scheme_id = ? AND holding_isin = ? AND is_hedged = 0",
            (etf, HDFC),
        )
        conn.execute(
            "UPDATE mf_portfolio_holdings SET weight = '37' WHERE scheme_id = ? AND holding_isin = ? AND is_hedged = 0",
            (etf, RELIANCE),
        )
    ledger_band = load_ledger(conn, as_of=TODAY)
    lt_band = compute_look_through(ledger_band, pan=PAN_A)
    pair_band = next(c for c in lt_band.overlap_matrix if c.scheme_a_id == fund and c.scheme_b_id == etf)
    assert pair_band.overlap_pct == Decimal("48.0")
    still_hidden = compute_risk_notes(
        ledger_band,
        cfg,
        dismissed={overlap_note.note_key: ("dismiss", None)},
        pan_ids=ids,
        pan=PAN_A,
        lookthrough=lt_band,
    )
    assert not any(n.note_key.startswith("overlap:high:") for n in still_hidden)
    conn.close()


def test_underlying_company_sources_direct_funds_and_family_merge(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn, PAN_A, "Primary")
    _pan(conn, PAN_B, "Spouse")
    demat_a = _account(conn, PAN_A, external_id="DEMAT-A", kind="demat")
    demat_b = _account(conn, PAN_B, external_id="DEMAT-B", kind="demat")
    mf_a = _account(conn, PAN_A, external_id="MF-A", kind="mf_folio")
    mf_b = _account(conn, PAN_B, external_id="MF-B", kind="mf_folio")

    hdfc = _inst(conn, isin=HDFC, name="HDFC Bank Ltd", ticker="HDFCBANK")
    _event(conn, demat_a, hdfc, "4", "100")  # ₹400 direct (PAN_A)
    _event(conn, demat_b, hdfc, "6", "100")  # ₹600 direct (PAN_B) -> ₹1,000 merged
    _price(conn, hdfc, "100")

    fund = _inst(
        conn,
        kind="mutual_fund",
        isin="INF000A09101",
        name="Shared Flexi Cap - Direct Growth",
        category="Equity Scheme",
        sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_a, fund, "40", "100")  # ₹4,000 (PAN_A)
    _event(conn, mf_b, fund, "60", "100")  # ₹6,000 (PAN_B) -> ₹10,000 merged
    _price(conn, fund, "100")

    etf = _inst(
        conn,
        kind="etf",
        isin="INF000A09102",
        name="Nifty Core ETF",
        category="Exchange Traded Funds (ETFs)",
        sub_category="Equity ETF",
    )
    _event(conn, demat_a, etf, "50", "100")  # ₹5,000 (PAN_A)
    _price(conn, etf, "100")

    _disclosure(conn, fund, [(HDFC, "HDFC Bank Ltd", "25"), (INFY, "Infosys Ltd", "75")])
    _disclosure(conn, etf, [(HDFC, "HDFC Bank Ltd", "30"), (TCS, "TCS Ltd", "70")])

    lt = _report(conn, pan=None)
    by_isin = {u.isin: u for u in lt.underlying_stocks}
    hdfc_exp = by_isin[HDFC]
    assert hdfc_exp.direct_value == Decimal("1000.00")
    assert hdfc_exp.fund_value == Decimal("4000.00")
    assert hdfc_exp.total_value == Decimal("5000.00")
    assert sum(s.value for s in hdfc_exp.sources) == hdfc_exp.total_value
    assert [(s.source_kind, s.instrument_id, s.name, s.value, s.pct_of_company) for s in hdfc_exp.sources] == [
        ("fund", fund, "Shared Flexi Cap - Direct Growth", Decimal("2500.00"), Decimal("50.0")),
        ("fund", etf, "Nifty Core ETF", Decimal("1500.00"), Decimal("30.0")),
        ("direct", hdfc, "HDFC Bank Ltd", Decimal("1000.00"), Decimal("20.0")),
    ]

    with _client(cfg, conn) as client:
        api = client.get("/api/analytics/look-through").json()
    mcp = _mcp(cfg, "get_look_through", {"top_n": 10})
    assert api["underlying_stocks"] == mcp["underlying_stocks"]
    api_hdfc = next(r for r in api["underlying_stocks"] if r["isin"] == HDFC)
    assert api_hdfc["sources"] == [
        {
            "source_kind": "fund",
            "instrument_id": fund,
            "name": "Shared Flexi Cap - Direct Growth",
            "value": "2500.00",
            "pct_of_company": "50.0",
        },
        {
            "source_kind": "fund",
            "instrument_id": etf,
            "name": "Nifty Core ETF",
            "value": "1500.00",
            "pct_of_company": "30.0",
        },
        {
            "source_kind": "direct",
            "instrument_id": hdfc,
            "name": "HDFC Bank Ltd",
            "value": "1000.00",
            "pct_of_company": "20.0",
        },
    ]
    conn.close()


def test_allocate_cents_never_negative_and_preserves_sources_sum(tmp_path: Path) -> None:
    from chavanni.core.analytics.lookthrough import _allocate_cents

    # 10 paisa across 20 equal weights -> ten 0.01 slices, ten 0.00 slices, zero negatives.
    alloc_20 = _allocate_cents(Decimal("0.10"), [Decimal("5")] * 20)
    assert sum(alloc_20, Decimal("0")) == Decimal("0.10")
    assert all(x >= Decimal("0") for x in alloc_20)
    assert alloc_20.count(Decimal("0.01")) == 10
    assert alloc_20.count(Decimal("0.00")) == 10

    # 1 paisa across 100 equal weights -> exact sum, zero negatives.
    alloc_100 = _allocate_cents(Decimal("0.01"), [Decimal("1")] * 100)
    assert sum(alloc_100, Decimal("0")) == Decimal("0.01")
    assert all(x >= Decimal("0") for x in alloc_100)
    assert alloc_100.count(Decimal("0.01")) == 1

    # Mixed signs with a negative payable: positive weights stay >= 0, negative stays <= 0.
    mixed = _allocate_cents(Decimal("1.00"), [Decimal("60.4"), Decimal("41.4"), Decimal("-1.8")])
    assert sum(mixed, Decimal("0")) == Decimal("1.00")
    assert mixed[0] >= Decimal("0") and mixed[1] >= Decimal("0")
    assert mixed[2] <= Decimal("0")

    # Unrounded values preserve the exact sub-paisa total across multi-weight splits.
    unrounded = _allocate_cents(Decimal("1234.5678"), [Decimal("60"), Decimal("40")])
    assert sum(unrounded, Decimal("0")) == Decimal("1234.5678")
    assert all(x > Decimal("0") for x in unrounded)

    sub_paisa_equal = _allocate_cents(Decimal("0.004"), [Decimal("50"), Decimal("50")])
    assert sum(sub_paisa_equal, Decimal("0")) == Decimal("0.004")
    assert all(x >= Decimal("0") for x in sub_paisa_equal)
    assert any(x > Decimal("0") for x in sub_paisa_equal)

    sub_paisa_zero_w = _allocate_cents(Decimal("0.004"), [Decimal("0"), Decimal("100")])
    assert sub_paisa_zero_w == [Decimal("0.00"), Decimal("0.004")]

    unrounded_mixed = _allocate_cents(
        Decimal("1.005"), [Decimal("60.4"), Decimal("41.4"), Decimal("-1.8")]
    )
    assert sum(unrounded_mixed, Decimal("0")) == Decimal("1.005")
    assert unrounded_mixed[0] >= Decimal("0") and unrounded_mixed[1] >= Decimal("0")
    assert unrounded_mixed[2] <= Decimal("0")

    # End-to-end tiny ₹0.10 fund across 20 equal-weight shares: no negative source or exposure,
    # and a direct holding whose fund slice rounds to ₹0.00 does not list the fund in via_names.
    _cfg, conn = _setup(tmp_path)
    _pan(conn, PAN_A, "Primary")
    demat = _account(conn, PAN_A, external_id="DEMAT-TINY", kind="demat")
    mf_acc = _account(conn, PAN_A, external_id="MF-TINY", kind="mf_folio")
    tiny_fund = _inst(
        conn,
        kind="mutual_fund",
        isin="INF000A09199",
        name="Tiny Value Fund - Direct Growth",
        category="Equity Scheme",
        sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, tiny_fund, "0.01", "10")
    _price(conn, tiny_fund, "10")  # market value ₹0.10
    _disclosure(
        conn,
        tiny_fund,
        [(f"INE{i:03d}A01011", f"Equal Co {i:02d}", "5") for i in range(1, 21)],
    )
    direct_20 = _inst(conn, isin="INE020A01011", name="Equal Co 20", ticker="EQ20")
    _event(conn, demat, direct_20, "10", "100")
    _price(conn, direct_20, "100")  # ₹1,000.00 direct; fund slice allocates ₹0.00

    lt = _report(conn, pan=PAN_A)
    assert lt.covered_value == Decimal("1000.10")
    assert len(lt.underlying_stocks) == 11
    for u in lt.underlying_stocks:
        assert u.total_value > Decimal("0")
        assert all(s.value > Decimal("0") for s in u.sources)
        assert sum((s.value for s in u.sources), Decimal("0")) == u.total_value
    co20 = next(u for u in lt.underlying_stocks if u.isin == "INE020A01011")
    assert co20.total_value == Decimal("1000.00")
    assert [(s.source_kind, s.value, s.pct_of_company) for s in co20.sources] == [
        ("direct", Decimal("1000.00"), Decimal("100.0")),
    ]
    assert co20.via_names == ()
    assert (
        sum((u.total_value for u in lt.underlying_stocks), Decimal("0")) + lt.not_in_shares_value
        == lt.covered_value
    )
    conn.close()


def test_underlying_company_sources_keeps_negative_offset_and_reconciles(tmp_path: Path) -> None:
    from dataclasses import replace

    from chavanni.core.ledger.engine import compute_holdings, replay_lots

    _cfg, conn = _setup(tmp_path)
    _pan(conn, PAN_A, "Primary")
    demat = _account(conn, PAN_A, external_id="DEMAT-NEG", kind="demat")
    mf_acc = _account(conn, PAN_A, external_id="MF-NEG", kind="mf_folio")

    hdfc = _inst(conn, isin=HDFC, name="HDFC Bank Ltd", ticker="HDFCBANK")
    _event(conn, demat, hdfc, "2", "100")
    _price(conn, hdfc, "100")

    fund = _inst(
        conn,
        kind="mutual_fund",
        isin="INF000A09200",
        name="Offset Flexi Cap - Direct Growth",
        category="Equity Scheme",
        sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_acc, fund, "10", "100")
    _price(conn, fund, "100")  # ₹1,000.00 -> 100% HDFC
    _disclosure(conn, fund, [(HDFC, "HDFC Bank Ltd", "100")])

    ledger = load_ledger(conn, as_of=TODAY)
    base_holdings = compute_holdings(ledger, replay_lots(ledger), pan=PAN_A)

    # Direct -200.00 + Fund +1000.00 -> net 800.00; keep the negative source so sums and % reconcile.
    partial_offset = [
        replace(h, market_value=Decimal("-200.00")) if h.instrument_id == hdfc else h
        for h in base_holdings
    ]
    lt_offset = compute_look_through(ledger, pan=PAN_A, holdings_list=partial_offset)
    hdfc_exp = next(u for u in lt_offset.underlying_stocks if u.isin == HDFC)
    assert hdfc_exp.total_value == Decimal("800.00")
    assert [(s.source_kind, s.value, s.pct_of_company) for s in hdfc_exp.sources] == [
        ("fund", Decimal("1000.00"), Decimal("125.0")),
        ("direct", Decimal("-200.00"), Decimal("-25.0")),
    ]
    assert sum((s.value for s in hdfc_exp.sources), Decimal("0")) == hdfc_exp.total_value
    assert sum((s.pct_of_company for s in hdfc_exp.sources), Decimal("0")) == Decimal("100.0")

    # Direct -1000.00 + Fund +1000.00 -> net 0.00; omitted rather than showing a made-up 0.0%.
    full_offset = [
        replace(h, market_value=Decimal("-1000.00")) if h.instrument_id == hdfc else h
        for h in base_holdings
    ]
    lt_zero = compute_look_through(ledger, pan=PAN_A, holdings_list=full_offset)
    assert not any(u.isin == HDFC for u in lt_zero.underlying_stocks)
    conn.close()


def test_fund_drilldown_top_holdings_sectors_family_merge_and_mcp_omission(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    _pan(conn, PAN_A, "Primary")
    _pan(conn, PAN_B, "Spouse")
    demat_a = _account(conn, PAN_A, external_id="DEMAT-A", kind="demat")
    mf_a = _account(conn, PAN_A, external_id="MF-A", kind="mf_folio")
    mf_b = _account(conn, PAN_B, external_id="MF-B", kind="mf_folio")

    mf = _inst(
        conn,
        kind="mutual_fund",
        isin="INF000A09301",
        name="Family Flexi Cap - Direct Growth",
        category="Equity Scheme",
        sub_category="Flexi Cap Fund",
    )
    _event(conn, mf_a, mf, "40", "100")  # ₹4,000 (PAN_A)
    _event(conn, mf_b, mf, "60", "100")  # ₹6,000 (PAN_B) -> ₹10,000 merged
    _price(conn, mf, "100")

    etf = _inst(
        conn,
        kind="etf",
        isin="INF000A09302",
        name="Core Index ETF",
        category="Exchange Traded Funds (ETFs)",
        sub_category="Equity ETF",
    )
    _event(conn, demat_a, etf, "50", "100")  # ₹5,000 (PAN_A)
    _price(conn, etf, "100")

    uncovered = _inst(
        conn,
        kind="mutual_fund",
        isin="INF000A09303",
        name="Missing Disclosure Fund - Direct Growth",
        category="Equity Scheme",
        sub_category="Large Cap Fund",
    )
    _event(conn, mf_a, uncovered, "10", "100")
    _price(conn, uncovered, "100")

    # 16 valid-ISIN equity holdings + 2 no-ISIN equity holdings = 18 shares summing to 90%,
    # plus 10% listed cash/debt = 100%. Weights strictly descending so top-15 order is exact.
    mf_rows: list[tuple[str, str, str, str | None, str]] = [
        ("INE001A01011", "Alpha Bank Ltd", "12", "Financial Services", "equity"),
        ("INE002A01011", "Beta Tech Ltd", "10", "IT", "equity"),
        ("INE003A01011", "Gamma Energy Ltd", "8", "Energy", "equity"),
        ("", "No ISIN One Ltd", "7", "Healthcare", "equity"),
        ("", "No ISIN Two Ltd", "6", "Healthcare", "equity"),
        ("INE004A01011", "Delta Co", "5", "Financial Services", "equity"),
        ("INE005A01011", "Epsilon Co", "5", "IT", "equity"),
        ("INE006A01011", "Zeta Co", "4", "Energy", "equity"),
        ("INE007A01011", "Eta Co", "4", "Consumer", "equity"),
        ("INE008A01011", "Theta Co", "4", "Consumer", "equity"),
        ("INE009A01011", "Iota Co", "4", "Auto", "equity"),
        ("INE010A01011", "Kappa Co", "3", "Auto", "equity"),
        ("INE011A01011", "Lambda Co", "3", "Industrials", "equity"),
        ("INE012A01011", "Mu Co", "3", "Industrials", "equity"),
        ("INE013A01011", "Nu Co", "3", "Materials", "equity"),
        ("INE014A01011", "Xi Co", "3", "Utilities", "equity"),
        ("INE015A01011", "Omicron Co", "3", "Telecom", "equity"),
        ("INE016A01011", "Pi Co", "3", None, "equity"),
        ("", "Listed Cash", "10", None, "debt"),
    ]
    assert sum(Decimal(r[2]) for r in mf_rows) == Decimal("100")
    with write_tx(conn):
        for isin, name, weight, sector, asset_type in mf_rows:
            conn.execute(
                "INSERT INTO mf_portfolio_holdings "
                "(scheme_id, month, holding_isin, holding_name, weight, asset_type, sector, market_cap, is_hedged, source) "
                "VALUES (?, '2026-12', ?, ?, ?, ?, ?, NULL, 0, 'test')",
                (mf, isin, name, weight, asset_type, sector),
            )
        conn.execute(
            "INSERT INTO mf_portfolio_holdings "
            "(scheme_id, month, holding_isin, holding_name, weight, asset_type, sector, market_cap, is_hedged, source) "
            "VALUES (?, '2026-12', ?, 'HDFC Bank Ltd', '60', 'equity', 'Financial Services', NULL, 0, 'test')",
            (etf, HDFC),
        )
        conn.execute(
            "INSERT INTO mf_portfolio_holdings "
            "(scheme_id, month, holding_isin, holding_name, weight, asset_type, sector, market_cap, is_hedged, source) "
            "VALUES (?, '2026-12', ?, 'Infosys Ltd', '40', 'equity', 'IT', NULL, 0, 'test')",
            (etf, INFY),
        )

    lt = _report(conn, pan=None)
    funds_by_id = {f.instrument_id: f for f in lt.funds}
    mf_lt = funds_by_id[mf]
    assert mf_lt.market_value == Decimal("10000.00")
    assert mf_lt.stocks_count == 18
    assert len(mf_lt.top_holdings) == 15
    assert mf_lt.top_holdings[0].name == "Alpha Bank Ltd"
    assert mf_lt.top_holdings[0].value == Decimal("1200.00")
    assert mf_lt.top_holdings[0].weight_pct == Decimal("12.0")

    # Both no-ISIN rows stay distinct and merge cleanly across PAN_A + PAN_B.
    by_name = {h.name: h for h in mf_lt.top_holdings}
    assert by_name["No ISIN One Ltd"].value == Decimal("700.00")
    assert by_name["No ISIN One Ltd"].weight_pct == Decimal("7.0")
    assert by_name["No ISIN Two Ltd"].value == Decimal("600.00")
    assert by_name["No ISIN Two Ltd"].weight_pct == Decimal("6.0")

    # Every top holding matches the exact merged source stake in underlying_stocks.
    source_by_isin_or_name: dict[tuple[str | None, str], Decimal] = {}
    for u in lt.underlying_stocks:
        for s in u.sources:
            if s.source_kind == "fund" and s.instrument_id == mf:
                source_by_isin_or_name[(u.isin, u.name)] = s.value
    for h in mf_lt.top_holdings:
        assert h.value == source_by_isin_or_name[(h.isin, h.name)]

    # Sector breakdown covers ALL 18 equity rows (including the 3 outside top 15: Utilities, Telecom, Unclassified).
    assert mf_lt.covered_value is not None and mf_lt.not_in_shares_value is not None
    equity_total = mf_lt.covered_value - mf_lt.not_in_shares_value
    assert equity_total == Decimal("9000.00")
    assert sum((s.value for s in mf_lt.sector_breakdown), Decimal("0")) == equity_total
    sector_map = {s.label: (s.value, s.pct) for s in mf_lt.sector_breakdown}
    assert sector_map["Financial Services"] == (Decimal("1700.00"), Decimal("17.0"))
    assert sector_map["Healthcare"] == (Decimal("1300.00"), Decimal("13.0"))
    assert sector_map["Utilities"] == (Decimal("300.00"), Decimal("3.0"))
    assert sector_map["Telecom"] == (Decimal("300.00"), Decimal("3.0"))
    assert sector_map["Unclassified"] == (Decimal("300.00"), Decimal("3.0"))

    # ETF drill-down populated; uncovered fund stays empty.
    etf_lt = funds_by_id[etf]
    assert [(h.name, h.value, h.weight_pct) for h in etf_lt.top_holdings] == [
        ("HDFC Bank Ltd", Decimal("3000.00"), Decimal("60.0")),
        ("Infosys Ltd", Decimal("2000.00"), Decimal("40.0")),
    ]
    assert [(s.label, s.value, s.pct) for s in etf_lt.sector_breakdown] == [
        ("Financial Services", Decimal("3000.00"), Decimal("60.0")),
        ("IT", Decimal("2000.00"), Decimal("40.0")),
    ]
    assert funds_by_id[uncovered].top_holdings == ()
    assert funds_by_id[uncovered].sector_breakdown == ()

    # REST includes top_holdings & sector_breakdown; MCP (and /api/ext/look-through) omit both while keeping sources.
    with _client(cfg, conn) as client:
        api = client.get("/api/analytics/look-through").json()
    mcp = _mcp(cfg, "get_look_through", {"top_n": 10})
    api_mf = next(f for f in api["funds"] if f["instrument_id"] == mf)
    assert len(api_mf["top_holdings"]) == 15
    assert api_mf["top_holdings"][0]["value"] == "1200.00"
    assert len(api_mf["sector_breakdown"]) > 0
    assert all("top_holdings" not in f and "sector_breakdown" not in f for f in mcp["funds"])
    assert all("sources" in u for u in mcp["underlying_stocks"])
    conn.close()


def test_foreign_equity_marked_etf_or_fund_leaves_direct_stocks_in_lookthrough_and_overview(
    tmp_path: Path,
) -> None:
    """A foreign equity marked company_share=False is an ETF/fund in Look-Through and Overview."""
    from chavanni.core.ledger.listing import set_company_share_batch

    cfg, conn = _setup(tmp_path)
    _pan(conn)
    acc = _account(conn, kind="broker", institution="Sample US Broker")
    with write_tx(conn):
        voo = int(
            conn.execute(
                "INSERT INTO instruments (kind, ticker, name, currency, exchange) "
                "VALUES ('equity', 'VOO', 'Vanguard S&P 500', 'USD', 'NYSE')"
            ).lastrowid
        )
        aapl = int(
            conn.execute(
                "INSERT INTO instruments (kind, isin, ticker, name, currency, exchange) "
                "VALUES ('equity', 'US0378331005', 'AAPL', 'Apple Inc', 'USD', 'NASDAQ')"
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO fx_rates (base, quote, as_of, rate, source) "
            "VALUES ('USD', 'INR', '2025-05-10', '85.00', 'manual'), "
            "('USD', 'INR', '2026-12-15', '86.00', 'manual')"
        )
        conn.execute(
            "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, "
            "price, amount, fees, currency, source_kind, dedup_key, occurrence_index, detail, created_at) "
            "VALUES ('BUY', ?, ?, '2025-05-10', '2', '500', '1000', '0', 'USD', 'manual', 'k-voo', 0, '{}', '2026-12-15T00:00:00Z'), "
            "('BUY', ?, ?, '2025-05-10', '1', '200', '200', '0', 'USD', 'manual', 'k-aapl', 0, '{}', '2026-12-15T00:00:00Z')",
            (acc, voo, acc, aapl),
        )
        conn.execute(
            "INSERT INTO prices (instrument_id, as_of, source, price, prev_close, currency) "
            "VALUES (?, '2026-12-15', 'manual', '550', '550', 'USD'), "
            "(?, '2026-12-15', 'manual', '250', '250', 'USD')",
            (voo, aapl),
        )

    set_company_share_batch(conn, [(voo, False), (aapl, True)])

    with _client(cfg, conn) as client:
        lt_api = client.get("/api/analytics/look-through").json()
        ov_api = client.get("/api/overview").json()

    # VOO is excluded from direct underlying stocks and treated as an uncovered ETF; AAPL stays direct.
    assert [u["name"] for u in lt_api["underlying_stocks"]] == ["Apple Inc"]
    assert lt_api["effective_stocks"] == "1.0"
    assert Decimal(lt_api["coverage_pct"]) < Decimal("100.0")
    assert any(
        f["instrument_id"] == voo
        and f["kind"] == "etf"
        and f["status"] == "uncovered"
        and f["reason_code"] == "no_disclosure"
        for f in lt_api["funds"]
    )
    assert any(
        u["instrument_id"] == voo
        and u["kind"] == "etf"
        and u["reason_code"] == "no_disclosure"
        for u in lt_api["uncovered_holdings"]
    )

    # Asset allocation and Overview Asset Mix bucket VOO into ETFs and AAPL into Direct Stocks.
    lt_alloc = {s["label"]: s["value"] for s in lt_api["asset_allocation"]}
    ov_alloc = {r["label"]: r["market_value"] for r in ov_api["allocation_rows"]}
    ov_mix = {s["label"]: s["value"] for s in ov_api["asset_mix"]}
    expected_voo = f"{Decimal('2') * Decimal('550') * Decimal('86'):.2f}"
    expected_aapl = f"{Decimal('1') * Decimal('250') * Decimal('86'):.2f}"
    assert lt_alloc == {"ETFs": expected_voo, "Direct Stocks": expected_aapl}
    assert ov_alloc == {"ETFs": expected_voo, "Direct Stocks": expected_aapl}
    assert ov_mix == {"ETFs": expected_voo, "Direct Stocks": expected_aapl}
    assert ov_api["market_cap_eligible_count"] == 1

    # When a monthly disclosure exists for VOO, look-through opens it rather than leaving it uncovered.
    _disclosure(conn, voo, [("US0378331005", "Apple Inc", "100")], month="2026-11")
    lt_with_disc = compute_look_through(load_ledger(conn, as_of=TODAY))
    assert lt_with_disc.coverage_pct == Decimal("100.0")
    assert any(f.instrument_id == voo and f.status == "covered" for f in lt_with_disc.funds)
    assert len(lt_with_disc.underlying_stocks) == 1
    assert lt_with_disc.underlying_stocks[0].fund_value == Decimal(expected_voo)
    assert lt_with_disc.underlying_stocks[0].direct_value == Decimal(expected_aapl)
    conn.close()
