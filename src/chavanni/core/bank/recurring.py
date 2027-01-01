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
from chavanni.core.bank.book import BankBook, Txn, counted
from chavanni.core.bank.periods import month_end, month_start
from chavanni.core.bank.recurring_payees import Paid
from chavanni.core.bank.store import ENDED, NOT_RECURRING, PAYING, RecurringAnswer, covers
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
        Every("monthly", 1, 30, 9, 10, 45), Every("two_monthly", 2, 61, 12, 14, 60),
        Every("quarterly", 3, 91, 16, 20, 75),
        Every("half_yearly", 6, 182, 30, 30, 120), Every("yearly", 12, 365, 50, 45, 180),
        # At odd times. Its amount is all that was paid in a year.
        Every("irregular", 12, 365, 0, 0, 0),
    )
}
MONTHLY, YEARLY, IRREGULAR = EVERY["monthly"], EVERY["yearly"], EVERY["irregular"]
_REGULAR = tuple(e for e in EVERY.values() if e is not IRREGULAR)

# Where a series stands today.
ON_TIME = "on_time"
MISSED = "missed"
# Its account has no statement for the days that would show the payment.
NO_STATEMENT = "no_statement"
STOPPED = "stopped"
# It no longer shows in the bank, and the person said it is still paid.
UNSEEN = "unseen"

# Why an amount isn't just what the bank shows.
PART_YEAR = "part_year"
TAX_REMOVED = "tax_removed"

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
_SAME_POLICY = Decimal("0.02")
# One policy is never paid twice within this many days, unless that is its rhythm.
_POLICY_DAYS = 140
_MOST_RISE = Decimal("1.6")
# A single payment this many times the usual one is left out of an average.
_UNUSUAL_TIMES = 4
_MIN_MAYBE = Decimal(100)
# Someone paid every few days has some equal amounts a month apart by chance.
_CROWDED_MIN = 6
_RECENT_MONTHS = 6
_YEAR_MONTHS = 12
_YEAR_DAYS = 365
# A year is scaled up only from this many days of statements; a few missing days don't matter.
_HALF_YEAR_DAYS = 182
_FULL_YEAR_DAYS = 350
# How far back a premium the bank no longer shows is still asked about.
_ASK_YEARS = 3
# GST of 18% went off individual life and health cover on this day. LIC's savings plans had far less of it.
_TAX_OFF = date(2025, 9, 22)
_TAX_RATE = Decimal("1.18")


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
    # What a person said about one that the bank no longer shows.
    said: RecurringAnswer | None = None
    # How often it was paid before its payments stopped coming in time.
    was: Every | None = None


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
    # Who it is paid to, as `recurring_payees.py` names them.
    payee: str = ""
    # Used instead of the latest: a year's payments, what a person said, or a premium without its tax.
    known: Decimal | None = None
    estimated: str = ""
    # For one paid at odd times: the payments that count, and the months of the year with statements.
    counted: int = 0
    covered_months: int = _YEAR_MONTHS
    # The month a person says it was last paid, such as 2026-01.
    said_month: str = ""
    # From an insurance policy's own papers: why nothing more is due, else the last day that something is.
    finished: str = ""
    until: date | None = None

    @property
    def amount(self) -> Decimal:
        if self.known is not None:
            return self.known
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
    for e in _REGULAR:
        direct = sum(abs(g - e.days) <= e.drift for g in gaps)
        skipped = sum(any(abs(g - n * e.days) <= e.drift * n for n in (2, 3)) for g in gaps if g > e.days + e.drift)
        # Mostly missed isn't a rhythm: gaps of any length are near some number of months.
        if direct > most and direct * 2 >= len(gaps) and (direct + skipped) * 10 >= len(gaps) * 7:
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
    """Premiums are often paid weeks late, or once by card, so gaps far from the usual one are normal.

    One late payment makes a yearly policy look half-yearly once, so yearly wins unless half a year is
    seen more often.
    """
    found = _every(days)
    if found and found.months < 6:
        return found
    gaps = [(b - a).days for a, b in zip(days, days[1:], strict=False)]
    half, year = (sum(abs(g - e.days) <= e.drift for g in gaps) for e in (EVERY["half_yearly"], YEARLY))
    if half or year:
        return YEARLY if year >= half else EVERY["half_yearly"]
    # Longer apart than half a year ever is: some were paid another way, or very late.
    return YEARLY if gaps and min(gaps) > EVERY["half_yearly"].days + EVERY["half_yearly"].drift else None


