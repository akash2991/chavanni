"""Profit and loss on what was sold, withdrawn or paid out, before tax."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from chavanni.core.analytics.date_range import date_range
from chavanni.core.analytics.realized import (
    PeriodTotals,
    RealizedGroup,
    RealizedHolding,
    RealizedRow,
    RealizedSale,
    SaleFigures,
    Totals,
    realized_profit,
)
from chavanni.core.clock import current_fy_label, today_ist
from chavanni.core.ledger.models import ZERO, Ledger
from chavanni.core.log_redaction import redact_text
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.common import DbDep, PeriodQuery, get_config, get_ledger_cache, range_dto
from chavanni.web.routes.contributions import _in_family_order, _owner_fields
from chavanni.web.schemas import (
    RealizedFiguresDto,
    RealizedGroupDto,
    RealizedHoldingDto,
    RealizedMemberDto,
    RealizedPeriodDto,
    RealizedProfitResponse,
    RealizedRowDto,
    RealizedSaleDto,
)

router = APIRouter()


def _figures_dto(t: Totals) -> RealizedFiguresDto:
    known = t.sale_count + t.income_count > 0
    return RealizedFiguresDto(
        gain=_s(t.gain) if known else None,
        sale_value=_s(t.sale_value) if known else None,
        cost=_s(t.cost) if known else None,
        income=_s(t.income) if known else None,
        sale_count=t.sale_count,
        income_count=t.income_count,
        unknown_count=t.unknown_count,
        before_charges_count=t.before_charges_count,
    )


def _period_dto(p: PeriodTotals) -> RealizedPeriodDto:
    return RealizedPeriodDto(
        inr=_figures_dto(p.inr), native=_figures_dto(p.native) if p.native else None
    )


def _row_dto(row: RealizedRow) -> RealizedRowDto:
    return RealizedRowDto(
        native_currency=row.native_currency,
        lifetime=_period_dto(row.lifetime),
        by_fy={fy: _period_dto(p) for fy, p in row.by_fy.items()},
    )


def _group_dto(ledger: Ledger, group: RealizedGroup) -> RealizedGroupDto:
    return RealizedGroupDto(
        key=group.key,
        label=group.label,
        row=_row_dto(group.row),
        members=[
            RealizedMemberDto(**_owner_fields(ledger, owner), row=_row_dto(group.members[owner]))
            for owner in _in_family_order(ledger, group.members)
        ],
    )


def _sale_figures_dto(f: SaleFigures) -> RealizedFiguresDto:
    return _figures_dto(
        Totals(
            sale_value=f.sale_value,
            cost=f.cost,
            income=f.income or ZERO,
            sale_count=int(f.known_units > ZERO),
            income_count=int(f.income is not None),
            unknown_count=int(bool(f.reasons)),
            before_charges_count=int(f.before_charges),
        )
    )


def _sale_dto(s: RealizedSale) -> RealizedSaleDto:
    return RealizedSaleDto(
        event_id=s.event_id,
        event_type=s.event_type,
        sold_on=s.sold_on.isoformat(),
        fy=s.fy,
        units=f"{s.units:f}",
        unknown_units=f"{s.inr.unknown_units:f}" if s.inr.unknown_units > ZERO else None,
        unknown_reason=redact_text(" ".join(s.inr.reasons)) or None,
        inr=_sale_figures_dto(s.inr),
        native=_sale_figures_dto(s.native) if s.native else None,
    )


def _holding_dto(ledger: Ledger, h: RealizedHolding) -> RealizedHoldingDto:
    owner = _owner_fields(ledger, h.owner_pan)
    return RealizedHoldingDto(
        instrument_id=h.instrument.id,
        name=h.instrument.display_name,
        pan_id=owner["pan_id"],
        owner_label=str(owner["label"]),
        row=_row_dto(h.row),
        sales=[_sale_dto(s) for s in h.sales],
    )


@router.get("/api/realized-profit", response_model=RealizedProfitResponse, tags=["portfolio"])
def get_realized_profit(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    bucket: str = Query(default="all"),
    period: PeriodQuery = "ALL",
) -> RealizedProfitResponse:
    """What sales, withdrawals, dividends and interest made or lost, by asset class, person, holding and Indian financial year."""
    cfg = get_config(request)
    ledger_cache = get_ledger_cache(request)
    require_full_session(request, conn, cfg)
    pan = _scope_pan(conn, pan_id)
    days = date_range(period, today_ist())
    ledger, native_ledger = ledger_cache.get_with_native(days.end)

    def build() -> RealizedProfitResponse:
        report = realized_profit(
            ledger,
            ledger_cache.replay(ledger),
            native_ledger=native_ledger,
            native_replay=ledger_cache.replay(native_ledger) if native_ledger else None,
            pan=pan,
            bucket=bucket,
            days=days,
        )
        return RealizedProfitResponse(
            range=range_dto(days, report.data_from),
            partial_fy=report.partial_fy,
            fys=report.fys,
            current_fy=current_fy_label(),
            classes=[_group_dto(ledger, g) for g in report.classes],
            total=_group_dto(ledger, report.total) if report.total else None,
            holdings=[_holding_dto(ledger, h) for h in report.holdings],
            stt_inr=_s(report.stt) if report.stt > ZERO else None,
        )

    return ledger_cache.derived(ledger, ("realized", pan, bucket, days), build)
