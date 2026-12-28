"""Figures only the new Summary screen shows: by person, each asset type split, and liquid money."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.liquids import Amount, build_liquids
from chavanni.core.analytics.summary import asset_label, filters_by_asset_type, share_pct, thinned
from chavanni.core.bank.balances import bank_balances
from chavanni.core.bank.display import masked
from chavanni.core.bank.money import BANK_LABEL, bank_in_scope, without_pan
from chavanni.core.clock import today_ist
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import foreign_holding_breakdowns
from chavanni.core.ledger.models import ZERO
from chavanni.core.log_redaction import redact_text
from chavanni.core.settings import effective_staleness_days, source_staleness_limit
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.routes.contributions import _in_family_order
from chavanni.web.routes.portfolio import _scope_holdings, build_overview
from chavanni.web.schemas import (
    AllocationRowDto,
    LoansInNetWorthDto,
    OverviewResponse,
    QualityDto,
)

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
    loans: LoansInNetWorthDto | None = Field(default=None, description="What `net_worth` is after.")
    share_pct: str | None = Field(
        description="Share of what the family has, before loans, to one decimal."
    )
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


class AssetPartDto(BaseModel):
    """One person's part of an asset type, or one holding of it."""

    pan_id: str | None = None
    instrument_id: int | None = None
    label: str
    market_value: str | None
    share_pct: str | None = Field(description="Share of the asset type, to one decimal.")
    unrealized_gain: str | None
    unrealized_gain_pct: str | None
    native_currency: str | None = None
    native_market_value: str | None = None
    native_unrealized_gain: str | None = None
    native_unrealized_gain_pct: str | None = None


