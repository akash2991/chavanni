"""Payments that repeat: rent, EMIs, insurance, bills and help, and the least a month costs because of them.

A payment is one of a series when the same payee was paid at a steady distance in time. Amounts only
tell apart several series with one payee, such as two policies. What isn't proven yet is offered as
"maybe" and never counted; a person's answer about a payment decides for its whole series.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from chavanni.core.bank import categories as cat
from chavanni.core.bank import recurring_payees as who
from chavanni.core.bank.book import BankBook, Txn
from chavanni.core.bank.periods import month_end, month_start
from chavanni.core.bank.recurring_payees import Paid
from chavanni.core.bank.store import NOT_RECURRING, RecurringAnswer, covers
from chavanni.core.bank.summary import bank_name
from chavanni.core.clock import add_months
from chavanni.core.ledger.models import ZERO


@dataclass(frozen=True, slots=True)
class Every:
    key: str
    months: int
    days: int
    # How far from `days` two payments may be.
    drift: int
    # Days after the expected one before it counts as missing, and before the series counts as over.
    late: int
    over: int


EVERY = {
    e.key: e
    for e in (
        Every("monthly", 1, 30, 9, 10, 45), Every("quarterly", 3, 91, 16, 20, 75),
        Every("half_yearly", 6, 182, 30, 30, 120), Every("yearly", 12, 365, 50, 45, 180),
    )
}
MONTHLY, YEARLY = EVERY["monthly"], EVERY["yearly"]

# Where a series stands today.
ON_TIME = "on_time"
MISSED = "missed"
# Its account has no statement for the days that would show the payment.
NO_STATEMENT = "no_statement"
STOPPED = "stopped"

# Why something is only offered.
TOO_FEW = "too_few"
OWN_ACCOUNT = "own_account"
MAYBE_FAMILY = "maybe_family"
OLD_STATEMENT = "old_statement"
# It repeats, but nothing says what it is for.
UNCLEAR = "unclear"

_SURE, _MAYBE, _NO = "sure", "maybe", "no"
# Two payments nearer than this belong to two series.
_APART_DAYS = 15
_SAME_AMOUNT = Decimal("0.05")
# A relative who pays someone's premium pays the same one, but for a change of tax.
_SAME_POLICY = Decimal("0.03")
_MOST_RISE = Decimal("1.6")
# A single payment this many times the usual one is left out of an average.
_UNUSUAL_TIMES = 4
_MIN_MAYBE = Decimal(100)
# Someone paid every few days has some equal amounts a month apart by chance.
_CROWDED_MIN = 6
_RECENT_MONTHS = 6
_YEAR_MONTHS = 12


@dataclass(slots=True, eq=False)
class _Series:
    paid: list[Paid]
    group: str
    verdict: str
    every: Every | None
    why: str = ""
    # Paid several times in a month, so months are added up.
    summed: bool = False
    confirmed: bool = False


@dataclass(slots=True, eq=False)
class Item:
    """One thing that is paid again and again."""

    # The newest payment, which an answer about this item is saved for.
    id: int
    name: str
    group: str
    # What an insurance policy covers, where the payments say.
    kind: str
    every: Every
    latest: Decimal
    # For amounts that change every time; then this, not the latest, is what it costs.
    average: Decimal | None
    summed: bool
    first: date
    last: date
    # None when it is paid several times a month, or is over.
    next: date | None
    standing: str
    # Where the statements that would show the next payment end; None when they don't matter.
    statements_end: date | None
    # Who mostly pays it, and who paid last.
    owner_id: str
    last_owner_id: str
    confirmed: bool
    why: str
    # It stopped, and the same person paid card bills since: a card may pay it now.
    card_since: bool
    payments: list[Txn]

    @property
    def amount(self) -> Decimal:
        return self.latest if self.average is None else self.average

    @property
    def yearly(self) -> Decimal:
        return self.amount * _YEAR_MONTHS / self.every.months

    @property
    def committed(self) -> bool:
        return self.group in who.COMMITTED


# --- Series ----------------------------------------------------------------------------------


def _near(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= _SAME_AMOUNT * max(a, b)


def _steady(paid: Sequence[Paid]) -> bool:
    """Mostly the same amount as the time before; one rise is fine."""
    recent = [p.amount for p in paid[-7:]]
    same = sum(_near(a, b) for a, b in zip(recent, recent[1:], strict=False))
    return len(recent) > 1 and same * 5 >= (len(recent) - 1) * 3


def _every(days: Sequence[date]) -> Every | None:
    """How often, from the gaps between payments. A gap of two or three periods is a missed payment."""
    gaps = [(b - a).days for a, b in zip(days, days[1:], strict=False)][-12:]
    best, most = None, 0
    for e in EVERY.values():
        direct = sum(abs(g - e.days) <= e.drift for g in gaps)
        skipped = sum(any(abs(g - n * e.days) <= e.drift * n for n in (2, 3)) for g in gaps if g > e.days + e.drift)
        if direct > most and (direct + skipped) * 10 >= len(gaps) * 7:
            best, most = e, direct
    return best


def _chains(paid: Iterable[Paid], low: Decimal, high: Decimal) -> list[list[Paid]]:
    """Splits one payee's payments into series by amount: each joins the series it is nearest to."""
    chains: list[list[Paid]] = []
    by_day: dict[date, list[Paid]] = defaultdict(list)
    for p in paid:
        by_day[p.txn.posted].append(p)
    for day in sorted(by_day):
        options = []
        for i, p in enumerate(by_day[day]):
            for j, chain in enumerate(chains):
                last = chain[-1]
                ratio = p.amount / last.amount
                if (day - last.txn.posted).days >= _APART_DAYS and low <= ratio <= high:
                    other_account = p.txn.account.id != last.txn.account.id
                    if other_account and p.group == who.INSURANCE and abs(ratio - 1) > _SAME_POLICY:
                        continue
                    options.append((abs(ratio - 1) + other_account * Decimal("0.02"), i, j))
        placed: set[int] = set()
        taken: set[int] = set()
        for _, i, j in sorted(options):
            if i not in placed and j not in taken:
                chains[j].append(by_day[day][i])
                placed.add(i)
                taken.add(j)
        chains += [[p] for i, p in enumerate(by_day[day]) if i not in placed]
    return chains


