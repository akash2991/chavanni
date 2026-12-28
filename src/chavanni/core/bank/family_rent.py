"""Rent one family member pays another: a family transfer in Bank, but rent for both people's tax.

It is a record of the payments, not advice. A payment counts on the day it left the payer's account,
also when it is for other months.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import BankBook, Txn, family_ends
from chavanni.core.bank.people import load_family
from chavanni.core.bank.periods import month_start, months_covered
from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.bank.store import RentRule, load_accounts, set_rent_rule
from chavanni.core.clock import add_months, indian_fy
from chavanni.core.ledger.models import ZERO


class RentRuleError(ValueError):
    """Why a rule can't be saved, in words for the person."""


@dataclass(frozen=True, slots=True)
class RentPayment:
    payer: str
    receiver: str
    day: date
    amount: Decimal
    # The receiver's own row, when their statement is here.
    received: Txn | None


@dataclass(frozen=True, slots=True)
class RentYear:
    """What one person paid another in a financial year. Months are their first days."""

    fy: str
    payer: str
    receiver: str
    # None when no payment was seen and a month has no statement.
    amount: Decimal | None
    count: int
    paid: tuple[date, ...]
    # Statements cover these months, and no payment is in them.
    unpaid: tuple[date, ...]
    # No payment seen, but the statements that would show one aren't here.
    unknown: tuple[date, ...]


@dataclass(frozen=True, slots=True)
class PersonRent:
    fy: str
    owner: str
    # None when a part isn't known.
    paid: Decimal | None
    received: Decimal | None


def checked_rule(
    payer: str, receiver: str, start: date, end: date | None = None, amount: Decimal | None = None
) -> RentRule:
    if payer == receiver:
        raise RentRuleError("Rent is paid by one person to another.")
    if end is not None and end < start:
        raise RentRuleError("The last day is before the first.")
    if amount is not None and (not amount.is_finite() or amount <= 0 or amount != round(amount, 2)):
        raise RentRuleError("The amount must be more than ₹0, in rupees and paise.")
    return RentRule(payer, receiver, start, end, amount)


def add_rent_rule(  # noqa: V103 -- for a script; the web app saves a rule with Undo
    conn: sqlite3.Connection, *, payer: str, receiver: str, start: date, end: date | None = None,
    amount: Decimal | None = None,
) -> RentRule:
    """Save that transfers from `payer` to `receiver`, each a name or an id, are rent for tax.

    It replaces a rule for the same two people and first day. Raises RentRuleError.
    """
    ensure_bank_schema(conn)
    labels = load_family(conn, load_accounts(conn)).labels

    def find(who: str) -> str:
        wanted = who.strip().casefold()
        found = [i for i, label in labels.items() if wanted in (i.casefold(), label.strip().casefold())]
        if len(found) != 1:
            raise RentRuleError(
                "More than one family member has that name." if found else "No family member has that name."
            )
        return found[0]

    rule = checked_rule(find(payer), find(receiver), start, end, amount)
    set_rent_rule(conn, rule.key, rule)
    return rule


def payments_that_fit(book: BankBook, rule: RentRule) -> int:
    """How many transfers a rule is about, each counted once, whatever was said about one alone."""
    return sum(
        rule.fits(*ends, t.posted, (t.amount, t.moved))
        for t in book.txns if (ends := family_ends(t)) and (t.debit or t.pair_id is None)
    )


def rent_payments(book: BankBook) -> list[RentPayment]:
    """Oldest first, a transfer with both sides seen once. Needs the categories."""
    by_id, found = book.by_id(), []
    for t in book.txns:
        ends = family_ends(t)
        if not t.family_rent or ends is None or (t.pair_id is not None and t.credit):
            continue
        other = by_id[t.pair_id] if t.pair_id is not None else None
        # A side with a category of its own is no family transfer any more.
        if cat.FAMILY in (t.category, other and other.category):
            found.append(RentPayment(*ends, t.posted, t.moved, t if t.credit else other))
    return found


def rent_received(book: BankBook, owner_id: str, fy: str) -> Decimal:
    """Rent from the family that isn't in this person's bank figures already."""
    return sum(
        (
            p.amount for p in rent_payments(book)
            if p.receiver == owner_id and indian_fy(p.day) == fy
            and (p.received is None or p.received.category == cat.FAMILY)
        ),
        ZERO,
    )


def rent_years(book: BankBook, today: date, owner_id: str | None = None) -> list[RentYear]:
    """Each pair's financial years, newest first. The month that isn't over yet is never missing."""
    pairs: dict[tuple[str, str], list[RentPayment]] = defaultdict(list)
    for p in rent_payments(book):
        pairs[(p.payer, p.receiver)].append(p)
    for r in book.rent_rules:
        pairs.setdefault((r.payer, r.receiver), [])
    seen = {o: _months_seen(book, o) for o in {o for pair in pairs for o in pair}}
    found = []
    for (payer, receiver), payments in pairs.items():
        if owner_id and owner_id not in (payer, receiver):
            continue
        paid = {month_start(p.day) for p in payments}
        expected = _expected(book, payer, receiver, paid, today) | paid
        for fy in {indian_fy(m) for m in expected}:
            rows = [p for p in payments if indian_fy(p.day) == fy]
            without = sorted(m for m in expected - paid if indian_fy(m) == fy)
            unknown = tuple(m for m in without if m not in seen[payer] | seen[receiver])
            found.append(
                RentYear(
                    fy, payer, receiver,
                    None if not rows and unknown else sum((p.amount for p in rows), ZERO), len(rows),
                    tuple(sorted(m for m in paid if indian_fy(m) == fy)),
                    tuple(m for m in without if m not in unknown), unknown,
                )
            )
    found.sort(key=lambda y: (y.payer, y.receiver))
    return sorted(found, key=lambda y: y.fy, reverse=True)


def rent_by_person(years: list[RentYear]) -> list[PersonRent]:
    """What each person paid and received in a year, in the order of `years`."""
    people = dict.fromkeys((y.fy, who) for y in years for who in (y.payer, y.receiver))

    def total(amounts: list[Decimal | None]) -> Decimal | None:
        known = [a for a in amounts if a is not None]
        return sum(known, ZERO) if len(known) == len(amounts) else None

    return [
        PersonRent(
            fy, who, total([y.amount for y in years if (y.fy, y.payer) == (fy, who)]),
            total([y.amount for y in years if (y.fy, y.receiver) == (fy, who)]),
        )
        for fy, who in people
    ]


def _months_seen(book: BankBook, owner_id: str) -> set[date]:
    """Months that the statements of every account of this person cover."""
    accounts = [a for a in book.accounts if a.owner_id == owner_id]
    return {m.month for m in months_covered(accounts, book.coverage) if m.known and not m.missing}


def _expected(book: BankBook, payer: str, receiver: str, paid: set[date], today: date) -> set[date]:
    """Months rent is due by the rules; without a rule, those from the first payment to the last."""
    this_month = month_start(today)
    spans = [
        (month_start(r.start), min(month_start(r.end or today), add_months(this_month, -1)))
        for r in book.rent_rules if (r.payer, r.receiver) == (payer, receiver)
    ] or ([(min(paid), max(paid))] if paid else [])
    months = set()
    for month, last in spans:
        while month <= last:
            months.add(month)
            month = add_months(month, 1)
    return months
