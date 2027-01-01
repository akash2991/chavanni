"""How each payment on a loan divides into interest and principal.

By the day, interest grows on the principal from payment to payment. By the month ("monthly rest", as most
Indian home loans), a payment pays for the month before it: that month's opening principal x the rate / 12.
Either way a payment pays the interest first, and unpaid interest earns none itself.

Interest that isn't due yet is never part of what is owed: a lender's own balance leaves it out too. By the
day, it is due after a month without a payment.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol

from chavanni.core.clock import add_months
from chavanni.core.ledger.models import HUNDRED, ZERO

_DAYS_IN_YEAR = 365
_MONTHS_IN_YEAR = 12
# No loan runs longer, so a plan that does never ends.
MOST_MONTHS = 600


class Rates(Protocol):
    """The terms of a loan, as far as its interest goes."""

    @property
    def start(self) -> date | None: ...
    def rate_on(self, day: date) -> Decimal | None: ...
    def rate_changes(self, after: date, before: date) -> list[date]: ...


class Payment(Protocol):
    @property
    def day(self) -> date: ...
    @property
    def amount(self) -> Decimal: ...


@dataclass(frozen=True, slots=True)
class Divided:
    """One payment, or one year's. What is over after the last of the principal is in neither part."""

    day: date
    interest: Decimal
    principal: Decimal


@dataclass(slots=True)
class Account:
    """A loan as its payments are taken off."""

    principal: Decimal
    # Interest that is due and wasn't paid.
    unpaid: Decimal = ZERO
    divided: list[Divided] = field(default_factory=list)

    @property
    def owed(self) -> Decimal:
        return (self.principal + self.unpaid).quantize(Decimal("0.01"))

    def pay(self, day: date, amount: Decimal) -> None:
        interest = min(self.unpaid, amount)
        principal = min(self.principal, amount - interest)
        self.unpaid -= interest
        self.principal -= principal
        self.divided.append(Divided(day, interest, principal))


def first_of(day: date) -> date:
    return day.replace(day=1)


def last_of(day: date) -> date:
    return add_months(first_of(day), 1) - timedelta(days=1)


def _rate(terms: Rates, day: date) -> Decimal:
    rate = terms.rate_on(day)
    if rate is None:
        raise ValueError(f"No interest rate for {day}")
    return rate


def by_day(terms: Rates, base: Decimal, since: date, until: date, payments: Iterable[Payment]) -> Account:
    account, last = Account(base), since

    def add_interest(end: date) -> None:
        for a, b in zip(cuts := [last, *terms.rate_changes(last, end), end], cuts[1:], strict=False):
            account.unpaid += account.principal * _rate(terms, a) / HUNDRED * (b - a).days / _DAYS_IN_YEAR

    for p in payments:
        add_interest(p.day)
        last = p.day
        account.pay(p.day, p.amount)
    if add_months(last, 1) <= until:
        add_interest(until)
    return account


def paid_through(terms: Rates, day: date) -> date:
    """The first month that a payment on `day` doesn't pay the interest of. In the month a loan begins,
    that month's own days are paid at once."""
    month = first_of(day)
    return add_months(month, 1) if terms.start is not None and month == first_of(terms.start) else month


def month_interest(terms: Rates, principal: Decimal, month: date) -> Decimal:
    start = terms.start
    if start is not None and start > month and first_of(start) == month:
        # Only the days it was borrowed for.
        days = (last_of(month) - start).days + 1
        return principal * _rate(terms, start) / HUNDRED * days / _DAYS_IN_YEAR
    return principal * _rate(terms, month) / HUNDRED / _MONTHS_IN_YEAR


def by_month(terms: Rates, base: Decimal, month: date, until: date, payments: Iterable[Payment]) -> Account:
    """`month` is the first one whose interest isn't paid yet."""
    account = Account(base)

    def add_interest(before: date) -> None:
        nonlocal month
        while month < before:
            account.unpaid += month_interest(terms, account.principal, month)
            month = add_months(month, 1)

    for p in payments:
        add_interest(paid_through(terms, p.day))
        account.pay(p.day, p.amount)
    # Each month's interest is due in the next one.
    add_interest(add_months(first_of(until), -1))
    return account


def planned(
    principal: Decimal, emi: Decimal, month: date, interest_of: Callable[[Decimal, date], Decimal]
) -> tuple[list[Divided], date] | None:
    """Every EMI still to come, each on the first of the month it is due in, and the last month with
    interest. None when the EMI never pays it off."""
    out: list[Divided] = []
    while principal > 0:
        interest = interest_of(principal, month)
        if emi <= interest or len(out) == MOST_MONTHS:
            return None
        part = min(principal, emi - interest)
        principal -= part
        month = add_months(month, 1)
        out.append(Divided(month, interest, part))
    return out, add_months(month, -1)
