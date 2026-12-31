"""When fixed deposits mature, for our own screens."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.deposits import deposit_plan, open_deposits
from chavanni.core.bank.display import masked
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.routes.portfolio import _scope_holdings

router = APIRouter()


class NextDepositDto(BaseModel):
    instrument_id: int
    name: str
    matures: str
    days: int
    amount: str | None = Field(description="What the bank will pay, or today's balance when that isn't known.")
    amount_known: bool = Field(description="Whether what the bank will pay is saved.")


class MaturingDto(BaseModel):
    period: str = Field(description="A month such as 2027-03, or a calendar year such as 2027.")
    amount: str | None
    count: int


class DepositsResponse(BaseModel):
    count: int = Field(description="Deposits still open.")
    next: NextDepositDto | None
    average_rate_pct: str | None = Field(description="Weighted by balance, over the deposits whose rate is saved.")
    without_rate: int
    undated: int = Field(description="Deposits without a maturity date, in none of the periods.")
    overdue: int = Field(description="Matured, but still open here. In none of the periods.")
    at_balance: int = Field(description="Deposits in `periods` at today's balance: what the bank will pay isn't saved.")
    by: Literal["month", "year"]
    periods: list[MaturingDto] = Field(description="From now to the last to mature, those with nothing due included.")


@router.get("/api/deposits", response_model=DepositsResponse, tags=["portfolio"])
def get_deposits(request: Request, conn: DbDep, pan_id: str | None = Query(default=None)) -> DepositsResponse:
    """When the fixed deposits mature, what comes back then, and their average interest rate."""
    cache = get_ledger_cache(request)
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    ledger = cache.get()
    held = open_deposits(ledger, cache.replay(ledger), _scope_holdings(cache, ledger, pan, "fixed"), pan)
    plan = deposit_plan(held, ledger.as_of)
    due = plan.next_due
    return DepositsResponse(
        count=plan.count,
        next=None if due is None or due.matures is None else NextDepositDto(
            instrument_id=due.instrument_id, name=masked(due.name), matures=due.matures.isoformat(),
            days=(due.matures - ledger.as_of).days, amount=_s(due.comes_back), amount_known=due.projected is not None,
        ),
        average_rate_pct=_s(plan.average_rate_pct, 2),
        without_rate=plan.without_rate,
        undated=plan.undated,
        overdue=plan.overdue,
        at_balance=plan.at_balance,
        by=plan.by,
        periods=[
            MaturingDto(period=f"{p.start:%Y}" if plan.by == "year" else f"{p.start:%Y-%m}", amount=_s(p.amount), count=p.count)
            for p in plan.periods
        ],
    )
