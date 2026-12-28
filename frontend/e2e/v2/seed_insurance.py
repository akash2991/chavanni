"""Save made-up premiums, claims and maturity money into the temporary database."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tests.support.bank_files import Row, hdfc_cells, sbi_cells, xlsx

from chavanni.core.bank import intake
from chavanni.core.bank.periods import month_start
from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.clock import add_months, today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw


def main() -> None:
    today = today_ist()

    def day(months_ago: int, n: int) -> str:
        return add_months(month_start(today), -months_ago).replace(day=n).isoformat()

    def upi(who: str, n: int) -> str:
        return f"UPI-{who}-{who.replace(' ', '')}@YBL-UTIB0000001-{500000000000 + n}-UPI"

    def out(months_ago: int, n: int, words: str, amount: int) -> Row:
        return (day(months_ago, n), words, "", str(amount), "")

    def into(months_ago: int, n: int, words: str, amount: int) -> Row:
        return (day(months_ago, n), words, "", "", str(amount))

    claim = "NEFT CR-DEUT0000001-TATA AIG GENERAL INSURANCE COMPANY LIMITED-AARAV SAMPLE-DEUTN0000000000"
    aarav = [
        out(19, 9, upi("STAR HEALTH", 1), 24000), out(7, 9, upi("STAR HEALTH", 2), 25200),
        out(17, 5, upi("LICPGINEW", 3), 14210), out(5, 6, upi("LIC BILLDESK", 4), 13980),
        out(17, 5, upi("LICPGINEW", 5), 6420), out(5, 6, upi("LIC BILLDESK", 6), 6310),
        out(14, 12, upi("TATA AIA LIFE", 7), 21000), out(2, 12, upi("TATA AIA LIFE", 8), 21000),
        out(10, 20, upi("TATA AIG GENERAL INS", 9), 16500),
        into(8, 11, claim + "1", 3400), into(6, 21, claim + "2", 1850),
        into(3, 18, "NEFT CR-SCBL0000001-LIFE INSURANCE-AARAV SAMPLE-SCBLN00000000003", 185000),
    ]
    meera = [
        out(18, 3, "WDL TFR UPI/DR/600000000001/LIFE INS/HDFC/lifeincorp/PAYM", 9100),
        out(6, 4, "WDL TFR UPI/DR/600000000002/LICPGINEW/YESB/paytm-1/Oid", 9080),
    ]
    start, end = day(20, 1), today.isoformat()
    cfg = Config.load()
    conn = connect_rw(cfg.db_path)
    try:
        ensure_bank_schema(conn)
        conn.execute("UPDATE pans SET label = 'Aarav' WHERE pan = 'ABCDE1234F'")
        conn.execute("UPDATE pans SET label = 'Meera' WHERE pan = 'FGHIJ5678K'")
        for name, cells in (
            ("aarav-insurance.xlsx", hdfc_cells(sorted(aarav), opening="900000", start=start, end=end, holder="MR AARAV SAMPLE")),
            ("meera-insurance.xlsx", sbi_cells(sorted(meera), opening="90000", start=start, end=end, holder="MRS MEERA SAMPLE")),
        ):
            raw = xlsx(cells)
            done = intake.save(conn, intake.read_file(raw), raw=raw, filename=name, config=cfg)
            print(f"{name}: {done.new_count} saved for {done.owner_label}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
