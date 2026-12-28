"""Payments that need a person: grouped by payee, so one answer files them all.

Nothing is filed here. A suggestion is only made from something on record, and says what that is.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import BankBook, Txn, friend_balances, rule_payee
from chavanni.core.ledger.models import ZERO

# Words people type as a payment's note.
_NOTE_WORDS = (
    ("medical", cat.OUT, r"MEDICINES?|DOCTOR|HOSPITAL"),
    ("food", cat.OUT, r"FOOD|DINNER|LUNCH|BREAKFAST|GROCER(?:Y|IES)|VEGETABLES?"),
    ("transport", cat.OUT, r"CAB|TAXI|PETROL|DIESEL|PARKING"),
    ("travel", cat.OUT, r"TRIP|HOTEL|FLIGHT"),
    ("education", cat.OUT, r"SCHOOL|TUITION|COURSE"),
    ("gifts", cat.OUT, r"GIFT|BIRTHDAY|SHAGUN"),
    (cat.LOAN_REPAYMENT, cat.OUT, r"EMI"),
    (cat.HOUSE_HELP, cat.OUT, r"MAID|COOK|HOUSE ?HELP"),
    (cat.LENT, cat.OUT, r"LOAN|LENT|BORROW(?:ED)?"),
    (cat.LOAN_RETURNED, cat.IN, r"LOAN|RETURN(?:ED)?|REPAY(?:MENT)?"),
)


@dataclass(frozen=True, slots=True)
class Suggestion:
    category: str
    why: str


@dataclass(slots=True)
class ReviewGroup:
    """Payments one way with one payee; alone when the bank names nobody. Newest first."""

    payee: str
    direction: str
    txns: list[Txn] = field(default_factory=list)
    # What a rule for the payee would also change, by its category now.
    also: Counter[str] = field(default_factory=Counter)
    suggestion: Suggestion | None = None

    @property
    def amount(self) -> Decimal:
        return sum((t.amount for t in self.txns), ZERO)


def review_groups(book: BankBook, owner_id: str | None = None) -> list[ReviewGroup]:
    """Largest total first."""
    groups: dict[tuple[str, str, int], ReviewGroup] = {}
    also: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    chosen: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for t in reversed(book.txns):
        payee = rule_payee(t)
        if t.source == "user":
            chosen[(payee, t.direction)][t.category] += 1
        elif t.category != cat.NEEDS_REVIEW:
            also[(payee, t.direction)][t.category] += 1
        elif not owner_id or t.account.owner_id == owner_id:
            key = (payee, t.direction, 0 if payee else t.id)
            groups.setdefault(key, ReviewGroup(payee, t.direction)).txns.append(t)
    lenders = {f.payee for f in friend_balances(book) if not f.confirmed}
    for g in groups.values():
        if g.payee:
            g.also = also[(g.payee, g.direction)]
        g.suggestion = _suggest(g, chosen[(g.payee, g.direction)] if g.payee else Counter(), lenders)
    return sorted(groups.values(), key=lambda g: (-g.amount, g.payee, g.txns[0].id))


def _suggest(g: ReviewGroup, chosen: Counter[str], lenders: set[str]) -> Suggestion | None:
    if len(chosen) == 1:
        (category, count), = chosen.items()
        payments = "payment" if count == 1 else "payments"
        return Suggestion(category, f"You chose this for {count} other {payments} with the same payee.")
    if g.payee in lenders:
        return Suggestion(
            cat.LENT if g.direction == cat.OUT else cat.LOAN_RETURNED,
            "Money went both ways with this payee, or a note says loan.",
        )
    for category, direction, words in _NOTE_WORDS:
        found = {
            m[0].lower() for t in g.txns if (m := re.search(rf"\b(?:{words})\b", t.party.note, re.IGNORECASE))
        }
        if direction == g.direction and found:
            return Suggestion(category, f"The note on a payment says “{min(found)}”.")
    return None
