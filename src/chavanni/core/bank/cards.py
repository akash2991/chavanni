"""Credit cards, as far as the bank shows them: the bills paid, never what was bought or is still owed.

A bill payment is a bank payment of the category `card_payment`. Its text may name the card's bank,
its last four digits, both or neither. A card is told apart only by what is printed: payments that
name both belong to one card, whoever pays. The others stay together for each person who paid.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.analytics.date_range import DateRange
from chavanni.core.bank.book import BankBook, Txn, counted
from chavanni.core.bank.periods import Gap, gaps, month_end, month_start
from chavanni.core.bank.store import BankAccount
from chavanni.core.clock import add_months
from chavanni.core.ledger.models import ZERO

CARD_PAYMENT = "card_payment"

# A card number with its middle hidden, or the last four digits after words that say so.
_LAST4_RES = (
    re.compile(r"(?<!\d)\d{4,6}[X*]{4,}(\d{4})(?!\d)", re.IGNORECASE),
    re.compile(r"\bCC BILLPAY[ -]*(\d{4})(?!\d)", re.IGNORECASE),
    re.compile(r"\bCARD (?:NO\.? |NUMBER )?(?:ENDING (?:IN |WITH )?)?[X*]+(\d{4})(?!\d)", re.IGNORECASE),
    re.compile(r"\bCARD (?:NO\.? |NUMBER )?ENDING (?:IN |WITH )?(\d{4})(?!\d)", re.IGNORECASE),
)
_CARD_WORDS = r"(?: BANK)?(?: LTD)?[ _-]*(?:CREDIT[ _-]*)?(?:CARDS?|CC)\b"
# Whose card it is. A bank's name alone isn't enough: a payment also names the banks it went through.
_BANK_RES = tuple(
    (name, re.compile(words, re.IGNORECASE))
    for name, words in (
        ("HDFC Bank", rf"^IB BILLPAY DR-HDFC|\bHDFC{_CARD_WORDS}"),
        ("ICICI Bank", rf"^BIL/.*/CC BILLPAY|\bICICI{_CARD_WORDS}"),
        ("SBI Card", rf"\bSBI{_CARD_WORDS}|\bSBIN00CARDS\b"),
        ("Axis Bank", rf"\bAXIS{_CARD_WORDS}"),
        ("Kotak Mahindra Bank", rf"\bKOTAK(?: MAHINDRA)?{_CARD_WORDS}"),
        ("IndusInd Bank", rf"\bINDUSIND{_CARD_WORDS}"),
        ("IDFC First Bank", rf"\bIDFC(?: FIRST)?{_CARD_WORDS}"),
        ("Yes Bank", rf"\bYES{_CARD_WORDS}"),
        ("RBL Bank", rf"\bRBL{_CARD_WORDS}"),
        ("AU Bank", rf"\bAU{_CARD_WORDS}"),
        ("HSBC", rf"\bHSBC{_CARD_WORDS}"),
        ("Standard Chartered", rf"\bSTANDARD CHARTERED{_CARD_WORDS}"),
        ("Bank of Baroda", r"\bBOB ?CARDS?\b"),
        ("OneCard", r"\bONE ?CARD\b"),
        ("American Express", r"\bAMEX\b|\bAMERICAN EXPRESS\b"),
    )
)
_CRED_RE = re.compile(r"\bCRED[ .]?(?:CLUB|CCBP|CC)\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class CardName:
    """What a payment says about the card. Empty where it says nothing."""

    bank: str = ""
    last4: str = ""
    # The app that passed the payment on, for a card with neither bank nor digits.
    through: str = ""
    # Who paid, unless bank and digits already say which card it is.
    payer: str = ""


def read_card(narration: str) -> CardName:
    text = " ".join(narration.split())
    bank = next((name for name, words in _BANK_RES if words.search(text)), "")
    last4 = next((m[1] for r in _LAST4_RES if (m := r.search(text))), "")
    through = "CRED" if not bank and not last4 and _CRED_RE.search(text) else ""
    return CardName(bank, last4, through)


@dataclass(slots=True)
class Card:
    name: CardName
    # Newest first.
    payments: list[Txn] = field(default_factory=list)

    @property
    def payers(self) -> list[str]:
        """Who paid its bills, the latest first. The bank doesn't say whose name is on the card."""
        return list(dict.fromkeys(t.account.owner_id for t in self.payments))


