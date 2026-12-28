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
)
LOAN_SCHEMA_VERSION = len(_STEPS)
# Every table that can change what is owed; `loan_meta` only has the version.
LOAN_TABLES = ("loans", "loan_borrowers", "loan_balances", "loan_payees", "loan_payments")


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
