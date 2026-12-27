"""Save made-up bank statements for the demo family into the temporary database."""

from __future__ import annotations

import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.bank_files import Cells, Row, hdfc_cells, sbi_cells, xlsx

from chavanni.core.bank import intake
from chavanni.core.bank.periods import month_end, month_start
from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.clock import add_months, today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw

AARAV, MEERA = "MR AARAV SAMPLE", "MRS MEERA SAMPLE"
# The bank account behind each payment here is made up, and so is every name.
_OUT = [
    ("04", "SWIGGY", "640"), ("06", "UBER INDIA", "310"), ("09", "NETFLIX", "649"), ("12", "CITY HOSPITAL", "2400"),
    ("15", "AMAZON PAY", "3150"), ("18", "BESCOM", "1850"),
]


def upi(who: str, n: int, note: str = "UPI") -> str:
    return f"UPI-{who}-SAMPLE{n}@YBL-UTIB0000001-{500000000000 + n}-{note}"


def aarav(months: list[str], funds: list[tuple[str, str]]) -> list[Row]:
    """`funds` holds the demo's own fund purchases, which these payments match."""
    clearing = "ACH D- INDIAN CLEARING CORP-O12345678901"
    rows: list[Row] = [(day, clearing, "", amount, "") for day, amount in funds]
    for i, month in enumerate(months, 1):
        rows.append((f"{month}-01", "NEFT CR-CITI0000001-SAMPLE SOFTWARE PVT LTD-AARAV SAMPLE-SALARY", "", "", "195000"))
        rows += [
            (f"{month}-{day}", upi(who, i * 100 + n), "", str(int(amount) + i * 40), "")
            for n, (day, who, amount) in enumerate(_OUT)
        ]
        rows.append((f"{month}-20", f"NEFT DR-SBIN0000001-MEERA SAMPLE-NETBANK, MUM-HDFCN0000000000{i}-HOME", "", "12000", ""))
    first, second, third, last = months
    rows += [
        (f"{second}-21", clearing, "", "5000", ""),
        (f"{second}-22", upi("KIRAN RAO", 901, "LOAN"), "", "15000", ""),
        (f"{third}-23", upi("KIRAN RAO", 902, "RETURN"), "", "", "9000"),
        (f"{first}-24", upi("ROHAN VERMA", 903, "DINNER"), "", "2200", ""),
        (f"{second}-24", upi("ROHAN VERMA", 904), "", "4800", ""),
        (f"{last}-25", "CHQ PAID-MICR CTS-SAMPLE INTERIORS", "", "18500", ""),
        (f"{last}-26", upi("A VERY LONG SHOP NAME WITHOUT ANY END SAMPLETRADERS", 905), "", "1300", ""),
    ]
    return sorted(rows, key=lambda r: r[0])


def meera(months: list[str]) -> list[Row]:
    """Only two months, so the later transfers miss their other side."""
    return [
        (f"{months[0]}-20", "DEP TFR NEFT*HDFC0099999*HDFCN00000000001*AARAV SAMPLE", "", "", "12000"),
        (f"{months[0]}-25", "ATM WDL-ATM CASH 1234 SAMPLE BRANCH", "", "4000", ""),
        (f"{months[1]}-20", "DEP TFR NEFT*HDFC0099999*HDFCN00000000002*AARAV SAMPLE", "", "", "12000"),
    ]


def _three_equal_funds(conn: sqlite3.Connection, day: str) -> None:
    """Three purchases of one amount on one day, so nothing tells their three payments apart."""
    account = conn.execute(
        "SELECT id FROM accounts WHERE kind = 'mf_folio' AND owner_pan = 'ABCDE1234F' ORDER BY id"
    ).fetchone()[0]
    for name in ("Sample Index Fund", "Sample Midcap Fund", "Sample Gilt Fund"):
        fund = conn.execute("INSERT INTO instruments (kind, name) VALUES ('mutual_fund', ?)", (name,)).lastrowid
        conn.execute(
            "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, price, "
            "amount, fees, currency, source_kind, dedup_key, occurrence_index, detail, created_at) "
            "VALUES ('BUY', ?, ?, ?, '100', '400', '40000', '0', 'INR', 'cas_cams', ?, 0, '{}', ?)",
            (account, fund, day, f"e2e-{name}", f"{day}T00:00:00+00:00"),
        )


def main() -> None:
    # The demo's own dates follow today's, so these do too: the last four whole months.
    firsts = [add_months(month_start(today_ist()), -n) for n in (4, 3, 2, 1)]
    months = [f"{day:%Y-%m}" for day in firsts]
    start = firsts[0].isoformat()
    cfg = Config.load()
    conn = connect_rw(cfg.db_path)
    try:
        ensure_bank_schema(conn)
        # A bank prints a whole name, which has to have every word of the person's own.
        conn.execute("UPDATE pans SET label = 'Aarav' WHERE pan = 'ABCDE1234F'")
        conn.execute("UPDATE pans SET label = 'Meera' WHERE pan = 'FGHIJ5678K'")
        _three_equal_funds(conn, f"{months[3]}-11")
        conn.commit()
        funds = conn.execute(
            "SELECT e.trade_date, e.amount, e.fees FROM ledger_events e "
            "JOIN instruments i ON i.id = e.instrument_id JOIN accounts a ON a.id = e.account_id "
            "WHERE i.kind = 'mutual_fund' AND e.event_type = 'BUY' AND a.owner_pan = 'ABCDE1234F' "
            "AND e.trade_date BETWEEN ? AND ? ORDER BY e.trade_date",
            (start, month_end(firsts[3]).isoformat()),
        ).fetchall()
        files: list[tuple[str, Cells]] = [
            (
                "aarav-bank.xlsx",
                hdfc_cells(
                    aarav(months, [(r[0], str(Decimal(r[1]) + Decimal(r[2]))) for r in funds]), opening="900000", start=start,
                    end=month_end(firsts[3]).isoformat(), holder=AARAV,
                ),
            ),
            (
                "meera-bank.xlsx",
                sbi_cells(meera(months), start=start, end=month_end(firsts[1]).isoformat(), holder=MEERA),
            ),
        ]
        for name, cells in files:
            raw = xlsx(cells)
            done = intake.save(conn, intake.read_file(raw), raw=raw, filename=name, config=cfg)
            print(f"{name}: {done.new_count} saved for {done.owner_label}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
