"""How a loan with interest is being repaid: principal and interest so far, and the plan from here."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from functools import partial

from chavanni.core.clock import add_months
from chavanni.core.ledger.models import ZERO
from chavanni.core.loans.owed import BORROWED, CLOSED, Loan, LoanTerms
from chavanni.core.loans.schedule import Divided, first_of, last_of, month_interest, planned

# A lender rounds, and charges for days differently, so its balance can differ from ours by this part of what was
# paid. A larger difference means that payments are missing here.
_LENDER_DIFFERS = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class RepaidYear:
    year: int
    interest: Decimal = ZERO
    principal: Decimal = ZERO
    planned_interest: Decimal = ZERO
    planned_principal: Decimal = ZERO


@dataclass(frozen=True, slots=True)
class Repayment:
    # Both None when the amount borrowed isn't known, or a payment can be missing here.
    principal_repaid: Decimal | None
    interest_paid: Decimal | None
    # The last month with interest, at today's rate and EMI. None without an EMI, or one that never ends it.
    ends: date | None
    # What `ends` was when the loan began.
    first_ends: date | None
    years: tuple[RepaidYear, ...]

    @property
    def months_later(self) -> int | None:
        a, b = self.first_ends, self.ends
        return None if a is None or b is None else (b.year - a.year) * 12 + b.month - a.month


def repayment_of(loan: Loan, day: date) -> Repayment | None:
    """None for a loan without interest, one that is closed, or when its rate or what is owed isn't known."""
    terms, now = loan.terms, loan.owed(day)
    if terms.start is None or now is None or now.how == CLOSED or now.as_of is None or not terms.rate_on(day):
        return None
    left, all_known = now.amount, now.not_taken_off == 0
    history = _history(loan, now.as_of)
    plan = None
    if terms.emi is not None:
        month = loan.next_month(now.as_of, began=now.how == BORROWED)
        # The days of a broken first month are paid for apart from the EMIs.
        month = max(month, _first_month(terms.start))
        if terms.rate_on(month) is not None:
            plan = planned(left, terms.emi, month, partial(month_interest, terms))
    return Repayment(
        principal_repaid=terms.amount - left if terms.amount is not None and all_known else None,
        interest_paid=sum((p.interest for p in history), ZERO) if history is not None and all_known else None,
        ends=last_of(plan[1]) if plan else None, first_ends=_first_end(terms),
        years=_years(history or (), plan[0] if plan else ()),
    )


def _first_month(start: date) -> date:
    return start if start.day == 1 else add_months(first_of(start), 1)


def _first_end(terms: LoanTerms) -> date | None:
    if terms.start is None:
        return None
    first = _first_month(terms.start)
    if terms.term_months is not None:
        return last_of(add_months(first, terms.term_months - 1))
    rate = terms.rate_on(terms.start)
    if terms.emi is None or terms.amount is None or rate is None:
        return None
    unchanged = replace(terms, rate=rate, rates=())
    plan = planned(terms.amount, terms.emi, first, partial(month_interest, unchanged))
    return last_of(plan[1]) if plan else None


def _history(loan: Loan, until: date) -> list[Divided] | None:
    """Every payment up to that day. None when some can be missing. Where the lender's own balance
    differs a little, the lender's is right."""
    terms = loan.terms
    if terms.start is None or terms.amount is None:
        return None
    out: list[Divided] = []
    start, base, began = terms.start, terms.amount, True
    for on, balance in loan.balances:
        if not start < on <= until:
            continue
        if not loan.has_rate(start):
            return None
        account = loan.account(start, base, on, began=began)
        more = account.principal - balance
        if abs(more) > sum((p.interest + p.principal for p in account.divided), ZERO) * _LENDER_DIFFERS:
            return None
        out += account.divided
        if more:
            out[-1] = replace(out[-1], interest=out[-1].interest - more, principal=out[-1].principal + more)
        start, base, began = on, balance, False
    if until == start:
        return out
    return [*out, *loan.account(start, base, until, began=began).divided] if loan.has_rate(start) else None


def _years(paid: Iterable[Divided], plan: Iterable[Divided]) -> tuple[RepaidYear, ...]:
    years: dict[int, RepaidYear] = defaultdict(lambda: RepaidYear(0))
    for p in paid:
        y = years[p.day.year]
        years[p.day.year] = replace(y, interest=y.interest + p.interest, principal=y.principal + p.principal)
    for p in plan:
        y = years[p.day.year]
        years[p.day.year] = replace(
            y, planned_interest=y.planned_interest + p.interest, planned_principal=y.planned_principal + p.principal
        )
    return tuple(replace(y, year=year) for year, y in sorted(years.items()))
