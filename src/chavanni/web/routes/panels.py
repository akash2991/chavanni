"""Charts on our own screens that have a date range of their own."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.cashflows import monthly_cashflows
from chavanni.core.analytics.date_range import date_range
from chavanni.core.analytics.summary import thinned
from chavanni.core.clock import today_ist
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _scope_pan
from chavanni.web.routes.common import (
    DbDep,
    PeriodQuery,
    get_config,
    get_ledger_cache,
    range_dto,
    table_stamp,
)
from chavanni.web.routes.portfolio import price_points
from chavanni.web.schemas import (
    MonthlyCashflowDto,
    PricePointDto,
    RangeDto,
    SqliteId,
)

router = APIRouter()

_MAX_PRICES = 400


class CashflowsResponse(BaseModel):
    """Money put in and taken out, by calendar month. The first month counts only from `range.start`."""

    range: RangeDto
    months: list[MonthlyCashflowDto]
    net: str | None = Field(description="In less out over the period. None when nothing ever moved.")
    switched_between_funds: str = Field(
        description="Moved from one fund to another in the period: in the inflow, and in the outflow of the fund it left."
    )
    us_cashflow_basis: str | None = Field(description="As in `/api/overview`.")
    us_cashflow_errors: list[str]
    notes: list[str] = Field(description="As `cashflow_notes` in `/api/overview`.")


class PriceHistoryResponse(BaseModel):
    """Prices on up to 400 days, per share as shares are today."""

    range: RangeDto
    prices: list[PricePointDto]


@router.get("/api/cashflows", response_model=CashflowsResponse, tags=["portfolio"])
def get_cashflows(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    bucket: str = Query(default="all"),
    period: PeriodQuery = "1Y",
) -> CashflowsResponse:
    """Money put in and taken out in each month of a period."""
    ledger_cache = get_ledger_cache(request)
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    days = date_range(period, today_ist())
    ledger = ledger_cache.get(days.end)

    def key_fn():
        return ("cashflows", pan, bucket, days, table_stamp(conn, ("app_settings",)))

    flows = ledger_cache.derived(
        ledger,
        key_fn(),
        lambda: monthly_cashflows(
            ledger, conn, pan=pan, bucket=bucket, start=days.start, today=days.end,
            cash_balances=ledger_cache.replay(ledger).cash_balances,
        ),
        key_check=key_fn,
    )
    return CashflowsResponse(
        range=range_dto(days, flows.data_from),
        months=[MonthlyCashflowDto.model_validate(m, from_attributes=True) for m in flows.months],
        net=flows.net if flows.data_from else None,
        switched_between_funds=flows.switched,
        us_cashflow_basis=flows.us_basis,
        us_cashflow_errors=flows.us_errors,
        notes=flows.notes,
    )


@router.get(
    "/api/price-history/{instrument_id}", response_model=PriceHistoryResponse, tags=["portfolio"]
)
def get_price_history(
    instrument_id: SqliteId, request: Request, conn: DbDep, period: PeriodQuery = "1Y"
) -> PriceHistoryResponse:
    """A holding's prices over a period. A year of them has more days than a chart can show apart."""
    require_full_session(request, conn, get_config(request))
    days = date_range(period, today_ist())
    ledger = get_ledger_cache(request).get(days.end)
    if instrument_id not in ledger.instruments:
        raise HTTPException(status_code=404, detail="No such holding.")
    known = ledger.prices_by_inst.get(instrument_id, [])
    return PriceHistoryResponse(
        range=range_dto(days, days.first(p.as_of for p in known)),
        prices=price_points(ledger, thinned([p for p in known if days.has(p.as_of)], _MAX_PRICES)),
    )
