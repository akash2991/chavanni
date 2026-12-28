"""Insurance in one place: premiums by policy, and money that insurers paid back.

What a policy costs a year is worked out by `recurring.py`, for this page and Recurring alike. What a
payment insures is a second fact beside its bank category: a person's answer, or what the payee's name
proves. An insurer that sells several kinds of cover proves nothing, so its payments wait for an answer.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank import insurance_claims as claims
from chavanni.core.bank import insurance_store as ins
from chavanni.core.bank import recurring_payees as who
from chavanni.core.bank.book import BankBook, Txn
from chavanni.core.bank.narration import Party
from chavanni.core.bank.recurring import (
    IRREGULAR,
    UNSEEN,
    Cost,
    Found,
    Item,
    cost_of,
    find_recurring,
)
from chavanni.core.bank.store import PERSON, BankAccount, RecurringAnswer, load_recurring
from chavanni.core.clock import add_months
from chavanni.core.ledger.models import ZERO

BY_HAND = "Entered by hand"
# A premium typed in and the bank payment that turns up for it: how far apart, and how different.
_SAME_DAYS = 10
_SAME_SHARE = Decimal("0.02")

# Where a policy stands. Only a current one is in the yearly total.
CURRENT = "current"
MAYBE = "maybe"
NOT_SEEN = "not_seen"
PAID_ONCE = "once"
ENDED = "ended"

# What Recurring calls a type that a person chose.
_KIND = {ins.HEALTH: "Medical", ins.CAR: "Car", ins.TERM: "Term", ins.LIC: "LIC"}


@dataclass(slots=True)
class Said:
    """Every saved answer about insurance."""

    payments: dict[int, ins.InsuranceAnswer]
    insurers: dict[str, str]
    premiums: list[ins.HandPremium]
    # Premiums told apart, each with the policy it is of.
    parts: dict[int, str] = field(default_factory=dict)
    claims: list[claims.Claim] = field(default_factory=list)

    def claim_of(self, t: Txn) -> claims.Claim | None:
        return next((c for c in self.claims if t.id in c.payments), None)


def load_said(conn: sqlite3.Connection) -> Said:
    return Said(
        ins.load_insurance(conn), ins.load_insurers(conn), ins.load_premiums(conn), ins.load_policy_parts(conn),
        claims.load_claims(conn),
    )


# --- What was paid ---------------------------------------------------------------------------


def _hand_payment(premium: ins.HandPremium, account: BankAccount) -> Txn:
    """The premium in the form `recurring.py` reads. Its id is below zero, so it is no bank row's."""
    return Txn(
        id=-premium.id, account=account, posted=premium.paid_on, value_date=None, narration=premium.insurer,
        reference="", debit=premium.amount, credit=ZERO, balance=ZERO, party=Party("other", premium.insurer),
        refs=frozenset(), provider=None, category=who.INSURANCE, source="user",
    )


def _match_by_hand(book: BankBook, premiums: Sequence[ins.HandPremium]) -> tuple[list[Txn], dict[int, int]]:
    """Those the bank doesn't show, and for the rest the bank payment that is the same one."""
    accounts: dict[str, BankAccount] = {}
    labels = {a.owner_id: a.owner_label for a in book.accounts} | book.family.labels
    in_bank = [t for t in book.txns if t.debit and t.category == who.INSURANCE]
    left: list[Txn] = []
    seen: dict[int, int] = {}
    for p in premiums:
        account = accounts.setdefault(p.owner_id, BankAccount(
            -1 - len(accounts), BY_HAND, "", "", PERSON, p.owner_id, labels.get(p.owner_id, "")
        ))
        payment = _hand_payment(p, account)
        same = [
            t for t in in_bank
            if t.account.owner_id == p.owner_id and t.id not in seen.values()
            and abs(t.posted - p.paid_on) <= timedelta(_SAME_DAYS)
            and abs(t.debit - p.amount) <= _SAME_SHARE * p.amount
            and (who.insurer_of(t) == who.insurer_of(payment) or not who.is_public(who.insurer_of(t)))
        ]
        if same:
            seen[p.id] = min(same, key=lambda t: (abs(t.debit - p.amount), abs(t.posted - p.paid_on), t.id)).id
        else:
            left.append(payment)
    return left, seen


