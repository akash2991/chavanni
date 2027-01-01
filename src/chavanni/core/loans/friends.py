"""Loans to friends as entries of a file: written by `bank-choices export`, or by hand for `loans load`.

Only what the bank's rows don't say themselves: which rows were really for a friend, and what came
back in cash.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping

from chavanni.core.bank import categories as cat
from chavanni.core.bank.friend_store import (
    FriendCash,
    FriendLoanError,
    cash_of,
    checked_cash,
    checked_friend,
    load_friend_cash,
    load_friend_rows,
    set_friend_cash,
    set_friend_row,
)
from chavanni.core.bank.narration import payee_key
from chavanni.core.bank.splits import load_splits
from chavanni.core.bank.store import set_choice
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.loans.entries import Entry, day_of, entries_of, number_of, text_of
from chavanni.core.loans.file import Payments, find_payment
from chavanni.core.loans.store import LoanError

# Each list of payments, with the direction and the category it gives them.
_LISTS = (("lent", cat.OUT, cat.LENT), ("returned", cat.IN, cat.LOAN_RETURNED))


def export_friends(conn: sqlite3.Connection, payments: Mapping[int, Entry]) -> list[Entry]:
    rows, cash = load_friend_rows(conn), load_friend_cash(conn)
    names: dict[str, str] = {}
    for name in (*rows.values(), *(c.friend for c in cash)):
        names.setdefault(payee_key(name), name)
    return [
        {
            "name": name,
            **{
                listed: [
                    payments[i] for i, friend in rows.items()
                    if payee_key(friend) == key and payments[i]["direction"] == direction
                ]
                for listed, direction, _ in _LISTS
            },
            "cash": [
                {"amount": f"{c.amount:.2f}", "date": c.paid_on and c.paid_on.isoformat(), "note": c.note}
                for c in cash_of(cash, name)
            ],
        }
        for key, name in sorted(names.items())
    ]


def load_friend(
    conn: sqlite3.Connection, e: Entry, payments: Payments, taken: set[int]
) -> tuple[object, object, list[str]]:
    """Save one entry. Returns what was said about the friend before and after, and what didn't fit.

    Nothing of it is saved unless every payment is found: a part would show a wrong balance. `taken`
    has the payments of the entries before it, and gets this one's.
    """
    try:
        name = checked_friend(text_of(e, "name"))
        cash = [
            checked_cash(
                FriendCash(
                    number_of(c, "amount"), None if c.get("date") is None else day_of(c, "date"),
                    str(c.get("note") or ""), name,
                ),
                today_ist(),
            )
            for c in entries_of(e, "cash")
        ]
    except FriendLoanError as exc:
        raise LoanError(str(exc)) from exc
    found: dict[int, str] = {}
    missed: list[str] = []
    for listed, direction, category in _LISTS:
        for p in entries_of(e, listed):
            try:
                txn_id = find_payment(payments, p, direction)
            except LoanError as exc:
                missed.append(str(exc))
                continue
            if txn_id in taken or txn_id in found:
                missed.append(f"the payment of {day_of(p, 'date')} is in the file twice.")
            found[txn_id] = category
    before, splits = _state(conn, name), load_splits(conn)
    missed += [
        "a split payment has no part that is a loan to a friend." for i, category in found.items()
        if i in splits and not any(p.category == category for p in splits[i])
    ]
    if missed:
        return before, before, missed
    if not found and not cash and "cash" not in e:
        raise LoanError("it has no payments and no cash.")
    taken.update(found)
    with write_tx(conn):
        for txn_id, category in found.items():
            # A split payment says it with one of its parts.
            if txn_id not in splits:
                set_choice(conn, txn_id, category)
            set_friend_row(conn, txn_id, name)
        if "cash" in e:
            # All of it, so that a corrected amount never counts beside the old one.
            set_friend_cash(conn, name, cash)
    return before, _state(conn, name), []


def _state(conn: sqlite3.Connection, name: str) -> object:
    """Everything said about a friend, to tell whether an entry changes it. None when nothing was."""
    rows = {i for i, friend in load_friend_rows(conn).items() if payee_key(friend) == payee_key(name)}
    cash = cash_of(load_friend_cash(conn), name)
    return (rows, cash) if rows or cash else None
