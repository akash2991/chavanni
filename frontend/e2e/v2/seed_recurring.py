"""Save a made-up year of bank statements with payments that repeat into the temporary database."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tests.support.bank_files import Cells, Row, hdfc_cells, sbi_cells, xlsx

from chavanni.core.bank import intake
from chavanni.core.bank.periods import month_start
from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.clock import add_months, today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw

MONTHS = 17


def upi(who: str, n: int, note: str = "UPI") -> str:
    return f"UPI-{who}-{who.replace(' ', '')}@YBL-UTIB0000001-{500000000000 + n}-{note}"


def out(day: str, words: str, amount: int) -> Row:
    return (day, words, "", str(amount), "")


def aarav(months: list[str]) -> list[Row]:
    rows: list[Row] = []
    for i, m in enumerate(months):
        n = i * 100
        rows += [
            (f"{m}-01", "NEFT CR-CITI0000001-SAMPLE SOFTWARE PVT LTD-AARAV SAMPLE-SALARY", "", "", "260000"),
            out(f"{m}-02", upi("SAMPLE LANDLORD", n + 1, "RENT"), 38000 if i < 8 else 41000),
            out(f"{m}-05", "ACH D- SAMPLE HOUSING FINANCE LTD-000000000009", 52000),
            out(f"{m}-06", "NEFT DR-UTIB0000001-AARAV SAMPLE-NETBANK, MUM-HDFCN00000000001-CAR", 18500),
            out(f"{m}-07", upi("SAMPLE COOK", n + 2, "COOK SALARY"), 6500),
            out(f"{m}-10", "IB BILLPAY DR-HDFCCS-123456XXXXXX7890", 30000 + i * 700),
            out(f"{m}-12", upi("BESCOM", n + 3), 1200 + (i * 370) % 1100),
        ]
        if i < 6:
            rows.append(out(f"{m}-14", upi("NETFLIX", n + 4), 649))
        if i % 6 == 1:
            rows.append(out(f"{m}-15", "ACH D- SAMPLE LIFE INSURANCE-000000000001", 14200))
        if i in (2, 14):
            rows.append(out(f"{m}-18", "ACH D- SAMPLE HEALTH INSURANCE-000000000002", 26000))
    # Yearly by bank until last year, then perhaps by card; and a phone recharged at odd times.
    rows.append(out(f"{months[0]}-21", "ACH D- SAMPLE TERM LIFE INSURANCE-000000000003", 23600))
    rows += [out(f"{months[i]}-23", upi("JIO PREPAID", 5000 + i), amount) for i, amount in ((3, 349), (4, 155), (8, 899), (13, 349))]
    return sorted(rows, key=lambda r: r[0])


def meera(months: list[str]) -> list[Row]:
    rows: list[Row] = []
    for i, m in enumerate(months):
        rows.append((f"{m}-01", "DEP TFR NEFT*CITI0000001*N0001*SAMPLE STUDIO SALARY", "", "", "90000"))
        rows.append(out(f"{m}-09", f"WDL TFR UPI/DR/{600000000000 + i}/SAMPLE FLOWERS/UTIB/sampleflowers@ybl/UPI", 1500))
        if i < MONTHS - 2:
            rows.append(out(f"{m}-04", f"WDL TFR UPI/DR/{610000000000 + i}/AIRTEL/UTIB/airtel@ybl/UPI", 999))
    return sorted(rows, key=lambda r: r[0])


def so_far(rows: list[Row]) -> list[Row]:
    return [r for r in rows if r[0] <= today_ist().isoformat()]


def main() -> None:
    months = [f"{add_months(month_start(today_ist()), n - MONTHS):%Y-%m}" for n in range(MONTHS + 1)]
    start, end = f"{months[0]}-01", today_ist().isoformat()
    cfg = Config.load()
    conn = connect_rw(cfg.db_path)
    try:
        ensure_bank_schema(conn)
        conn.execute("UPDATE pans SET label = 'Aarav' WHERE pan = 'ABCDE1234F'")
        conn.execute("UPDATE pans SET label = 'Meera' WHERE pan = 'FGHIJ5678K'")
        files: list[tuple[str, Cells]] = [
            ("aarav-year.xlsx", hdfc_cells(so_far(aarav(months)), opening="900000", start=start, end=end, holder="MR AARAV SAMPLE")),
            ("meera-year.xlsx", sbi_cells(so_far(meera(months)), opening="90000", start=start, end=end, holder="MRS MEERA SAMPLE")),
        ]
        for name, cells in files:
            raw = xlsx(cells)
            done = intake.save(conn, intake.read_file(raw), raw=raw, filename=name, config=cfg)
            print(f"{name}: {done.new_count} saved for {done.owner_label}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
