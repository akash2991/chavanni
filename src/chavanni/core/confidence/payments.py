"""How sure each bank payment is: that it happened with this amount, and what it was for."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from urllib.parse import urlencode

from chavanni.core.bank import categories as cat
from chavanni.core.bank import reconcile as rec
from chavanni.core.bank.book import SALARY_MIN_AMOUNT, BankBook, Txn, rule_payee
from chavanni.core.bank.open_groups import OpenGroup, open_groups
from chavanni.core.bank.providers import OTHER_NAME
from chavanni.core.bank.shares import Share, shares
from chavanni.core.bank.summary import AccountLoop, BankSnapshot, account_loops
from chavanni.core.confidence.evidence import (
    BANK_STATEMENT,
    OWN_RECORD,
    TAX_PAPER,
    Records,
    bank_says,
    is_employer,
    taken_off,
    tds_explained,
)
from chavanni.core.confidence.levels import (
    AMOUNT,
    ANSWER,
    BANK,
    CLAUDE,
    DOCUMENT,
    FAMILY,
    INVESTMENTS,
    PURPOSE,
    US,
    Level,
    Part,
    Rated,
    Step,
)
from chavanni.core.ledger.models import ZERO

_SECOND_PAPER = Step(DOCUMENT, "A paper from the other side, such as a bill or receipt, with the same amount")


@dataclass(slots=True)
class Evidence:
    """What else is known about bank payments, by their id."""

    records: Records
    # What the person themself said each payment was, as a category.
    said: Mapping[int, str] = field(default_factory=dict)
    # Payments that an insurance policy's papers name, with the exact premium, where they print it.
    policies: Mapping[int, Decimal | None] = field(default_factory=dict)
    # (owner, whole rupees) of each tax payment and refund that a tax paper prints.
    tax_paid: Collection[tuple[str, int]] = frozenset()
    tds: Mapping[tuple[str, str], list[Decimal]] = field(default_factory=dict)
    employers: Mapping[tuple[str, str], frozenset[str]] = field(default_factory=dict)


def rate_payments(conn: sqlite3.Connection, bank: BankSnapshot, known: Evidence) -> list[Rated]:
    """Each payment once: with its investment record, with its other side in the family, or alone."""
    statements = _Statements(account_loops(conn, bank.book))
    out = list(_rate_items(bank.reconciliation.items, bank.book, known, statements))
    done = {i for r in out for i in r.txn_ids}
    by_id = bank.book.by_id()
    for t in bank.book.txns:
        if t.id in done:
            continue
        other = by_id.get(t.pair_id) if t.pair_id is not None else None
        done.update({t.id} if other is None else {t.id, other.id})
        # The side that paid comes first, so that a pair is always rated the same way.
        sides = [t] if other is None else sorted((t, other), key=lambda s: not s.debit)
        out.append(
            _rate_family(sides, bank.book, statements) if t.other_owner is not None and t.category == cat.FAMILY
            else _rate_alone(sides, known, statements)
        )
    return out


class _Statements:
    """Whether the statement a payment is in adds up."""

    def __init__(self, loops: Iterable[AccountLoop]) -> None:
        self.broken = [x for x in loops if not x.closes]

    def amount(self, t: Txn) -> Part:
        for x in self.broken:
            if x.account.id == t.account.id and x.start <= t.posted <= x.end:
                return Part(
                    AMOUNT, Level.UNKNOWN, "The bank statement's own balances don't add up.", (BANK_STATEMENT,),
                    Step(CLAUDE, f"Import the statements of {t.account.label} again"),
                )
        return Part(AMOUNT, Level.DOCUMENTED, "The bank statement shows it.", (BANK_STATEMENT,), _SECOND_PAPER)


def _direction(t: Txn) -> str:
    return "To" if t.debit else "From"


def _payee_name(t: Txn) -> str:
    return t.party.name or t.party.upi_id


# --- Payments with nobody else's record ------------------------------------------------------


def _rate_alone(sides: list[Txn], known: Evidence, statements: _Statements) -> Rated:
    t = sides[0]
    amount, purpose = statements.amount(t), _purpose(t, sides, known)
    premium = known.policies.get(t.id)
    if amount.level is Level.DOCUMENTED and (premium == t.amount or _in_tax_papers(t, known)):
        paper = "Policy papers" if premium == t.amount else TAX_PAPER
        amount = Part(
            AMOUNT, Level.PROVEN, "The bank statement and the paper have the same amount.", (BANK_STATEMENT, paper)
        )
    payee, name = rule_payee(t), _payee_name(t)
    # Without a name, only the category says what several payments have in common.
    same = f"{t.direction}:{payee}" if payee else f"{t.direction}:{t.account.id}:{t.category}"
    label = cat.BY_KEY[t.category].label if t.category in cat.BY_KEY else t.category
    return Rated(
        key=f"txn-{t.id}", area=FAMILY if t.category == cat.FAMILY else BANK, owner_id=t.account.owner_id, name=name or label,
        amount=t.amount, parts=(amount, purpose), fix=f"payee:{same}",
        fix_name=f"{_direction(t)} {name}" if name else f"{label}, with no name",
        fy=t.fy, day=t.day.isoformat(), link="/bank" + (f"?{urlencode({'find': name})}" if name else ""),
        txn_ids=tuple(s.id for s in sides),
        payee=(payee, t.direction, t.category) if payee else None,
    )


def _in_tax_papers(t: Txn, known: Evidence) -> bool:
    refund = t.category == "refund" and cat.bank_rule(t.narration, t.direction) == ("refund", "Income tax refund")
    return (refund or t.category == "tax") and (t.account.owner_id, round(t.amount)) in known.tax_paid


def _purpose(t: Txn, sides: list[Txn], known: Evidence) -> Part:
    label = cat.BY_KEY[t.category].label if t.category in cat.BY_KEY else t.category
    confirm = Step(ANSWER, f"Say whether this is {label}")

    def part(level: Level, reason: str, source: str = "", step: Step | None = confirm) -> Part:
        return Part(PURPOSE, level, reason, (source,) if source else (), step)

    if t.parts:
        return part(Level.PROVEN, "You said what each part of it was.", "You", None)
    if known.said.get(t.id) == t.category:
        return part(Level.PROVEN, "You said what this was.", "You", None)
    if t.category == cat.NEEDS_REVIEW:
        return part(Level.UNKNOWN, "Nothing says what this was for.", step=Step(ANSWER, "Say what this was for"))
    if t.id in known.policies:
        if known.policies[t.id] == t.amount:
            return part(Level.PROVEN, "The policy's papers have this premium.", "Policy papers", None)
        return part(
            Level.INFERRED, "Filed under this policy, but its papers here don't show this amount.", "Policy papers",
            Step(DOCUMENT, "The policy's premium receipt for the year"),
        )
    if _in_tax_papers(t, known):
        return part(Level.PROVEN, "The tax papers have this payment.", TAX_PAPER, None)
    if len(sides) > 1 and t.category == cat.REVERSED:
        return part(Level.PROVEN, "It came back with the same reference.", BANK_STATEMENT, None)
    if t.category == cat.SALARY and t.amount >= SALARY_MIN_AMOUNT and is_employer(t, known.employers):
        # What reached the bank is after tax, and an employer pays other things too.
        return part(
            Level.DOCUMENTED, "The tax papers list this company as the employer that year.", TAX_PAPER,
            Step(DOCUMENT, "The salary slip for the month"),
        )
    if bank_says(t):
        return part(Level.PROVEN, "The bank's own words say what it was.", BANK_STATEMENT, None)
    if t.source == "user":
        return part(Level.INFERRED, "A category was chosen, but not recorded as your own answer.")
    if t.source == "rule":
        return part(Level.INFERRED, "A saved rule for this payee.")
    if t.category == cat.REVERSED:
        return part(Level.INFERRED, "Too small to be anything but a test payment.")
    if t.reason.startswith("Not recognised"):
        return part(Level.ESTIMATED, "Not recognised. It is small, so it is counted as miscellaneous.")
    if t.reason == "Paid regularly by the same company":
        return part(
            Level.ESTIMATED, "Taken as salary, only because a company pays it regularly.",
            step=Step(DOCUMENT, "A salary slip or Form 16"),
        )
    return part(Level.INFERRED, f"Worked out from the bank's text ({t.reason}).")


# --- Between family members ------------------------------------------------------------------


def _rate_family(sides: list[Txn], book: BankBook, statements: _Statements) -> Rated:
    t = sides[0]
    who = book.family.labels.get(t.other_owner or "", "the family")
    amount = min((statements.amount(s) for s in sides), key=lambda p: p.level)
    if len(sides) == 1:
        purpose = Part(
            PURPOSE, Level.INFERRED, "Only a name in the bank's text says it stayed in the family.", (BANK_STATEMENT,),
            Step(DOCUMENT, f"{who}'s bank statement for these days"),
        )
        fix, fix_name = f"family-side:{t.other_owner}", f"{who}'s side of family transfers"
    else:
        paid, received = sides
        named = all(
            book.family.owner_of(s.party) == o.account.owner_id for s, o in ((paid, received), (received, paid))
        )
        fix, fix_name = "family-pairs", "Transfers paired by name and day"
        # An account number has only digits; a transfer's own reference between banks has letters too.
        paid_ref, received_ref = (any(not r.isdigit() for r in s.refs) for s in sides)
        if named and paid_ref and received_ref and not paid.refs & received.refs:
            purpose = Part(
                PURPOSE, Level.INFERRED, "Each statement names the other person, but they give different references.",
                (BANK_STATEMENT,), Step(ANSWER, "Whether these two are one transfer"),
            )
        elif paid.refs & received.refs or named:
            how = "the same reference" if paid.refs & received.refs else "each other's name"
            purpose = Part(PURPOSE, Level.PROVEN, f"Both statements show it, with {how}.", (BANK_STATEMENT,))
            if amount.level is Level.DOCUMENTED:
                amount = Part(
                    AMOUNT, Level.PROVEN, "The payer's and the receiver's statements agree.",
                    ("Payer's statement", "Receiver's statement"),
                )
        else:
            purpose = Part(
                PURPOSE, Level.INFERRED, "Paired by one name, the amount and the day.", (BANK_STATEMENT,),
                Step(CLAUDE, "Compare the two statements' references"),
            )
    return Rated(
        key=f"txn-{t.id}", area=FAMILY, owner_id=t.account.owner_id,
        name=f"{_direction(t)} {who}", amount=t.amount, parts=(amount, purpose), fix=fix, fix_name=fix_name,
        fy=t.fy, day=t.day.isoformat(), link="/bank", txn_ids=tuple(s.id for s in sides),
    )


# --- Investments -----------------------------------------------------------------------------


def _rate_items(
    items: list[rec.Item], book: BankBook, known: Evidence, statements: _Statements
) -> Iterator[Rated]:
    groups: dict[int, OpenGroup] = {id(i): g for g in open_groups(items) for i in g.items}
    explained = tds_explained(items, known.tds)
    equal: dict[_Equal, list[rec.Movement]] = defaultdict(list)
    for m in {m.key: m for i in items for m in i.movements}.values():
        equal[_equal_key(m)].append(m)
    for item in items:
        if item.status in (rec.MATCHED, rec.MATCHED_FAMILY):
            for share in shares(item):
                yield _matched(
                    item, share, known, statements, by_tds=id(item) in explained, rival=_has_rival(share, equal)
                )
        else:
            yield _open(item, groups.get(id(item)), book, known, statements)


_Equal = tuple[str, str, str, Decimal]


def _equal_key(m: rec.Movement) -> _Equal:
    return (m.owner_id, m.channel, m.direction, m.amount)


def _has_rival(share: Share, equal: Mapping[_Equal, list[rec.Movement]]) -> bool:
    """Whether another investment's record has the same amount, just as near to the payment.

    A clearing corporation takes the money for every fund, so then only the order of the days
    says which fund this payment was for.
    """
    if len(share.payments) != 1 or len(share.movements) != 1:
        return False
    paid, mine = share.payments[0].first, share.movements[0]

    def named(m: rec.Movement) -> bool:
        return m.name.split(" ")[0].casefold() in paid.narration.casefold()

    def days(m: rec.Movement) -> int:
        return abs((m.day - paid.posted).days)

    return not named(mine) and any(
        m.name != mine.name and days(m) <= days(mine) for m in equal[_equal_key(mine)]
    )


def _item(item: rec.Item, share: Share, parts: tuple[Part, ...], fix: str, fix_name: str) -> Rated:
    movements, ids = share.movements, share.txn_ids
    names = dict.fromkeys(m.name for m in movements)
    return Rated(
        key="match-" + (movements[0].key if movements else f"txn-{ids[0]}"),
        area=US if item.channel == cat.US else INVESTMENTS, owner_id=item.owner_id,
        name=next(iter(names)) if len(names) == 1 else item.provider,
        amount=share.amount or sum((m.amount for m in movements), ZERO), parts=parts, fix=fix, fix_name=fix_name,
        fy=item.fy, day=item.day.isoformat(), link="/reconcile?view=bank", txn_ids=tuple(ids),
        records=tuple(m.key for m in movements),
    )


def _matched(item: rec.Item, share: Share, known: Evidence, statements: _Statements, *, by_tds: bool, rival: bool) -> Rated:
    origins = [known.records.origin(m.key) for m in share.movements]
    names = tuple(dict.fromkeys(o.name for o in origins))
    txns = [t for p in share.payments for t in p.txns]
    shown = min((statements.amount(t) for t in txns), key=lambda p: p.level)
    alone = rec.Item(item.status, item.channel, item.owner_id, item.direction, item.day, share.movements, share.payments)
    both = (BANK_STATEMENT, *names)
    compare = Step(CLAUDE, f"Compare with {item.provider}'s own list of transactions")
    fix, fix_name = f"check:{item.provider}:{item.owner_id}", item.provider

    if shown.level is not Level.DOCUMENTED:
        amount = shown
    elif alone.difference and alone.same_dollars:
        amount = Part(
            AMOUNT, Level.INFERRED, "The dollars agree, but each side used its own exchange rate for the rupees.",
            both, Step(DOCUMENT, "The bank's forex advice for this transfer"),
        )
    elif by_tds and taken_off(alone):
        amount = Part(
            AMOUNT, Level.DOCUMENTED, "The bank got less than was recorded. The tax papers show the rest as TDS.",
            (BANK_STATEMENT, TAX_PAPER), Step(DOCUMENT, "The bank's interest certificate for this deposit"),
        )
    elif alone.difference:
        amount = Part(
            AMOUNT, Level.UNKNOWN, "The bank and the record have different amounts, and no paper explains why.", both,
            Step(DOCUMENT, "The bank's interest certificate, or Form 26AS for the year")
            if item.channel == cat.DEPOSITS else compare,
        )
        fix = f"differs:{item.provider}:{item.owner_id}:{item.fy}"
        fix_name = f"{item.provider}: amounts that differ"
    elif item.channel == cat.DEPOSITS and taken_off(alone):
        amount = Part(
            AMOUNT, Level.INFERRED, "The bank got less than was recorded. Only the record itself says the rest is tax.",
            (BANK_STATEMENT, *names), Step(DOCUMENT, "The bank's interest certificate, or Form 26AS for the year"),
        )
        fix, fix_name = f"tax:{item.provider}:{item.owner_id}", f"{item.provider}: tax taken off"
    elif not all(o.independent for o in origins):
        amount = Part(
            AMOUNT, Level.DOCUMENTED,
            "The bank statement shows it. Your record may be a copy of that, so it isn't a second source.",
            (BANK_STATEMENT,), Step(DOCUMENT, f"{item.provider}'s own statement or advice"),
        )
    elif not all(o.exact_rupees for o in origins):
        amount = Part(
            AMOUNT, Level.DOCUMENTED,
            f"The bank statement shows the rupees. The bank sets them, so {item.provider}'s list isn't a second source.",
            (BANK_STATEMENT,), Step(DOCUMENT, "The bank's forex advice for this transfer"),
        )
    else:
        amount = Part(AMOUNT, Level.PROVEN, "The bank statement and the record agree to the rupee.", both)
    parts = (amount, _match_purpose(item, share, origins[0].independent, compare, rival=rival))
    apart = alone.difference if amount.level is Level.UNKNOWN and shown.level is Level.DOCUMENTED else None
    return replace(_item(item, share, parts, fix, fix_name), difference=apart)


def _match_purpose(item: rec.Item, share: Share, independent: bool, compare: Step, *, rival: bool) -> Part:
    """Whether it is this record that the payment was for, and not another of the same amount."""
    firsts = [p.first for p in share.payments]

    def part(level: Level, reason: str, step: Step | None = compare) -> Part:
        return Part(PURPOSE, level, reason, (BANK_STATEMENT,), None if level is Level.PROVEN else step)

    if all(any(m.refs & p.refs for m in share.movements) for p in share.payments):
        return part(Level.PROVEN, "Both have the same reference.")
    if all(bank_says(t) for t in firsts):
        return part(Level.PROVEN, "The bank's own words say what it was.")
    if item.why == rec.BY_AMOUNT:
        return part(Level.INFERRED, "Matched by amount and date alone: the bank's text doesn't say what it is for.")
    if item.source == "user":
        return part(Level.INFERRED, "Linked by hand, with no reference that both sides have.")
    if item.status == rec.MATCHED_FAMILY:
        return part(Level.INFERRED, "Paid from another member's account, which nothing on it explains.")
    if share.one_of:
        return part(
            Level.INFERRED, "Equal payments and equal records: together they agree, but not which is which."
        )
    if len(share.payments) > 1 or len(share.movements) > 1:
        return part(Level.INFERRED, "Several payments and records agree only when added up.")
    if rival:
        return part(
            Level.INFERRED, "Another record of the same amount is just as near, and the bank doesn't say which it paid for."
        )
    if not independent:
        return part(Level.INFERRED, "The bank's text names who was paid, and your record fits.")
    return part(Level.PROVEN, "It went to an investment company, and this is the nearest record of that amount.")


def _open(
    item: rec.Item, group: OpenGroup | None, book: BankBook, known: Evidence, statements: _Statements
) -> Rated:
    share = Share(item.payments, item.movements)
    origins = [known.records.origin(m.key) for m in item.movements]
    sources = tuple(dict.fromkeys(o.name for o in origins))
    paid = min((statements.amount(t) for p in item.payments for t in p.txns), key=lambda p: p.level, default=None)
    if paid is None:
        documented = all(o.name != OWN_RECORD for o in origins)
        paid = Part(
            AMOUNT, Level.DOCUMENTED if documented else Level.ESTIMATED,
            f"{sources[0]} shows it." if documented else "Typed in, without a document.", sources, _SECOND_PAPER,
        )
    who = book.family.labels.get(item.owner_id) or next(
        (a.owner_label for a in book.accounts if a.owner_id == item.owner_id), "this person"
    )
    fix = f"open:{group.id}" if group else f"statements:{item.owner_id}"
    provider = item.provider
    if provider == OTHER_NAME and item.payments and (payee := _payee_name(item.payments[0].first)):
        # Nobody but the payee's name says which investment it is.
        first = item.payments[0].first
        provider, fix = payee, f"open:{first.direction}:{rule_payee(first)}"
    fix_name = " ".join(dict.fromkeys(x for x in (provider, group.name if group else "") if x))
    if item.status == rec.NOT_CHECKABLE and item.payments:
        purpose = Part(
            PURPOSE, Level.INFERRED, f"The bank's text names {provider}, but no file from it covers these days.",
            (BANK_STATEMENT,), Step(DOCUMENT, f"{provider}'s funds statement for these days"),
        )
        return _item(item, share, (paid, purpose), f"no-file:{provider}:{item.owner_id}", provider)
    if item.status == rec.NOT_CHECKABLE:
        # Only the record is rated: a missing statement contradicts nothing.
        step = Step(DOCUMENT, f"{who}'s bank statements for the days before they begin here")
        part = Part(paid.name, paid.level, f"{paid.reason} No bank statement covers these days.", paid.sources, step)
        return _item(item, share, (part,), fix, f"{who}'s missing bank statements")
    if item.tiny_credit:
        purpose = Part(PURPOSE, Level.INFERRED, "A few rupees from a clearing corporation.", (BANK_STATEMENT,))
    elif item.status == rec.AMBIGUOUS:
        purpose = Part(
            PURPOSE, Level.ESTIMATED, item.why or "More than one payment and record fit equally well.", (BANK_STATEMENT,),
            Step(ANSWER, f"Say who paid {provider}") if item.another_payer
            else Step(CLAUDE, "Tell them apart by the order numbers in the fund's or broker's list"),
        )
    elif item.status == rec.NO_PAYMENT:
        purpose = Part(
            PURPOSE, Level.UNKNOWN, "The record says it was paid, but the bank statements for those days don't show it.",
            sources, Step(CLAUDE, "Look for the payment in the family's other accounts"),
        )
    else:
        purpose = Part(
            PURPOSE, Level.UNKNOWN, "The bank shows the payment, but no investment is recorded for it.",
            (BANK_STATEMENT,), Step(DOCUMENT, _missing_paper(item, provider)),
        )
    return _item(item, share, (paid, purpose), fix, fix_name)


def _missing_paper(item: rec.Item, provider: str) -> str:
    if item.channel == cat.DEPOSITS:
        return "The deposit's advice, or the bank's list of closed deposits"
    if item.channel == cat.MUTUAL_FUNDS:
        return "A fund statement (CAS) that includes closed folios"
    if item.channel == cat.DIVIDENDS:
        return "The broker's dividend report"
    return f"A statement from {provider}"

