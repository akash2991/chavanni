"""Insurance in one place: premiums by policy, and money that insurers paid back.

What a policy costs a year is worked out by `recurring.py`, for this page and Recurring alike. What a
payment insures is a second fact beside its bank category: a person's answer, or what the payee's name
proves. An insurer that sells several kinds of cover proves nothing, so its payments wait for an answer.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank import insurance_claims as claims
from chavanni.core.bank import insurance_store as ins
from chavanni.core.bank import recurring_payees as who
from chavanni.core.bank.book import BankBook, Txn, counted
from chavanni.core.bank.insurance_papers import NOTES, POLICY, Paper, load_papers
from chavanni.core.bank.narration import Party
from chavanni.core.bank.periods import month_end
from chavanni.core.bank.recurring import (
    IRREGULAR,
    UNSEEN,
    Cost,
    Found,
    Item,
    cost_of,
    find_recurring,
    finish,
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
# Known only from its papers: no payment is linked to it.
PAPER_ONLY = "paper"

# Why nothing more is due, by the policy's own papers.
MATURED = "matured"
ALL_PAID = "all_paid"
# The last premium's day has passed, and it wasn't found.
LAST_UNSEEN = "last_unseen"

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

    papers: list[Paper] = field(default_factory=list)

    def paper_of(self, txns: Iterable[Txn]) -> Paper | None:
        """The policy whose papers name one of these payments, or the end of a premium's policy number."""
        ids = {t.id for t in txns}
        ends = {(p.owner_id, p.type, p.last4) for p in self.premiums if -p.id in ids and p.last4}
        return next(
            (p for p in self.papers if ids & set(p.payments) or (p.owner_id, p.type, p.last4) in ends), None
        )

    def claim_of(self, t: Txn) -> claims.Claim | None:
        return next((c for c in self.claims if t.id in c.payments), None)


