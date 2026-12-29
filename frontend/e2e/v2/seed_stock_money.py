"""On top of seed_cash.py: three years of transfers to a US broker, trades with fees, dividends, and an Indian broker's
funds statement. Everything here is made up."""

from __future__ import annotations

import json
from decimal import Decimal

import seed_cash
import seed_loans

from chavanni.core.bank.broker_funds import parse_broker_funds, save_broker_funds
from chavanni.core.bank.statement import parse_grid
from chavanni.core.bank.store import save_statement
from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx
from tests.support.bank_files import Cells, funds_cells, hdfc_cells, xlsx

MEERA = "FGHIJ5678K"


def _grid(cells: Cells) -> list[list[str | None]]:
    return [[None if c is None else str(c) for c in row] for row in cells]


def _deposit(day: str, who: str, usd: str, rate: str, **more: object) -> dict[str, object]:
    deal = Decimal(usd) * Decimal(rate)
    return {
        "date": day, "owner_label": who, "broker": seed_cash.BROKER, "bank": "Federal Bank", "amount_inr": str(deal + 45),
        "gst_inr": "45", "tcs_inr": None, "bank_fee_inr": None, "usd": usd, "rate": rate, "kind": None,
        "source_file": "made-up.xlsx", **more,
    }


def main() -> None:
    seed_cash.main()
    cfg = Config.load()
    conn = connect_rw(cfg.db_path)
    paid_on = seed_loans.day(7, 6)
    try:
        rows = [_deposit(seed_loans.day(m, 5), "Aarav", "300", str(82 + (30 - m) // 4), kind="sip") for m in range(30, 0, -2)]
        rows += [_deposit(seed_loans.day(m, 12), "Meera", usd, r) for m, usd, r in ((26, "900", "83"), (14, "1500", "86"))]
        rows.append(_deposit(paid_on, "Meera", "100", "90", bank="HDFC", amount_inr="9000"))
        rows.append(_deposit(seed_loans.day(3, 9), "Aarav", "50", "91", gst_inr=None, amount_inr="4550", direction="out"))
        save_broker_deposits(conn, rows)
        cells = hdfc_cells(
            [
                (paid_on, "RFX 060526BTT00001 USD100.00@90", "", "9000", ""),
                (paid_on, "060526BTT00001 DPO0000000000001 CGST", "", "22.50", ""),
                (paid_on, "060526BTT00001 DPO0000000000001 SGST", "", "22.50", ""),
            ],
            opening="50000", start=seed_loans.day(8, 1), end=seed_loans.day(6, 28), number="50100000009999",
            holder="MRS MEERA SAMPLE",
        )
        save_statement(conn, parse_grid(_grid(cells)), raw=xlsx(cells), filename="meera-second-bank.xlsx")

        with write_tx(conn):
            conn.execute("DELETE FROM fx_rates WHERE base = 'USD' AND source = 'manual'")
            for m in range(31, -1, -1):
                conn.execute(
                    "INSERT OR IGNORE INTO fx_rates (base, quote, as_of, source, rate) VALUES ('USD', 'INR', ?, 'manual', ?)",
                    (seed_loans.day(m, 1), str(82 + (31 - m) // 4)),
                )
            shares = [
                conn.execute(
                    "INSERT INTO instruments (kind, ticker, name, currency) VALUES (?, ?, ?, 'USD')", (kind, ticker, name)
                ).lastrowid
                for kind, ticker, name in (("equity", "SMPL", "Sample US Company"), ("etf", "SMPE", "Sample US Index ETF"))
            ]
            for n, account in enumerate(
                r[0] for r in conn.execute("SELECT id FROM accounts WHERE institution = ? ORDER BY id", (seed_cash.BROKER,))
            ):
                events = [("BUY", 28 - 3 * i, "2", str(210 + 9 * i), "1.05", {}) for i in range(8)]
                events += [("SELL", 9 - n, "1", "145", "0.62", {})]
                events += [
                    ("DIVIDEND", 25 - 3 * i, "1", str(4 + i), "0", {"foreign_tax_withheld": str(Decimal(4 + i) / 4)})
                    for i in range(8)
                ]
                for i, (kind, ago, units, amount, fee, detail) in enumerate(events):
                    conn.execute(
                        "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, price, "
                        "amount, fees, currency, source_kind, dedup_key, occurrence_index, detail, created_at) "
                        "VALUES (?, ?, ?, ?, ?, '0', ?, ?, 'USD', 'manual', ?, 0, ?, '2026-01-01T00:00:00+00:00')",
                        (kind, account, shares[(i + n) % 2] if kind != "SELL" else shares[0], seed_loans.day(ago, 15), units,
                         amount, fee, f"stock-money-{n}-{i}", json.dumps(detail)),
                    )
        funds = funds_cells(
            [
                ("Funds added using UPI with reference number 500000000077", seed_loans.day(12, 5), "Bank Receipts", "0", "2000"),
                ("AMC charges", seed_loans.day(11, 9), "Journal Entry", "300", "0"),
            ],
            start=seed_loans.day(13, 1), end=seed_loans.day(1, 1),
        )
        owner = conn.execute("SELECT pan_id FROM pans WHERE pan = ?", (MEERA,)).fetchone()[0]
        save_broker_funds(conn, str(owner), parse_broker_funds(_grid(funds)), raw=xlsx(funds), filename="funds.xlsx")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
