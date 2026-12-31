"""Save the demo family's made-up bank statements, a flat with a bank loan and a family loan on it, a car loan whose terms
aren't known, finished loans without all of their dates, payments filed as borrowed and paid back, and a loan to a friend
that partly came back in cash."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import seed_bank

from chavanni.cli.main import main as chavanni
from chavanni.core.bank.periods import month_start
from chavanni.core.bank.store import set_payee_rules
from chavanni.core.clock import add_months, today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw


def day(months_ago: int, number: int) -> str:
    return add_months(month_start(today_ist()), -months_ago).replace(day=number).isoformat()


def main() -> None:
    seed_bank.main()
    owners = [{"person": "Aarav", "share": "60"}, {"person": "Meera", "share": "40"}]
    data = {
        "properties": [
            {
                "name": "Sample Flat", "price": "6000000", "owners": owners,
                "parts": [
                    {"date": day(4, 2), "amount": "100000", "paid_by": "Kiran Rao"},
                    {"date": day(4, 10), "amount": "5900000", "paid_by": "Aarav"},
                ],
                "costs": [
                    {"kind": "Stamp duty", "amount": "300000", "paid_by": "Meera"},
                    {"kind": "Registration", "amount": "30000"},
                ],
            }
        ],
        "loans": [
            {
                "lender": "Example Bank", "kind": "home", "amount": "4000000", "start_date": day(4, 10),
                "borrowers": owners, "emi": "18500", "property": "Sample Flat",
            },
            {
                "lender": "Kiran Rao", "kind": "family", "amount": "50000", "start_date": day(4, 2), "rate": "0",
                "borrowers": [{"person": "Meera", "share": "100"}], "closed_on": day(4, 6),
            },
            {
                "lender": "Sample Motors", "kind": "car", "amount": None, "start_date": day(4, 3),
                "borrowers": [{"person": "Aarav", "share": "100"}], "payees": ["UBER INDIA"],
            },
            {
                "for": "TV", "store": "Sample Mart", "kind": "other", "closed": True, "start_about": "2025-04", "price": "50000",
                "down_payment": "8000", "down_payment_certain": False, "emi": "3500", "term_months": 12,
                "borrowers": [{"person": "Aarav", "share": "100"}],
            },
            {"for": "Sofa", "kind": "other", "closed": True, "emi": "1500", "borrowers": [{"person": "Meera", "share": "100"}]},
            {
                "lender": "Sample Finance", "kind": "personal", "closed": True, "closed_on": day(4, 6), "amount": "45000",
                "emi": "7000", "term_months": 7, "borrowers": owners,
            },
        ],
        "friends": [{"name": "Kiran Rao", "cash": [{"amount": "4000", "date": None, "note": "Handed over at home"}]}],
    }
    conn = connect_rw(Config.load().db_path)
    set_payee_rules(conn, "ROHAN VERMA", {"out": "loan_repayment"})
    set_payee_rules(conn, "KIRAN RAO", {"out": "lent", "in": "loan_returned"})
    conn.close()
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "loans.json"
        file.write_text(json.dumps(data))
        chavanni(["loans", "load", str(file), "--apply"])


if __name__ == "__main__":
    main()
