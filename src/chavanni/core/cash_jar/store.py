"""What a person said about cash in hand, in this fork's own table.

Kept apart from the numbered migrations like `core/loans/schema.py`: its own version, made the first
time something is saved, and no foreign keys. An entry about something that is already in the app only
points to it (`records.py`), so its amount and day are never held twice.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from chavanni.core.db.connect import write_tx

IN = "in"
OUT = "out"
# Cash taken from a bank, or paid into one, that the person doesn't track: in no sum, and not offered again.
ASIDE = "not_tracked"
# In `part`: what the record's other entries leave of it.
REST = "rest"
# What a person can say isn't confirmed yet.
UNSURE = ("day", "amount", "purpose", "cash")

_VERSION = 1

Reference = dict[str, Any]


class CashJarError(ValueError):
    """What was given can't be saved, in words for the person."""


@dataclass(frozen=True, slots=True)
class Entry:
    """Cash that came or went, or is left aside. None and "" are things the person didn't say."""

    # A short name of its own, by which a file changes it.
    id: str
    direction: str
    # Empty takes the record's name.
    what: str = ""
    # Entries with the same one are shown as one thing.
    group: str = ""
    record: Reference | None = None
    # How much of the record is this: an amount, or REST.
    part: Decimal | str | None = None
    # Taken off the record before the cash changed hands: what, and how much.
    less: tuple[tuple[str, Decimal], ...] = ()
    # Only without a record.
    amount: Decimal | None = None
    day: date | None = None
    person: str | None = None
    # The record holds only the person's word.
    only_said: bool = False
    # Of UNSURE, with why.
    unsure: Mapping[str, str] = field(default_factory=dict)
    note: str = ""
    # Only of what came in: the entries it went to directly, past the pool, each with how much. None is
    # all that its other parts leave.
    direct: tuple[tuple[str, Decimal | None], ...] = ()
    # A mark of the record's amount and day when it was linked, to notice a change.
    seen: str = ""


def _written(entry: Entry) -> str:
    def plain(value: object) -> str:
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, Decimal):
            return f"{value:.2f}"
        raise TypeError(type(value))

    said = {k: v for k, v in asdict(entry).items() if v not in (None, "", (), {}, False)}
    return json.dumps(said, ensure_ascii=False, default=plain)


def _read(text: str) -> Entry:
    e = json.loads(text)
    part = e.get("part")
    return Entry(
        **{
            **e,
            "part": part if part in (None, REST) else Decimal(part),
            "less": tuple((what, Decimal(amount)) for what, amount in e.get("less", ())),
            "direct": tuple((to, None if amount is None else Decimal(amount)) for to, amount in e.get("direct", ())),
            "amount": Decimal(e["amount"]) if "amount" in e else None,
            "day": date.fromisoformat(e["day"]) if "day" in e else None,
        }
    )


def _version(conn: sqlite3.Connection) -> int:
    found = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'cash_jar_meta'").fetchone()
    version = int(conn.execute("SELECT version FROM cash_jar_meta").fetchone()[0]) if found else 0
    if version > _VERSION:
        raise CashJarError("The cash entries were saved by a newer version of Chavanni. Upgrade Chavanni to open them.")
    return version


def load_entries(conn: sqlite3.Connection) -> list[Entry]:
    """In the order they were given, which decides between two of one day."""
    if not _version(conn):
        return []
    return [_read(r[0]) for r in conn.execute("SELECT entry FROM cash_jar_entries ORDER BY position")]


def save_entries(conn: sqlite3.Connection, entries: Iterable[Entry]) -> None:
    """All of them, in place of those saved before."""
    with write_tx(conn):
        if not _version(conn):
            conn.execute("CREATE TABLE cash_jar_meta (version INTEGER NOT NULL) STRICT")
            conn.execute("INSERT INTO cash_jar_meta VALUES (?)", (_VERSION,))
            conn.execute(
                "CREATE TABLE cash_jar_entries (position INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, "
                "entry TEXT NOT NULL, saved_at TEXT NOT NULL) STRICT"
            )
        now = datetime.now(UTC).isoformat()
        conn.execute("DELETE FROM cash_jar_entries")
        conn.executemany(
            "INSERT INTO cash_jar_entries VALUES (?, ?, ?, ?)",
            [(n, e.id, _written(e), now) for n, e in enumerate(entries)],
        )