def find_payments(conn: sqlite3.Connection, book: BankBook, today: date) -> Found:
    """Everything that repeats, with the premiums entered by hand. For Recurring and Insurance alike."""
    said = load_said(conn)
    by_hand, _ = _match_by_hand(book, [p for p in said.premiums if p.every != ins.ONCE])
    left = {-t.id for t in by_hand}
    answers = load_recurring(conn) | {
        -p.id: RecurringAnswer(who.INSURANCE, p.every, chosen_at=p.created_at) for p in said.premiums if p.id in left
    }
    found = find_recurring(book, answers, today, by_hand, said.parts)
    for item in _insurance_items(found):
        kind, chosen = _type_of_item(item, said)
        if kind and chosen:
            item.kind = _KIND.get(kind, item.kind)
    return found


def _insurance_items(found: Found) -> list[Item]:
    every = (found.items, found.maybe, found.by_card, found.stopped, found.older, found.dismissed)
    return [i for items in every for i in items if i.group == who.INSURANCE]


# --- What it insures -------------------------------------------------------------------------


def _type_of(txns: Sequence[Txn], payee: str, words: str, said: Said) -> tuple[str, bool]:
    """The type, and whether a person said so; "" when nothing says it."""
    chosen = [a for t in txns if (a := said.payments.get(t.id)) and a.type]
    by_hand = [p for t in txns if t.id < 0 for p in said.premiums if p.id == -t.id]
    if chosen:
        return max(chosen, key=lambda a: a.chosen_at).type, True
    if by_hand:
        return by_hand[-1].type, True
    if claim := next((c for t in txns if (c := said.claim_of(t))), None):
        return claim.type, True
    if rule := said.insurers.get(payee):
        return rule, True
    return who.insurance_type(payee, words), False


def _type_of_item(item: Item, said: Said) -> tuple[str, bool]:
    return _type_of(item.payments, item.payee, " ".join(t.narration for t in item.payments), said)


def _kind_received(t: Txn, said: Said) -> tuple[str, bool]:
    """What money from an insurer is, and whether that is sure: said by a person, or by the payment."""
    if said.claim_of(t):
        return ins.CLAIM, True
    answer = said.payments.get(t.id)
    if answer and answer.kind:
        return answer.kind, True
    words = t.narration.upper()
    if "MATURITY" in words or "SURVIVAL" in words:
        return ins.MATURITY, True
    if "CLAIM" in words:
        return ins.CLAIM, True
    return (ins.MATURITY if who.is_life_insurer(t) else ins.CLAIM), False


# --- The page --------------------------------------------------------------------------------


@dataclass(slots=True)
class Policy:
    """Premiums that belong together: one policy where amounts and dates tell, else one payee's rest."""

    type: str
    # Whether a person said the type.
    chosen: bool
    payee: str
    name: str
    owner_id: str
    state: str
    payments: list[Txn]
    # What Recurring worked out; None for payments that show no rhythm.
    item: Item | None = None

    @property
    def id(self) -> int:
        return self.item.id if self.item else self.payments[0].id

    def due_unseen(self, today: date) -> date | None:
        """The first day one was due after the last payment, when that has passed and no one said it was paid."""
        item = self.item
        if not item or self.state == ENDED or item.every is IRREGULAR or item.summed or item.standing == UNSEEN:
            return None
        due = item.next or add_months(self.payments[0].posted, item.every.months)
        return due if due < today else None


@dataclass(slots=True)
class Row:
    """One payment, to an insurer or from one."""

    txn: Txn
    what: str
    # False when it is only what such an insurer usually pays for.
    sure: bool
    type: str
    chosen: bool
    payee: str
    name: str


@dataclass(slots=True)
class Sums:
    """Payments of some days, by what they are."""

    by_what: dict[str, Cost] = field(default_factory=dict)

    def add(self, row: Row) -> None:
        cost = self.by_what.setdefault(row.what, Cost())
        # `yearly` is only a sum here.
        cost.yearly += row.txn.amount
        cost.count += 1


@dataclass(slots=True)
class Insurance:
    policies: list[Policy]
    # Newest first.
    rows: list[Row]
    # Premiums entered by hand whose bank payment turned up, by their id.
    seen_in_bank: dict[int, int]
    premiums: list[ins.HandPremium]
    # Newest first.
    claims: list[claims.Outcome] = field(default_factory=list)

    def yearly(self) -> dict[str, Cost]:
        """What the current policies cost a year, by type; "" for those without one."""
        by_type: dict[str, list[Item]] = defaultdict(list)
        for p in self.policies:
            if p.state == CURRENT and p.item:
                by_type[p.type].append(p.item)
        return {t: cost_of(items) for t, items in by_type.items()}

    def yearly_by_owner(self) -> dict[str, Cost]:
        by_owner: dict[str, list[Item]] = defaultdict(list)
        for p in self.policies:
            if p.state == CURRENT and p.item:
                by_owner[p.owner_id].append(p.item)
        return {o: cost_of(items) for o, items in by_owner.items()}


