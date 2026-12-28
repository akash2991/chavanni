"""What each bank account holds, by the newest balance the bank printed: `money.py`, without its days."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.bank.money import load_bank_money
from chavanni.core.bank.store import BankAccount


@dataclass(frozen=True, slots=True)
class BankBalance:
    account: BankAccount
    # None without a statement, which isn't zero.
    balance: Decimal | None
    as_of: date | None
    old: bool


def bank_balances(
    conn: sqlite3.Connection, today: date, limit_days: int, owner_id: str | None = None
) -> list[BankBalance]:
    """Every account of one owner (a `pan_id`, or a HUF's own id), or of everybody."""
    return [
        BankBalance(b.account, b.balance, b.as_of, b.is_old(today, limit_days))
        for b in load_bank_money(conn, today)
        if owner_id is None or b.account.owner_id == owner_id
    ]
