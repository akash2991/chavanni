"""Sums of dated rows by person and by Indian financial year."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Protocol

from chavanni.core.analytics.date_range import DateRange
from chavanni.core.clock import indian_fy
from chavanni.core.ledger.models import ZERO


class Sums[T](Protocol):
    def add(self, row: T) -> None: ...


@dataclass(slots=True)
class YearSums[S]:
    fy: str
    total: S
    # By owner PAN; only those with a row in this year.
    people: dict[str | None, S] = field(default_factory=dict)


@dataclass(slots=True)
class Grouped[S]:
    total: S
    people: dict[str | None, S]
    # Every year from the first to the last with a row, newest first: one without any stays in it.
    years: list[YearSums[S]]


@dataclass(slots=True)
class Amount:
    """A sum in the holdings' own currency and in rupees."""

    native: Decimal = ZERO
    _inr: Decimal = ZERO
    # Rows without an exchange rate. The rupee sum isn't known then.
    without_rate: int = 0

    def add(self, native: Decimal, inr: Decimal | None) -> None:
        self.native += native
        if inr is None:
            self.without_rate += 1
        else:
            self._inr += inr

    @property
    def inr(self) -> Decimal | None:
        return None if self.without_rate else self._inr


def years_between(first: date, last: date) -> list[str]:
    """Every financial year from the one `first` is in to the one `last` is in."""
    start = int(indian_fy(first)[:4])
    return [indian_fy(date(y, 4, 1)) for y in range(start, int(indian_fy(last)[:4]) + 1)]


def group_by_year[T, S: Sums](
    rows: Iterable[T],
    new: Callable[[], S],
    *,
    day: Callable[[T], date],
    owner: Callable[[T], str | None],
    last_day: date | None = None,
) -> Grouped[S]:
    """`last_day` adds the years after the last row up to that day."""
    found = sorted(rows, key=day)
    out: Grouped[S] = Grouped(new(), {}, [])
    if not found:
        return out
    years = {
        fy: YearSums(fy, new()) for fy in years_between(day(found[0]), last_day or day(found[-1]))
    }
    for row in found:
        year, who = years[indian_fy(day(row))], owner(row)
        for sums in (
            out.total,
            out.people.setdefault(who, new()),
            year.total,
            year.people.setdefault(who, new()),
        ):
            sums.add(row)
    out.years = list(years.values())[::-1]
    return out


def partial_fy(days: DateRange, first: date | None) -> str | None:
    """The year that the range starts in the middle of, when an earlier row may be left out of it."""
    if days.start is None or first is None or first >= days.start:
        return None
    return None if (days.start.month, days.start.day) == (4, 1) else indian_fy(days.start)
