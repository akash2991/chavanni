"""What our own Holdings screen adds to `/api/holdings`: groups, and each holding's lines per person."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.fund_types import FUND_TYPES, fund_type
from chavanni.core.analytics.holdings_split import (
    GROUP_LABELS,
    DepositFigures,
    PersonLine,
    deposit_figures,
    fund_type_returns,
    group_returns,
    has_units,
    holding_group,
    latest_price_day,
    split_by_person,
)
from chavanni.core.analytics.returns import XirrResult, portfolio_totals
from chavanni.core.analytics.summary import share_pct
from chavanni.core.ledger.asset_types import manager_of
from chavanni.core.ledger.engine import foreign_holding_breakdowns
from chavanni.core.ledger.models import ZERO, HoldingSummary
from chavanni.core.log_redaction import redact_text
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.routes.contributions import _in_family_order
from chavanni.web.routes.portfolio import _scope_holdings

router = APIRouter()


class DepositFiguresDto(BaseModel):
    rate_pct: str | None
    maturity_date: str | None
    principal: str | None
    interest: str | None = Field(description="None when no interest is recorded for the deposit.")


class HoldingPersonDto(BaseModel):
    """One person's part of a holding, from that person's own holdings."""

    pan_id: str
    label: str
    share_pct: str | None = Field(description="Share of this holding's value, to one decimal.")
    units: str | None = Field(description="None for a balance, such as cash or a deposit.")
    avg_cost: str | None
    cost_basis: str | None
    market_value: str | None
    unrealized_gain: str | None
    unrealized_gain_pct: str | None
    native_avg_cost: str | None
    native_cost_basis: str | None
    native_market_value: str | None
    native_unrealized_gain: str | None
    native_unrealized_gain_pct: str | None
    xirr_pct: str | None
    xirr_annualised: bool
    xirr_note: str | None
    deposit: DepositFiguresDto | None


class HoldingRowDto(BaseModel):
    instrument_id: int
    has_units: bool
    units: str = Field(description="Unrounded enough to check the lines against.")
    deposit: DepositFiguresDto | None
    manager: str | None = Field(description="Who runs a PMS account, when its owner has named them.")
    fund_type: str | None = Field(
        description="What kind of mutual fund it is, as an ID in `fund_types`. None for anything else."
    )
    share_pct: str | None = Field(
        description="Share of the value of every holding in view, to four decimals. None without a value."
    )
    people: list[HoldingPersonDto] = Field(description="Empty when one person is chosen.")
    gaps: dict[str, str] = Field(
        description="Total less the lines, by figure, where they don't agree. Empty when they do."
    )


class ReturnDto(BaseModel):
    pct: str | None
    annualised: bool
    multi_root_warning: bool
    left_out_count: int = Field(description="Holdings it leaves out.")


class FundTypeDto(BaseModel):
    id: str
    label: str
    count: int = Field(description="Funds of this type in view, those listed under a metal included.")
    xirr: ReturnDto = Field(description="With what was sold of this type since.")


class HoldingGroupDto(BaseModel):
    id: str
    label: str
    prices_as_of: str | None = Field(description="The newest price day in this group.")
    xirr: ReturnDto = Field(description="With what was sold from the group since.")
    rows: list[HoldingRowDto]


class HoldingsV2Response(BaseModel):
    groups: list[HoldingGroupDto] = Field(description="Every holding once, in the order to show.")
    fund_types: list[FundTypeDto] = Field(
        description="The types of mutual fund held, in the order to show."
    )
    xirr: ReturnDto = Field(description="XIRR of everything in view, as on Summary.")


def _return_dto(rate: XirrResult, left_out: int) -> ReturnDto:
    return ReturnDto(
        pct=_s(rate.rate_pct, 1),
        annualised=rate.annualised,
        multi_root_warning=rate.multi_root_warning,
        left_out_count=left_out,
    )


def _deposit_dto(d: DepositFigures | None) -> DepositFiguresDto | None:
    if d is None:
        return None
    return DepositFiguresDto(
        rate_pct=d.rate_pct,
        maturity_date=d.maturity_date,
        principal=_s(d.principal),
        interest=_s(d.interest),
    )


@router.get("/api/holdings-v2", response_model=HoldingsV2Response, tags=["portfolio"])
def get_holdings_v2(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    bucket: str = Query(default="all"),
) -> HoldingsV2Response:
    """Holdings by asset type, each split by person. The totals are those of `/api/holdings`."""
    ledger_cache = get_ledger_cache(request)
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    ledger, native_ledger = ledger_cache.get_with_native()

    def person_dto(line: PersonLine, deposit: DepositFigures | None) -> HoldingPersonDto:
        h, native, f = line.holding, line.native, line.figures
        info = ledger.pans[line.owner_pan]
        return HoldingPersonDto(
            pan_id=info.pan_id,
            label=redact_text(info.label),
            share_pct=_s(line.share_pct, 1),
            units=f"{h.units:.8f}" if has_units(h) else None,
            avg_cost=_s(h.avg_cost) if has_units(h) else None,
            cost_basis=_s(f.cost_basis),
            market_value=_s(f.market_value),
            unrealized_gain=_s(f.gain),
            unrealized_gain_pct=_s(h.unrealized_gain_pct, 1),
            native_avg_cost=_s(native.native_avg_cost) if native and has_units(h) else None,
            native_cost_basis=_s(f.native_cost_basis),
            native_market_value=_s(f.native_market_value),
            native_unrealized_gain=_s(f.native_gain),
            native_unrealized_gain_pct=_s(native.native_unrealized_gain_pct, 1) if native else None,
            xirr_pct=_s(h.xirr_pct, 1),
            xirr_annualised=h.xirr_annualised,
            xirr_note=h.xirr_note,
            deposit=_deposit_dto(deposit),
        )

    def build() -> HoldingsV2Response:
        replay = ledger_cache.replay(ledger)
        native_replay = ledger_cache.replay(native_ledger) if native_ledger is not None else None

        def held_by(owner: str | None) -> dict[int, tuple[HoldingSummary, object]]:
            rows = _scope_holdings(ledger_cache, ledger, owner, bucket)
            native = foreign_holding_breakdowns(
                ledger, native_ledger, rows, native_replay=native_replay, pan=owner, bucket=bucket
            )
            return {h.instrument_id: (h, native.get(h.instrument_id)) for h in rows}

        whole = held_by(pan)
        value = sum((h.market_value for h, _native in whole.values() if h.market_value), ZERO)
        # One pass per person, however many holdings there are.
        owners = [] if pan else _in_family_order(ledger, ledger.pans)
        by_owner = {owner: held_by(owner) for owner in owners}

        type_of = {i: fund_type(ledger, i) for i in whole}
        funds: dict[str, list[HoldingSummary]] = {}
        for i, (h, _native) in whole.items():
            if kind := type_of[i]:
                funds.setdefault(kind, []).append(h)

        def row(instrument_id: int) -> HoldingRowDto:
            h, native = whole[instrument_id]
            inst = ledger.instruments[instrument_id]
            own = [(o, *held[instrument_id]) for o, held in by_owner.items() if instrument_id in held]
            split = split_by_person(h, native, own) if pan is None else None
            return HoldingRowDto(
                instrument_id=instrument_id,
                has_units=has_units(h),
                units=f"{h.units:.8f}",
                deposit=_deposit_dto(deposit_figures(ledger, replay, instrument_id, pan=pan)),
                manager=manager_of(inst.kind, inst.metadata),
                fund_type=type_of[instrument_id],
                share_pct=_s(share_pct(h.market_value, value), 4),
                people=[
                    person_dto(
                        line, deposit_figures(ledger, replay, instrument_id, pan=line.owner_pan)
                    )
                    for line in (split.lines if split else ())
                ],
                gaps={
                    name: f"{gap:.8f}" if name == "units" else f"{gap:.2f}"
                    for name, gap in (split.gaps if split else {}).items()
                },
            )

        members: dict[str, list[HoldingSummary]] = {}
        for h, _native in whole.values():
            members.setdefault(holding_group(ledger, h, bucket), []).append(h)
        total = portfolio_totals(
            ledger, [h for h, _native in whole.values()], pan=pan, bucket=bucket, replay=replay
        )
        returns = group_returns(ledger, replay, members, pan=pan, bucket=bucket)
        type_returns = fund_type_returns(ledger, replay, funds, pan=pan, bucket=bucket)
        return HoldingsV2Response(
            groups=[
                HoldingGroupDto(
                    id=group,
                    label=label,
                    prices_as_of=day.isoformat() if (day := latest_price_day(held)) else None,
                    xirr=_return_dto(returns[group].xirr, returns[group].left_out),
                    rows=[row(h.instrument_id) for h in held],
                )
                for group, label in GROUP_LABELS.items()
                if (held := members.get(group))
            ],
            fund_types=[
                FundTypeDto(
                    id=kind,
                    label=label,
                    count=len(funds[kind]),
                    xirr=_return_dto(type_returns[kind].xirr, type_returns[kind].left_out),
                )
                for kind, label in FUND_TYPES.items()
                if kind in funds
            ],
            xirr=_return_dto(total.xirr, total.xirr_excluded_count),
        )

    return ledger_cache.derived(ledger, ("holdings-v2", pan, bucket), build)
