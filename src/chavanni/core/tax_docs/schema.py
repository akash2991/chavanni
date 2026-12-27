"""This fork's own tax document tables, kept apart from the numbered migrations.

The same arrangement as `core/bank/schema.py`, for the same reason: upstream owns
`core/db/migrations` and `user_version`, and a number taken here would clash with its next one.
Nothing in the ledger, holdings or net worth reads these tables.
"""

from __future__ import annotations

import secrets
import sqlite3

from chavanni.core.db.connect import write_tx

# Add a step at the end; never edit one that has been released.
_STEPS = (
    # Amounts are decimal text; NULL is a figure the paper has no value for. `pan_hash` is keyed
    # with `tax_docs_meta.hash_key`: the PAN itself is only ever in `pans`, which a person fills in.
    """
    CREATE TABLE tax_documents (
        id INTEGER PRIMARY KEY,
        file_sha256 TEXT NOT NULL UNIQUE,
        file_name TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('computation', 'itr_v', 'ais', 'tis', '26as')),
        pan_hash TEXT NOT NULL,
        holder TEXT NOT NULL,
        is_huf INTEGER NOT NULL CHECK (is_huf IN (0, 1)),
        assessment_year TEXT NOT NULL,
        form TEXT,
        regime TEXT CHECK (regime IN ('old', 'new')),
        ack_number TEXT,
        filed_on TEXT,
        revised INTEGER NOT NULL CHECK (revised IN (0, 1)),
        printed_on TEXT,
        previous_ack TEXT,
        previous_filed_on TEXT,
        reader_version INTEGER NOT NULL,
        imported_at TEXT NOT NULL
    ) STRICT;
    CREATE TABLE tax_document_figures (
        document_id INTEGER NOT NULL REFERENCES tax_documents(id),
        position INTEGER NOT NULL,
        code TEXT NOT NULL,
        label TEXT NOT NULL,
        amount TEXT,
        page INTEGER NOT NULL,
        is_detail INTEGER NOT NULL CHECK (is_detail IN (0, 1)),
        source TEXT,
        reported TEXT,
        processed TEXT,
        tds TEXT,
        PRIMARY KEY (document_id, position)
    ) STRICT;
    CREATE TABLE tax_document_problems (
        document_id INTEGER NOT NULL REFERENCES tax_documents(id),
        position INTEGER NOT NULL,
        line TEXT NOT NULL,
        page INTEGER NOT NULL,
        adds_to TEXT,
        printed TEXT,
        PRIMARY KEY (document_id, position)
    ) STRICT;
    """,
)
TAX_DOCS_SCHEMA_VERSION = len(_STEPS)


class TaxDocsSchemaError(RuntimeError):
    """The tax document tables were made by a newer version of this fork."""


def tax_docs_schema_version(conn: sqlite3.Connection) -> int:
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'tax_docs_meta'"
    ).fetchone()
    return int(get_meta(conn, "schema_version") or 0) if found else 0


def ensure_tax_docs_schema(conn: sqlite3.Connection) -> None:
    """Create or upgrade the tables; does nothing when they are current."""
    version = tax_docs_schema_version(conn)
    if version == TAX_DOCS_SCHEMA_VERSION:
        return
    if version > TAX_DOCS_SCHEMA_VERSION:
        raise TaxDocsSchemaError(
            "The tax documents were saved by a newer version of Chavanni. Upgrade Chavanni to open them."
        )
    with write_tx(conn):
        conn.execute(
            "CREATE TABLE IF NOT EXISTS tax_docs_meta "
            "(key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT"
        )
        # Another process may have upgraded it while this one waited for the lock.
        for step in _STEPS[tax_docs_schema_version(conn) :]:
            for statement in step.split(";"):
                if statement.strip():
                    conn.execute(statement)
        conn.execute(
            "INSERT OR IGNORE INTO tax_docs_meta (key, value) VALUES ('hash_key', ?)",
            (secrets.token_hex(32),),
        )
        set_meta(conn, "schema_version", str(TAX_DOCS_SCHEMA_VERSION))


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM tax_docs_meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else str(row[0])


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO tax_docs_meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
