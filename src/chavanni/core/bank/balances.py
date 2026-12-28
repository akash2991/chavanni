"""What each bank account holds, by the newest balance the bank printed. The one source of it."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.bank.schema import bank_schema_version, ensure_bank_schema
from chavanni.core.bank.store import BankAccount, load_accounts
from chavanni.core.ledger.models import ZERO


@dataclass(frozen=True, slots=True)
class BankBalance:
    account: BankAccount
    # The closing balance of its newest statement. None without a statement, which isn't zero.
    balance: Decimal | None
    as_of: date | None
    old: bool


def bank_balances(
    conn: sqlite3.Connection, today: date, limit_days: int, owner_id: str | None = None
) -> list[BankBalance]:
    """Every account of one owner (a `pan_id`, or a HUF's own id), or of everybody."""
    if bank_schema_version(conn) == 0:
        return []
    ensure_bank_schema(conn)
    newest = {
        int(row[0]): (date.fromisoformat(row[1]), Decimal(row[2]))
        for row in conn.execute(
            "SELECT account_id, period_to, closing FROM bank_statements ORDER BY period_to, id"
        )
    }
    out = []
    for account in load_accounts(conn):
        if owner_id is not None and account.owner_id != owner_id:
            continue
        as_of, balance = newest.get(account.id, (None, None))
        old = as_of is not None and (today - as_of).days > limit_days
        out.append(BankBalance(account, balance, as_of, old))
    return out


def bank_total(balances: Iterable[BankBalance]) -> Decimal | None:
    """The sum of the balances that are known. None when none is."""
    known = [b.balance for b in balances if b.balance is not None]
    return sum(known, ZERO) if known else None
