"""Figures only the new Summary screen shows: by person, and what each type and asset is."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.exposure import (
    BANK_ACCOUNTS,
    CASH,
    CASH_TYPES,
    MUTUAL_FUNDS,
    US_WALLET,
    Money,
    asset_held,
    held_as,
    investment_type,
    no_value_reason,
    parts_of,
)
from chavanni.core.analytics.summary import filters_by_label, share_pct
from chavanni.core.bank.money import bank_in_scope, without_pan
from chavanni.core.clock import today_ist
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.cash_in_hand import set_cash_in_hand
from chavanni.core.ledger.engine import foreign_holding_breakdowns
from chavanni.core.ledger.models import ZERO, ForeignHoldingBreakdown, HoldingSummary
from chavanni.core.ledger.mutations import parse_event_date, parse_event_decimal
from chavanni.core.ledger.us_wallet import wallets_in_scope
from chavanni.core.log_redaction import redact_text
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
    SqliteId,
)

router = APIRouter()

# The figures below don't depend on the chart's period. This is the one the app starts with, so a
# person's own Summary is already worked out when it is opened.
_PERIOD = "1Y"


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


class BankHolderDto(BaseModel):
    """A HUF, or another account holder without a PAN here, with money in the bank."""

    label: str
    net_worth: str | None
    share_pct: str | None


class AssetPartDto(BaseModel):
    """One person's part of an investment type or asset, or one holding or bank account of it."""

    pan_id: str | None = None
    instrument_id: int | None = None
    label: str
    market_value: str | None
    share_pct: str | None = Field(description="Share of the type or asset, to one decimal.")
    unrealized_gain: str | None
    unrealized_gain_pct: str | None
    native_currency: str | None = None
    native_market_value: str | None = None
    native_unrealized_gain: str | None = None
    native_unrealized_gain_pct: str | None = None
    note: str | None = Field(
        default=None, description="Why it has no value, or why what it holds isn't known."
    )
    bank_account_id: int | None = None
    as_of: str | None = Field(
        default=None, description="Of a bank account: the last day its newest statement covers. Of cash in hand: the day it was entered for."
    )
    old: bool = Field(default=False, description="Whether that statement is old.")


class ExposurePartDto(BaseModel):
    """What an investment type has of one asset, or an asset of one investment type."""

    label: str
    market_value: str | None
    share_pct: str | None = Field(description="Share of the type or asset, to one decimal.")
    native_currency: str | None = Field(description="Only when all of it is in this one currency.")
    native_market_value: str | None
    quality: QualityDto | None = Field(
        default=None,
        description="Of the whole investment type, when all of it is in this asset; else null.",
    )
    holdings: list[AssetPartDto] = Field(
        description="Largest first. Only for an asset: an investment type has `split`."
    )


class AssetTypeSplitDto(BaseModel):
    by: str = Field(description="person; holding when only one person is in view, and account for their bank money.")
    parts: list[AssetPartDto] = Field(description="Largest first; those without a value last.")
    no_owner_value: str | None = Field(
        default=None, description="What accounts without an owner hold of it: in no part."
    )


class ExposureGroupDto(BaseModel):
    """Parts that belong together, such as the kinds of cash in Liquid."""

    label: str
    parts: list[str] = Field(description="Labels of `parts`, which come first there.")
    market_value: str | None
    share_pct: str | None


