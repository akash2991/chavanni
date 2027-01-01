"""One bank payment told apart into parts, each with its own category.

The parts are the person's own decision, kept beside the bank's row: its amount and balance stay, and
without the parts the payment is filed as it was before. Every figure by category counts the parts
(`Txn.counted`); matching, family transfers, statements and balances keep the whole row.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.notes import Note, NoteError, checked_note
from chavanni.core.bank.schema import bump_revision, ensure_bank_schema, has_table, now_text
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.models import ZERO
from chavanni.core.number_format import format_inr

MOST_PARTS = 20
# These say something about the whole payment, or nothing yet.
WHOLE_ONLY = (cat.FAMILY, cat.REVERSED, cat.NEEDS_REVIEW)


class SplitError(ValueError):
    """Why a payment can't be split so, in words for the person."""


@dataclass(frozen=True, slots=True)
class SplitPart:
    category: str
    amount: Decimal
    note: str = ""


Split = tuple[SplitPart, ...]


def checked_split(parts: Sequence[SplitPart], amount: Decimal, direction: str, saved: Split = ()) -> Split:
    """The parts as they are saved. They must come to exactly the payment's amount.

    Screens mask long numbers in a note, so an edited one gets them back from the `saved` parts.
    """
    notes = {p.category: Note(p.note, date.min) for p in saved}
    if len(parts) < 2:
        raise SplitError("A split needs two parts or more.")
    if len(parts) > MOST_PARTS:
        raise SplitError(f"A split can't have more than {MOST_PARTS} parts.")
    found = []
    for p in parts:
        if p.category in WHOLE_ONLY or not cat.fits(p.category, direction):
            raise SplitError("One of the parts has a category that doesn't fit this payment.")
        if not p.amount.is_finite() or p.amount <= 0:
            raise SplitError("Each part needs an amount above zero.")
        if p.amount != p.amount.quantize(Decimal("0.01")):
            raise SplitError("Give each part in rupees and paise.")
        try:
            # The day isn't kept: a part's note is written with the part.
            note = checked_note(p.note, date.min, notes.get(p.category))
        except NoteError as exc:
            raise SplitError(str(exc)) from exc
        found.append(replace(p, amount=p.amount.quantize(Decimal("0.01")), note=note.text if note else ""))
    # A payment's answers are kept by its id, so two parts of one category couldn't be told apart.
    if len({p.category for p in found}) != len(found):
        raise SplitError("Two parts have the same category. Put them together.")
    left = amount - sum((p.amount for p in found), ZERO)
    if left:
        more = "less" if left > 0 else "more"
        raise SplitError(f"The parts come to {format_inr(abs(left), 2)} {more} than the payment.")
    return tuple(found)


def load_splits(conn: sqlite3.Connection) -> dict[int, Split]:
    if not has_table(conn, "bank_splits"):
        return {}
    found: dict[int, list[SplitPart]] = defaultdict(list)
    for r in conn.execute("SELECT txn_id, category, amount, note FROM bank_splits ORDER BY txn_id, position"):
        found[int(r[0])].append(SplitPart(str(r[1]), Decimal(r[2]), str(r[3])))
    return {txn_id: tuple(parts) for txn_id, parts in found.items()}


def set_split(conn: sqlite3.Connection, txn_id: int, split: Split | None) -> None:
    """`split` as `checked_split` returned it; None makes the payment one again."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        conn.execute("DELETE FROM bank_splits WHERE txn_id = ?", (txn_id,))
        conn.executemany(
            "INSERT INTO bank_splits (txn_id, position, category, amount, note, split_at) VALUES (?, ?, ?, ?, ?, ?)",
            [(txn_id, n, p.category, f"{p.amount:.2f}", p.note, now_text()) for n, p in enumerate(split or ())],
        )
        bump_revision(conn)
