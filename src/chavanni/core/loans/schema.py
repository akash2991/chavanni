"""This fork's own loan tables, kept apart from the numbered migrations like `core/bank/schema.py`.

Upstream owns `core/db/migrations` and `user_version`. These tables have their own version, are
created the first time a loan is saved, and have no foreign keys into other tables. Being in the same
SQLite file, every backup and restore includes them.
"""

from __future__ import annotations

import sqlite3

from chavanni.core.db.connect import write_tx

# Add a step at the end; never edit one that has been released.
_STEPS = (
    # Amounts, rates and shares are decimal text. NULL is something the person didn't give.
    """
    CREATE TABLE loans (
        id INTEGER PRIMARY KEY,
        lender TEXT NOT NULL,
        lender_id TEXT,
        kind TEXT NOT NULL,
        amount TEXT NOT NULL,
        start_date TEXT NOT NULL,
        rate TEXT,
        term_months INTEGER,
        emi TEXT,
        property_id INTEGER,
        note TEXT NOT NULL,
        closed_on TEXT
    ) STRICT;
    CREATE TABLE loan_borrowers (
        loan_id INTEGER NOT NULL REFERENCES loans(id),
        owner_id TEXT NOT NULL,
        share TEXT NOT NULL,
        PRIMARY KEY (loan_id, owner_id)
    ) STRICT;
    CREATE TABLE loan_balances (
        loan_id INTEGER NOT NULL REFERENCES loans(id),
        as_of TEXT NOT NULL,
        balance TEXT NOT NULL,
        PRIMARY KEY (loan_id, as_of)
    ) STRICT;
    CREATE TABLE loan_payees (
        payee TEXT PRIMARY KEY,
        loan_id INTEGER NOT NULL REFERENCES loans(id)
    ) STRICT;
    CREATE TABLE loan_payments (
        txn_id INTEGER PRIMARY KEY,
        loan_id INTEGER NOT NULL REFERENCES loans(id),
        linked INTEGER NOT NULL CHECK (linked IN (0, 1))
    ) STRICT;
    """,
    # A property of the loans file, as it was given; the ledger has its purchases.
    """
    CREATE TABLE property_entries (
        instrument_id INTEGER PRIMARY KEY,
        entry TEXT NOT NULL
    ) STRICT;
    """,
    # The amount borrowed can be unknown until the loan's statement is here.
    """
    ALTER TABLE loans ADD COLUMN borrowed TEXT;
    UPDATE loans SET borrowed = amount;
    ALTER TABLE loans DROP COLUMN amount;
    ALTER TABLE loans RENAME COLUMN borrowed TO amount;
    """,
    # A finished loan can have no known days, so `closed` says that it is finished. `purpose` is what the
    # money was for, and an empty `lender` isn't known. `start_about` is a month or day that is only
    # approximate, so nothing is worked out from it. The table itself stays, with all that points to it.
    """
    ALTER TABLE loans ADD COLUMN began TEXT;
    UPDATE loans SET began = start_date;
    ALTER TABLE loans DROP COLUMN start_date;
    ALTER TABLE loans RENAME COLUMN began TO start_date;
    ALTER TABLE loans ADD COLUMN purpose TEXT NOT NULL DEFAULT '';
    ALTER TABLE loans ADD COLUMN closed INTEGER NOT NULL DEFAULT 0 CHECK (closed IN (0, 1));
    UPDATE loans SET closed = closed_on IS NOT NULL;
    ALTER TABLE loans ADD COLUMN start_about TEXT NOT NULL DEFAULT '';
    ALTER TABLE loans ADD COLUMN store TEXT NOT NULL DEFAULT '';
    ALTER TABLE loans ADD COLUMN price TEXT;
    ALTER TABLE loans ADD COLUMN down_payment TEXT;
    ALTER TABLE loans ADD COLUMN down_payment_certain INTEGER NOT NULL DEFAULT 1 CHECK (down_payment_certain IN (0, 1));
    ALTER TABLE loans ADD COLUMN all_payments INTEGER NOT NULL DEFAULT 0 CHECK (all_payments IN (0, 1));
    """,
    # Paid back in a way no bank row shows, such as by card or in cash: only the person's word. `paid_on`
    # is NULL when the day isn't known, and `said_on` is when they said it.
    """
    CREATE TABLE loan_said_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        loan_id INTEGER NOT NULL REFERENCES loans(id),
        amount TEXT NOT NULL,
        paid_on TEXT,
        note TEXT NOT NULL,
        said_on TEXT NOT NULL
    ) STRICT;
    """,
    # A floating rate has one row from each day it changed on, and no `loans.rate`. A co-borrower is one the
    # papers name without a share.
    """
    CREATE TABLE loan_rates (
        loan_id INTEGER NOT NULL REFERENCES loans(id),
        since TEXT NOT NULL,
        rate TEXT NOT NULL,
        PRIMARY KEY (loan_id, since)
    ) STRICT;
    CREATE TABLE loan_co_borrowers (
        loan_id INTEGER NOT NULL REFERENCES loans(id),
        owner_id TEXT NOT NULL,
        PRIMARY KEY (loan_id, owner_id)
    ) STRICT;
    ALTER TABLE loans ADD COLUMN monthly_rest INTEGER NOT NULL DEFAULT 0 CHECK (monthly_rest IN (0, 1));
    """,
)
LOAN_SCHEMA_VERSION = len(_STEPS)
# Every table that can change what is owed; `loan_meta` only has the version.
LOAN_TABLES = (
    "loans", "loan_borrowers", "loan_balances", "loan_payees", "loan_payments", "loan_said_payments", "loan_rates",
    "loan_co_borrowers",
)


class LoanSchemaError(RuntimeError):
    """The loan tables were made by a newer version of this fork."""


def loan_schema_version(conn: sqlite3.Connection) -> int:
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'loan_meta'"
    ).fetchone()
    return int(conn.execute("SELECT version FROM loan_meta").fetchone()[0]) if found else 0


def ensure_loan_schema(conn: sqlite3.Connection) -> None:
    """Create or upgrade the tables; does nothing when they are current."""
    version = loan_schema_version(conn)
    if version == LOAN_SCHEMA_VERSION:
        return
    if version > LOAN_SCHEMA_VERSION:
        raise LoanSchemaError(
            "The loans were saved by a newer version of Chavanni. Upgrade Chavanni to open them."
        )
    with write_tx(conn):
        # Another process may have upgraded it while this one waited for the lock.
        version = loan_schema_version(conn)
        if not version:
            conn.execute("CREATE TABLE loan_meta (version INTEGER NOT NULL) STRICT")
            conn.execute("INSERT INTO loan_meta VALUES (0)")
        for step in _STEPS[version:]:
            for statement in filter(str.strip, step.split(";")):
                conn.execute(statement)
        conn.execute("UPDATE loan_meta SET version = ?", (LOAN_SCHEMA_VERSION,))