_LIMITS = {
    who.RENT: (Decimal("0.7"), Decimal("1.45")),
    # An EMI changes little; a bill's own plan too.
    who.LOAN: (Decimal("0.9"), Decimal("1.1")),
    # GST of 18% was taken off premiums in September 2025; a late fee adds a little.
    who.INSURANCE: (Decimal("0.84"), Decimal("1.06")),
}
_EXACT_PREMIUM = (Decimal("0.999"), Decimal("1.001"))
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
        # People and shops are paid far apart by chance.
        chance = every.months not in (1, 3) and group in (*who.PEOPLE, who.OTHER)
        if chance:
            enough = 4
        if count >= enough and (steady or group in (who.RENT, who.INSURANCE)):
            return _Series(paid, group, _SURE, every)
        if count == 2 and steady and paid[-1].amount >= _MIN_MAYBE and not chance:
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
    if paid[-1].payee == who.OTHER_BILLS:
        return [_Series(paid, who.BILLS, _SURE, IRREGULAR)]
    if who.is_grocer(paid[-1]):
        often = _often(paid, group, book, today)
        return [often or _Series(paid, group, _NO, None)]
    if group == who.BILLS and len(paid) >= 3 and not _steady(paid) and (every := _every([p.txn.posted for p in paid])):
        # One bill whose amount changes. Months that happen to cost the same aren't another one.
        return [_Series(paid, group, _SURE, every)]
    low, high = _LIMITS.get(group, _USUAL_LIMITS)
    recent = [p for p in paid if (paid[-1].txn.posted - p.txn.posted).days <= YEARLY.days]
    if paid[-1].txn.category == cat.HOUSE_HELP and (len(recent) > len(_by_month(recent)) or not _steady(paid)):
        # Wages with advances and extras: all of it is what this person costs.
        if often := _often(paid, group, book, today):
            return [often]
    crowded = group in (*who.PEOPLE, who.OTHER) and len(recent) > 2 * len(_by_month(recent))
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
    if group in (*who.PEOPLE, who.OTHER, who.SUBSCRIPTIONS):
        series = _twice_a_month(series)
    if group not in (who.BILLS, *who.PEOPLE):
        return series
    if group in who.PEOPLE and any(s.verdict == _SURE and _is_current(s, today) for s in series):
        return series
    # What no fixed amount explains may still come every month or quarter, as a power bill does.
    rest = sorted((p for s in series if s.verdict != _SURE for p in s.paid), key=lambda p: (p.txn.posted, p.txn.id))
    sure = [s for s in series if s.verdict == _SURE]
    if group == who.BILLS:
        every = _every([p.txn.posted for p in rest]) if len(rest) >= 3 else None
        if sure and every is None:
            # Beside a bill known to repeat, a much larger one is something else, such as a fee.
            rest = [p for p in rest if p.amount <= 2 * max(s.paid[-1].amount for s in sure)]
        return [*sure, *([_Series(rest, group, _SURE, every or IRREGULAR)] if rest else [])]
    often = _often(rest, group, book, today)
    return series if often is None else [*sure, often]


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
    """One insurer can have several policies, told apart by their premiums and the time of year."""
    by_payee: dict[str, list[Paid]] = defaultdict(list)
    known = who.insurer_known(paid)
    # One policy can be paid through several names.
    payees = {p.part: p.payee for p in known if p.part}
    for p in known:
        p.payee = payees.get(p.part, p.payee)
        by_payee[p.payee].append(p)
    out: list[list[Paid]] = []
    for ps in by_payee.values():
        # The very same premium is the same policy, whoever paid it. Then the nearest amounts go together.
        chains = [[p for p in ps if p.part == part] for part in sorted({p.part for p in ps} - {""})]
        chains += _chains([p for p in ps if not p.part], *_EXACT_PREMIUM)
        while True:
            near = [
                (far, i, j) for i, a in enumerate(chains) for j, b in enumerate(chains[:i])
                if (far := _policy_distance(a, b)) is not None
            ]
            if not near:
                break
            _, i, j = min(near)
            chains[j] = _in_order([*chains[j], *chains.pop(i)])
        chains.sort(key=lambda c: (c[0].txn.posted, c[0].txn.id))
        kept: list[list[Paid]] = []
        for chain in chains:
            first = chain[0]
            for other in kept:
                last = other[-1]
                # Health cover can rise a lot. It is the same policy when no other with this insurer is due then.
                if (
                    1 < first.amount / last.amount <= _MOST_RISE
                    # Two relatives can each have their own there.
                    and first.txn.account.owner_id == last.txn.account.owner_id
                    and not _told_apart(chain, other)
                    and abs((first.txn.posted - last.txn.posted).days - YEARLY.days) <= MONTHLY.days
                    and sum(abs((p.txn.posted - first.txn.posted).days) <= MONTHLY.days for p in ps) == 1
                ):
                    other += chain
                    break
            else:
                kept.append(chain)
        out += kept
    return [_judge(c, who.INSURANCE) for c in out]