class ExposureDto(BaseModel):
    filter: str | None = Field(description="The narrowest of `filters` that shows all of it.")
    parts: list[ExposurePartDto] = Field(description="Largest first. They add up to its value.")
    split: AssetTypeSplitDto | None = Field(description="By person or holding. Null for an asset.")
    group: ExposureGroupDto | None = Field(
        default=None, description="Set for Liquid when it has funds besides cash."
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
    investment_types: dict[str, ExposureDto] = Field(
        description="What each row of `investment_rows` is made of, by its label."
    )
    assets: dict[str, ExposureDto] = Field(
        description="What each row of `asset_rows` is made of, by its label."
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
    """Each person's figures side by side, and what each investment type and asset is made of."""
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
            rows_of[info.pan_id] = (redact_text(info.label), own.investment_rows)
            share = share_pct(_decimal(own.total_assets), family)
            named += _decimal(own.total_assets) or ZERO
            people.append(
                SummaryPersonDto(
                    **own.model_dump(include=set(SummaryPersonDto.model_fields)),
                    pan_id=info.pan_id,
                    label=redact_text(info.label),
                    share_pct=None if share is None else f"{share:.1f}",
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
    held_parts = _held_parts(ledger_cache, whole, pan, bucket)
    qualities = {row.label: row.quality for row in whole.investment_rows}

    def parts_of_asset(row: AllocationRowDto) -> tuple[list[ExposurePartDto], ExposureGroupDto | None]:
        """An asset by investment type."""
        parts = _parts(row, [(h.form, h) for h in held_parts if h.asset == row.label])
        for part in parts:
            if all(h.asset == row.label for h in held_parts if h.investment == part.label):
                part.quality = qualities.get(part.label)
            if row.label == CASH and part.label == MUTUAL_FUNDS:
                part.label = "Liquid mutual funds"
        return (parts, None) if row.label != CASH else _with_cash_first(parts, row)

    if len(rows_of) + len(holders) > 1 or no_owner is not None:
        splits = {
            row.label: _by_person(row, rows_of, holders if row.label == BANK_ACCOUNTS else [])
            for row in whole.investment_rows
        }
    else:
        splits = {
            row.label: _by_holding(row, [h for h in held_parts if h.investment == row.label])
            for row in whole.investment_rows
        }

    def investment(instrument_id: int) -> str:
        return investment_type(ledger, instrument_id)

    def asset(instrument_id: int) -> str:
        return asset_held(ledger, instrument_id).label

    type_filters = filters_by_label(ledger, held, offered, investment)
    asset_filters = filters_by_label(ledger, held, offered, asset)
    return SummaryV2Response(
        people=people,
        bank_holders=holders,
        no_owner_net_worth=_s(no_owner),
        investment_types={
            row.label: ExposureDto(
                filter=type_filters.get(row.label),
                parts=[
                    part.model_copy(update={"holdings": []})
                    for part in _parts(row, [(h.asset, h) for h in held_parts if h.investment == row.label])
                ],
                split=splits[row.label],
            )
            for row in whole.investment_rows
        },
        assets={
            row.label: ExposureDto(
                filter=asset_filters.get(row.label),
                parts=parts,
                split=None,
                group=group,
            )
            for row in whole.asset_rows
            for parts, group in (parts_of_asset(row),)
        },
    )


@dataclass(frozen=True, slots=True)
class _Held:
    """One holding or bank account, with the type and the asset it counts under."""

    investment: str
    # The investment type, but for a metal how it is held.
    form: str
    asset: str
    value: Decimal | None
    native_value: Decimal | None
    dto: AssetPartDto


def _held_parts(
    ledger_cache: LedgerCache, whole: OverviewResponse, pan: str | None, bucket: str
) -> list[_Held]:
    ledger, native_ledger = ledger_cache.get_with_native(today_ist())
    native_replay = ledger_cache.replay(native_ledger) if native_ledger is not None else None

    def held_by(owner: str | None) -> list[tuple[HoldingSummary, ForeignHoldingBreakdown | None]]:
        rows = _scope_holdings(ledger_cache, ledger, owner, bucket)
        native = foreign_holding_breakdowns(
            ledger, native_ledger, rows, native_replay=native_replay, pan=owner, bucket=bucket
        )
        return [(h, native.get(h.instrument_id)) for h in rows]

    # A wallet, or cash in hand, is one holding for everyone, so in the family's view it is by person.
    held = [(pan, h, own) for h, own in held_by(pan) if pan or not h.is_cash]
    if pan is None and (ledger.us_wallets or ledger.cash_in_hand):
        held += [
            (owner, h, own)
            for owner in _in_family_order(ledger, ledger.pans)
            for h, own in held_by(owner)
            if h.is_cash
        ]
    out = []
    for owner, h, own in held:
        whose = f"{redact_text(ledger.pans[owner].label)}, " if owner and owner != pan else ""
        asset = asset_held(ledger, h.instrument_id)
        notes = [note for note in (no_value_reason(h), asset.missing) if note]
        dto = AssetPartDto(
            pan_id=ledger.pans[owner].pan_id if h.cash_in_hand and owner else None,
            as_of=h.price_date.isoformat() if h.cash_in_hand and h.price_date else None,
            instrument_id=h.instrument_id,
            label=whose + redact_text(h.name),
            market_value=_s(h.market_value),
            share_pct=None,
            unrealized_gain=_s(h.unrealized_gain),
            unrealized_gain_pct=_s(h.unrealized_gain_pct, 1),
            native_currency=own.native_currency if own else None,
            native_market_value=_s(own.native_market_value) if own else None,
            native_unrealized_gain=_s(own.native_unrealized_gain) if own else None,
            native_unrealized_gain_pct=_s(own.native_unrealized_gain_pct, 1) if own else None,
            note=" · ".join(notes) or None,
        )
        out.append(
            _Held(
                investment_type(ledger, h.instrument_id), held_as(ledger, h.instrument_id), asset.label,
                h.market_value,
                own.native_market_value if own else None, dto,
            )
        )
    for w in wallets_in_scope(ledger, pan=pan, bucket=bucket):
        if not w.counted:
            name = redact_text(ledger.instruments[w.instrument_id].name)
            dto = _no_value(
                name if pan else f"{redact_text(ledger.pans[w.owner_pan].label)}, {name}",
                f"Not counted. {redact_text(' '.join(w.problems))}",
            )
            out.append(_Held(US_WALLET, US_WALLET, CASH, None, None, dto))
    accounts = whole.bank.accounts if whole.bank else []
    for b, a in zip(bank_in_scope(ledger, pan=pan, bucket=bucket), accounts, strict=True):
        # One person's accounts are all theirs.
        label = a.account if pan else f"{a.owner}, {a.account}"
        dto = _no_value(label, "No statement yet" if a.balance is None else None).model_copy(
            update={"bank_account_id": b.account.id, "as_of": a.as_of, "old": a.old}
        )
        out.append(_Held(BANK_ACCOUNTS, BANK_ACCOUNTS, CASH, _decimal(a.balance), None, dto))
    return out


def _no_value(label: str, note: str | None) -> AssetPartDto:
    return AssetPartDto(
        label=label,
        market_value=None,
        share_pct=None,
        unrealized_gain=None,
        unrealized_gain_pct=None,
        note=note,
    )


def _parts(row: AllocationRowDto, held: list[tuple[str, _Held]]) -> list[ExposurePartDto]:
    """The holdings of one row by their label on the other side."""
    money = [Money(label, h.value, at) for at, (label, h) in enumerate(held)]
    out = []
    for part in parts_of(money, _decimal(row.market_value)):
        inside = [(held[int(at)][1], value) for at, value in part.items]
        currencies = {h.dto.native_currency for h, _value in inside}
        dollars = [h.native_value for h, _value in inside if h.native_value is not None]
        # As in `allocation_rows`: only when every holding is in it, and none lacks a figure.
        native = len(currencies) == 1 and None not in currencies and len(dollars) == len(inside)
        out.append(
            ExposurePartDto(
                label=part.label,
                market_value=_s(part.value),
                share_pct=_share_text(part.value, row),
                native_currency=currencies.pop() if native else None,
                native_market_value=_s(sum(dollars, ZERO)) if native else None,
                holdings=[
                    h.dto.model_copy(
                        update={"market_value": _s(value), "share_pct": _share_text(value, row)}
                    )
                    for h, value in inside
                ],
            )
        )
    return out


def _with_cash_first(
    parts: list[ExposurePartDto], row: AllocationRowDto
) -> tuple[list[ExposurePartDto], ExposureGroupDto | None]:
    """Liquid as cash and then funds. Only one of the two needs no total of its own."""
    cash = [p for p in parts if p.label in CASH_TYPES]
    rest = [p for p in parts if p.label not in CASH_TYPES]
    if not cash or not rest:
        return parts, None
    known = [v for p in cash if (v := _decimal(p.market_value)) is not None]
    total = sum(known, ZERO) if known else None
    return cash + rest, ExposureGroupDto(
        label="Cash", parts=[p.label for p in cash], market_value=_s(total), share_pct=_share_text(total, row)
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


def _by_holding(row: AllocationRowDto, held: list[_Held]) -> AssetTypeSplitDto:
    """One person's holdings of a type, or bank accounts."""
    parts = _parts(row, [(row.label, h) for h in held])
    return AssetTypeSplitDto(
        by="account" if row.label == BANK_ACCOUNTS else "holding",
        parts=[h for part in parts for h in part.holdings],
    )


class CashPersonDto(BaseModel):
    pan_id: str
    label: str


class CashResponse(BaseModel):
    """Bank balances, dollar cash at US brokers and cash in hand."""

    as_of: str
    market_value: str | None
    quality: QualityDto
    parts: list[ExposurePartDto] = Field(description="Largest first. Only those with something in them.")
    people: list[CashPersonDto] = Field(description="Who cash in hand can be entered for.")


class CashInHandRequest(BaseModel):
    pan_id: str
    amount: str = Field(max_length=32, description="All the cash there is on `day`, in rupees.")
    day: str = Field(description="YYYY-MM-DD")
    instrument_id: SqliteId | None = Field(
        default=None, description="The cash it is a new amount of, when it has a name of its own."
    )


class CashInHandSaved(BaseModel):
    instrument_id: int


@router.get("/api/cash", response_model=CashResponse, tags=["portfolio"])
def get_cash(request: Request, conn: DbDep, pan_id: str | None = Query(default=None)) -> CashResponse:
    """All cash, by where it is and whose."""
    ledger_cache, cfg = get_ledger_cache(request), get_config(request)
    require_full_session(request, conn, cfg)
    pan = _scope_pan(conn, pan_id)
    ledger = ledger_cache.get_with_native(today_ist())[0]
    whole = build_overview(ledger_cache, conn, cfg, pan, "cash", _PERIOD)
    held = _held_parts(ledger_cache, whole, pan, "cash")
    qualities = {row.label: row.quality for row in whole.investment_rows}
    parts = [part for row in whole.asset_rows for part in _parts(row, [(h.investment, h) for h in held])]
    for part in parts:
        part.quality = qualities.get(part.label)
    return CashResponse(
        as_of=whole.as_of,
        market_value=whole.net_worth,
        quality=whole.net_worth_quality,
        parts=parts,
        people=[
            CashPersonDto(pan_id=ledger.pans[p].pan_id, label=redact_text(ledger.pans[p].label))
            for p in ([pan] if pan else _in_family_order(ledger, ledger.pans))
        ],
    )


@router.post("/api/cash-in-hand", response_model=CashInHandSaved, tags=["portfolio"])
def post_cash_in_hand(body: CashInHandRequest, request: Request, conn: DbDep) -> CashInHandSaved:
    """Enter how much cash someone has on a day. Every earlier amount stays in the records."""
    require_full_session(request, conn, get_config(request))
    try:
        instrument_id = set_cash_in_hand(
            conn, body.pan_id, parse_event_date(body.day), parse_event_decimal("amount", body.amount),
            body.instrument_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return CashInHandSaved(instrument_id=instrument_id)
