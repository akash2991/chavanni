"""Which saved original an id from the app means, and which row of it.

An id names a row of the database (`import-3`, `bank-5`, `txn-812`), never a file or a hash, so
there is nothing in it to point elsewhere and nothing private when a server logs the address.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.bank.schema import bank_schema_version, has_table
from chavanni.core.ledger.epf_passbook import passbook_detail, printed_day
from chavanni.core.source_files.clues import Clues
from chavanni.core.source_files.deposit_files import (
    deposit_groups,
    deposit_key,
    kept_deposit_files,
)
from chavanni.core.source_files.model import BANK, BROKER, DEPOSITS, INSURANCE, LEDGER, TAX
from chavanni.core.tax_docs.schema import tax_docs_schema_version

_ID_RE = re.compile(r"(import|event|bank|txn|broker|transfer|tax|policy)-([1-9][0-9]{0,17})|deposits-([0-9a-f]{32})")
# An edit of an edit of an edit; more would be a loop in damaged data.
_MAX_EDITS = 100


@dataclass(frozen=True, slots=True)
class OriginalRef:
    kind: str
    file_name: str
    # None when no original was ever kept.
    sha256: str | None
    # The row's number in the file, when the reader saved it.
    row: int | None = None
    # What to look for instead.
    clues: Clues | None = None


@dataclass(frozen=True, slots=True)
class TypedByHand:
    """The transaction exists, but no file has it."""


def find_original(conn: sqlite3.Connection, file_id: str) -> OriginalRef | TypedByHand | None:
    match = _ID_RE.fullmatch(file_id)
    if match is None:
        return None
    if match[3]:
        return _deposits(conn, match[3])
    name, number = match[1], int(match[2])
    if name == "import":
        row = conn.execute("SELECT filename, sha256 FROM import_files WHERE id = ?", (number,)).fetchone()
        return OriginalRef(LEDGER, row["filename"], row["sha256"]) if row else None
    if name == "event":
        return _event(conn, number)
    if name == "tax":
        if not tax_docs_schema_version(conn):
            return None
        row = conn.execute("SELECT file_name, file_sha256 FROM tax_documents WHERE id = ?", (number,)).fetchone()
        return OriginalRef(TAX, row["file_name"], row["file_sha256"]) if row else None
    if not bank_schema_version(conn):
        return None
    if name == "policy":
        row = has_table(conn, "bank_policy_files") and conn.execute(
            "SELECT file_name, sha256 FROM bank_policy_files WHERE id = ?", (number,)
        ).fetchone()
        return OriginalRef(INSURANCE, row["file_name"], row["sha256"]) if row else None
    if name == "txn":
        row = conn.execute(
            "SELECT s.file_name, s.file_sha256, t.source_row FROM bank_transactions t "
            "JOIN bank_statements s ON s.id = t.statement_id WHERE t.id = ?", (number,),
        ).fetchone()
        return OriginalRef(BANK, row["file_name"], row["file_sha256"], row["source_row"]) if row else None
    if name == "transfer":
        row = conn.execute(
            "SELECT s.file_name, s.file_sha256, t.source_row FROM bank_broker_transfers t "
            "JOIN bank_broker_statements s ON s.owner_id = t.owner_id AND s.broker = t.broker "
            "AND s.file_name = t.source_file AND t.paid_on BETWEEN s.period_from AND s.period_to "
            "WHERE t.id = ? ORDER BY s.id", (number,),
        ).fetchone()
        return OriginalRef(BROKER, row["file_name"], row["file_sha256"], row["source_row"]) if row else None
    table, kind = ("bank_statements", BANK) if name == "bank" else ("bank_broker_statements", BROKER)
    row = conn.execute(f"SELECT file_name, file_sha256 FROM {table} WHERE id = ?", (number,)).fetchone()
    return OriginalRef(kind, row["file_name"], row["file_sha256"]) if row else None


def _deposits(conn: sqlite3.Connection, key: str) -> OriginalRef | None:
    if not bank_schema_version(conn):
        return None
    name = next((g[2] for g in deposit_groups(conn) if deposit_key(conn, g) == key), None)
    return None if name is None else OriginalRef(DEPOSITS, name, kept_deposit_files(conn).get(key))


def _event(conn: sqlite3.Connection, event_id: int) -> OriginalRef | TypedByHand | None:
    def load(number: int) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT e.*, i.isin, i.ticker, i.metadata, f.filename, f.sha256 FROM ledger_events e "
            "JOIN instruments i ON i.id = e.instrument_id "
            "LEFT JOIN import_files f ON f.id = e.import_file_id WHERE e.id = ?", (number,),
        ).fetchone()

    row = load(event_id)
    if row is None:
        return None
    if row["sha256"] is None:
        return TypedByHand()
    detail = json.loads(row["detail"])
    # The file has the row as it was before you edited it.
    for _ in range(_MAX_EDITS):
        before = detail.get("edited_from_event_id")
        earlier = load(int(before)) if before is not None else None
        if earlier is None:
            break
        row, detail = earlier, json.loads(earlier["detail"])
    figures = {abs(Decimal(row[c])) for c in ("quantity", "price", "amount")} - {Decimal(0)}
    day = date.fromisoformat(row["trade_date"])
    if book := passbook_detail(detail):
        day = printed_day(book, day)
        # A passbook prints the two shares apart, never their sum.
        figures |= {abs(Decimal(book[k])) for k in ("employee", "employer_part")} - {Decimal(0)}
    # A deposit is saved as 1 unit, which any row could have.
    figures = figures - {Decimal(1)} or figures
    deposit = json.loads(row["metadata"] or "{}").get("fixed_deposit") or {}
    codes = [row["isin"], row["ticker"], detail.get("trade_id"), deposit.get("reference")]
    return OriginalRef(
        LEDGER, row["filename"], row["sha256"],
        clues=Clues(
            day, tuple(sorted(figures)), tuple(str(c) for c in codes if c)
        ),
    )