def _in_order(paid: Iterable[Paid]) -> list[Paid]:
    return sorted(paid, key=lambda p: (p.txn.posted, p.txn.id))


def _told_apart(a: list[Paid], b: list[Paid]) -> bool:
    return len({p.part for p in [*a, *b]} - {""}) > 1


def _policy_distance(a: list[Paid], b: list[Paid]) -> Decimal | None:
    """How far apart two runs of premiums are, or None when they can't be one policy."""
    if _told_apart(a, b):
        return None
    low, high = _LIMITS[who.INSURANCE]
    shared = {p.txn.account.id for p in a} & {p.txn.account.id for p in b}
    ids, far = {p.txn.id for p in a}, ZERO
    both = _in_order([*a, *b])
    for p, q in zip(both, both[1:], strict=False):
        if (p.txn.id in ids) == (q.txn.id in ids):
            continue
        ratio, days = q.amount / p.amount, (q.txn.posted - p.txn.posted).days
        if not low <= ratio <= high or (not shared and abs(ratio - 1) > _SAME_POLICY):
            return None
        if days < _POLICY_DAYS:
            rhythm = next((e for run in (a, b) if len(run) > 2 and (e := _every([x.txn.posted for x in run]))), None)
            if rhythm is None or abs(days - rhythm.days) > rhythm.drift:
                return None
        far = max(far, abs(ratio - 1))
    return far + (0 if shared else 2 * _SAME_POLICY)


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


def _answered(
    book: BankBook, series: list[_Series], paid: list[Paid], anchor: Txn, answer: RecurringAnswer, today: date
) -> _Series:
    """The series a person's answer is about, made when nothing was found by itself."""
    known = {p.txn.id: p for p in paid}
    found = next((s for s in series if any(p.txn.id == anchor.id for p in s.paid)), None)
    if found is not None and found.verdict != _NO:
        if found.every is not IRREGULAR or answer.every in ("", IRREGULAR.key):
            return found
        # One plan among payments at odd times: only the ones like it.
        low, high = _LIMITS.get(answer.kind, _USUAL_LIMITS)
        made = _Series([p for p in found.paid if low <= p.amount / anchor.debit <= high], answer.kind, _NO, None)
    elif anchor.id not in known:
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
    # No statement will show one entered by hand.
    accounts = {p.txn.account.id for p in s.paid[-6:] if p.txn.id > 0}
    if not accounts or s.paid[-1].txn.id < 0:
        return MISSED, None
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


def _in_year(s: _Series, book: BankBook, today: date) -> tuple[list[Paid], int]:
    """The payments of the last year with statements, without a clear one-off, and how many of its days are covered."""
    accounts = {p.txn.account.id for p in s.paid}
    end = min(today, max((c.end for c in book.coverage if c.account_id in accounts), default=today))
    if (today - end).days > _YEAR_DAYS:
        return [], 0
    start = end - timedelta(days=_YEAR_DAYS - 1)
    covered = sum(
        any(c.account_id in accounts and c.start <= day <= c.end for c in book.coverage)
        for day in (start + timedelta(days=n) for n in range(_YEAR_DAYS))
    )
    inside = [p for p in s.paid if start <= p.txn.posted <= end]
    if len(inside) > 2:
        most = median(p.amount for p in inside) * _UNUSUAL_TIMES
        inside = [p for p in inside if p.amount <= most]
    return inside, covered


