"""What a person wrote about a bank payment, kept beside the bank's own text, which never changes.

A PAN is masked before it is saved, so neither the database nor an exported file has it.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date

from chavanni.core.bank.display import LONG_NUMBER_RE, masked
from chavanni.core.bank.schema import bump_revision, ensure_bank_schema, has_table
from chavanni.core.db.connect import write_tx
from chavanni.core.log_redaction import redact_text

MOST_LETTERS = 1000


class NoteError(ValueError):
    """What was given can't be saved, in words for the person."""


@dataclass(frozen=True, slots=True)
class Note:
    text: str
    written_on: date


def checked_note(text: str, day: date, saved: Note | None = None) -> Note | None:
    """The note as it is saved; None for an empty one. The same words keep the day they were written.

    Screens mask long numbers, so an edited note comes back with "••1234": it gets the saved
    number again.
    """
    text = "\n".join(re.sub(r"\s+", " ", line).strip() for line in text.strip().splitlines())
    if saved is not None:
        for number in LONG_NUMBER_RE.finditer(saved.text):
            text = text.replace(masked(number[0]), number[0], 1)
    text = redact_text(text)
    if len(text) > MOST_LETTERS:
        raise NoteError(f"The note is longer than {MOST_LETTERS} letters.")
    if saved is not None and text == saved.text:
        return saved
    return Note(text, day) if text else None


def load_notes(conn: sqlite3.Connection) -> dict[int, Note]:
    if not has_table(conn, "bank_notes"):
        return {}
    return {
        int(r[0]): Note(str(r[1]), date.fromisoformat(r[2]))
        for r in conn.execute("SELECT txn_id, note, written_on FROM bank_notes ORDER BY txn_id")
    }


def set_note(conn: sqlite3.Connection, txn_id: int, note: Note | None) -> None:
    """`note` as `checked_note` returned it; None removes it."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        conn.execute("DELETE FROM bank_notes WHERE txn_id = ?", (txn_id,))
        if note is not None:
            conn.execute(
                "INSERT INTO bank_notes (txn_id, note, written_on) VALUES (?, ?, ?)",
                (txn_id, note.text, note.written_on.isoformat()),
            )
        bump_revision(conn)
