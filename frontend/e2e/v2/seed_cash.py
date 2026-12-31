"""Save the demo family's made-up bank statements, and dollars sent to a US broker."""

from __future__ import annotations

from datetime import UTC, datetime

import seed_loans

from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.clock import today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx

BROKER = "Sample US Broker"


def main() -> None:
    seed_loans.main()
    conn = connect_rw(Config.load().db_path)
    try:
        now = datetime.now(UTC).isoformat()
        with write_tx(conn):
            # Its own rate for today, as the bundled ones end some day.
            conn.execute(
                "INSERT OR IGNORE INTO fx_rates (base, quote, as_of, source, rate) VALUES ('USD', 'INR', ?, 'manual', '90')",
                (today_ist().isoformat(),),
            )
            for n, person in enumerate(conn.execute("SELECT pan FROM pans ORDER BY label").fetchall()):
                conn.execute(
                    "INSERT INTO accounts (kind, institution, external_id, owner_pan, status, created_at) "
                    "VALUES ('demat', ?, ?, ?, 'confirmed', ?)",
                    (BROKER, f"US{n}", person["pan"], now),
                )
        save_broker_deposits(
            conn,
            [
                {
                    "date": seed_loans.day(2, 5), "owner_label": who, "broker": BROKER, "bank": None,
                    "amount_inr": inr, "gst_inr": None, "tcs_inr": None, "bank_fee_inr": None, "usd": usd,
                    "rate": "90", "kind": None, "source_file": "made-up.xlsx",
                }
                for who, usd, inr in (("Aarav", "300", "27000"), ("Meera", "120.50", "10845"))
            ],
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
