"""This fork's own `bank_*` tables, kept apart from the numbered migrations.

Upstream owns `core/db/migrations` and the database's `user_version`; a number taken here would
clash with its next one. These tables carry their own version in `bank_meta`, are created the first
time they are needed, and have no foreign keys into upstream's tables, so upstream can rebuild
those freely. Being in the same SQLite file, every backup and restore includes them.
"""

from __future__ import annotations

import secrets
import sqlite3
from datetime import UTC, datetime

from chavanni.core.db.connect import write_tx

# Add a step at the end; never edit one that has been released.
_STEPS = (
    """
    CREATE TABLE IF NOT EXISTS bank_accounts (
        id INTEGER PRIMARY KEY,
        bank TEXT NOT NULL,
        number_hash TEXT NOT NULL UNIQUE,
        last4 TEXT NOT NULL,
        holder TEXT NOT NULL,
        owner_kind TEXT NOT NULL CHECK (owner_kind IN ('person', 'huf', 'other')),
        owner_id TEXT NOT NULL,
        owner_label TEXT NOT NULL,
        created_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_statements (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES bank_accounts(id),
        file_sha256 TEXT NOT NULL,
        file_name TEXT NOT NULL,
        period_from TEXT NOT NULL,
        period_to TEXT NOT NULL,
        opening TEXT NOT NULL,
        closing TEXT NOT NULL,
        row_count INTEGER NOT NULL,
        added_count INTEGER NOT NULL,
        imported_at TEXT NOT NULL,
        UNIQUE (account_id, file_sha256)
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_transactions (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES bank_accounts(id),
        statement_id INTEGER NOT NULL REFERENCES bank_statements(id),
        txn_date TEXT NOT NULL,
        day_position INTEGER NOT NULL,
        value_date TEXT,
        narration TEXT NOT NULL,
        reference TEXT NOT NULL,
        debit TEXT NOT NULL,
        credit TEXT NOT NULL,
        balance TEXT NOT NULL,
        occurrence INTEGER NOT NULL,
        UNIQUE (account_id, txn_date, debit, credit, balance, occurrence)
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_choices (
        txn_id INTEGER PRIMARY KEY REFERENCES bank_transactions(id),
        category TEXT NOT NULL,
        chosen_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_rules (
        id INTEGER PRIMARY KEY,
        payee TEXT NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
        category TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (payee, direction)
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_names (
        name TEXT PRIMARY KEY,
        owner_id TEXT NOT NULL,
        created_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_dismissed_loans (
        payee TEXT PRIMARY KEY,
        created_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_links (
        txn_id INTEGER NOT NULL REFERENCES bank_transactions(id),
        movement TEXT NOT NULL,
        link_group TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('linked', 'rejected')),
        created_at TEXT NOT NULL,
        PRIMARY KEY (txn_id, movement)
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_broker_statements (
        id INTEGER PRIMARY KEY,
        owner_id TEXT NOT NULL,
        broker TEXT NOT NULL,
        file_sha256 TEXT NOT NULL,
        file_name TEXT NOT NULL,
        period_from TEXT NOT NULL,
        period_to TEXT NOT NULL,
        opening TEXT NOT NULL,
        paid_in TEXT NOT NULL,
        paid_out TEXT NOT NULL,
        purchases TEXT NOT NULL,
        sales TEXT NOT NULL,
        charges TEXT NOT NULL,
        closing TEXT NOT NULL,
        rounding TEXT NOT NULL,
        imported_at TEXT NOT NULL,
        UNIQUE (owner_id, broker, file_sha256)
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_broker_transfers (
        id INTEGER PRIMARY KEY,
        owner_id TEXT NOT NULL,
        broker TEXT NOT NULL,
        paid_on TEXT NOT NULL,
        amount TEXT NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
        reference TEXT NOT NULL,
        source_file TEXT NOT NULL,
        occurrence INTEGER NOT NULL,
        UNIQUE (owner_id, broker, paid_on, amount, direction, reference, occurrence)
    ) STRICT;
    """,
    # The row's number in the file that added it. NULL until the file is read again (`repair.py`).
    """
    ALTER TABLE bank_transactions ADD COLUMN source_row INTEGER;
    ALTER TABLE bank_broker_transfers ADD COLUMN source_row INTEGER;
    """,
    # Which PAN a HUF's accounts were given to (`huf_links.py`). `own_names` is a JSON list of the
    # names the PAN had before, which stay when it is undone.
    """
    CREATE TABLE bank_huf_links (
        huf_id TEXT PRIMARY KEY,
        huf_label TEXT NOT NULL,
        pan_id TEXT NOT NULL UNIQUE,
        own_names TEXT NOT NULL,
        created_at TEXT NOT NULL
    ) STRICT;
    """,
    # What a person said about a payment that repeats, or doesn't. It holds for its whole series
    # (`recurring.py`). `every` is "" when it isn't recurring.
    """
    CREATE TABLE bank_recurring (
        txn_id INTEGER PRIMARY KEY REFERENCES bank_transactions(id),
        kind TEXT NOT NULL,
        every TEXT NOT NULL,
        chosen_at TEXT NOT NULL
    ) STRICT;
    """,
    # Family transfers that are rent for tax, or aren't (`family_rent.py`): one payment, or all from
    # one person to another from a day on.
    """
    CREATE TABLE IF NOT EXISTS bank_family_rent (
        txn_id INTEGER PRIMARY KEY REFERENCES bank_transactions(id),
        is_rent INTEGER NOT NULL CHECK (is_rent IN (0, 1)),
        chosen_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bank_family_rent_rules (
        payer_id TEXT NOT NULL,
        receiver_id TEXT NOT NULL,
        start_date TEXT NOT NULL,
        end_date TEXT,
        amount TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (payer_id, receiver_id, start_date)
    ) STRICT;
    """,
    # For one that no longer shows in the bank: "paying" (by card, say) or "ended", with the amount
    # and the month (2026-01) it was last paid, where the person gave them.
    """
    ALTER TABLE bank_recurring ADD COLUMN unseen TEXT NOT NULL DEFAULT '';
    ALTER TABLE bank_recurring ADD COLUMN amount TEXT;
    ALTER TABLE bank_recurring ADD COLUMN paid_month TEXT;
    """,
    # What a payment to or from an insurer is about, and premiums no statement shows (`insurance_store.py`).
    # `type` and `kind` are "" when nothing was said about them.
    """
    CREATE TABLE bank_insurance (
        txn_id INTEGER PRIMARY KEY REFERENCES bank_transactions(id),
        type TEXT NOT NULL,
        kind TEXT NOT NULL,
        chosen_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE bank_insurers (
        payee TEXT PRIMARY KEY,
        type TEXT NOT NULL,
        created_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE bank_premiums (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id TEXT NOT NULL,
        type TEXT NOT NULL,
        insurer TEXT NOT NULL,
        amount TEXT NOT NULL,
        paid_on TEXT NOT NULL,
        every TEXT NOT NULL,
        last4 TEXT NOT NULL,
        created_at TEXT NOT NULL
    ) STRICT;
    """,
    # Premiums a person told apart: those with the same `part` are one policy, two parts never are.
    """
    CREATE TABLE bank_policy_parts (
        txn_id INTEGER PRIMARY KEY REFERENCES bank_transactions(id),
        part TEXT NOT NULL
    ) STRICT;
    """,
    # Claims made on insurance, and the bank payments a person linked to each (`insurance_claims.py`).
    """
    CREATE TABLE bank_claims (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id TEXT NOT NULL,
        type TEXT NOT NULL,
        insurer TEXT NOT NULL,
        about TEXT NOT NULL,
        made_on TEXT NOT NULL,
        amount TEXT,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE bank_claim_payments (
        txn_id INTEGER PRIMARY KEY REFERENCES bank_transactions(id),
        claim_id INTEGER NOT NULL REFERENCES bank_claims(id)
    ) STRICT;
    """,
    # What policy papers say, as the file that told it has it, with the policy's bank payments and
    # documents (`insurance_papers.py`). The documents themselves are in `imports/`.
    """
    CREATE TABLE bank_policies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id TEXT NOT NULL,
        details TEXT NOT NULL,
        imported_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE bank_policy_payments (
        txn_id INTEGER PRIMARY KEY REFERENCES bank_transactions(id),
        policy_id INTEGER NOT NULL REFERENCES bank_policies(id)
    ) STRICT;
    CREATE TABLE bank_policy_files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        policy_id INTEGER NOT NULL REFERENCES bank_policies(id),
        file_name TEXT NOT NULL,
        kind TEXT NOT NULL,
        sha256 TEXT NOT NULL
    ) STRICT;
    """,
    # What the person said themself, and how sure the figures were each day (`core/confidence`).
    """
    CREATE TABLE bank_confirmed (
        kind TEXT NOT NULL CHECK (kind IN ('payment', 'payee')),
        thing TEXT NOT NULL,
        category TEXT NOT NULL,
        said_at TEXT NOT NULL,
        PRIMARY KEY (kind, thing)
    ) STRICT;
    CREATE TABLE bank_confidence_days (
        day TEXT NOT NULL,
        owner_id TEXT NOT NULL,
        area TEXT NOT NULL,
        level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 5),
        items INTEGER NOT NULL,
        amount TEXT NOT NULL,
        PRIMARY KEY (day, owner_id, area, level)
    ) STRICT;
    """,
    # Money lent to friends: who a payment was really for, and what came back in cash (`friend_store.py`).
    # `paid_on` is NULL when the day isn't known.
    """
    CREATE TABLE bank_friend_rows (
        txn_id INTEGER PRIMARY KEY REFERENCES bank_transactions(id),
        friend TEXT NOT NULL,
        chosen_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE bank_friend_cash (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        friend TEXT NOT NULL,
        amount TEXT NOT NULL,
        paid_on TEXT,
        note TEXT NOT NULL,
        created_at TEXT NOT NULL
    ) STRICT;
    """,
    # What a person wrote about a payment, beside the bank's own text (`notes.py`).
    """
    CREATE TABLE bank_notes (
        txn_id INTEGER PRIMARY KEY REFERENCES bank_transactions(id),
        note TEXT NOT NULL,
        written_on TEXT NOT NULL
    ) STRICT;
    """,
    # The parts a person told a payment apart into, which add up to it (`splits.py`).
    """
    CREATE TABLE bank_splits (
        txn_id INTEGER NOT NULL REFERENCES bank_transactions(id),
        position INTEGER NOT NULL,
        category TEXT NOT NULL,
        amount TEXT NOT NULL,
        note TEXT NOT NULL,
        split_at TEXT NOT NULL,
        PRIMARY KEY (txn_id, position),
        UNIQUE (txn_id, category)
    ) STRICT;
    """,
    # What a person said about a row of the To do page (`todo.py`). `item_key` names a step or a
    # question of their own plan file; `until_date` is the day a row put off comes back.
    """
    CREATE TABLE bank_todo (
        item_key TEXT PRIMARY KEY,
        state TEXT NOT NULL CHECK (state IN ('open', 'done', 'not_needed', 'later')),
        until_date TEXT,
        pinned INTEGER NOT NULL CHECK (pinned IN (0, 1)),
        updated_at TEXT NOT NULL,
        CHECK ((state = 'later') = (until_date IS NOT NULL))
    ) STRICT;
    """,
    # Which fund a person keeps of a group of funds with much the same shares, and the name they
    # gave the group (`fund_choices.py`). `group_key` and `fund` are ISINs, so a rebuild finds them.
    # And what each person said of their income of the year, by the person's opaque id, for the rebate line.
    """
    CREATE TABLE bank_fund_choices (
        group_key TEXT PRIMARY KEY,
        keep TEXT CHECK (keep IN ('fund', 'new', 'all')),
        fund TEXT,
        new_name TEXT NOT NULL,
        label TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK ((keep IS 'fund') = (fund IS NOT NULL)),
        CHECK ((keep IS 'new') = (new_name <> ''))
    ) STRICT;
    CREATE TABLE bank_fund_incomes (
        person TEXT PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN ('above', 'amount')),
        amount TEXT,
        updated_at TEXT NOT NULL,
        CHECK ((kind = 'amount') = (amount IS NOT NULL))
    ) STRICT;
    """,
    # A person's income from the next 1 April, where they said it differs from this year's.
    """
    CREATE TABLE bank_fund_next_incomes (
        person TEXT PRIMARY KEY,
        amount TEXT NOT NULL,
        updated_at TEXT NOT NULL
    ) STRICT;
    """,
)
BANK_SCHEMA_VERSION = len(_STEPS)
# Reading works from here on without an upgrade: later steps only add tables and columns that may be missing.
_OLDEST_READABLE = 3


