"""Bank money in net worth: each account's own printed balance on every day.

A balance is never worked out. It is the last one the bank printed up to that day, from the first day
of the account's first statement. Between two statements, and after the newest, that balance stays
until the bank prints another. It counts even when it is old, and `untold_transfers` says where money
has moved since. It has no cost or gain, so invested, gain, XIRR and TWR never include it.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Protocol

from chavanni.core.bank.categories import TEST_PAYMENT_MAX
from chavanni.core.bank.schema import bank_schema_version
from chavanni.core.bank.store import BankAccount, load_accounts, load_coverage
from chavanni.core.ledger.models import ZERO, Ledger

if TYPE_CHECKING:
    from chavanni.core.bank.book import BankBook, Txn

# What `load_bank_money` reads that can change.
BANK_MONEY_TABLES = ("bank_accounts", "bank_statements")
BANK_LABEL = "Bank"


@dataclass(frozen=True, slots=True)
class BankMoney:
    account: BankAccount
    # Oldest first: the days the printed balance changed, and what it was at the end of each.
    days: tuple[date, ...]
    balances: tuple[Decimal, ...]
    # The last day the newest statement covers. None without a statement: the balance isn't known.
    as_of: date | None
    # Days between two statements that none covers.
    gaps: tuple[tuple[date, date], ...] = ()
    # Before the first payment of the first statement. An account opened with it has 0.
    opening: Decimal | None = None

    @property
    def balance(self) -> Decimal | None:
        """Less than 0 when overdrawn."""
        return self.balances[-1] if self.balances else None

    def on(self, day: date) -> Decimal | None:
        at = bisect_right(self.days, day)
        return self.balances[at - 1] if at else None

    def is_old(self, today: date, limit_days: int) -> bool:
        return self.as_of is not None and (today - self.as_of).days > limit_days


def load_bank_money(conn: sqlite3.Connection, as_of: date) -> tuple[BankMoney, ...]:
    if bank_schema_version(conn) == 0:
        return ()
    until = as_of.isoformat()
    points: dict[int, dict[date, Decimal]] = defaultdict(dict)
    spans: dict[int, list[tuple[date, date]]] = defaultdict(list)
    for c in load_coverage(conn):
        if c.start <= as_of:
            spans[c.account_id].append((c.start, min(c.end, as_of)))
    openings: dict[int, Decimal] = {}
    starts = {(account_id, start) for account_id, runs in spans.items() for start, _end in runs}
    for account_id, start, opening in conn.execute(
        "SELECT account_id, period_from, opening FROM bank_statements ORDER BY id"
    ):
        key = (int(account_id), date.fromisoformat(start))
        if key in starts:
            points[key[0]].setdefault(key[1], Decimal(opening))
            if key[1] == spans[key[0]][0][0]:
                openings.setdefault(key[0], Decimal(opening))
    for account_id, day, balance in conn.execute(
        "SELECT account_id, txn_date, balance FROM bank_transactions WHERE txn_date <= ? "
        "ORDER BY txn_date, day_position, id",
        (until,),
    ):
        points[int(account_id)][date.fromisoformat(day)] = Decimal(balance)
    for account_id, day, closing in conn.execute(
        "SELECT account_id, period_to, closing FROM bank_statements WHERE period_to <= ? ORDER BY id",
        (until,),
    ):
        points[int(account_id)][date.fromisoformat(day)] = Decimal(closing)
    out = []
    for account in load_accounts(conn):
        runs, known = spans[account.id], sorted(points[account.id].items())
        out.append(
            BankMoney(
                account,
                tuple(day for day, _ in known),
                tuple(balance for _, balance in known),
                runs[-1][1] if runs else None,
                tuple(
                    (before[1] + timedelta(days=1), after[0] - timedelta(days=1))
                    for before, after in zip(runs, runs[1:], strict=False)
                ),
                openings.get(account.id),
            )
        )
    return tuple(out)


def bank_in_scope(
    ledger: Ledger, *, pan: str | None = None, bucket: str | None = None
) -> list[BankMoney]:
    """A HUF's or another holder's account is only in the family's, never in a person's.

    Of the asset filters, only `cash` has bank money.
    """
    if bucket not in (None, "", "all", "cash"):
        return []
    if pan is None:
        return list(ledger.bank_money)
    info = ledger.pans.get(pan)
    return [b for b in ledger.bank_money if info is not None and b.account.owner_id == info.pan_id]


class _HasBalance(Protocol):
    @property
    def balance(self) -> Decimal | None: ...


def _added(values: Iterable[Decimal | None]) -> Decimal | None:
    known = [v for v in values if v is not None]
    return sum(known, ZERO) if known else None


def bank_total(accounts: Iterable[_HasBalance]) -> Decimal | None:
    """The sum of the balances that are known. None when none is."""
    return _added(b.balance for b in accounts)


def bank_total_on(accounts: Iterable[BankMoney], day: date) -> Decimal | None:
    return _added(b.on(day) for b in accounts)


def for_owners(
    accounts: Iterable[BankMoney], pan_ids: Collection[str], *, everyone: bool
) -> tuple[BankMoney, ...]:
    """Those of these people. A HUF without a PAN here belongs to no one of them, so only to everyone."""
    return tuple(
        b for b in accounts if b.account.owner_id in pan_ids or (everyone and not _has_pan(b.account))
    )


def without_pan(accounts: Iterable[BankMoney]) -> list[tuple[str, Decimal | None]]:
    """Each HUF, or other holder, that no PAN stands for, with what its accounts hold."""
    found: dict[str, list[BankMoney]] = defaultdict(list)
    for b in accounts:
        if not _has_pan(b.account):
            found[b.account.owner_id].append(b)
    return [(held[0].account.owner_label, bank_total(held)) for held in found.values()]


def _has_pan(account: BankAccount) -> bool:
    return ":" not in account.owner_id


def joined_on(accounts: Iterable[BankMoney], start: date, end: date) -> list[tuple[date, list[str]]]:
    """Accounts whose first statement begins between two days: net worth jumps there without a gain."""
    found: dict[date, list[str]] = defaultdict(list)
    for b in accounts:
        if b.days and start < b.days[0] <= end:
            found[b.days[0]].append(b.account.label)
    return sorted(found.items())


@dataclass(frozen=True, slots=True)
class UntoldTransfer:
    """A family transfer that only the other account's statement has, dated after an old balance.

    `amount` more than 0 left the old account, and less than 0 reached it. It doesn't say how wrong
    the old balance is: see `UnsureBalance`.
    """

    owner_id: str
    owner_label: str
    # Of the owner whose balance is old. More than one: which of them it was isn't printed.
    old: tuple[BankMoney, ...]
    other_owner: str
    other_account: str
    day: date
    amount: Decimal


def untold_transfers(book: BankBook, accounts: Sequence[BankMoney]) -> list[UntoldTransfer]:
    by_owner: dict[str, list[BankMoney]] = defaultdict(list)
    for b in accounts:
        if b.as_of is not None:
            by_owner[b.account.owner_id].append(b)

    def told(t: Txn) -> list[BankMoney]:
        # The other side can only be in an account whose statements end before that day.
        return [
            b
            for b in by_owner.get(t.other_owner or "", ())
            if b.account.id != t.account.id and b.as_of is not None and b.as_of < t.posted
        ]

    counted = {b.account.id: b for b in accounts}
    return [
        UntoldTransfer(
            old[0].account.owner_id,
            old[0].account.owner_label,
            tuple(old),
            t.account.owner_label,
            t.account.label,
            t.posted,
            t.credit - t.debit,
        )
        for t in book.txns
        if t.pair_id is None
        and t.other_owner is not None
        and t.account.id in counted
        and t.amount > TEST_PAYMENT_MAX
        and (old := told(t))
    ]


@dataclass(frozen=True, slots=True)
class UnsureBalance:
    """One person's old balance that family transfers have changed since.

    What it is now isn't known: other money came in and went out that no statement here shows. So the
    transfers never add up to an error in net worth.
    """

    owner_label: str
    accounts: tuple[BankMoney, ...]
    transfers: tuple[UntoldTransfer, ...]

    @property
    def as_of(self) -> date:
        return min(b.as_of for b in self.accounts if b.as_of is not None)

    @property
    def balance(self) -> Decimal | None:
        return bank_total(self.accounts)

    @property
    def left(self) -> Decimal:
        return sum((t.amount for t in self.transfers if t.amount > 0), ZERO)

    @property
    def reached(self) -> Decimal:
        return -sum((t.amount for t in self.transfers if t.amount < 0), ZERO)

    @property
    def too_high_by_at_most(self) -> Decimal | None:
        """An account that isn't overdrawn holds 0 or more, so net worth can't count more than this too much."""
        held = [b.balance for b in self.accounts if b.balance is not None and b.balance > 0]
        return sum(held, ZERO) if held else None


def unsure_balances(transfers: Iterable[UntoldTransfer]) -> list[UnsureBalance]:
    by_owner: dict[str, list[UntoldTransfer]] = defaultdict(list)
    for t in transfers:
        by_owner[t.owner_id].append(t)
    return [
        UnsureBalance(
            found[0].owner_label,
            tuple({b.account.id: b for t in found for b in t.old}.values()),
            tuple(found),
        )
        for found in by_owner.values()
    ]
