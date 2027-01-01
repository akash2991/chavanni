"""What a person said about money lent to a friend that the bank's rows can't say.

Which friend a payment was really for, when the bank names nobody or somebody else, and what came
back in cash. Cash is only the person's word: it never becomes a bank row, and no balance or net
worth counts it.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.narration import payee_key
from chavanni.core.bank.schema import bump_revision, ensure_bank_schema, has_table, now_text
from chavanni.core.bank.splits import load_splits
from chavanni.core.db.connect import write_tx

_MOST = Decimal(10) ** 13


class FriendLoanError(ValueError):
    """What was given can't be saved, in words for the person."""


@dataclass(frozen=True, slots=True)
class FriendCash:
    """One part of a loan that came back in cash."""

    amount: Decimal
    # None when the person doesn't know the day.
    paid_on: date | None = None
    note: str = ""
    # As the person wrote the name; `payee_key` of it says which friend it is.
    friend: str = field(default="", compare=False)
    id: int = field(default=0, compare=False)


def checked_friend(name: str) -> str:
    """The name as it is saved, or FriendLoanError."""
    found = " ".join(name.split())
    if not payee_key(found) or len(found) > 120:
        raise FriendLoanError("Give the friend's name, in English letters.")
    return found


def checked_cash(cash: FriendCash, today: date) -> FriendCash:
    """The cash as it is saved, or FriendLoanError."""
    if not cash.amount.is_finite() or not 0 < cash.amount < _MOST:
        raise FriendLoanError("The amount has to be more than zero.")
    amount = cash.amount.quantize(Decimal("0.01"))
    if amount != cash.amount:
        raise FriendLoanError("Give the amount in rupees and paise.")
    if cash.paid_on is not None and cash.paid_on > today:
        raise FriendLoanError("The day it came back can't be in the future.")
    note = cash.note.strip()
    if len(note) > 1000:
        raise FriendLoanError("The note is too long.")
    return FriendCash(amount, cash.paid_on, note, checked_friend(cash.friend))


def load_friend_rows(conn: sqlite3.Connection) -> dict[int, str]:
    """Payments to the friend each was for. One given another category since is no longer in a loan."""
    if not has_table(conn, "bank_friend_rows"):
        return {}
    splits = load_splits(conn)
    return {
        int(r[0]): str(r[1])
        for r in conn.execute(
            "SELECT f.txn_id, f.friend, c.category FROM bank_friend_rows f "
            "LEFT JOIN bank_choices c ON c.txn_id = f.txn_id ORDER BY f.txn_id"
        )
        # Of a split payment only the parts count.
        if any(c in cat.FRIEND_LOANS for c in ([p.category for p in splits[r[0]]] if r[0] in splits else [r[2]]))
    }


def set_friend_row(conn: sqlite3.Connection, txn_id: int, friend: str | None) -> None:
    """Who a payment was for. It counts while the payment's own category is one of a loan."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        conn.execute("DELETE FROM bank_friend_rows WHERE txn_id = ?", (txn_id,))
        if friend is not None:
            conn.execute(
                "INSERT INTO bank_friend_rows (txn_id, friend, chosen_at) VALUES (?, ?, ?)",
                (txn_id, friend, now_text()),
            )
        bump_revision(conn)


def load_friend_cash(conn: sqlite3.Connection) -> list[FriendCash]:
    """In the order it was entered."""
    if not has_table(conn, "bank_friend_cash"):
        return []
    return [
        FriendCash(Decimal(r[2]), date.fromisoformat(r[3]) if r[3] else None, str(r[4]), str(r[1]), int(r[0]))
        for r in conn.execute("SELECT id, friend, amount, paid_on, note FROM bank_friend_cash ORDER BY id")
    ]


def cash_of(cash: Sequence[FriendCash], friend: str) -> tuple[FriendCash, ...]:
    return tuple(c for c in cash if payee_key(c.friend) == payee_key(friend))


def set_friend_cash(conn: sqlite3.Connection, friend: str, cash: Sequence[FriendCash]) -> None:
    """All the cash one friend gave back, in place of what was saved. Each is from `checked_cash`."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        conn.executemany(
            "DELETE FROM bank_friend_cash WHERE id = ?", [(c.id,) for c in cash_of(load_friend_cash(conn), friend)]
        )
        conn.executemany(
            "INSERT INTO bank_friend_cash (friend, amount, paid_on, note, created_at) VALUES (?, ?, ?, ?, ?)",
            [
                (c.friend, f"{c.amount:.2f}", c.paid_on.isoformat() if c.paid_on else None, c.note, now_text())
                for c in cash
            ],
        )
        bump_revision(conn)
