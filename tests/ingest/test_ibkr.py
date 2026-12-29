"""Tests for Interactive Brokers (IBKR) Activity Statement CSV parser.

All accounts, symbols, ISINs, and amounts are synthetic.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.ingest.accounts import manual_account_identity
from chavanni.core.ingest.models import IngestionError
from chavanni.core.ingest.parsers import detect, ibkr, parse
from chavanni.core.ingest.pipeline import commit_import, preview_import
from chavanni.core.ledger.engine import compute_holdings, load_ledger, replay_lots
from tests.support.app import fresh_db as _fresh_db

PAN_A = "ABCDE1234F"
ACCOUNT_ID = "U1234567"
CONFIRMATIONS = {f"broker:Interactive Brokers:{ACCOUNT_ID}": PAN_A}


def _csv_bytes(rows: list[list[str]], *, quote_all: bool = False) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(
        buf,
        quoting=csv.QUOTE_ALL if quote_all else csv.QUOTE_MINIMAL,
        lineterminator="\n",
    )
    writer.writerows(rows)
    return buf.getvalue().encode()


def _sample_rows() -> list[list[str]]:
    return [
        ["Statement", "Header", "Field Name", "Field Value"],
        ["Statement", "Data", "BrokerName", "Interactive Brokers LLC"],
        ["Statement", "Data", "Title", "Activity Statement"],
        ["Statement", "Data", "Period", "January 1, 2025 - December 31, 2025"],
        ["Account Information", "Header", "Field Name", "Field Value"],
        ["Account Information", "Data", "Name", "Sample Investor"],
        ["Account Information", "Data", "Account", ACCOUNT_ID],
        [
            "Financial Instrument Information",
            "Header",
            "Asset Category",
            "Symbol",
            "Description",
            "Conid",
            "Security ID",
            "Listing Exch",
            "Type",
        ],
        [
            "Financial Instrument Information",
            "Data",
            "Stocks",
            "ACME",
            "ACME CORP",
            "10001",
            "US0000000010",
            "NASDAQ",
            "COMMON",
        ],
        [
            "Financial Instrument Information",
            "Data",
            "Stocks",
            "VETF",
            "SAMPLE INDEX ETF",
            "10002",
            "",
            "ARCA",
            "ETF",
        ],
        [
            "Trades",
            "Header",
            "DataDiscriminator",
            "Asset Category",
            "Currency",
            "Symbol",
            "Date/Time",
            "Quantity",
            "T. Price",
            "Proceeds",
            "Comm/Fee",
            "Code",
        ],
        [
            "Trades",
            "Data",
            "Order",
            "Stocks",
            "USD",
            "ACME",
            "2025-02-10, 10:15:00",
            "10",
            "100.00",
            "-1000.00",
            "-1.00",
            "O",
        ],
        # Individual fill beneath the Order above: must be ignored so ACME isn't double-counted.
        [
            "Trades",
            "Data",
            "Trade",
            "Stocks",
            "USD",
            "ACME",
            "2025-02-10, 10:15:00",
            "10",
            "100.00",
            "-1000.00",
            "-1.00",
            "O",
        ],
        [
            "Trades",
            "Data",
            "Order",
            "Stocks",
            "USD",
            "ACME",
            "2025-06-20, 14:30:00",
            "-4",
            "125.00",
            "500.00",
            "-1.05",
            "C",
        ],
        ["Trades", "SubTotal", "", "Stocks", "USD", "ACME", "", "6", "", "-500.00", "-2.05", ""],
        # Second Trades row with ticker only (no entry in Financial Instrument Information):
        # its ISIN should be picked up from the dividend description below.
        [
            "Trades",
            "Data",
            "Order",
            "Stocks",
            "USD",
            "BETA",
            "2025-03-01, 09:35:00",
            "5",
            "50.00",
            "-250.00",
            "-0.50",
            "O",
        ],
        # ETF trade without ISIN.
        [
            "Trades",
            "Data",
            "Order",
            "Stocks",
            "USD",
            "VETF",
            "2025-04-02, 11:00:00",
            "2",
            "200.00",
            "-400.00",
            "-1.00",
            "O",
        ],
        # Unsupported option trade: must be warned, not silently dropped.
        [
            "Trades",
            "Data",
            "Order",
            "Equity and Index Options",
            "USD",
            "ACME 20JUN25 120 C",
            "2025-04-05, 11:00:00",
            "1",
            "5.00",
            "-500.00",
            "-0.65",
            "O",
        ],
        # Second Header block inside Trades (Forex).
        [
            "Trades",
            "Header",
            "DataDiscriminator",
            "Asset Category",
            "Currency",
            "Symbol",
            "Date/Time",
            "Quantity",
            "T. Price",
            "Proceeds",
            "Comm in USD",
            "Code",
        ],
        [
            "Trades",
            "Data",
            "Order",
            "Forex",
            "USD",
            "EUR.USD",
            "2025-02-09, 08:00:00",
            "1000",
            "1.08",
            "-1080.00",
            "-2.00",
            "",
        ],
        ["Dividends", "Header", "Currency", "Date", "Description", "Amount"],
        [
            "Dividends",
            "Data",
            "USD",
            "2025-05-15",
            "ACME(US0000000010) Cash Dividend USD 1.00 per Share (Ordinary Dividend)",
            "10.00",
        ],
        [
            "Dividends",
            "Data",
            "USD",
            "2025-08-15",
            "BETA(US0000000028) Cash Dividend USD 2.00 per Share (Ordinary Dividend)",
            "10.00",
        ],
        ["Dividends", "Data", "Total", "", "", "20.00"],
        ["Withholding Tax", "Header", "Currency", "Date", "Description", "Amount", "Code"],
        [
            "Withholding Tax",
            "Data",
            "USD",
            "2025-05-15",
            "ACME(US0000000010) Cash Dividend USD 1.00 per Share - US Tax",
            "-2.50",
            "",
        ],
        # Unmatched withholding tax row: must warn clearly.
        [
            "Withholding Tax",
            "Data",
            "USD",
            "2025-09-01",
            "GAMMA(US0000000036) Cash Dividend - US Tax",
            "-1.25",
            "",
        ],
        [
            "Corporate Actions",
            "Header",
            "Asset Category",
            "Currency",
            "Report Date",
            "Date/Time",
            "Description",
            "Quantity",
            "Proceeds",
            "Value",
            "Code",
        ],
        [
            "Corporate Actions",
            "Data",
            "Stocks",
            "USD",
            "2025-10-01",
            "2025-10-01",
            "ACME(US0000000010) Split 2 for 1",
            "6",
            "0",
            "0",
            "",
        ],
        [
            "Open Positions",
            "Header",
            "DataDiscriminator",
            "Asset Category",
            "Currency",
            "Symbol",
            "Quantity",
            "Mult",
            "Cost Price",
            "Cost Basis",
            "Close Price",
            "Value",
        ],
        [
            "Open Positions",
            "Data",
            "Summary",
            "Stocks",
            "USD",
            "ACME",
            "6",
            "1",
            "100.10",
            "600.60",
            "130.00",
            "780.00",
        ],
    ]


@pytest.mark.parametrize("quote_all", [False, True])
def test_detect_activity_statement_csv(quote_all: bool) -> None:
    raw = _csv_bytes(_sample_rows(), quote_all=quote_all)
    det = detect(raw, "activity_2025.csv")
    assert det.parser == "ibkr"
    assert det.confidence >= 0.9


def test_detect_ignores_non_ibkr_and_binary_files() -> None:
    assert ibkr.detect_ibkr(b"date,action,symbol\n2025-01-01,Buy,ACME\n", "other.csv") is None
    assert ibkr.detect_ibkr(b"%PDF-1.7\nStatement,Header,Field Name,Field Value", "s.pdf") is None
    assert ibkr.detect_ibkr(b"PK\x03\x04Statement,Header,Field Name,Field Value", "s.xlsx") is None


def test_parse_activity_statement_csv_extracts_trades_dividends_snapshots_and_warnings() -> None:
    raw = _csv_bytes(_sample_rows())
    stmt = parse(detect(raw, "ibkr_2025.csv"), raw, "ibkr_2025.csv")

    assert stmt.source_kind == "ibkr_activity_csv"
    assert len(stmt.accounts) == 1
    acc = stmt.accounts[0]
    assert (acc.kind, acc.institution, acc.external_id) == ("broker", "Interactive Brokers", ACCOUNT_ID)
    assert acc.coverage_start == date(2025, 1, 1)
    assert acc.coverage_end == date(2025, 12, 31)

    # Check instruments: ACME (ISIN from info), BETA (ISIN seeded from dividend description), VETF (ETF).
    assert stmt.instruments["US0000000010"].ticker == "ACME"
    assert stmt.instruments["US0000000028"].ticker == "BETA"
    assert stmt.instruments["EQUITY:VETF"].kind == "etf"
    assert stmt.instruments["EQUITY:VETF"].currency == "USD"

    buys_sells = [e for e in stmt.events if e.event_type in ("BUY", "SELL")]
    assert len(buys_sells) == 4  # ACME buy (Order only), ACME sell, BETA buy, VETF buy
    acme_buy = next(e for e in buys_sells if e.instrument_key == "US0000000010" and e.event_type == "BUY")
    assert acme_buy.quantity == Decimal("10")
    assert acme_buy.price == Decimal("100.00")
    assert acme_buy.amount == Decimal("1000.00")
    assert acme_buy.fees == Decimal("1.00")
    assert acme_buy.currency == "USD"
    assert acme_buy.detail["ibkr_codes"] == "O"

    acme_sell = next(e for e in buys_sells if e.instrument_key == "US0000000010" and e.event_type == "SELL")
    assert acme_sell.quantity == Decimal("4")
    assert acme_sell.price == Decimal("125.00")
    assert acme_sell.amount == Decimal("500.00")
    assert acme_sell.fees == Decimal("1.05")

    divs = {e.instrument_key: e for e in stmt.events if e.event_type == "DIVIDEND"}
    assert set(divs) == {"US0000000010", "US0000000028"}
    assert divs["US0000000010"].amount == Decimal("10.00")
    assert divs["US0000000010"].detail == {
        "foreign_tax_withheld": "2.5",
        "dividend_tax_date": "2025-05-15",
        "dividend_tax_country": "US",
    }
    assert divs["US0000000028"].detail == {}

    assert len(stmt.snapshots) == 1
    snap = stmt.snapshots[0]
    assert snap.instrument_key == "US0000000010"
    assert snap.as_of == date(2025, 12, 31)
    assert snap.reported_units == Decimal("6")
    assert snap.reported_value == Decimal("780.00")

    joined = "\n".join(stmt.warnings)
    assert "Equity and Index Options" in joined
    assert "Forex" in joined
    assert "GAMMA" in joined
    assert "corporate action" in joined.lower()


def test_parse_falls_back_to_trade_rows_when_no_order_rows_exist() -> None:
    rows = [
        ["Statement", "Header", "Field Name", "Field Value"],
        ["Statement", "Data", "BrokerName", "Interactive Brokers"],
        ["Account Information", "Header", "Field Name", "Field Value"],
        ["Account Information", "Data", "Account", ACCOUNT_ID],
        [
            "Trades",
            "Header",
            "DataDiscriminator",
            "Asset Category",
            "Currency",
            "Symbol",
            "Date/Time",
            "Quantity",
            "T. Price",
            "Proceeds",
            "Comm/Fee",
            "Code",
        ],
        [
            "Trades",
            "Data",
            "Trade",
            "Stocks",
            "USD",
            "ACME",
            "2025-03-01, 10:00:00",
            "3",
            "50.00",
            "-150.00",
            "-1.00",
            "O",
        ],
    ]
    raw = _csv_bytes(rows)
    stmt = parse(detect(raw, "trades_only.csv"), raw, "trades_only.csv")
    assert len(stmt.events) == 1
    assert stmt.events[0].event_type == "BUY"
    assert stmt.events[0].quantity == Decimal("3")


def test_parse_warns_on_proceeds_mismatch_and_excessive_tax_rate() -> None:
    rows = [
        ["Statement", "Header", "Field Name", "Field Value"],
        ["Statement", "Data", "BrokerName", "Interactive Brokers"],
        ["Account Information", "Header", "Field Name", "Field Value"],
        ["Account Information", "Data", "Account", ACCOUNT_ID],
        [
            "Trades",
            "Header",
            "DataDiscriminator",
            "Asset Category",
            "Currency",
            "Symbol",
            "Date/Time",
            "Quantity",
            "T. Price",
            "Proceeds",
            "Comm/Fee",
            "Code",
        ],
        [
            "Trades",
            "Data",
            "Order",
            "Stocks",
            "USD",
            "ACME",
            "2025-03-01",
            "10",
            "50.00",
            "-999.00",
            "-1.00",
            "O",
        ],
        ["Dividends", "Header", "Currency", "Date", "Description", "Amount"],
        ["Dividends", "Data", "USD", "2025-05-01", "ACME(US0000000010) Cash Dividend", "10.00"],
        ["Withholding Tax", "Header", "Currency", "Date", "Description", "Amount", "Code"],
        ["Withholding Tax", "Data", "USD", "2025-05-01", "ACME(US0000000010) Tax", "-5.00", ""],
    ]
    raw = _csv_bytes(rows)
    stmt = parse(detect(raw, "mismatch.csv"), raw, "mismatch.csv")
    assert [e for e in stmt.events if e.event_type == "BUY"] == []
    div = next(e for e in stmt.events if e.event_type == "DIVIDEND")
    assert div.detail == {}
    joined = "\n".join(stmt.warnings)
    assert "proceeds" in joined.lower()
    assert "paired automatically" in joined.lower()


def test_parse_rejects_missing_or_multiple_accounts() -> None:
    no_acc = _csv_bytes(
        [
            ["Statement", "Header", "Field Name", "Field Value"],
            ["Statement", "Data", "BrokerName", "Interactive Brokers"],
        ]
    )
    with pytest.raises(IngestionError, match="Account ID"):
        ibkr.parse_ibkr(no_acc)

    two_acc = _csv_bytes(
        [
            ["Statement", "Header", "Field Name", "Field Value"],
            ["Statement", "Data", "BrokerName", "Interactive Brokers"],
            ["Account Information", "Header", "Field Name", "Field Value"],
            ["Account Information", "Data", "Account", "U1234567"],
            ["Account Information", "Data", "Account", "U7654321"],
        ]
    )
    with pytest.raises(IngestionError, match="multiple accounts"):
        ibkr.parse_ibkr(two_acc)


def test_manual_account_identity_matches_ibkr_broker_account() -> None:
    assert manual_account_identity(
        pan=PAN_A,
        account="u1234567",
        inst_kind="equity",
        institution="interactive brokers",
    ) == ("broker", "Interactive Brokers", "U1234567")


def test_builder_is_reusable_without_csv_reader() -> None:
    """A future Flex Query XML reader can populate `_IbkrStatementData` directly."""
    data = ibkr._IbkrStatementData(
        account_id="U9876543",
        period_start=date(2025, 1, 1),
        period_end=date(2025, 12, 31),
        instruments={
            "ACME": ibkr._IbkrInstrumentInfo(
                symbol="ACME",
                description="ACME CORP",
                conid="123",
                security_id="US0000000010",
                listing_exchange="NASDAQ",
                asset_category="Stocks",
            )
        },
        trades=[
            ibkr._IbkrTrade(
                trade_date=date(2025, 2, 1),
                settle_date=date(2025, 2, 3),
                symbol="ACME",
                asset_category="STK",
                currency="USD",
                quantity=Decimal("2"),
                price=Decimal("100.00"),
                proceeds=Decimal("-200.00"),
                commission=Decimal("-1.00"),
                order_codes="O",
                description="STK ACME",
                line=1,
            )
        ],
    )
    stmt = ibkr._build_statement(data)
    assert stmt.accounts[0].external_id == "U9876543"
    assert len(stmt.events) == 1
    assert stmt.events[0].settle_date == date(2025, 2, 3)


def test_import_commit_replay_and_reimport_are_idempotent(tmp_path: Path) -> None:
    cfg, conn = _fresh_db(tmp_path)
    try:
        raw = _csv_bytes(_sample_rows())
        prev = preview_import(conn, raw, "ibkr_2025.csv", pan_confirmations=CONFIRMATIONS)
        done = commit_import(conn, cfg, prev, raw, pan_confirmations=CONFIRMATIONS)
        assert done.inserted_events == 6  # 4 trades + 2 dividends

        ledger = load_ledger(conn, as_of=date(2025, 12, 31))
        rep = replay_lots(ledger)
        assert rep.unmatched_disposals == []
        held = {h.ticker or h.name: h.units for h in compute_holdings(ledger, replay=rep)}
        assert held["ACME"] == Decimal("6")
        assert held["BETA"] == Decimal("5")
        assert held["VETF"] == Decimal("2")

        prev2 = preview_import(conn, raw, "ibkr_2025.csv", pan_confirmations=CONFIRMATIONS)
        done2 = commit_import(conn, cfg, prev2, raw, pan_confirmations=CONFIRMATIONS)
        assert done2.inserted_events == 0
    finally:
        conn.close()


def test_real_statement_quirks_bom_reversal_tax_fractional_and_proceeds_exact() -> None:
    """Synthetic regression covering UTF-8 BOM, tax reversals, fractional shares, and exact proceeds."""
    rows = [
        ["Statement", "Header", "Field Name", "Field Value"],
        ["Statement", "Data", "BrokerName", "Interactive Brokers LLC"],
        ["Statement", "Data", "Title", "Activity Statement"],
        ["Statement", "Data", "Period", "January 1, 2026 - December 25, 2026"],
        ["Account Information", "Header", "Field Name", "Field Value"],
        ["Account Information", "Data", "Account", ACCOUNT_ID],
        [
            "Financial Instrument Information",
            "Header",
            "Asset Category",
            "Symbol",
            "Description",
            "Conid",
            "Security ID",
            "Listing Exch",
            "Type",
        ],
        [
            "Financial Instrument Information",
            "Data",
            "Stocks",
            "IETF",
            "SAMPLE UCITS ETF",
            "55555",
            "US0000000010",
            "LSEETF",
            "ETF",
        ],
        [
            "Trades",
            "Header",
            "DataDiscriminator",
            "Asset Category",
            "Currency",
            "Symbol",
            "Date/Time",
            "Quantity",
            "T. Price",
            "Proceeds",
            "Comm/Fee",
            "Code",
        ],
        # T. Price rounded slightly: 2 * 736.5842 = 1473.1684, reported Proceeds = -1473.17.
        [
            "Trades",
            "Data",
            "Order",
            "Stocks",
            "USD",
            "IETF",
            "2026-02-18, 07:50:02",
            "2",
            "736.5842",
            "-1473.17",
            "-1.7",
            "IA;O",
        ],
        # Fractional share order with 9-decimal price and commission.
        [
            "Trades",
            "Data",
            "Order",
            "Stocks",
            "USD",
            "FRAC",
            "2026-05-18, 14:17:14",
            "4.636",
            "288.457057808",
            "-1337.28692",
            "-0.351198358",
            "O;P;RPA",
        ],
        ["Dividends", "Header", "Currency", "Date", "Description", "Amount"],
        [
            "Dividends",
            "Data",
            "USD",
            "2026-03-27",
            "FRAC(US0000000028) Cash Dividend USD 0.32769 per Share (Ordinary Dividend)",
            "1.46",
        ],
        ["Withholding Tax", "Header", "Currency", "Date", "Description", "Amount", "Code"],
        # Initial 30% tax (-0.44), reversal (+0.44), corrected 25% treaty tax (-0.37) -> net 0.37.
        [
            "Withholding Tax",
            "Data",
            "USD",
            "2026-03-27",
            "FRAC(US0000000028) Cash Dividend USD 0.32769 per Share - US Tax",
            "-0.44",
            "",
        ],
        [
            "Withholding Tax",
            "Data",
            "USD",
            "2026-03-27",
            "FRAC(US0000000028) Cash Dividend USD 0.32769 per Share - US Tax",
            "0.44",
            "",
        ],
        [
            "Withholding Tax",
            "Data",
            "USD",
            "2026-03-27",
            "FRAC(US0000000028) Cash Dividend USD 0.32769 per Share - US Tax",
            "-0.37",
            "",
        ],
    ]
    raw = b"\xef\xbb\xbf" + _csv_bytes(rows)
    stmt = parse(detect(raw, "activity_2026.csv"), raw, "activity_2026.csv")
    assert stmt.warnings == []

    ietf_buy = next(e for e in stmt.events if e.instrument_key == "US0000000010")
    assert ietf_buy.amount == Decimal("1473.17")
    assert ietf_buy.fees == Decimal("1.7")
    assert ietf_buy.detail["ibkr_codes"] == "IA;O"

    frac_buy = next(
        e for e in stmt.events if e.instrument_key == "US0000000028" and e.event_type == "BUY"
    )
    assert frac_buy.quantity == Decimal("4.636")
    assert frac_buy.amount == Decimal("1337.28692")
    assert frac_buy.fees == Decimal("0.351198358")

    div = next(
        e for e in stmt.events if e.instrument_key == "US0000000028" and e.event_type == "DIVIDEND"
    )
    assert div.amount == Decimal("1.46")
    assert div.detail == {
        "foreign_tax_withheld": "0.37",
        "dividend_tax_date": "2026-03-27",
        "dividend_tax_country": "US",
    }


def test_usd_only_lazy_instruments_short_positions_special_codes_and_tax_country() -> None:
    """Covers accepted #526 scope: USD-only, lazy registration, short positions, Ca/A/Ex, rebates, IE ISIN."""
    rows = [
        ["Statement", "Header", "Field Name", "Field Value"],
        ["Statement", "Data", "BrokerName", "Interactive Brokers LLC"],
        ["Statement", "Data", "Title", "Activity Statement"],
        ["Statement", "Data", "Period", "January 1, 2026 - December 31, 2026"],
        ["Account Information", "Header", "Field Name", "Field Value"],
        ["Account Information", "Data", "Account", ACCOUNT_ID],
        [
            "Financial Instrument Information",
            "Header",
            "Asset Category",
            "Symbol",
            "Description",
            "Conid",
            "Security ID",
            "Listing Exch",
            "Type",
        ],
        # Unused instrument must NOT be emitted in ParsedStatement.instruments.
        [
            "Financial Instrument Information",
            "Data",
            "Stocks",
            "UNUSED",
            "UNUSED CORP",
            "99999",
            "US0000000036",
            "NASDAQ",
            "COMMON",
        ],
        # Non-US USD ETF on LSEETF.
        [
            "Financial Instrument Information",
            "Data",
            "Stocks",
            "IEETF",
            "SAMPLE IRISH ETF",
            "77777",
            "IE0000000012",
            "LSEETF",
            "ETF",
        ],
        [
            "Trades",
            "Header",
            "DataDiscriminator",
            "Asset Category",
            "Currency",
            "Symbol",
            "Date/Time",
            "Quantity",
            "T. Price",
            "Proceeds",
            "Comm/Fee",
            "Code",
        ],
        # Valid USD trade.
        ["Trades", "Data", "Order", "Stocks", "USD", "IEETF", "2026-02-01", "2", "100.00", "-200.00", "-1.00", "O"],
        # Non-USD trade -> held out.
        ["Trades", "Data", "Order", "Stocks", "EUR", "EURO", "2026-02-02", "5", "50.00", "-250.00", "-1.00", "O"],
        # Special codes Ca / A / Ex -> held out.
        ["Trades", "Data", "Order", "Stocks", "USD", "IEETF", "2026-02-03", "1", "100.00", "-100.00", "-1.00", "O;Ca"],
        ["Trades", "Data", "Order", "Stocks", "USD", "IEETF", "2026-02-04", "1", "100.00", "-100.00", "-1.00", "A"],
        ["Trades", "Data", "Order", "Stocks", "USD", "IEETF", "2026-02-05", "1", "100.00", "-100.00", "-1.00", "Ex"],
        # Positive commission rebate -> held out.
        ["Trades", "Data", "Order", "Stocks", "USD", "IEETF", "2026-02-06", "1", "100.00", "-100.00", "0.50", "O"],
        ["Dividends", "Header", "Currency", "Date", "Description", "Amount"],
        # Irish USD ETF dividend -> tax country IE.
        ["Dividends", "Data", "USD", "2026-04-15", "IEETF(IE0000000012) Cash Dividend", "10.00"],
        # Non-USD dividend -> held out.
        ["Dividends", "Data", "EUR", "2026-04-16", "EURO(IE0000000012) Cash Dividend", "5.00"],
        ["Dividends", "Data", "USD", "2026-05-15", "IEETF(IE0000000012) Cash Dividend", "10.00"],
        ["Withholding Tax", "Header", "Currency", "Date", "Description", "Amount", "Code"],
        ["Withholding Tax", "Data", "USD", "2026-04-15", "IEETF(IE0000000012) Tax", "-1.50", ""],
        # Negative net withholding tax (positive refund without withholding) -> held out.
        ["Withholding Tax", "Data", "USD", "2026-05-15", "IEETF(IE0000000012) Tax Refund", "1.00", ""],
        # Non-USD withholding tax -> held out.
        ["Withholding Tax", "Data", "GBP", "2026-04-16", "IEETF(IE0000000012) Tax", "-1.00", ""],
        [
            "Open Positions",
            "Header",
            "DataDiscriminator",
            "Asset Category",
            "Currency",
            "Symbol",
            "Quantity",
            "Value",
        ],
        ["Open Positions", "Data", "Summary", "Stocks", "USD", "IEETF", "2", "210.00"],
        ["Open Positions", "Data", "Summary", "Stocks", "USD", "SHRT", "-10", "-500.00"],
        ["Open Positions", "Data", "Summary", "Stocks", "EUR", "EURO", "5", "250.00"],
    ]
    raw = _csv_bytes(rows)
    stmt = parse(detect(raw, "edges_2026.csv"), raw, "edges_2026.csv")

    # Only IE0000000012 registered (UNUSED, EURO, SHRT excluded).
    assert list(stmt.instruments) == ["IE0000000012"]
    inst = stmt.instruments["IE0000000012"]
    assert inst.kind == "etf"
    assert inst.metadata["indian_listed"] is False

    # Only the 1 valid USD BUY and 2 USD dividends emitted.
    buys = [e for e in stmt.events if e.event_type == "BUY"]
    assert len(buys) == 1
    assert buys[0].trade_date == date(2026, 2, 1)
    assert buys[0].fees == Decimal("1.00")

    divs = {e.trade_date: e for e in stmt.events if e.event_type == "DIVIDEND"}
    assert divs[date(2026, 4, 15)].detail == {
        "foreign_tax_withheld": "1.5",
        "dividend_tax_date": "2026-04-15",
        "dividend_tax_country": "IE",
    }
    assert divs[date(2026, 5, 15)].detail == {}

    # Only the long USD snapshot emitted.
    assert len(stmt.snapshots) == 1
    assert stmt.snapshots[0].instrument_key == "IE0000000012"
    assert stmt.snapshots[0].reported_units == Decimal("2")

    joined = "\n".join(stmt.warnings)
    assert "only USD trades" in joined
    assert "cancelled trade (Ca)" in joined
    assert "option assignment (A)" in joined
    assert "option exercise (Ex)" in joined
    assert "rebate" in joined
    assert "short/negative positions" in joined
    assert "only USD positions" in joined
    assert "paired automatically" in joined