def _odd_times(item: Item, s: _Series, book: BankBook, today: date) -> Item:
    """What was really paid in a year. A shorter time with statements is scaled up when it is long enough to say."""
    inside, covered = _in_year(s, book, today)
    item.known, item.counted = sum((p.amount for p in inside), ZERO), len(inside)
    item.covered_months = min(_YEAR_MONTHS, round(covered * _YEAR_MONTHS / _YEAR_DAYS))
    if _HALF_YEAR_DAYS <= covered < _FULL_YEAR_DAYS:
        item.known, item.estimated = item.known * _YEAR_DAYS / covered, PART_YEAR
    return item


def _last_known(item: Item, said: RecurringAnswer | None, today: date) -> Item:
    """For one the bank no longer shows: what it costs now, as far as anyone knows."""
    if said and said.amount is not None:
        item.known = said.amount
    elif item.kind in ("Life", "Term", "Medical") and item.last < _TAX_OFF:
        item.known, item.estimated = item.latest / _TAX_RATE, TAX_REMOVED
    if said:
        item.standing, item.statements_end, item.said_month = UNSEEN, None, said.paid_month
        due = date.fromisoformat(f"{said.paid_month}-01") if said.paid_month else item.last
        while due < today:
            due = add_months(due, item.every.months)
        item.next = due
    return item


def _item(book: BankBook, s: _Series, every: Every, today: date, labels: Mapping[str, str]) -> Item:
    last = s.paid[-1].txn
    # What stopped coming in time was due by its old rhythm.
    rhythm = s.was or every
    due = last.posted + timedelta(days=rhythm.days) if s.summed else _next(s, rhythm)
    if every is IRREGULAR:
        standing, end = (MISSED if s.was else ON_TIME), None
    else:
        standing, end = _standing(book, s, every, due, today)
    payers = Counter(p.txn.account.owner_id for p in s.paid[-6:])
    most = max(payers.values())
    owner = next(p.txn.account.owner_id for p in reversed(s.paid) if payers[p.txn.account.owner_id] == most)
    name = _label(s, labels)
    item = Item(
        # An answer is saved for a bank payment, where there is one.
        id=next((p.txn.id for p in reversed(s.paid) if p.txn.id > 0), last.id), name=name, group=s.group,
        kind=who.insurance_kind(name, (p.txn.narration for p in s.paid)) if s.group == who.INSURANCE else "",
        every=every, latest=last.debit, average=_average(s, book, today), summed=s.summed,
        first=s.paid[0].txn.posted, last=last.posted,
        next=None if s.summed or standing == STOPPED or (every is IRREGULAR and not s.was) else due,
        standing=standing, statements_end=end, owner_id=owner, last_owner_id=last.account.owner_id,
        confirmed=s.confirmed, why=s.why,
        card_since=standing in (MISSED, STOPPED) and any(
            t.category == "card_payment" and t.debit and t.posted > last.posted and t.account.owner_id == owner
            for t in counted(book.txns)
        ),
        payments=[p.txn for p in reversed(s.paid)], payee=s.paid[-1].payee,
    )
    return _odd_times(item, s, book, today) if every is IRREGULAR else item


@dataclass(slots=True)
class Found:
    """Everything that repeats in the family's accounts. Largest yearly cost first."""

    items: list[Item] = field(default_factory=list)
    maybe: list[Item] = field(default_factory=list)
    # Premiums and other yearly ones that the bank no longer shows, while this person pays card bills.
    by_card: list[Item] = field(default_factory=list)
    # Those of the last two years, newest first.
    stopped: list[Item] = field(default_factory=list)
    # The other ones that stopped.
    older: list[Item] = field(default_factory=list)
    # What a person said doesn't repeat, so that they can take it back.
    dismissed: list[Item] = field(default_factory=list)