def load_said(conn: sqlite3.Connection) -> Said:
    papers = load_papers(conn)
    # A policy's papers say which payments are its own, so they win over what was said by hand.
    by_paper = {t: f"paper-{p.id}" for p in papers for t in p.payments}
    return Said(
        ins.load_insurance(conn), ins.load_insurers(conn), ins.load_premiums(conn),
        ins.load_policy_parts(conn) | by_paper, claims.load_claims(conn), papers,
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
    in_bank = [t for t in counted(book.txns) if t.debit and t.category == who.INSURANCE]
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
    rhythms = {f"paper-{p.id}": p.premium.every for p in said.papers if p.premium and p.source in (POLICY, NOTES)}
    found = find_recurring(book, answers, today, by_hand, said.parts, rhythms)
    for item in _insurance_items(found):
        kind, chosen = _type_of_item(item, said)
        if kind and chosen:
            item.kind = _KIND.get(kind, item.kind)
        paper = said.paper_of(item.payments)
        if paper is None or paper.source not in (POLICY, NOTES):
            continue
        fixed = paper.premium.amount if paper.premium and paper.type in (ins.LIC, ins.TERM) else None
        if fixed is not None and item.known is None and fixed < item.latest:
            # Life premiums stay the same: the rest is late interest, or a second premium paid with it.
            item.known = fixed
        if paper.source != POLICY:
            continue
        if why := _finished(paper, item.payments, item, today):
            finish(found, item, why, today)
        elif ends := [d for d in (paper.premium and paper.premium.last(), paper.matures) if d]:
            item.until = min(ends)
            item.next = item.next and min(item.next, item.until)
    return found


def _finished(paper: Paper, payments: Iterable[Txn], item: Item | None, today: date) -> str:
    """Why nothing more is due; "" when something is, or when no policy says. A proposal proves nothing."""
    if paper.source != POLICY:
        return ""
    if paper.matures and paper.matures <= today:
        return MATURED
    last = paper.premium.last() if paper.premium else None
    paid = [t.posted for t in payments]
    if paper.premium is None or last is None or not paid:
        return ""
    if item and item.standing == UNSEEN:
        # Someone said it is still paid, perhaps up to which month.
        paid.append(month_end(date.fromisoformat(f"{item.said_month}-01")) if item.said_month else today)
    if max(paid) >= last - paper.premium.early():
        return ALL_PAID
    return LAST_UNSEEN if last < today else ""


def _insurance_items(found: Found) -> list[Item]:
    every = (found.items, found.maybe, found.by_card, found.stopped, found.older, found.dismissed)
    return [i for items in every for i in items if i.group == who.INSURANCE]


# --- What it insures -------------------------------------------------------------------------


def _type_of(txns: Sequence[Txn], payee: str, words: str, said: Said) -> tuple[str, bool]:
    """The type, and whether a person said so; "" when nothing says it."""
    if paper := said.paper_of(txns):
        return paper.type, True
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
    if (paper := said.paper_of([t])) and paper.type in (ins.LIC, ins.TERM):
        return ins.MATURITY, True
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
class PaperFigures:
    """What a policy's papers and its linked bank payments come to together."""

    paper: Paper
    # Premiums due so far by the papers, and what they come to; None when the papers don't say.
    due_count: int
    due_total: Decimal | None
    # The same, from the bank payments linked to it.
    seen_count: int
    seen_total: Decimal
    # The years without a known premium, for one whose papers give no amount.
    missing_years: list[int]
    received: Decimal | None
    # Money received less premiums, once the policy has matured and every premium is known.
    gain: Decimal | None
    matured: bool
    dues_known: bool
    due_unseen: date | None
    next_due: date | None
    # The last day of any cover, when that has passed.
    cover_ended: date | None
    # `MATURED`, `ALL_PAID` or `LAST_UNSEEN`; "" while premiums go on.
    finished: str
    later_policy: bool = False

    @property
    def premiums(self) -> Decimal | None:
        """All of them so far, or None when one isn't known."""
        if self.due_total is not None:
            return self.due_total
        return self.seen_total if self.due_count and not self.missing_years else None


def _figures(
    paper: Paper, book: BankBook, today: date, payments: Sequence[Txn] = (), *, said_paid: bool, finished: str
) -> PaperFigures:
    """`payments` are all the policy's own premiums, those entered by hand too."""
    linked = [t for t in counted(book.txns) if t.id in paper.payments]
    paid = [t for t in linked if t.debit and t.category == who.INSURANCE]
    got = [t for t in linked if t.credit and t.category == cat.INSURANCE_IN]
    premium = paper.premium
    dues = premium.dues(today) if premium else []
    # A premium paid a little early is still the one due next.
    early = premium.early() if premium else timedelta()

    def seen(n: int, among: Iterable[Txn]) -> bool:
        end = dues[n + 1] - early if n + 1 < len(dues) else date.max
        return any(dues[n] - early <= t.posted < end for t in among)

    matured = finished == MATURED
    ends = [c.end for c in paper.covers if c.end]
    ended = max(ends) if ends and len(ends) == len(paper.covers) and paper.matures is None else None
    found = PaperFigures(
        paper, due_count=len(dues),
        due_total=premium.amount * len(dues) if premium and premium.amount is not None and dues else None,
        seen_count=len(paid), seen_total=sum((t.debit for t in paid), ZERO),
        missing_years=sorted({d.year for n, d in enumerate(dues) if not seen(n, paid)}) if premium and premium.amount is None else [],
        received=sum((t.credit for t in got), ZERO) if got else None, gain=None, matured=matured,
        dues_known=bool(dues) and premium is not None and premium.every != ins.ONCE,
        # Said only of a policy whose payments are followed here.
        due_unseen=premium.last() if premium and finished == LAST_UNSEEN
        else dues[-1] if not finished and payments and not said_paid and dues and not seen(len(dues) - 1, payments) else None,
        next_due=premium.next_due(today) if premium and not finished else None,
        cover_ended=ended if ended and ended < today else None, finished=finished,
    )
    if matured and found.received is not None and found.premiums is not None:
        found.gain = found.received - found.premiums
    return found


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
    paper: PaperFigures | None = None

    @property
    def id(self) -> int | None:
        """None for one known only from its papers."""
        return self.item.id if self.item else self.payments[0].id if self.payments else None

    def due_unseen(self, today: date) -> date | None:
        """The first day one was due after the last payment, when that has passed and no one said it was paid."""
        item = self.item
        if self.paper and (self.paper.dues_known or self.paper.finished):
            return self.paper.due_unseen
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
    # The person chosen: what they pay for someone else's policy is shown, not added.
    owner: str = ""

    def _counted(self) -> Iterator[tuple[Policy, Item]]:
        for p in self.policies:
            if p.state == CURRENT and p.item and self.owner in ("", _insured(p)):
                yield p, p.item

    def yearly(self) -> dict[str, Cost]:
        """What the current policies cost a year, by type; "" for those without one."""
        by_type: dict[str, list[Item]] = defaultdict(list)
        for p, item in self._counted():
            by_type[p.type].append(item)
        return {t: cost_of(items) for t, items in by_type.items()}

    def yearly_by_owner(self) -> dict[str, Cost]:
        """By the person insured, whoever pays."""
        by_owner: dict[str, list[Item]] = defaultdict(list)
        for p, item in self._counted():
            by_owner[_insured(p)].append(item)
        return {o: cost_of(items) for o, items in by_owner.items()}


def _add_papers(policies: list[Policy], book: BankBook, said: Said, today: date) -> None:
    left = {p.id: p for p in said.papers}
    for p in policies:
        if (paper := said.paper_of(p.payments)) and left.pop(paper.id, None):
            finished = p.item.finished if p.item else _finished(paper, p.payments, None, today)
            if p.state == PAID_ONCE and finished == ALL_PAID:
                # That it was paid once says it already.
                finished = ""
            said_paid = bool(p.item and p.item.standing == UNSEEN)
            p.paper = _figures(paper, book, today, p.payments, said_paid=said_paid, finished=finished)
    policies += [
        Policy(
            p.type, True, p.insurer, p.insurer, p.owner_id, PAPER_ONLY, [],
            paper=_figures(p, book, today, said_paid=False, finished=_finished(p, [], None, today)),
        )
        for p in left.values()
    ]
    for p in policies:
        if p.paper and p.paper.cover_ended:
            p.paper.later_policy = any(
                o is not p and o.type == p.type and _insured(o) == _insured(p)
                and (o.state in (CURRENT, MAYBE) or (o.paper and any(c.end and c.end >= today for c in o.paper.paper.covers)))
                for o in policies
            )


def _insured(policy: Policy) -> str:
    return policy.paper.paper.owner_id if policy.paper else policy.owner_id


def _concerns(policy: Policy, owner: str) -> bool:
    """Whether it covers this person."""
    return owner == _insured(policy) or bool(policy.paper and owner in policy.paper.paper.also_covers)


def work_out(book: BankBook, found: Found, said: Said, today: date) -> Insurance:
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
    for t in counted(book.txns):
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
    _add_papers(policies, book, said, today)
    rows = [
        Row(t, ins.PREMIUM, True, p.type, p.chosen, p.payee, p.name) for p in policies for t in p.payments
    ]
    for t in counted(book.txns):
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
    policies = [p for p in insurance.policies if owner == p.owner_id or _concerns(p, owner)]
    # Someone else may pay for them, or get the money for them.
    theirs = {t.id for p in policies if _concerns(p, owner) for t in p.payments}
    theirs |= {i for p in policies if p.paper and _concerns(p, owner) for i in p.paper.paper.payments}
    return Insurance(
        policies,
        [r for r in insurance.rows if r.txn.account.owner_id == owner or r.txn.id in theirs],
        insurance.seen_in_bank, [p for p in insurance.premiums if p.owner_id == owner],
        [c for c in insurance.claims if c.claim.owner_id == owner], owner,
    )


def sums(rows: Iterable[Row]) -> dict[str, Sums]:
    """By type, "" for those without one."""
    out: dict[str, Sums] = defaultdict(Sums)
    for row in rows:
        out[row.type].add(row)
    return dict(out)


def answer_fault(t: Txn, answer: ins.InsuranceAnswer) -> str:
    """What is wrong with an answer, in words for a person; "" when it can be saved."""
    if not any(p.category == (who.INSURANCE if t.debit else cat.INSURANCE_IN) for p in t.counted):
        return "This payment isn't filed as insurance. Change its category in Bank first."
    return shape_fault(t.direction, answer)


def linkable(t: Txn) -> str:
    """Why a payment can't belong to a policy; "" when it can."""
    return answer_fault(t, ins.InsuranceAnswer())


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