class BankSchemaError(RuntimeError):
    """The bank tables were made by a newer version of this fork."""


def bank_schema_version(conn: sqlite3.Connection) -> int:
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'bank_meta'"
    ).fetchone()
    return int(get_meta(conn, "schema_version") or 0) if found else 0


def bank_tables_readable(conn: sqlite3.Connection) -> bool:
    """Whether bank data can be read as it is, for commands that must not change it. False without any."""
    version = bank_schema_version(conn)
    if version and not _OLDEST_READABLE <= version <= BANK_SCHEMA_VERSION:
        raise BankSchemaError(
            "The bank data was saved by another version of Chavanni. Open Bank in this version first, "
            "or upgrade Chavanni. Nothing was changed."
        )
    return version > 0


def ensure_bank_schema(conn: sqlite3.Connection) -> None:
    """Create or upgrade the tables; does nothing when they are current."""
    version = bank_schema_version(conn)
    if version == BANK_SCHEMA_VERSION:
        return
    if version > BANK_SCHEMA_VERSION:
        raise BankSchemaError(
            "The bank data was saved by a newer version of Chavanni. Upgrade Chavanni to open it."
        )
    with write_tx(conn):
        conn.execute(
            "CREATE TABLE IF NOT EXISTS bank_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT"
        )
        # Another process may have upgraded it while this one waited for the lock.
        for step in _STEPS[bank_schema_version(conn):]:
            for statement in step.split(";"):
                if statement.strip():
                    conn.execute(statement)
        # Account numbers are saved only as hashes with this key, so a copy of the table alone
        # can't be searched for a number.
        conn.execute(
            "INSERT OR IGNORE INTO bank_meta (key, value) VALUES ('hash_key', ?)",
            (secrets.token_hex(32),),
        )
        set_meta(conn, "schema_version", str(BANK_SCHEMA_VERSION))


def has_table(conn: sqlite3.Connection, name: str) -> bool:
    """A read-only command can meet tables from before a later step."""
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone() is not None


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM bank_meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else str(row[0])


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO bank_meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def bump_revision(conn: sqlite3.Connection) -> None:
    """Mark the bank data as changed, inside the caller's transaction, so cached reports expire."""
    set_meta(conn, "revision", str(int(get_meta(conn, "revision") or 0) + 1))


def now_text() -> str:
    return datetime.now(UTC).isoformat()