def _cards(bills: Iterable[Txn]) -> list[Card]:
    read = [(t, read_card(t.narration)) for t in bills]
    banks: dict[str, set[str]] = {}
    for _t, name in read:
        if name.bank and name.last4:
            banks.setdefault(name.last4, set()).add(name.bank)
    found: dict[CardName, Card] = {}
    for t, name in read:
        # The digits alone are enough when only one card here ends in them.
        if name.last4 and not name.bank and len(known := banks.get(name.last4, set())) == 1:
            name = replace(name, bank=next(iter(known)))
        if not (name.bank and name.last4):
            name = replace(name, payer=t.account.owner_id)
        found.setdefault(name, Card(name)).payments.append(t)
    return sorted(found.values(), key=lambda c: (-c.payments[0].posted.toordinal(), -c.payments[0].id))


@dataclass(frozen=True, slots=True)
class CardMonth:
    month: date
    # None when no statement covers any day of it.
    total: Decimal | None
    # By the card's place in `CardBills.cards`, and by who paid.
    by_card: Mapping[int, Decimal]
    by_payer: Mapping[str, Decimal]


@dataclass(slots=True)
class CardBills:
    cards: list[Card] = field(default_factory=list)
    # Those of the chosen days, with the card's place in `cards`. Newest first.
    payments: list[tuple[Txn, int]] = field(default_factory=list)
    months: list[CardMonth] = field(default_factory=list)
    # None when no statement covers any of the chosen days.
    total: Decimal | None = None
    # The first day of the statements that show card bills.
    data_from: date | None = None
    # A month or more without a statement: long enough to miss a bill, which comes once a month.
    gaps: list[tuple[BankAccount, Gap]] = field(default_factory=list)


def card_bills(book: BankBook, owner: str | None, days: DateRange) -> CardBills:
    """Every card a bill was paid for, and what was paid in the chosen days."""
    bills = [
        t for t in counted(reversed(book.txns))
        if t.category == CARD_PAYMENT and t.debit and (not owner or t.account.owner_id == owner)
    ]
    paying = {t.account.id for t in bills}
    spans = [c for c in book.coverage if c.account_id in paying]
    if not bills or not spans:
        return CardBills()
    cards = _cards(bills)
    place = {t.id: n for n, card in enumerate(cards) for t in card.payments}
    payments = [(t, place[t.id]) for t in bills if days.has(t.posted)]
    begun = min(c.start for c in spans)
    first = max(begun, days.start or begun)
    months = []
    day = month_start(first)
    while day <= days.end:
        start, end = max(day, first), min(month_end(day), days.end)
        mine = [(t, n) for t, n in payments if month_start(t.posted) == day]
        known = any(c.start <= end and start <= c.end for c in spans)
        months.append(
            CardMonth(
                day, sum((t.debit for t, _n in mine), ZERO) if known else None,
                _sums((n, t.debit) for t, n in mine), _sums((t.account.owner_id, t.debit) for t, _n in mine),
            )
        )
        day = add_months(day, 1)
    return CardBills(
        cards=cards, payments=payments, months=months, data_from=begun,
        total=sum((t.debit for t, _n in payments), ZERO) if any(m.total is not None for m in months) else None,
        gaps=[
            (a, gap) for a in book.accounts if a.id in paying
            for gap in gaps([c for c in spans if c.account_id == a.id], days.end)
            if gap.end >= first and gap.end >= add_months(gap.start, 1) - timedelta(days=1)
        ],
    )


def _sums[K](parts: Iterable[tuple[K, Decimal]]) -> dict[K, Decimal]:
    found: dict[K, Decimal] = {}
    for key, amount in parts:
        found[key] = found.get(key, ZERO) + amount
    return found
