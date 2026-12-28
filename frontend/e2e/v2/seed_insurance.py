"""Save made-up premiums, claims and maturity money into the temporary database."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tests.support.bank_files import Row, hdfc_cells, sbi_cells, xlsx
from tests.support.tax_files import pdf

from chavanni.core.bank import intake
from chavanni.core.bank.insurance_import import import_policy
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
        paper = pdf([[[(20, "Sample policy schedule")]], [[(20, "Sample terms")]]])

        def place(page: int) -> dict[str, object]:
            return {"document": "sample-policy.pdf", "page": page}

        first = {"format": "chavanni-insurance-policy", "version": 1, "insurer": "LIC", "source": "policy",
                 "documents": [{"file": "sample-policy.pdf", "kind": "schedule"}]}
        started = add_months(today, -150)
        policies = [
            {**first, "person": "Aarav", "type": "lic", "name": "Sample Endowment", "last4": "1234",
             "premium": {"amount": "11000", "every": "yearly", "first_due": started.isoformat(), "last_due": add_months(started, 132).isoformat()},
             "facts": [{"key": "maturity_date", "value": add_months(started, 144).isoformat(), **place(1)}, {"key": "nominee", "value": "Meera", **place(1)}],
             "payments": [{"date": day(3, 18), "amount": "185000", "direction": "in"}]},
            {**first, "person": "Aarav", "type": "health", "insurer": "Sample Health", "name": "Sample Family Cover", "last4": "",
             "covers": [{"name": "Hospital", "start": day(7, 9), "end": add_months(today, 5).isoformat(), "sum_insured": "1000000", **place(1)}],
             "facts": [{"key": "room_rent", "value": "Up to a single private room.", **place(2)}, {"key": "sum_insured", "value": "1000000", **place(1)}],
             "review": {"date": today.isoformat(), "by": "Sample Reader",
                        "covers": [{"text": "Hospital costs, with 60 days before and 90 days after.", **place(2)}],
                        "watch": [{"text": "A dearer room cuts the whole claim by 10%.", **place(2)}, {"text": "Existing diseases wait 36 months.", **place(2)}],
                        "alternatives": [{"text": "A cover without a room limit costs a little more."}]}},
            {**first, "person": "Meera", "type": "car", "insurer": "Sample Motor", "name": "Sample Car Cover", "last4": "5678", "source": "proposal",
             "premium": {"amount": "9000", "every": "once", "first_due": day(30, 3)},
             "covers": [{"name": "Own damage", "start": day(30, 3), "end": day(18, 2)}, {"name": "Third party", "start": day(30, 3), "end": day(2, 2)}]},
        ]
        for policy in policies:
            saved = import_policy(conn, cfg, policy, {"sample-policy.pdf": paper}, apply=True)
            assert not saved.missed, saved.missed
    finally:
        conn.close()


if __name__ == "__main__":
    main()
