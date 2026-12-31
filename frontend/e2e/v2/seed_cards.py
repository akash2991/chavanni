"""Save made-up bank statements with card bills into the temporary database."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tests.support.bank_files import Cells, Row, hdfc_cells, sbi_cells, xlsx

from chavanni.core.bank import intake
from chavanni.core.bank.periods import month_end, month_start
from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.clock import add_months, today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw

MONTHS = 15
# Months ago that have no statement of the first account.
MISSING = 5


def out(day: str, words: str, amount: int) -> Row:
    return (day, words, "", str(amount), "")


def main() -> None:
    today = today_ist()
    months = [f"{add_months(month_start(today), n - MONTHS):%Y-%m}" for n in range(MONTHS)]
    first: list[Row] = []
    second: list[Row] = []
    for i, m in enumerate(months):
        first.append(out(f"{m}-10", "IB BILLPAY DR-HDFCCS-123456XXXXXX7890", 21000 + (i * 7300) % 19000))
        if i % 2:
            first.append(out(f"{m}-14", "IB BILLPAY DR-HDFCCS-654321XXXXXX2345", 6400 + i * 310))
        if i % 3 == 0:
            first.append(out(f"{m}-18", f"UPI-CRED CLUB-CRED.CLUB@AXISB-UTIB0000001-{500000000000 + i}-PAYMENT ON CRED", 9200))
        second.append(out(f"{m}-08", f"WDL TFR UPI/DR/{600000000000 + i}/SBI CREDIT CARD/SBIN/sbicard@sbi/UPI", 12500 + i * 420))
    gap = add_months(month_start(today), -MISSING)
    before = [r for r in first if r[0] < gap.isoformat()]
    after = [r for r in first if r[0] > month_end(gap).isoformat()]
    end = today.isoformat()
    cfg = Config.load()
    conn = connect_rw(cfg.db_path)
    try:
        ensure_bank_schema(conn)
        conn.execute("UPDATE pans SET label = 'Aarav' WHERE pan = 'ABCDE1234F'")
        conn.execute("UPDATE pans SET label = 'Meera' WHERE pan = 'FGHIJ5678K'")
        a = {"opening": "900000", "holder": "MR AARAV SAMPLE"}
        files: list[tuple[str, Cells]] = [
            ("aarav-1.xlsx", hdfc_cells(before, start=f"{months[0]}-01", end=month_end(add_months(gap, -1)).isoformat(), **a)),
            ("aarav-2.xlsx", hdfc_cells(after, start=add_months(gap, 1).isoformat(), end=end, **a)),
            ("meera.xlsx", sbi_cells(second, opening="900000", start=f"{months[0]}-01", end=end, holder="MRS MEERA SAMPLE")),
        ]
        for name, cells in files:
            raw = xlsx(cells)
            done = intake.save(conn, intake.read_file(raw), raw=raw, filename=name, config=cfg)
            print(f"{name}: {done.new_count} saved for {done.owner_label}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
