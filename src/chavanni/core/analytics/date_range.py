"""The days a panel on screen covers, by the same rules as the net worth chart's periods."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from chavanni.core.analytics.overview import period_start

PERIOD_PATTERN = r"^(?:1M|6M|1Y|5Y|FY|CY|ALL)$"


@dataclass(frozen=True, slots=True)
class DateRange:
    """Both days included. Without a `start` there is no first day."""

    period: str
    start: date | None
    end: date

    def has(self, day: date) -> bool:
        return day <= self.end and (self.start is None or day >= self.start)

    def first(self, days: Iterable[date]) -> date | None:
        """The first of `days` up to the end, also before the start: where a panel's data begins."""
        return min((d for d in days if d <= self.end), default=None)


def date_range(period: str, today: date) -> DateRange:
    return DateRange(period, None if period == "ALL" else period_start(period, today), today)
