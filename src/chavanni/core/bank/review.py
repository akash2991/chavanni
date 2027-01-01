"""Payments that need a person: grouped by payee, so one answer files them all.

Nothing is filed here. A suggestion is only made from something on record, and says what that is.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import BankBook, Txn, friend_balances, rule_payee
from chavanni.core.ledger.models import ZERO

# Words people type as a payment's note.
_NOTE_WORDS = (
    # First: what it was lent for may be named too.
    (cat.LENT, cat.OUT, r"LENT|LOAN TO"),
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
# Known from more than words, or no answer at all: a person's note never points at these.
_NOT_FROM_A_NOTE = (
    cat.INVESTMENTS, cat.INVESTMENT_SOLD, cat.FAMILY, cat.REVERSED, cat.MISC, cat.OTHER_IN, cat.NEEDS_REVIEW,
)
# A category called by its own name, or by a part of it: "Food" or "groceries".
_LABEL_WORDS = tuple(
    (c.key, c.direction, "|".join(re.escape(part) for part in re.split(r" & | or ", c.label)))
    for c in cat.CATEGORIES if c.key not in _NOT_FROM_A_NOTE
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
        if t.parts:
            # Its parts say nothing about the payee's other payments, and no rule changes them.
            continue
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
        said = [note_suggestion(book, t) for t in g.txns]
        if said[0] and len({s and s.category for s in said}) == 1:
            g.suggestion = said[0]
            continue
        g.suggestion = _suggest(g, chosen[(g.payee, g.direction)] if g.payee else Counter(), lenders)
    return sorted(groups.values(), key=lambda g: (-g.amount, g.payee, g.txns[0].id))


def note_suggestion(book: BankBook, t: Txn) -> Suggestion | None:
    """What the person's note says a payment is, when its category says something else.

    Only an offer: nothing is filed until they take it, and a category they chose is never questioned.
    """
    note = book.notes.get(t.id)
    settled = t.category in (cat.INVESTMENTS, cat.INVESTMENT_SOLD, cat.FAMILY, cat.REVERSED)
    if note is None or t.source == "user" or settled:
        return None
    found = _read_note(note.text, t.direction)
    return found if found and found.category != t.category else None


def _read_note(text: str, direction: str) -> Suggestion | None:
    """The rules that read the bank's text, then the words people use for a payment."""
    if found := _by_words(_NOTE_WORDS[:1], [text], direction):
        return Suggestion(found[0], f"Your note says “{found[1]}”.")
    rule = cat.refund_rule(text, "") if direction == cat.IN else None
    if rule := rule or cat.merchant_rule(text, "", text, direction):
        return Suggestion(rule[0], f"From your note: {rule[1][0].lower()}{rule[1][1:]}.")
    if found := _by_words((*_NOTE_WORDS, *_LABEL_WORDS), [text], direction):
        return Suggestion(found[0], f"Your note says “{found[1]}”.")
    return None


def _by_words(
    rules: Iterable[tuple[str, str, str]], texts: Collection[str], direction: str
) -> tuple[str, str] | None:
    """The first category with a word in one of the texts, and that word."""
    for category, way, words in rules:
        found = {m[0].lower() for text in texts if (m := re.search(rf"\b(?:{words})\b", text, re.IGNORECASE))}
        if way in (direction, cat.BOTH) and found:
            return category, min(found)
    return None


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
    if found := _by_words(_NOTE_WORDS, [t.party.note for t in g.txns], g.direction):
        return Suggestion(found[0], f"The note on a payment says “{found[1]}”.")
    return None