class AssetTypeSplitDto(BaseModel):
    by: str = Field(description="person; holding when only one person is in view, and account for their bank money.")
    parts: list[AssetPartDto] = Field(description="Largest first; those without a value last.")
    no_owner_value: str | None = Field(
        default=None, description="What accounts without an owner hold of it: in no part."
    )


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
    asset_type_splits: dict[str, AssetTypeSplitDto] = Field(
        description="What makes up each row of `allocation_rows`, by its label."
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
    held = _scope_holdings(ledger_cache, ledger, pan, bucket)
    whole = build_overview(ledger_cache, conn, cfg, pan, bucket, _PERIOD)

    people: list[SummaryPersonDto] = []
    holders: list[BankHolderDto] = []
    rows_of: dict[str, tuple[str, list[AllocationRowDto]]] = {}
    no_owner: Decimal | None = None
    if pan is None:
        # Shares and money without an owner are parts of what there is, which loans don't change.
        family = _decimal(whole.total_assets)
        named = ZERO
        for owner in _in_family_order(ledger, ledger.pans):
            info = ledger.pans[owner]
            own = build_overview(ledger_cache, conn, cfg, owner, bucket, _PERIOD)
            if own.holdings_count == 0 and own.bank is None and own.loans is None:
                continue
            rows_of[info.pan_id] = (redact_text(info.label), own.allocation_rows)
            share = share_pct(_decimal(own.total_assets), family)
            named += _decimal(own.total_assets) or ZERO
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
        rest = (family or ZERO) - named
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
    if len(rows_of) + len(holders) > 1 or no_owner is not None:
        splits = {
            row.label: _by_person(row, rows_of, holders if row.label == BANK_LABEL else [])
            for row in whole.allocation_rows
        }
    else:
        splits = _by_holding(ledger_cache, whole.allocation_rows, pan, bucket)
        _add_accounts(splits, whole)
    return SummaryV2Response(
        people=people,
        bank_holders=holders,
        no_owner_net_worth=_s(no_owner),
        asset_type_filters=filters_by_asset_type(ledger, held, offered),
        asset_type_splits=splits,
    )


def _largest_first(parts: list[AssetPartDto]) -> list[AssetPartDto]:
    return sorted(parts, key=lambda p: (p.market_value is None, -(_decimal(p.market_value) or ZERO)))


def _share_text(part: Decimal | None, whole: AllocationRowDto) -> str | None:
    share = share_pct(part, _decimal(whole.market_value))
    return None if share is None else f"{share:.1f}"


def _by_person(
    whole: AllocationRowDto,
    rows_of: dict[str, tuple[str, list[AllocationRowDto]]],
    holders: list[BankHolderDto],
) -> AssetTypeSplitDto:
    """Each person's own row of this type, as their own Summary shows it, and any bank holders."""
    own = [
        (pan_id, label, row)
        for pan_id, (label, rows) in rows_of.items()
        for row in rows
        if row.label == whole.label
    ]
    figures = set(AssetPartDto.model_fields) & set(AllocationRowDto.model_fields) - {"label"}
    named = sum((_decimal(row.market_value) or ZERO for _id, _label, row in own), ZERO)
    named += sum((_decimal(h.net_worth) or ZERO for h in holders), ZERO)
    rest = (_decimal(whole.market_value) or ZERO) - named
    return AssetTypeSplitDto(
        by="person",
        parts=_largest_first(
            [
                AssetPartDto(
                    pan_id=pan_id,
                    label=label,
                    share_pct=_share_text(_decimal(row.market_value), whole),
                    **row.model_dump(include=figures),
                )
                for pan_id, label, row in own
            ]
            + [_bank_part(h.label, h.net_worth, whole) for h in holders]
        ),
        no_owner_value=_s(rest) if abs(rest) >= 1 else None,
    )


def _bank_part(label: str, value: str | None, whole: AllocationRowDto) -> AssetPartDto:
    return AssetPartDto(
        label=label,
        market_value=value,
        share_pct=_share_text(_decimal(value), whole),
        unrealized_gain=None,
        unrealized_gain_pct=None,
    )


def _add_accounts(splits: dict[str, AssetTypeSplitDto], whole: OverviewResponse) -> None:
    """One person's bank money by account."""
    row = next((r for r in whole.allocation_rows if r.label == BANK_LABEL), None)
    if row is None or whole.bank is None:
        return
    parts = [_bank_part(a.account, a.balance, row) for a in whole.bank.accounts]
    splits[BANK_LABEL] = AssetTypeSplitDto(by="account", parts=_largest_first(parts))


def _by_holding(
    ledger_cache: LedgerCache, rows: list[AllocationRowDto], pan: str | None, bucket: str
) -> dict[str, AssetTypeSplitDto]:
    ledger, native_ledger = ledger_cache.get_with_native(today_ist())
    held = _scope_holdings(ledger_cache, ledger, pan, bucket)
    native = foreign_holding_breakdowns(
        ledger,
        native_ledger,
        held,
        native_replay=ledger_cache.replay(native_ledger) if native_ledger is not None else None,
        pan=pan,
        bucket=bucket,
    )
    whole = {row.label: row for row in rows}
    parts: dict[str, list[AssetPartDto]] = {label: [] for label in whole}
    for h in held:
        label = asset_label(ledger, h)
        if label not in whole:
            continue
        own = native.get(h.instrument_id)
        parts[label].append(
            AssetPartDto(
                instrument_id=h.instrument_id,
                label=redact_text(h.name),
                market_value=_s(h.market_value),
                share_pct=_share_text(h.market_value, whole[label]),
                unrealized_gain=_s(h.unrealized_gain),
                unrealized_gain_pct=_s(h.unrealized_gain_pct, 1),
                native_currency=own.native_currency if own else None,
                native_market_value=_s(own.native_market_value) if own else None,
                native_unrealized_gain=_s(own.native_unrealized_gain) if own else None,
                native_unrealized_gain_pct=_s(own.native_unrealized_gain_pct, 1) if own else None,
            )
        )
    return {
        label: AssetTypeSplitDto(by="holding", parts=_largest_first(p)) for label, p in parts.items()
    }


class LiquidAmountDto(BaseModel):
    value: str | None = Field(description="What is known of it, in rupees. None when none of it is.")
    complete: bool = Field(description="False when a part of it isn't known.")
    native_value: str | None = Field(description="In dollars, for money held only in dollars.")


class LiquidOwnerDto(BaseModel):
    """A part is null when the owner has none of it, which is not the same as unknown."""

    id: str | None = Field(description="A `pan_id`, a HUF's own id, or null for no owner.")
    label: str | None
    bank: LiquidAmountDto | None
    us_wallet: LiquidAmountDto | None
    liquid_funds: LiquidAmountDto | None
    total: LiquidAmountDto


class LiquidBankDto(BaseModel):
    id: int
    label: str
    owner_id: str
    balance: str | None = Field(description="The newest balance a statement printed.")
    as_of: str | None
    old: bool


class LiquidsResponse(BaseModel):
    """Bank balances, dollar cash at US brokers and liquid mutual funds."""

    total: LiquidAmountDto
    bank: LiquidAmountDto | None
    us_wallet: LiquidAmountDto | None
    liquid_funds: LiquidAmountDto | None
    owners: list[LiquidOwnerDto]
    bank_accounts: list[LiquidBankDto]
    old_count: int = Field(description="Accounts whose newest statement is old.")
    oldest: str | None = Field(description="The day of the oldest of those balances.")
    missing: list[str] = Field(description="What the total leaves out, as its amount isn't known.")


def _amount_dto(a: Amount) -> LiquidAmountDto:
    return LiquidAmountDto(value=_s(a.value), complete=a.complete, native_value=_s(a.usd))


@router.get("/api/liquids", response_model=LiquidsResponse, tags=["portfolio"])
def get_liquids(
    request: Request, conn: DbDep, pan_id: str | None = Query(default=None)
) -> LiquidsResponse:
    """Money that can be used soon, by person and bank account."""
    ledger_cache, cfg = get_ledger_cache(request), get_config(request)
    require_full_session(request, conn, cfg)
    pan = _scope_pan(conn, pan_id)
    today = today_ist()
    ledger = ledger_cache.get(today)
    limit = source_staleness_limit("bank_statement", effective_staleness_days(conn, cfg))
    owners = [pan] if pan else _in_family_order(ledger, ledger.pans)
    found = build_liquids(
        ledger,
        {owner: _scope_holdings(ledger_cache, ledger, owner, "all") for owner in owners},
        bank_balances(conn, today, limit, pan_id or None),
        None if pan else _scope_holdings(ledger_cache, ledger, None, "all"),
    )
    old = [b.as_of for b in found.banks if b.old and b.as_of is not None]

    def part(a: Amount | None) -> LiquidAmountDto | None:
        return None if a is None else _amount_dto(a)

    return LiquidsResponse(
        total=_amount_dto(found.total),
        bank=part(found.bank),
        us_wallet=part(found.us_wallet),
        liquid_funds=part(found.liquid_funds),
        owners=[
            LiquidOwnerDto(
                id=o.owner_id,
                label=None if o.label is None else masked(o.label),
                bank=part(o.bank),
                us_wallet=part(o.us_wallet),
                liquid_funds=part(o.liquid_funds),
                total=_amount_dto(o.total),
            )
            for o in found.owners
        ],
        bank_accounts=[
            LiquidBankDto(
                id=b.account.id,
                label=b.account.label,
                owner_id=b.account.owner_id,
                balance=_s(b.balance),
                as_of=b.as_of.isoformat() if b.as_of else None,
                old=b.old,
            )
            for b in found.banks
        ],
        old_count=len(old),
        oldest=min(old).isoformat() if old else None,
        missing=[masked(m) for m in found.missing],
    )
