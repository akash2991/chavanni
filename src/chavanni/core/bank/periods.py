"""The days a view of the bank data is for, and the earlier days it can fairly be compared with."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

from chavanni.core.bank.store import BankAccount, Coverage, covers
from chavanni.core.clock import add_months

LATEST = "latest"
THIS_MONTH = "this-month"
LAST_MONTH = "last-month"
ALL = "all"
# Also `month:2025-04`, `fy:2025-26`, and two dates: `2025-04-01..2025-05-15`.
PATTERN = (
    r"^(?:latest|this-month|last-month|all|month:\d{4}-(?:0[1-9]|1[0-2])|fy:\d{4}-\d{2}"
    r"|\d{4}-\d{2}-\d{2}\.\.\d{4}-\d{2}-\d{2})$"
)


class PeriodError(ValueError):
    """The dates can't be a period, in words for the person."""


@dataclass(frozen=True, slots=True)
class Period:
    """Both days included. None at both ends is everything."""

    start: date | None = None
    end: date | None = None

    def has(self, day: date) -> bool:
        return self.start is None or self.end is None or self.start <= day <= self.end


@dataclass(frozen=True, slots=True)
class Comparison:
    """Two like periods, and the accounts whose statements cover both in full."""

    now: Period
    before: Period
    account_ids: frozenset[int]
    left_out: tuple[BankAccount, ...] = ()


@dataclass(frozen=True, slots=True)
class Gap:
    """Days no statement covers. `latest` when it runs up to now rather than between two statements."""

    start: date
    end: date
    latest: bool = False


@dataclass(slots=True)
class MonthCover:
    month: date
    # Accounts that have statements before this month, but none for all of it.
    missing: list[BankAccount] = field(default_factory=list)
    # False when no statement at all covers a day of it, so its totals aren't known.
    known: bool = True


def month_start(day: date) -> date:
    return day.replace(day=1)


def month_end(day: date) -> date:
    return add_months(month_start(day), 1) - timedelta(days=1)


def _month(day: date) -> Period:
    return Period(month_start(day), month_end(day))


def read_period(key: str, accounts: Sequence[BankAccount], coverage: Sequence[Coverage], today: date) -> Period:
    if key == ALL:
        return Period()
    if key == LATEST:
        return latest_full_month(accounts, coverage) or _month(today)
    if key == THIS_MONTH:
        return _month(today)
    if key == LAST_MONTH:
        return _month(add_months(today, -1))
    try:
        if key.startswith("month:"):
            return _month(date.fromisoformat(f"{key[6:]}-01"))
        if key.startswith("fy:"):
            year = int(key[3:7])
            return Period(date(year, 4, 1), date(year + 1, 3, 31))
        first, _, last = key.partition("..")
        start, end = date.fromisoformat(first), date.fromisoformat(last)
    except ValueError as exc:
        raise PeriodError("These dates don't exist.") from exc
    if start > end:
        raise PeriodError("The first day must be before the last day.")
    return Period(start, end)


def _of(accounts: Iterable[BankAccount], coverage: Iterable[Coverage]) -> list[Coverage]:
    ids = {a.id for a in accounts}
    return [c for c in coverage if c.account_id in ids]


def latest_full_month(accounts: Sequence[BankAccount], coverage: Sequence[Coverage]) -> Period | None:
    """The newest month that every account's statements cover, else the one that most of them do."""
    mine = _of(accounts, coverage)
    if not mine:
        return None
    day, first = month_start(max(c.end for c in mine)), min(c.start for c in mine)
    best, most = None, 0
    while day >= month_start(first):
        full = sum(covers(mine, {a.id}, day, month_end(day)) for a in accounts)
        if full > most:
            best, most = _month(day), full
        if most == len(accounts):
            break
        day = add_months(day, -1)
    return best or _month(max(c.end for c in mine))


def compare(
    period: Period, accounts: Sequence[BankAccount], coverage: Sequence[Coverage], *, yearly: bool
) -> Comparison | None:
    """The period before this one, of the same length, for the accounts that have both.

    A financial year that isn't over is compared up to its last month with statements. None when
    there is nothing before, or no account covers both.
    """
    mine = _of(accounts, coverage)
    if period.start is None or period.end is None or not mine:
        return None
    start, end, newest = period.start, period.end, max(c.end for c in mine)
    if end > newest:
        end = newest if newest == month_end(newest) else month_start(newest) - timedelta(days=1)
        if not yearly or end < start:
            return None
    if start == month_start(start) and end == month_end(end):
        months = 12 if yearly else (end.year - start.year) * 12 + end.month - start.month + 1
        before = Period(add_months(start, -months), month_end(add_months(month_start(end), -months)))
    else:
        before = Period(start - (end - start) - timedelta(days=1), start - timedelta(days=1))
    assert before.start is not None and before.end is not None
    both = frozenset(
        a.id for a in accounts
        if covers(mine, {a.id}, start, end) and covers(mine, {a.id}, before.start, before.end)
    )
    if not both:
        return None
    return Comparison(Period(start, end), before, both, tuple(a for a in accounts if a.id not in both))


def gaps(spans: Sequence[Coverage], today: date) -> list[Gap]:
    """What to download for one account: days between its statements, and whole months since the last."""
    found = [
        Gap(a.end + timedelta(days=1), b.start - timedelta(days=1))
        for a, b in zip(spans, spans[1:], strict=False)
    ]
    over = month_start(today) - timedelta(days=1)
    if spans and spans[-1].end < over:
        found.append(Gap(spans[-1].end + timedelta(days=1), over, latest=True))
    return found


def months_covered(accounts: Sequence[BankAccount], coverage: Sequence[Coverage]) -> list[MonthCover]:
    """Every month from the first statement to the last, without a break."""
    mine = _of(accounts, coverage)
    if not mine:
        return []
    begun = {a.id: min((c.start for c in mine if c.account_id == a.id), default=None) for a in accounts}
    day, last = month_start(min(c.start for c in mine)), max(c.end for c in mine)
    found = []
    while day <= last:
        end = month_end(day)
        found.append(
            MonthCover(
                day,
                [
                    a for a in accounts
                    if (first := begun[a.id]) and first <= end and not covers(mine, {a.id}, max(day, first), end)
                ],
                any(c.start <= end and day <= c.end for c in mine),
            )
        )
        day = add_months(day, 1)
    return found
