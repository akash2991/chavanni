"""Fixed deposits still open: when each matures, what comes back then, and the interest they earn."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from chavanni.core.clock import add_months
from chavanni.core.ledger.cash import FIXED_DEPOSIT_KIND, is_summary_deposit
from chavanni.core.ledger.fixed_deposits import deposit_terms
from chavanni.core.ledger.models import ZERO, HoldingSummary, Ledger, ReplayResult

# With a deposit that matures later than this, a bar is a year and not a month.
MONTHS_SHOWN = 18


@dataclass(frozen=True, slots=True)
class OpenDeposit:
    instrument_id: int
    account_id: int
    name: str
    balance: Decimal
    rate_pct: Decimal | None
    matures: date | None
    # What the bank says it will pay, when that is saved.
    projected: Decimal | None

    @property
    def comes_back(self) -> Decimal:
        """What the bank says it will pay, or today's balance when that isn't known."""
        return self.projected or self.balance


@dataclass(frozen=True, slots=True)
class Maturing:
    """What comes back in one month or calendar year."""

    start: date
    amount: Decimal
    count: int


@dataclass(slots=True)
class DepositPlan:
    count: int = 0
    # The next to mature, from today on.
    next_due: OpenDeposit | None = None
    # Weighted by balance, over the deposits whose rate is known.
    average_rate_pct: Decimal | None = None
    without_rate: int = 0
    # In no bar: no maturity date saved, or one that has passed while the deposit is still open.
    undated: int = 0
    overdue: int = 0
    # In a bar at today's balance, as what the bank will pay isn't saved.
    at_balance: int = 0
    by: Literal["month", "year"] = "month"
    periods: list[Maturing] = field(default_factory=list)


def open_deposits(
    ledger: Ledger, replay: ReplayResult, holdings: Sequence[HoldingSummary], pan: str | None
) -> list[OpenDeposit]:
    """One for each account that holds a deposit among `holdings`."""
    names = {h.instrument_id: h.name for h in holdings if h.kind == FIXED_DEPOSIT_KIND}
    found = []
    for (account_id, instrument_id), state in replay.cash_balances.items():
        if instrument_id not in names or state.balance <= ZERO or pan not in (None, state.owner_pan):
            continue
        inst = ledger.instruments[instrument_id]
        terms = state.fd_summary_terms if is_summary_deposit(inst.kind, inst.metadata) else deposit_terms(inst.metadata)
        rate, matures, projected = (terms.get(k) for k in ("rate_pct", "maturity_date", "projected_maturity_value"))
        found.append(
            OpenDeposit(
                instrument_id, account_id, names[instrument_id], state.balance,
                rate_pct=Decimal(rate) if rate else None,
                matures=date.fromisoformat(matures) if matures else None,
                projected=Decimal(projected) if projected else None,
            )
        )
    return found


def deposit_plan(deposits: Sequence[OpenDeposit], today: date) -> DepositPlan:
    dated = sorted(
        ((d.matures, d) for d in deposits if d.matures is not None and d.matures >= today), key=lambda x: x[0]
    )
    rated = [(d.balance, d.rate_pct) for d in deposits if d.rate_pct is not None]
    undated = sum(d.matures is None for d in deposits)
    plan = DepositPlan(
        count=len(deposits),
        next_due=dated[0][1] if dated else None,
        average_rate_pct=sum((b * r for b, r in rated), ZERO) / sum((b for b, _r in rated), ZERO) if rated else None,
        without_rate=len(deposits) - len(rated),
        undated=undated,
        overdue=len(deposits) - undated - len(dated),
        at_balance=sum(d.projected is None for _day, d in dated),
    )
    if not dated:
        return plan
    last = dated[-1][0]
    if last >= add_months(today.replace(day=1), MONTHS_SHOWN):
        plan.by = "year"
    step = 12 if plan.by == "year" else 1

    def start_of(day: date) -> date:
        return date(day.year, 1, 1) if plan.by == "year" else day.replace(day=1)

    start = start_of(today)
    while start <= last:
        due = [d.comes_back for day, d in dated if start_of(day) == start]
        plan.periods.append(Maturing(start, sum(due, ZERO), len(due)))
        start = add_months(start, step)
    return plan
