"""What a person said about each row of the To do page: done, not needed, put off until a day, pinned.

The rows themselves are the steps and questions of `PLANNING.md`, which is only read. A row nothing
was said about has no entry here.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date

from chavanni.core.bank.schema import ensure_bank_schema, has_table, now_text
from chavanni.core.db.connect import write_tx

STATES = ("open", "done", "not_needed", "later")
# Small letters, digits and a few marks: a key is made by the page from a short name in the file.
KEY_RE = re.compile(r"[a-z0-9][a-z0-9:_.-]{0,119}")
# Five letters, four digits and a letter, in whatever case: the key is saved and exported as it is.
_PAN_SHAPE = re.compile(r"[a-z]{5}[0-9]{4}[a-z]")


class TodoError(ValueError):
    """What was given can't be saved, in words for the person."""


@dataclass(frozen=True, slots=True)
class TodoState:
    state: str = "open"
    until: date | None = None
    pinned: bool = False

    def on(self, today: date) -> TodoState:
        """As it counts on `today`: a row put off until a day that has come is open again."""
        if self.state == "later" and self.until is not None and self.until <= today:
            return TodoState(pinned=self.pinned)
        return self


def checked_state(key: str, state: str, until: date | None, pinned: bool, today: date) -> TodoState:
    if not KEY_RE.fullmatch(key):
        raise TodoError("The name of the row isn't one this page makes.")
    if _PAN_SHAPE.search(key):
        raise TodoError("The name of a row must not contain a PAN.")
    if state not in STATES:
        raise TodoError("A row is open, done, not needed or put off.")
    if state == "later":
        if until is None or until <= today:
            raise TodoError("Choose a day after today to put it off until.")
    elif until is not None:
        raise TodoError("Only a row put off has a day to come back on.")
    return TodoState(state, until, pinned)


def load_todo(conn: sqlite3.Connection) -> dict[str, TodoState]:
    if not has_table(conn, "bank_todo"):
        return {}
    return {
        str(r[0]): TodoState(str(r[1]), date.fromisoformat(r[2]) if r[2] else None, bool(r[3]))
        for r in conn.execute("SELECT item_key, state, until_date, pinned FROM bank_todo ORDER BY item_key")
    }


def set_todo(conn: sqlite3.Connection, key: str, said: TodoState) -> None:
    """`said` as `checked_state` returned it. A row that is open and not pinned keeps no entry."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        if said == TodoState():
            conn.execute("DELETE FROM bank_todo WHERE item_key = ?", (key,))
            return
        conn.execute(
            "INSERT INTO bank_todo (item_key, state, until_date, pinned, updated_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(item_key) DO UPDATE SET state = excluded.state, until_date = excluded.until_date, "
            "pinned = excluded.pinned, updated_at = excluded.updated_at",
            (key, said.state, said.until and said.until.isoformat(), int(said.pinned), now_text()),
        )
