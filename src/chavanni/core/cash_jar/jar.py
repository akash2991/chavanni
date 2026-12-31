"""Cash in hand as one jar: everything that came in, less everything that went out.

Which cash paid for what isn't worked out: all of it goes into one pool. Once someone counts the cash
there is (`ledger/cash_in_hand.py`), what the entries can't explain is unknown: a source when more went
out than came in, else a use. That is worked out each time and never saved, so it shrinks as entries
are added. An entry without a day counts in the total, but on no day.

It is only about cash in hand. A bank account is never in it: only cash withdrawn from one, or paid
into one, is. Nothing here changes net worth.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import BankBook, Txn
from chavanni.core.bank.periods import Period
from chavanni.core.cash_jar.records import APP, BANK, GoneError, Sources, kind_of
from chavanni.core.cash_jar.store import ASIDE, IN, Entry, load_entries
from chavanni.core.ledger.cash_in_hand import cash_in_hand_on
from chavanni.core.ledger.models import ZERO, Ledger

SAID = "said"
# Up to this much taken out of a bank at once is assumed to be for daily spending, unless an entry has it.
DAILY_LIMIT = Decimal("10000")


@dataclass(slots=True, eq=False)
class Line:
    """One entry with what its record says now."""

    entry: Entry
    what: str
    # BANK, APP or SAID.
    known: str
    amount: Decimal | None = None
    day: date | None = None
    owner_id: str | None = None
    owner_label: str = ""
    instrument_id: int | None = None
    txn_id: int | None = None
    # Why it can't be counted, or what no longer fits.
    problems: list[str] = field(default_factory=list)
    # In the jar after it. None without a day.
    balance: Decimal | None = None

    @property
    def is_in(self) -> bool:
        return self.entry.direction == IN


@dataclass(frozen=True, slots=True)
class Count:
    """The cash in hand people said there is, together."""

    amount: Decimal
    # The latest day one of them counted on. What happened up to and on it is in the count.
    day: date


@dataclass(frozen=True, slots=True)
class Jar:
    # Oldest first, and those without a day last.
    lines: tuple[Line, ...]
    count: Count | None = None
    # Bank payments the person doesn't track as cash, newest first. They are in no figure.
    aside: tuple[Line, ...] = ()

    def _until_count(self) -> list[Line]:
        """Without a day, an entry is taken to be before the count, as it is known about."""
        return [x for x in self.lines if self.count is None or x.day is None or x.day <= self.count.day]

    @property
    def missing(self) -> Decimal:
        """What the entries leave unexplained: above zero a source, below zero a use.

        Without a count it is only how much more went out than came in.
        """
        until = self._until_count()
        return (self.count.amount if self.count else ZERO) + total(until, is_in=False) - total(until, is_in=True)

    @property
    def balance(self) -> Decimal:
        """Cash that should be in hand now. Below zero is what still has no source."""
        return total(self.lines, is_in=True) - total(self.lines, is_in=False) + (self.missing if self.count else ZERO)

    @property
    def unconfirmed(self) -> Decimal:
        """Of what went out, how much may not have been cash or not that much."""
        return total((x for x in self._until_count() if {"cash", "amount"} & set(x.entry.unsure)), is_in=False)

    @property
    def unknown(self) -> int:
        """Entries without an amount, which no sum has in it."""
        return sum(line.amount is None for line in self.lines)

    @property
    def closed(self) -> bool:
        """Whether every rupee that went out has a source, and with a count, that came in has a use."""
        if not any(not line.is_in for line in self.lines) or self.unknown or self.balance < 0:
            return False
        return self.missing == 0 if self.count else self.missing <= 0

    @property
    def below_zero(self) -> Line | None:
        """The first entry after which more had gone out than the records show coming in by then."""
        return next((line for line in self.lines if line.balance is not None and line.balance < 0), None)


def total(lines: Iterable[Line], *, is_in: bool) -> Decimal:
    return sum((line.amount or ZERO for line in lines if line.is_in == is_in), ZERO)


@dataclass(frozen=True, slots=True)
class Flow:
    """What came from, or went to, one thing. Several small ones may be one flow."""

    name: str
    lines: tuple[Line, ...]
    amount: Decimal
    # How many things it stands for.
    things: int = 1


def flows(lines: Iterable[Line], *, is_in: bool, most: int = 8) -> list[Flow]:
    """By group, largest first, with what is past `most` as one. Entries without an amount have none to show."""
    groups: dict[str, list[Line]] = defaultdict(list)
    for line in lines:
        if line.is_in == is_in and line.amount is not None:
            groups[line.entry.group or line.what].append(line)
    found = sorted(
        (Flow(name, tuple(own), total(own, is_in=is_in)) for name, own in groups.items()),
        key=lambda f: f.amount, reverse=True,
    )
    if len(found) <= most:
        return found
    rest = found[most - 1:]
    small = tuple(line for f in rest for line in f.lines)
    return [*found[:most - 1], Flow("Others", small, total(small, is_in=is_in), len(rest))]


def mark(amount: Decimal, day: date | None) -> str:
    """Tells whether a record still has the amount and day it had, without keeping them."""
    return hashlib.sha256(f"{amount:.2f}|{day}".encode()).hexdigest()[:16]


def _read_line(of: Sources, entry: Entry) -> Line:
    """An entry with what its record says, before a record in parts is split."""
    if entry.record is None:
        return Line(
            entry, entry.what, SAID, amount=entry.amount, day=entry.day, owner_id=entry.person,
            owner_label=of.label(entry.person),
        )
    try:
        found = kind_of(entry.record).read(of, entry.direction, entry.record)
    except GoneError as exc:
        return Line(
            entry, entry.what or "Entry without its record", APP, owner_id=entry.person,
            owner_label=of.label(entry.person), problems=[str(exc)],
        )
    owner = entry.person or found.owner_id
    line = Line(
        entry, entry.what or found.name, SAID if entry.only_said and found.proof != BANK else found.proof,
        amount=found.amount - sum((amount for _what, amount in entry.less), ZERO), day=found.day, owner_id=owner,
        owner_label=of.label(owner) or found.owner_label, instrument_id=found.instrument_id, txn_id=found.txn_id,
    )
    if found.warning:
        line.problems.append(found.warning)
    if entry.seen and entry.seen != mark(found.amount, found.day):
        line.problems.append("The record was changed after it was linked. This is what it says now.")
    if line.amount is not None and line.amount <= 0:
        line.amount = None
        line.problems.append("What was taken off it comes to all of the record's amount, or more.")
    return line


def _split(lines: Sequence[Line]) -> None:
    """Give each entry that is a part of a record its share of it."""
    parts: dict[str, list[Line]] = defaultdict(list)
    for line in lines:
        if line.entry.part is not None and line.amount is not None:
            parts[str(line.entry.record)].append(line)
    for shares in parts.values():
        whole = shares[0].amount or ZERO
        fixed = sum((line.entry.part for line in shares if isinstance(line.entry.part, Decimal)), ZERO)
        for line in shares:
            share = line.entry.part if isinstance(line.entry.part, Decimal) else whole - fixed
            line.amount = share if fixed <= whole and share > 0 else None
            if line.amount is None:
                line.problems.append("The parts its record is split into come to more than the record says.")


def _newest_first(line: Line) -> int:
    return -line.day.toordinal() if line.day else 0


def fill_jar(of: Sources, entries: Iterable[Entry]) -> Jar:
    found = [_read_line(of, e) for e in entries]
    lines = [line for line in found if line.entry.direction != ASIDE]
    aside = sorted((line for line in found if line.entry.direction == ASIDE), key=_newest_first)
    _split(lines)
    # Of one day, cash comes before it goes; then the order they were given in.
    lines.sort(key=lambda line: (line.day or date.max, not line.is_in))
    count = _count(of.ledger)
    there, counted = ZERO, False
    for line in lines:
        if line.day is None:
            continue
        if count and line.day > count.day and not counted:
            there, counted = count.amount, True
        there += (line.amount or ZERO) * (1 if line.is_in else -1)
        line.balance = there
    return Jar(tuple(lines), count, tuple(aside))


def _count(ledger: Ledger) -> Count | None:
    """None when nobody counted, or when someone's own amounts don't add up."""
    amount = cash_in_hand_on(ledger.cash_in_hand, ledger.as_of)
    if amount is None or any(c.balance is None for c in ledger.cash_in_hand):
        return None
    return Count(amount, max(c.as_of for c in ledger.cash_in_hand))


def load_jar(conn: sqlite3.Connection, ledger: Ledger, book: BankBook | None) -> Jar:
    return fill_jar(Sources(conn, ledger, book), load_entries(conn))


def lines_of(lines: Iterable[Line], owner_id: str | None, days: Period) -> tuple[list[Line], int]:
    """Those of one person and some days, and how many of theirs are left out for want of a day."""
    own = [line for line in lines if owner_id is None or line.owner_id == owner_id]
    if days.start is None:
        return own, 0
    return [line for line in own if line.day and days.has(line.day)], sum(line.day is None for line in own)


def daily_spending(book: BankBook, jar: Jar) -> list[Txn]:
    """Small withdrawals no entry has. They are taken to come and go, so they change nothing in the jar."""
    return [t for t in _other_rows(book, jar) if _is_daily(t)]


def cash_rows(book: BankBook, jar: Jar) -> list[Txn]:
    """Larger cash withdrawn from a bank, or any paid into one, that no entry has. Newest first."""
    return [t for t in reversed(_other_rows(book, jar)) if not _is_daily(t)]


def _is_daily(t: Txn) -> bool:
    return bool(t.debit) and t.moved <= DAILY_LIMIT


def _other_rows(book: BankBook, jar: Jar) -> list[Txn]:
    here = {line.txn_id for line in (*jar.lines, *jar.aside)}
    return [
        t for t in book.txns
        if t.id not in here and (t.category == cat.CASH if t.debit else cat.is_cash_deposit(t.narration))
    ]