def work_out(book: BankBook, found: Found, said: Said) -> Insurance:
    """`found` is what `find_payments` returned for the same data."""
    policies: list[Policy] = []
    for state, items in (
        (CURRENT, found.items), (MAYBE, found.maybe), (NOT_SEEN, found.by_card),
        (ENDED, [*found.stopped, *found.older, *found.dismissed]),
    ):
        for item in items:
            if item.group == who.INSURANCE:
                kind, chosen = _type_of_item(item, said)
                policies.append(Policy(
                    kind, chosen, item.payee, item.name, item.owner_id, state, item.payments, item
                ))
    by_hand, seen = _match_by_hand(book, said.premiums)
    grouped = {t.id for p in policies for t in p.payments}
    rest: dict[tuple[str, str], list[Txn]] = defaultdict(list)
    for t in book.txns:
        if t.debit and t.category == who.INSURANCE and t.id not in grouped:
            rest[(t.account.owner_id, who.insurer_of(t))].append(t)
    for (owner_id, payee), txns in rest.items():
        kind, chosen = _type_of(txns, payee, " ".join(t.narration for t in txns), said)
        policies.append(Policy(kind, chosen, payee, who.shown_name(txns[-1], payee), owner_id, ENDED, txns[::-1]))
    once = {-p.id for p in said.premiums if p.every == ins.ONCE}
    for t in by_hand:
        if t.id in once:
            kind, chosen = _type_of([t], who.insurer_of(t), t.narration, said)
            policies.append(Policy(kind, chosen, who.insurer_of(t), t.party.name, t.account.owner_id, PAID_ONCE, [t]))
    rows = [
        Row(t, ins.PREMIUM, True, p.type, p.chosen, p.payee, p.name) for p in policies for t in p.payments
    ]
    for t in book.txns:
        if t.credit and t.category == cat.INSURANCE_IN:
            payee = who.insurer_of(t)
            kind, chosen = _type_of([t], payee, t.narration, said)
            what, sure = _kind_received(t, said)
            rows.append(Row(t, what, sure, kind, chosen, payee, who.shown_name(t, payee)))
    rows.sort(key=lambda r: (r.txn.posted, r.txn.id), reverse=True)
    received = [(r.txn, r.what) for r in rows if r.txn.credit]
    return Insurance(policies, rows, seen, said.premiums, claims.outcomes(said.claims, received))


def of_owner(insurance: Insurance, owner: str | None) -> Insurance:
    if not owner:
        return insurance
    return Insurance(
        [p for p in insurance.policies if p.owner_id == owner],
        [r for r in insurance.rows if r.txn.account.owner_id == owner],
        insurance.seen_in_bank, [p for p in insurance.premiums if p.owner_id == owner],
        [c for c in insurance.claims if c.claim.owner_id == owner],
    )


def sums(rows: Iterable[Row]) -> dict[str, Sums]:
    """By type, "" for those without one."""
    out: dict[str, Sums] = defaultdict(Sums)
    for row in rows:
        out[row.type].add(row)
    return dict(out)


def answer_fault(t: Txn, answer: ins.InsuranceAnswer) -> str:
    """What is wrong with an answer, in words for a person; "" when it can be saved."""
    if t.category != (who.INSURANCE if t.debit else cat.INSURANCE_IN):
        return "This payment isn't filed as insurance. Change its category in Bank first."
    return shape_fault(t.direction, answer)


def shape_fault(direction: str, answer: ins.InsuranceAnswer) -> str:
    if answer.type and answer.type not in ins.TYPES:
        return "This version has no such type of insurance."
    if answer.kind and (direction == cat.OUT or answer.kind not in ins.RECEIVED):
        return "This version has no such answer for this payment."
    return ""


def same_policy(insurance: Insurance, txn_id: int) -> list[Txn]:
    """The payments that an answer about this one also holds for."""
    return next((p.payments for p in insurance.policies if any(t.id == txn_id for t in p.payments)), [])


def parts_after_split(policy: Sequence[Txn], chosen: set[int], new_part: str, rest_part: str) -> dict[int, str | None]:
    """What to save so that `chosen` are one policy and the policy's other premiums another."""
    return {t.id: new_part if t.id in chosen else rest_part for t in policy if t.id > 0}


def merged(answers: Mapping[int, ins.InsuranceAnswer], txn_id: int, new: ins.InsuranceAnswer) -> ins.InsuranceAnswer:
    """`new` over what was said before: a part it doesn't mention stays."""
    old = answers.get(txn_id, ins.InsuranceAnswer())
    return ins.InsuranceAnswer(new.type or old.type, new.kind or old.kind)