@pytest.mark.parametrize(
    ("institution", "account", "expected"),
    [
        ("charles schwab", "equity-awards", ("broker", "Charles Schwab", "EQUITY-AWARDS")),
        ("e*trade", "stock-plan", ("broker", "E*TRADE", "STOCK-PLAN")),
        ("interactive brokers", "u1234567", ("broker", "Interactive Brokers", "U1234567")),
    ],
)
def test_broker_account_rules_table_matches_all_three_brokers(
    institution: str, account: str, expected: tuple[str, str, str]
) -> None:
    assert manual_account_identity(
        pan=PAN_A,
        account=account,
        inst_kind="equity",
        institution=institution,
    ) == expected


def test_parse_standalone_synthetic_fixture_csv() -> None:
    fixture = Path(__file__).parents[1] / "fixtures" / "ibkr_activity_statement_sample.csv"
    raw = fixture.read_bytes()
    det = detect(raw, fixture.name)
    assert det.parser == "ibkr"
    stmt = parse(det, raw, fixture.name)

    assert stmt.source_kind == "ibkr_activity_csv"
    assert set(stmt.instruments) == {"US0000000010", "IE0000000012", "US0000000028"}
    assert "US0000000036" not in stmt.instruments  # UNUSED stays out
    assert len(stmt.snapshots) == 3
    assert len([e for e in stmt.events if e.event_type in ("BUY", "SELL")]) == 4
    divs = {e.instrument_key: e for e in stmt.events if e.event_type == "DIVIDEND"}
    assert divs["US0000000028"].detail["foreign_tax_withheld"] == "0.37"
    assert divs["IE0000000012"].detail["dividend_tax_country"] == "IE"
    joined = "\n".join(stmt.warnings)
    assert "cancelled trade (Ca)" in joined
    assert "option assignment (A)" in joined
    assert "option exercise (Ex)" in joined
    assert "rebate" in joined
    assert "only USD trades" in joined
    assert "only USD positions" in joined
    assert "short/negative positions" in joined
    assert "found EUR" in joined
    assert "found GBP" in joined
    assert "Forex" in joined
    assert "corporate action" in joined.lower()