def _without_breaks(chain: list[Paid]) -> list[list[Paid]]:
    """A payee paid again after more than a year is a new series."""
    out: list[list[Paid]] = []
    for p in chain:
        if out and (p.txn.posted - out[-1][-1].txn.posted).days <= YEARLY.days + YEARLY.drift:
            out[-1].append(p)
        else:
            out.append([p])
    return out


def _joined(chains: list[list[Paid]], low: Decimal, high: Decimal) -> list[list[Paid]]:
    """Puts back a series that a payment made twice, or very late, broke in two."""
    out: list[list[Paid]] = []
    for chain in sorted(chains, key=len, reverse=True):
        for other in out:
            both = sorted([*other, *chain], key=lambda p: (p.txn.posted, p.txn.id))
            close = sum(
                (b.txn.posted - a.txn.posted).days < _APART_DAYS for a, b in zip(both, both[1:], strict=False)
            )
            usual = median(p.amount for p in chain) / median(p.amount for p in other)
            if low <= usual <= high and close <= max(len(both) // 7, 1 if len(both) >= 6 else 0):
                other[:] = both
                break
        else:
            out.append(list(chain))
    return out


def _premium_every(days: list[date]) -> Every | None:
    """Premiums are often paid weeks late, or once by card, so the newest few and the average count too."""
    for part in (days, days[-3:], days[-2:]):
        if found := _every(part):
            return found
    if len(days) < 3:
        return None
    usual = (days[-1] - days[0]).days / (len(days) - 1)
    return next((e for e in (EVERY["half_yearly"], YEARLY) if abs(usual - e.days) <= e.drift), None)


_LIMITS = {
    who.RENT: (Decimal("0.7"), Decimal("1.45")),
    # An EMI changes little; a bill's own plan too.
    who.LOAN: (Decimal("0.9"), Decimal("1.1")),
    # GST of 18% was taken off premiums in September 2025; a late fee adds a little.
    who.INSURANCE: (Decimal("0.84"), Decimal("1.06")),
}
_USUAL_LIMITS = (Decimal("0.8"), Decimal("1.25"))
_EXACT_LIMITS = (Decimal("0.99"), Decimal("1.01"))


def _judge(paid: list[Paid], group: str) -> _Series:
    days, count = [p.txn.posted for p in paid], len(paid)
    every = _premium_every(days) if group == who.INSURANCE else _every(days)
    mandate, steady = paid[-1].mandate, _steady(paid)
    if every is not None:
        # A standing instruction repeats by itself, so two payments prove it. So does a premium paid
        # again half a year or a year later.
        long = every.months >= 6
        enough = 2 if (mandate and steady) or (group == who.INSURANCE and long) else 3
        if long and group in (who.HELP, who.OTHER):
            enough = 4
        if count >= enough and (steady or group in (who.RENT, who.INSURANCE)):
            return _Series(paid, group, _SURE, every)
        if count == 2 and steady and paid[-1].amount >= _MIN_MAYBE and not (long and group in (who.HELP, who.OTHER)):
            return _Series(paid, group, _MAYBE, every, TOO_FEW)
    if group == who.INSURANCE and paid[-1].amount >= _MIN_MAYBE:
        return _Series(paid, group, _MAYBE, MONTHLY if mandate and count == 1 else YEARLY, TOO_FEW)
    if count == 1 and mandate and group in (who.LOAN, who.SUBSCRIPTIONS):
        return _Series(paid, group, _MAYBE, MONTHLY, TOO_FEW)
    return _Series(paid, group, _NO, None)


def _by_month(paid: Iterable[Paid]) -> dict[date, list[Paid]]:
    months: dict[date, list[Paid]] = defaultdict(list)
    for p in paid:
        months[month_start(p.txn.posted)].append(p)
    return months


def _full_months(today: date, count: int) -> list[date]:
    return [add_months(month_start(today), -n) for n in range(1, count + 1)]


def _often(paid: list[Paid], group: str, book: BankBook, today: date) -> _Series | None:
    """Someone paid in most months, for changing amounts or several times: help, milk, power."""
    if not paid:
        return None
    accounts = {p.txn.account.id for p in paid}
    known = [
        m for m in _full_months(today, _RECENT_MONTHS)
        if any(covers(book.coverage, {a}, m, month_end(m)) for a in accounts)
    ]
    seen = _by_month(paid)
    hits = sum(m in seen for m in known)
    end = max((c.end for c in book.coverage if c.account_id in accounts), default=today)
    if hits < 3 or hits * 3 < len(known) * 2 or (min(end, today) - paid[-1].txn.posted).days > MONTHLY.over:
        return None
    return _Series(paid, group, _SURE, MONTHLY, summed=True)


def _of_payee(paid: list[Paid], book: BankBook, today: date) -> list[_Series]:
    """Every series with one payee, and what is left of its payments."""
    group = Counter(p.group for p in paid[-12:]).most_common(1)[0][0]
    if who.is_grocer(paid[-1]):
        often = _often(paid, group, book, today)
        return [often or _Series(paid, group, _NO, None)]
    if group == who.BILLS and len(paid) >= 3 and not _steady(paid) and (every := _every([p.txn.posted for p in paid])):
        # One bill whose amount changes. Months that happen to cost the same aren't another one.
        return [_Series(paid, group, _SURE, every)]
    low, high = _LIMITS.get(group, _USUAL_LIMITS)
    recent = [p for p in paid if (paid[-1].txn.posted - p.txn.posted).days <= YEARLY.days]
    crowded = group in (who.HELP, who.OTHER) and len(recent) > 2 * len(_by_month(recent))
    if crowded:
        # Paid every few days: amounts that are only nearly the same say nothing.
        low, high = _EXACT_LIMITS
    chains = _joined(_chains(paid, low, high), low, high)
    series = [_judge(part, group) for c in chains for part in _without_breaks(c)]
    if crowded:
        for s in series:
            if s.every is not MONTHLY or len(s.paid) < _CROWDED_MIN:
                s.verdict = _NO
        if group == who.OTHER and _alike(recent) and (often := _often(paid, group, book, today)):
            return [often]
    if group in (who.HELP, who.OTHER, who.SUBSCRIPTIONS):
        series = _twice_a_month(series)
    if group not in (who.BILLS, who.HELP):
        return series
    if group == who.HELP and any(s.verdict == _SURE and _is_current(s, today) for s in series):
        return series
    # What no fixed amount explains may still come every month or quarter, as a power bill does.
    rest = sorted((p for s in series if s.verdict != _SURE for p in s.paid), key=lambda p: (p.txn.posted, p.txn.id))
    every = _every([p.txn.posted for p in rest]) if group == who.BILLS and len(rest) >= 3 else None
    found = _Series(rest, group, _SURE, every) if every else _often(rest, group, book, today)
    return series if found is None else [*(s for s in series if s.verdict == _SURE), found]


def _alike(paid: list[Paid]) -> bool:
    """Nearly the same amount each time, as for a delivery that comes every few days."""
    usual = median(p.amount for p in paid)
    return sum(abs(p.amount - usual) * 100 <= usual * 15 for p in paid) * 10 >= len(paid) * 7


def _is_current(s: _Series, today: date) -> bool:
    return s.every is not None and (today - s.paid[-1].txn.posted).days <= s.every.days + s.every.over


def _twice_a_month(series: list[_Series]) -> list[_Series]:
    """One person paid the same amount twice a month is one item, not two."""
    out: list[_Series] = []
    for s in series:
        twin = next(
            (
                o for o in out
                if s.verdict == o.verdict == _SURE and s.every is o.every is MONTHLY
                and _near(s.paid[-1].amount, o.paid[-1].amount)
                and abs((s.paid[-1].txn.posted - o.paid[-1].txn.posted).days) <= MONTHLY.over
            ),
            None,
        )
        if twin is None:
            out.append(s)
        else:
            twin.paid = sorted([*twin.paid, *s.paid], key=lambda p: (p.txn.posted, p.txn.id))
            twin.summed = True
    return out


def _policies(paid: list[Paid]) -> list[_Series]:
    """One insurer can have several policies, told apart by their premiums."""
    by_payee: dict[str, list[Paid]] = defaultdict(list)
    for p in who.insurer_known(paid):
        by_payee[p.payee].append(p)
    low, high = _LIMITS[who.INSURANCE]
    out: list[list[Paid]] = []
    for chain in sorted(
        (c for ps in by_payee.values() for c in _chains(ps, low, high)), key=lambda c: (c[0].txn.posted, c[0].txn.id)
    ):
        first = chain[0]
        for other in out:
            last = other[-1]
            # Health cover can rise a lot. It is the same policy when no other with this insurer is due then.
            if (
                first.payee == last.payee and 1 < first.amount / last.amount <= _MOST_RISE
                and abs((first.txn.posted - last.txn.posted).days - YEARLY.days) <= MONTHLY.days
                and sum(abs((p.txn.posted - first.txn.posted).days) <= MONTHLY.days for p in by_payee[first.payee]) == 1
            ):
                other += chain
                break
        else:
            out.append(list(chain))
    return [_judge(c, who.INSURANCE) for c in out]


def _family_key(t: Txn) -> tuple[str, str | None, str]:
    return t.account.owner_id, t.other_owner, t.party.payee


def _to_own_account(book: BankBook) -> list[_Series]:
    """The same amount every month to a person's own account elsewhere: perhaps an EMI taken there."""
    pools: dict[tuple[str, str | None, str], list[Paid]] = defaultdict(list)
    for t in book.txns:
        if t.debit and t.category == cat.FAMILY and t.pair_id is None and t.other_owner == t.account.owner_id:
            pools[_family_key(t)].append(Paid(t, t.party.payee, who.LOAN))
    out = []
    for paid in pools.values():
        for chain in _joined(_chains(paid, *_LIMITS[who.LOAN]), *_LIMITS[who.LOAN]):
            s = _judge(chain, who.LOAN)
            if s.verdict == _SURE and s.every is MONTHLY and len(chain) >= 4:
                s.verdict, s.why = _MAYBE, OWN_ACCOUNT
                out.append(s)
    return out


def _answered(book: BankBook, series: list[_Series], paid: list[Paid], anchor: Txn, today: date) -> _Series:
    """The series a person's answer is about, made when nothing was found by itself."""
    known = {p.txn.id: p for p in paid}
    found = next((s for s in series if any(p.txn.id == anchor.id for p in s.paid)), None)
    if found is not None and found.verdict != _NO:
        return found
    if anchor.id not in known:
        # A family transfer: only the ones like it, as the same person gets other money too.
        low, high = _LIMITS[who.LOAN]
        pool = [
            Paid(t, t.party.payee, who.OTHER) for t in book.txns
            if t.debit and t.category == cat.FAMILY and _family_key(t) == _family_key(anchor)
            and low <= t.debit / anchor.debit <= high
        ]
        made = _Series(pool, who.OTHER, _NO, None)
    else:
        payee = known[anchor.id].payee
        mine = [p for p in paid if p.payee == payee]
        loose = [p for p in mine if any(p in s.paid for s in series if s.verdict == _NO)]
        often = _often(loose, who.OTHER, book, today)
        if often and len(loose) > len(_by_month(loose)) and any(p.txn.id == anchor.id for p in loose):
            made = often
        else:
            made = found or _Series([known[anchor.id]], who.OTHER, _NO, None)
    if made is not found:
        ids = {p.txn.id for p in made.paid}
        for s in series:
            s.paid = [p for p in s.paid if p.txn.id not in ids]
        series[:] = [s for s in series if s.paid]
        series.append(made)
    return made


# --- Items -----------------------------------------------------------------------------------


def _changes(amounts: Sequence[Decimal]) -> bool:
    """Whether the amount is another one nearly every time, rather than having risen once."""
    recent = amounts[-7:]
    moved = sum(abs(a - b) > Decimal("0.02") * max(a, b) for a, b in zip(recent, recent[1:], strict=False))
    return moved >= 2 and moved * 2 > len(recent) - 1


def _usual(amounts: Sequence[Decimal]) -> list[Decimal]:
    most = median(amounts) * _UNUSUAL_TIMES
    return [a for a in amounts if a <= most]


def _average(s: _Series, book: BankBook, today: date) -> Decimal | None:
    if s.summed:
        accounts = {p.txn.account.id for p in s.paid}
        began = month_start(s.paid[0].txn.posted)
        months = [
            m for m in _full_months(today, _RECENT_MONTHS)
            if m >= began and any(covers(book.coverage, {a}, m, month_end(m)) for a in accounts)
        ]
        inside = _usual([p.amount for p in s.paid if month_start(p.txn.posted) in months] or [ZERO])
        return sum(inside, ZERO) / len(months) if months and any(inside) else s.paid[-1].amount
    if not _changes([p.amount for p in s.paid]) or s.group in (who.RENT, who.LOAN, who.INSURANCE):
        return None
    since = add_months(s.paid[-1].txn.posted, -_YEAR_MONTHS)
    year = _usual([p.amount for p in s.paid if p.txn.posted > since])
    return sum(year, ZERO) / len(year)


def _next(s: _Series, every: Every) -> date:
    """The usual day of the month, one period after the last payment."""
    last = s.paid[-1].txn.posted
    due = add_months(last, every.months)
    if every is not MONTHLY:
        return due
    # Of two payments the newer says more: a first one is often late.
    usual = int(median(p.txn.posted.day for p in s.paid[-6:])) if len(s.paid) > 2 else last.day
    first = month_start(due)
    days = [min(m.replace(day=1) + timedelta(days=usual - 1), month_end(m)) for m in (add_months(first, n) for n in (-1, 0, 1))]
    return min(days, key=lambda d: abs((d - due).days))


def _standing(book: BankBook, s: _Series, every: Every, due: date, today: date) -> tuple[str, date | None]:
    late = due + timedelta(days=every.late)
    if today <= late:
        return ON_TIME, None
    last = s.paid[-1].txn.posted
    accounts = {p.txn.account.id for p in s.paid[-6:]}
    ends = [
        max((c.end for c in book.coverage if c.account_id == a and c.end >= last), default=last) for a in accounts
    ]
    if today > due + timedelta(days=every.over) and all(e >= due + timedelta(days=every.over) for e in ends):
        return STOPPED, None
    if all(covers(book.coverage, {a}, min(due, late), late) for a in accounts):
        return MISSED, None
    return NO_STATEMENT, min(ends)


_ACRONYMS = {"HDFC", "SBI", "ICICI", "IDFC", "LLC", "BSES", "BESCOM"}


def _label(s: _Series, labels: Mapping[str, str]) -> str:
    last = s.paid[-1]
    if last.txn.category == cat.FAMILY:
        bank = bank_name(last.txn.party.bank)
        name = labels.get(last.txn.other_owner or "", "") or last.txn.party.name.title()
        return f"To {name}" + (f", {bank}" if bank else "")
    if who.is_public(last.payee) or not last.payee:
        return last.payee or "Insurance"
    names = [p.txn.party.name.strip() for p in s.paid if p.txn.party.name]
    longest = max(names, key=len, default=last.payee)
    if not any(c.isalpha() for c in longest):
        return f"UPI ••{longest[-4:]}"
    return " ".join(w if w in _ACRONYMS else w.title() for w in longest.split()) if longest.isupper() else longest


def _item(book: BankBook, s: _Series, every: Every, today: date, labels: Mapping[str, str]) -> Item:
    last = s.paid[-1].txn
    due = last.posted + timedelta(days=every.days) if s.summed else _next(s, every)
    standing, end = _standing(book, s, every, due, today)
    payers = Counter(p.txn.account.owner_id for p in s.paid[-6:])
    most = max(payers.values())
    owner = next(p.txn.account.owner_id for p in reversed(s.paid) if payers[p.txn.account.owner_id] == most)
    name = _label(s, labels)
    return Item(
        id=last.id, name=name, group=s.group,
        kind=who.insurance_kind(name, (p.txn.narration for p in s.paid)) if s.group == who.INSURANCE else "",
        every=every, latest=last.debit, average=_average(s, book, today), summed=s.summed,
        first=s.paid[0].txn.posted, last=last.posted,
        next=None if s.summed or standing == STOPPED else due,
        standing=standing, statements_end=end, owner_id=owner, last_owner_id=last.account.owner_id,
        confirmed=s.confirmed, why=s.why,
        card_since=standing == STOPPED and any(
            t.category == "card_payment" and t.debit and t.posted > last.posted and t.account.owner_id == owner
            for t in book.txns
        ),
        payments=[p.txn for p in reversed(s.paid)],
    )


@dataclass(slots=True)
class Found:
    """Everything that repeats in the family's accounts. Largest yearly cost first."""

    items: list[Item] = field(default_factory=list)
    maybe: list[Item] = field(default_factory=list)
    # Those of the last two years, newest first.
    stopped: list[Item] = field(default_factory=list)
    # What a person said doesn't repeat, so that they can take it back.
    dismissed: list[Item] = field(default_factory=list)


def find_recurring(book: BankBook, answers: Mapping[int, RecurringAnswer], today: date) -> Found:
    """`book` needs its categories. `answers` are the person's own, by payment."""
    paid = who.repeatable([t for t in book.txns if t.posted <= today])
    by_payee: dict[str, list[Paid]] = defaultdict(list)
    for p in paid:
        if p.group != who.INSURANCE:
            by_payee[p.payee].append(p)
    series = _policies([p for p in paid if p.group == who.INSURANCE])
    for ps in by_payee.values():
        series += _of_payee(ps, book, today)
    series += _to_own_account(book)

    txns = book.by_id()
    dismissed: list[_Series] = []
    # The newest answer about a series wins.
    for txn_id, answer in sorted(answers.items(), key=lambda a: a[1].chosen_at):
        anchor = txns.get(txn_id)
        if anchor is None or not can_repeat(anchor):
            continue
        s = _answered(book, series, paid, anchor, today)
        if answer.kind == NOT_RECURRING:
            dismissed.append(s)
            continue
        if s in dismissed:
            dismissed.remove(s)
        s.group, s.verdict, s.confirmed, s.why = answer.kind, _SURE, True, ""
        s.every = EVERY.get(answer.every, s.every or MONTHLY)
        s.summed = s.summed and s.every is MONTHLY

    found = Found()
    labels = {a.owner_id: a.owner_label for a in book.accounts} | book.family.labels
    for s in series:
        if s in dismissed:
            found.dismissed.append(_item(book, s, s.every or MONTHLY, today, labels))
            continue
        if s.verdict == _NO or s.every is None:
            continue
        if not s.confirmed and s.verdict == _SURE and who.is_kin(s.paid[-1].payee):
            s.verdict, s.why = _MAYBE, MAYBE_FAMILY
        elif not s.confirmed and s.verdict == _SURE and s.group == who.OTHER and not who.is_grocer(s.paid[-1]):
            s.verdict, s.why = _MAYBE, UNCLEAR
        item = _item(book, s, s.every, today, labels)
        too_old = (today - item.last).days > s.every.days + s.every.over
        if s.verdict == _MAYBE:
            if item.standing != STOPPED and not too_old:
                found.maybe.append(item)
        elif item.standing == STOPPED:
            found.stopped.append(item)
        elif too_old:
            # Whether it goes on can't be told, so it isn't counted.
            item.why = OLD_STATEMENT
            found.maybe.append(item)
        else:
            found.items.append(item)
    # A payee whose amount rose isn't also one that stopped.
    going = {(i.name, i.group) for i in found.items}
    since = add_months(today, -2 * _YEAR_MONTHS)
    found.stopped = [
        i for i in found.stopped
        if i.last >= since and (i.confirmed or i.group in who.COMMITTED or (i.name, i.group) not in going)
    ]
    for items in (found.items, found.maybe):
        items.sort(key=lambda i: (-i.yearly, i.id))
    found.stopped.sort(key=lambda i: (i.last, i.id), reverse=True)
    return found


def can_repeat(t: Txn) -> bool:
    """Whether a person may call it recurring. A family transfer may be an EMI in disguise."""
    return bool(t.debit) and (t.category == cat.FAMILY or t.category not in who.NEVER)


# --- What it adds up to ------------------------------------------------------------------------


@dataclass(slots=True)
class Cost:
    yearly: Decimal = ZERO
    count: int = 0

    @property
    def monthly(self) -> Decimal:
        return self.yearly / _YEAR_MONTHS

    def add(self, item: Item) -> None:
        self.yearly += item.yearly
        self.count += 1


@dataclass(slots=True)
class DueMonth:
    month: date
    by_group: dict[str, Decimal] = field(default_factory=dict)
    # What isn't paid every month, with its day.
    dues: list[tuple[date, Item]] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum(self.by_group.values(), ZERO)


@dataclass(slots=True)
class CardSpending:
    """Card bills hide what was bought with the card, which may repeat too."""

    monthly: Decimal
    months: int


@dataclass(slots=True)
class Floor:
    """The least a month costs, for one person or the family."""

    total: Cost = field(default_factory=Cost)
    committed: Cost = field(default_factory=Cost)
    regular: Cost = field(default_factory=Cost)
    by_group: dict[str, Cost] = field(default_factory=dict)
    by_owner: dict[str, Cost] = field(default_factory=dict)
    months: list[DueMonth] = field(default_factory=list)
    card: CardSpending | None = None


def work_out_floor(book: BankBook, items: Sequence[Item], owner: str | None, today: date) -> Floor:
    """`items` are the current ones of `owner`, or everyone's."""
    floor = Floor(card=_card_spending(book, owner, today), months=_months(items, today))
    for item in items:
        for cost in (
            floor.total, floor.committed if item.committed else floor.regular,
            floor.by_group.setdefault(item.group, Cost()), floor.by_owner.setdefault(item.owner_id, Cost()),
        ):
            cost.add(item)
    return floor


def _months(items: Iterable[Item], today: date) -> list[DueMonth]:
    """This month and the next eleven. One that is overdue is due now."""
    first = month_start(today)
    months = {add_months(first, n): DueMonth(add_months(first, n)) for n in range(_YEAR_MONTHS)}
    for item in items:
        if item.every is MONTHLY:
            for m in months.values():
                m.by_group[item.group] = m.by_group.get(item.group, ZERO) + item.amount
            continue
        if item.next is None:
            continue
        days = [add_months(item.next, n) for n in range(0, _YEAR_MONTHS, item.every.months)]
        if item.next < first:
            days = [today, *days[1:]]
        # Already paid this month: it is still part of what the month costs.
        if item.last >= first:
            days.insert(0, item.last)
        for day in days:
            if m := months.get(month_start(day)):
                m.by_group[item.group] = m.by_group.get(item.group, ZERO) + item.amount
                m.dues.append((day, item))
    for m in months.values():
        m.dues.sort(key=lambda d: (d[0], d[1].id))
    return list(months.values())


def _card_spending(book: BankBook, owner: str | None, today: date) -> CardSpending | None:
    bills = [
        t for t in book.txns
        if t.debit and t.category == "card_payment" and (not owner or t.account.owner_id == owner)
    ]
    accounts = {t.account.id for t in bills}
    months = {
        m for m in _full_months(today, _YEAR_MONTHS)
        if all(covers(book.coverage, {a}, m, month_end(m)) for a in accounts)
    }
    if not bills or not months:
        return None
    paid = sum((t.debit for t in bills if month_start(t.posted) in months), ZERO)
    return CardSpending(paid / len(months), len(months)) if paid else None
