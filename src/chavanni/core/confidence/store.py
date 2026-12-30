"""What the person said themself, and each day's levels. The tables are in `bank/schema.py`.

What they said is about one category: when the payment gets another, it no longer counts.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal

from chavanni.core.bank.book import BankBook, rule_payee
from chavanni.core.bank.schema import bank_schema_version, ensure_bank_schema, has_table
from chavanni.core.bank.store import load_confirmed, payee_said, payment_said
from chavanni.core.confidence.levels import Level
from chavanni.core.db.connect import write_tx


def said_by_payment(conn: sqlite3.Connection, book: BankBook) -> dict[int, str]:
    """The category the person gave each payment, where they did. One about the payment itself wins."""
    said = load_confirmed(conn)
    if not said:
        return {}
    found = {}
    for t in book.txns:
        category = said.get(payment_said(t.id)) or said.get(payee_said(rule_payee(t), t.direction))
        if category:
            found[t.id] = category
    return found


# (owner, area, level) -> (how many, rupees)
DayTotals = Mapping[tuple[str, str, int], tuple[int, Decimal]]


def save_day(conn: sqlite3.Connection, day: date, totals: DayTotals) -> bool:
    """The levels of one day. A later look on the same day replaces them, when they changed.

    Saves nothing before the first bank statement, which is what makes the tables.
    """
    if not bank_schema_version(conn):
        return False
    ensure_bank_schema(conn)
    saved = {
        (owner, area, level): (items, Decimal(amount))
        for owner, area, level, items, amount in conn.execute(
            "SELECT owner_id, area, level, items, amount FROM bank_confidence_days WHERE day = ?",
            (day.isoformat(),),
        )
    }
    if saved == dict(totals):
        return False
    with write_tx(conn):
        conn.execute("DELETE FROM bank_confidence_days WHERE day = ?", (day.isoformat(),))
        conn.executemany(
            "INSERT INTO bank_confidence_days (day, owner_id, area, level, items, amount) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (day.isoformat(), owner, area, level, count, f"{amount:f}")
                for (owner, area, level), (count, amount) in totals.items()
            ],
        )
    return True


def load_days(
    conn: sqlite3.Connection, areas: Iterable[str], owner_id: str | None
) -> dict[str, dict[Level, Decimal]]:
    """Rupees at each level on every saved day, oldest first."""
    if not has_table(conn, "bank_confidence_days"):
        return {}
    wanted = set(areas)
    out: dict[str, dict[Level, Decimal]] = {}
    for day, owner, area, level, amount in conn.execute(
        "SELECT day, owner_id, area, level, amount FROM bank_confidence_days ORDER BY day"
    ):
        if area in wanted and owner_id in (None, owner):
            out.setdefault(day, defaultdict(Decimal))[Level(level)] += Decimal(amount)
    return out
