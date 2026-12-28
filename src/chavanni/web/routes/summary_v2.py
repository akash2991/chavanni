"""Figures only the new Summary screen shows: one row per person, and where each asset type opens."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.summary import filters_by_asset_type, share_pct, thinned
from chavanni.core.bank.money import bank_in_scope, without_pan
from chavanni.core.clock import today_ist
from chavanni.core.ledger.engine import compute_holdings
from chavanni.core.ledger.models import ZERO
from chavanni.core.log_redaction import redact_text
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.routes.contributions import _in_family_order
from chavanni.web.routes.portfolio import build_overview
from chavanni.web.schemas import QualityDto

router = APIRouter()

# The figures below don't depend on the chart's period. This is the one the app starts with, so a
# person's own Summary is already worked out when it is opened.
_PERIOD = "1Y"


class TrendPointDto(BaseModel):
    as_of: str
    value: str


class SummaryPersonDto(BaseModel):
    """One person's headline figures: the same as `/api/overview` gives for that person."""

    pan_id: str
    label: str
    holdings_count: int
    net_worth: str | None
    net_worth_quality: QualityDto
    share_pct: str | None = Field(description="Share of the family's net worth, to one decimal.")
    total_gain: str | None
    total_gain_pct: str | None
    gain_quality: QualityDto
    xirr_pct: str | None
    xirr_annualised: bool
    xirr_quality: QualityDto
    trend: list[TrendPointDto] = Field(
        description="Up to 60 days of the past year, from this person's own `twr_series`: the value "
        "of their holdings, which leaves out what the chart on Summary leaves out."
    )


class BankHolderDto(BaseModel):
    """A HUF, or another account holder without a PAN here, with money in the bank."""

    label: str
    net_worth: str | None
    share_pct: str | None


class SummaryV2Response(BaseModel):
    people: list[SummaryPersonDto] = Field(
        description="People with something to show under this asset filter. Empty for one person."
    )
    bank_holders: list[BankHolderDto] = Field(
        description="In the family's net worth, and in no person's row."
    )
    no_owner_net_worth: str | None = Field(
        description="What accounts without an owner hold: in the family's net worth, in no row."
    )
    asset_type_filters: dict[str, str] = Field(
        description="For each label in `allocation_rows`, the one of `filters` that shows it."
    )


def _decimal(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


@router.get("/api/summary-v2", response_model=SummaryV2Response, tags=["portfolio"])
def get_summary_v2(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    bucket: str = Query(default="all"),
    filters: str = Query(default="", max_length=400, description="The asset filters on offer."),
) -> SummaryV2Response:
    """Each person's figures side by side, and the asset filter that shows each asset type."""
    ledger_cache, cfg = get_ledger_cache(request), get_config(request)
    require_full_session(request, conn, cfg)
    pan = _scope_pan(conn, pan_id)
    ledger = ledger_cache.get_with_native(today_ist())[0]
    offered = [f for f in filters.split(",") if f and f != "all"]
    held = compute_holdings(ledger, ledger_cache.replay(ledger), pan=pan, bucket=bucket)

    people: list[SummaryPersonDto] = []
    holders: list[BankHolderDto] = []
    no_owner: Decimal | None = None
    if pan is None:
        family = _decimal(build_overview(ledger_cache, conn, cfg, None, bucket, _PERIOD).net_worth)
        for owner in _in_family_order(ledger, ledger.pans):
            info = ledger.pans[owner]
            own = build_overview(ledger_cache, conn, cfg, owner, bucket, _PERIOD)
            if own.holdings_count == 0 and own.bank is None:
                continue
            share = share_pct(_decimal(own.net_worth), family)
            people.append(
                SummaryPersonDto(
                    **own.model_dump(include=set(SummaryPersonDto.model_fields)),
                    pan_id=info.pan_id,
                    label=redact_text(info.label),
                    share_pct=None if share is None else f"{share:.1f}",
                    trend=[
                        TrendPointDto(as_of=p.as_of, value=p.portfolio_value)
                        for p in thinned(own.twr_series)
                    ],
                )
            )
        rest = (family or ZERO) - sum((_decimal(p.net_worth) or ZERO for p in people), ZERO)
        for label, value in without_pan(bank_in_scope(ledger, bucket=bucket)):
            share = share_pct(value, family)
            holders.append(
                BankHolderDto(
                    label=redact_text(label),
                    net_worth=_s(value),
                    share_pct=None if share is None else f"{share:.1f}",
                )
            )
            rest -= value or ZERO
        # Each person's figure is rounded to the paisa, so a sliver isn't money without an owner.
        no_owner = rest if abs(rest) >= 1 else None
    return SummaryV2Response(
        people=people,
        bank_holders=holders,
        no_owner_net_worth=_s(no_owner),
        asset_type_filters=filters_by_asset_type(ledger, held, offered),
    )