def find_recurring(
    book: BankBook, answers: Mapping[int, RecurringAnswer], today: date, by_hand: Sequence[Txn] = (),
    parts: Mapping[int, str] | None = None, rhythms: Mapping[str, str] | None = None,
) -> Found:
    """`book` needs its categories. `answers` are the person's own, by payment.

    `by_hand` are premiums that no statement shows, with ids below zero. `parts` are
    premiums a person told apart, each with the policy it is of. `rhythms` say how often a policy
    is paid, where that is known.
    """
    every_txn = list(counted(sorted([*book.txns, *by_hand], key=lambda t: t.posted) if by_hand else book.txns))
    paid = who.repeatable([t for t in every_txn if t.posted <= today])
    by_payee: dict[str, list[Paid]] = defaultdict(list)
    for p in paid:
        p.part = (parts or {}).get(p.txn.id, "")
        if p.group != who.INSURANCE:
            by_payee[p.payee].append(p)
    series = _policies([p for p in paid if p.group == who.INSURANCE])
    for s in series:
        if known := EVERY.get((rhythms or {}).get(s.paid[-1].part, "")):
            s.every, s.verdict, s.why = known, _SURE, ""
    _pool_single_bills(by_payee)
    for ps in by_payee.values():
        for s in _of_payee(ps, book, today):
            series += _by_payer(s) if s.every is IRREGULAR else [s]
    series += _to_own_account(book)

    # An answer about a split payment is about the largest part that can repeat.
    txns = {t.id: t for t in sorted(every_txn, key=lambda t: (can_repeat(t), t.debit))}
    dismissed: list[_Series] = []
    # The newest answer about a series wins.
    for txn_id, answer in sorted(answers.items(), key=lambda a: a[1].chosen_at):
        anchor = txns.get(txn_id)
        if anchor is None or not can_repeat(anchor):
            continue
        s = _answered(book, series, paid, anchor, answer, today)
        if answer.kind == NOT_RECURRING:
            dismissed.append(s)
            continue
        if s in dismissed:
            dismissed.remove(s)
        s.group, s.verdict, s.confirmed, s.why = answer.kind, _SURE, True, ""
        s.every = EVERY.get(answer.every, s.every or MONTHLY)
        s.summed = s.summed and s.every is MONTHLY
        # Seen in the bank again since the answer: then the bank says more.
        s.said = answer if answer.unseen and s.paid[-1].txn.posted <= anchor.posted else None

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
        if (
            s.group == who.INSURANCE and s.verdict == _MAYBE and s.every is MONTHLY
            and (today - s.paid[-1].txn.posted).days > MONTHLY.days + MONTHLY.over
        ):
            # Not paid again the next month, so it isn't monthly.
            s.every = YEARLY
        item = _item(book, s, s.every, today, labels)
        if (
            item.standing == STOPPED and s.group == who.BILLS and s.said is None and 1 < s.every.months
            and _in_year(s, book, today)[0] and not _goes_on(s, series, today)
        ):
            # A bill that didn't come this time still cost what was paid in the year.
            s.was, s.every = s.every, IRREGULAR
            item = _item(book, s, s.every, today, labels)
        if s.every is IRREGULAR:
            if item.counted:
                found.items.append(item)
            continue
        if s.said is not None:
            if s.said.unseen == ENDED:
                item.standing, item.next = STOPPED, None
                found.stopped.append(item)
            else:
                found.items.append(_last_known(item, s.said, today))
            continue
        # A premium entered by hand is in no statement, so an old one says nothing.
        by_hand = s.paid[-1].txn.id < 0 and s.every.months >= 6
        too_old = not by_hand and (today - item.last).days > s.every.days + s.every.over
        gone = item.standing == STOPPED or (item.standing == MISSED and s.verdict == _MAYBE)
        if item.latest < _MIN_MAYBE and (gone or s.verdict == _MAYBE):
            continue
        if gone and s.every.months >= 6 and s.why in ("", TOO_FEW) and (s.verdict == _SURE or s.group == who.INSURANCE):
            if item.card_since and item.last >= add_months(today, -_ASK_YEARS * _YEAR_MONTHS):
                found.by_card.append(_last_known(item, None, today))
                continue
            if item.standing == STOPPED:
                found.stopped.append(item)
                continue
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
    stopped = found.stopped
    found.stopped = [
        i for i in stopped
        if _lately(i, today) and (i.confirmed or i.group in who.COMMITTED or (i.name, i.group) not in going)
    ]
    shown = {i.id for i in found.stopped}
    found.older = [i for i in stopped if i.id not in shown]
    for items in (found.items, found.maybe, found.by_card):
        items.sort(key=lambda i: (-i.yearly, i.id))
    found.stopped.sort(key=lambda i: (i.last, i.id), reverse=True)
    return found


