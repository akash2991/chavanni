"""When fixed deposits mature, what comes back and at what rate."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from chavanni.core.analytics.deposits import OpenDeposit, deposit_plan

TODAY = date(2026, 12, 20)


def deposit(balance: str, matures: str | None, rate: str | None = "7", projected: str | None = None) -> OpenDeposit:
    return OpenDeposit(
        1, 1, "Sample FD", Decimal(balance), Decimal(rate) if rate else None,
        date.fromisoformat(matures) if matures else None, Decimal(projected) if projected else None,
    )


def test_near_deposits_are_shown_by_month_with_the_empty_ones() -> None:
    plan = deposit_plan(
        [deposit("300", "2027-02-10", "8"), deposit("100", "2026-12-20", "6", "110"), deposit("50", "2027-02-01", None, "60")],
        TODAY,
    )
    assert [(p.start, p.amount, p.count) for p in plan.periods] == [
        (date(2026, 12, 1), 110, 1), (date(2027, 1, 1), 0, 0), (date(2027, 2, 1), 360, 2),
    ]
    assert (plan.by, plan.at_balance, plan.without_rate, plan.average_rate_pct) == ("month", 1, 1, Decimal("7.5"))
    assert plan.next_due is not None and plan.next_due.matures == TODAY


def test_a_far_deposit_makes_the_bars_years() -> None:
    assert deposit_plan([deposit("100", "2028-05-31")], TODAY).by == "month"
    plan = deposit_plan([deposit("100", "2028-06-01"), deposit("40", "2027-03-01")], TODAY)
    assert (plan.by, [(p.start.year, p.amount) for p in plan.periods]) == ("year", [(2026, 0), (2027, 40), (2028, 100)])


def test_one_without_a_date_or_past_it_is_counted_and_in_no_bar() -> None:
    plan = deposit_plan([deposit("100", None, None), deposit("70", "2026-12-19", None)], TODAY)
    assert (plan.count, plan.undated, plan.overdue, plan.periods, plan.next_due) == (2, 1, 1, [], None)
    assert plan.average_rate_pct is None
    assert deposit_plan([], TODAY).count == 0