def _lately(item: Item, today: date) -> bool:
    return item.last >= add_months(today, -2 * _YEAR_MONTHS)


def finish(found: Found, item: Item, why: str, today: date) -> None:
    """Nothing more is due for this one, so it is counted nowhere and waited for no longer."""
    item.finished = why
    for items in (found.items, found.maybe, found.by_card):
        if item in items:
            items.remove(item)
            # What it costs now was only of interest while it went on.
            item.known, item.estimated = None, ""
            (found.stopped if _lately(item, today) else found.older).append(item)
            found.stopped.sort(key=lambda i: (i.last, i.id), reverse=True)
    if item not in found.dismissed:
        item.standing, item.next, item.statements_end = STOPPED, None, None


def _pool_single_bills(by_payee: dict[str, list[Paid]]) -> None:
    """A bill paid once to someone unknown says nothing alone, so it goes with the other ones like it."""
    for payee, ps in list(by_payee.items()):
        if len(ps) == 1 and ps[0].group == who.BILLS and not who.is_public(payee):
            ps[0].payee = who.OTHER_BILLS
            by_payee[who.OTHER_BILLS] = _in_order([*by_payee[who.OTHER_BILLS], *by_payee.pop(payee)])


def _by_payer(s: _Series) -> list[_Series]:
    """Bills at odd times aren't one bill that relatives share, so each person has their own."""
    owners: dict[str, list[Paid]] = defaultdict(list)
    for p in s.paid:
        owners[p.txn.account.owner_id].append(p)
    return [_Series(ps, s.group, s.verdict, s.every) for ps in owners.values()]


def _goes_on(s: _Series, series: Iterable[_Series], today: date) -> bool:
    """The same bill under another name, paid lately."""
    return any(
        o is not s and o.group == s.group and o.every is s.every and _is_current(o, today)
        and _near(o.paid[-1].amount, s.paid[-1].amount) for o in series
    )


def answer_fault(answer: RecurringAnswer, today: date) -> str:
    """What is wrong with an answer, in words for a person; "" when it can be saved."""
    if answer.kind == NOT_RECURRING:
        return "Nothing else goes with “not recurring”." if answer.every or answer.unseen else ""
    if answer.kind not in who.GROUPS:
        return "This version has no such answer."
    if answer.every not in EVERY:
        return "Say how often it is paid."
    if answer.unseen not in ("", PAYING, ENDED):
        return "This version has no such answer."
    if answer.unseen != PAYING and (answer.amount is not None or answer.paid_month):
        return "An amount and a month go only with “still paying”."
    if answer.unseen == PAYING and answer.every == IRREGULAR.key:
        return "Say how often it is paid."
    if answer.amount is not None and not (answer.amount.is_finite() and answer.amount > 0):
        return "The amount has to be more than zero."
    if answer.paid_month:
        try:
            month = date.fromisoformat(f"{answer.paid_month}-01")
        except ValueError:
            return "Give the month as 2026-01."
        if month > today:
            return "The month it was last paid can't be in the future."
    return ""


def can_repeat(t: Txn) -> bool:
    """Whether a person may call it recurring. A family transfer may be an EMI in disguise."""
    return bool(t.debit) and any(p.category == cat.FAMILY or p.category not in who.NEVER for p in t.counted)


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


def cost_of(items: Iterable[Item]) -> Cost:
    cost = Cost()
    for item in items:
        cost.add(item)
    return cost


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
        if item.every is MONTHLY or item.every is IRREGULAR:
            # One paid at odd times has no known day, so each month has its share.
            for m in months.values():
                if item.until is None or m.month <= item.until:
                    m.by_group[item.group] = m.by_group.get(item.group, ZERO) + item.yearly / _YEAR_MONTHS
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
            if (item.until is None or day <= item.until) and (m := months.get(month_start(day))):
                m.by_group[item.group] = m.by_group.get(item.group, ZERO) + item.amount
                m.dues.append((day, item))
    for m in months.values():
        m.dues.sort(key=lambda d: (d[0], d[1].id))
    return list(months.values())


def _card_spending(book: BankBook, owner: str | None, today: date) -> CardSpending | None:
    bills = [
        t for t in counted(book.txns)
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
