"""New money put into mutual funds and sent to a US broker, split into SIP and lump sum."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

from fastapi import APIRouter, Query, Request

from chavanni.core.analytics.contributions import (
    DepositSplit,
    Split,
    deposit_contributions,
    first_contribution,
    fund_contributions,
    new_money,
    sum_deposit_splits,
    sum_splits,
    us_buyers,
)
from chavanni.core.analytics.date_range import date_range
from chavanni.core.broker_deposits import (
    BrokerDeposit,
    BrokerDepositsError,
    load_broker_deposits,
)
from chavanni.core.clock import today_ist
from chavanni.core.ledger.models import US_MONEY_BUCKETS, ZERO, Ledger
from chavanni.core.log_redaction import redact_text
from chavanni.core.pans import pan_id_for
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.common import (
    DbDep,
    PeriodQuery,
    get_config,
    get_ledger_cache,
    range_dto,
    table_stamp,
)
from chavanni.web.schemas import (
    ContributionSplitDto,
    ContributionsResponse,
    FundContributionRowDto,
    FundContributionsDto,
    NewMoneyDto,
    UsDepositRowDto,
    UsDepositsDto,
)

router = APIRouter()


def _split_dto(split: Split) -> ContributionSplitDto:
    def figure(value: Decimal, count: int) -> str | None:
        # With an unknown amount around, "none found" isn't the same as ₹0.
        return None if count == 0 and split.unknown_count else _s(value)

    return ContributionSplitDto(
        sip=figure(split.sip, split.sip_count),
        sip_by_pattern=_s(split.sip_by_pattern),
        lump_sum=figure(split.lump_sum, split.lump_sum_count),
        total=figure(split.total, split.sip_count + split.lump_sum_count),
        sip_count=split.sip_count,
        sip_by_pattern_count=split.sip_by_pattern_count,
        lump_sum_count=split.lump_sum_count,
        unknown_count=split.unknown_count,
    )


def _owner_fields(ledger: Ledger, pan: str | None) -> dict[str, str | None]:
    info = ledger.pans.get(pan) if pan else None
    return {
        "pan_id": pan_id_for(ledger, pan),
        "label": redact_text(info.label) if info else "No owner set",
    }


def _in_family_order[P: (str, str | None)](ledger: Ledger, pans: Iterable[P]) -> list[P]:
    def rank(pan: P) -> tuple[bool, bool, str]:
        info = ledger.pans.get(pan) if pan else None
        return (info is None, not (info and info.is_primary), info.label.casefold() if info else "")

    return sorted(pans, key=rank)


def _deposits_dto(ledger: Ledger, splits: dict[str, DepositSplit]) -> UsDepositsDto:
    total = sum_deposit_splits(splits.values())
    by_pan = {info.pan: splits[info.pan_id] for info in ledger.pans.values() if info.pan_id in splits}
    return UsDepositsDto(
        rows=[
            UsDepositRowDto(
                **_owner_fields(ledger, pan),
                inr=_split_dto(by_pan[pan].inr),
                usd=_split_dto(by_pan[pan].usd),
            )
            for pan in _in_family_order(ledger, by_pan)
        ],
        total_inr=_split_dto(total.inr),
        total_usd=_split_dto(total.usd),
        gst_inr=None if total.gst_unknown_count == total.inr.sip_count + total.inr.lump_sum_count
        else _s(total.gst_inr),
        gst_unknown_count=total.gst_unknown_count,
    )


def _new_money_dto(split: Split | None, without_deposits: list[str]) -> NewMoneyDto:
    sip_pct = split.sip_pct if split else None
    return NewMoneyDto(
        split=_split_dto(split) if split else None,
        sip_pct=None if sip_pct is None else f"{sip_pct:.1f}",
        lump_sum_pct=None if sip_pct is None else f"{100 - sip_pct:.1f}",
        us_purchases_without_deposits=without_deposits,
    )


@router.get("/api/contributions", response_model=ContributionsResponse, tags=["portfolio"])
def get_contributions(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    bucket: str = Query(default="all"),
    period: PeriodQuery = "ALL",
) -> ContributionsResponse:
    """SIP and lump sum totals of a period. US deposits are in them for the buckets `all` and `us_stocks`."""
    cfg = get_config(request)
    ledger_cache = get_ledger_cache(request)
    require_full_session(request, conn, cfg)
    pan = _scope_pan(conn, pan_id)
    ledger = ledger_cache.get()
    days = date_range(period, today_ist())

    def key_fn():
        return ("contributions", pan, bucket, days, table_stamp(conn, ("app_settings",)))

    def build() -> ContributionsResponse:
        funds = fund_contributions(ledger, pan=pan, bucket=bucket, days=days)
        metal = (
            sum_splits(fund_contributions(ledger, pan=pan, bucket="metals", days=days).values()).total
            if bucket == "all"
            else ZERO
        )
        saved: tuple[BrokerDeposit, ...] = ()
        errors: tuple[str, ...] = ()
        if bucket in US_MONEY_BUCKETS:
            try:
                saved = load_broker_deposits(conn)
            except BrokerDepositsError as exc:
                errors = exc.problems
        deposits = deposit_contributions(saved, owner_id=pan_id_for(ledger, pan), days=days)
        # A damaged list can't say whose deposits are missing, nor how much they add up to.
        no_deposits = (
            []
            if errors
            else [
                owner
                for owner in us_buyers(ledger, pan=pan, bucket=bucket, days=days)
                if pan_id_for(ledger, owner) not in {d.owner_id for d in saved if not d.is_withdrawal}
            ]
        )
        return ContributionsResponse(
            range=range_dto(
                days, first_contribution(ledger, saved, days, pan=pan, bucket=bucket)
            ),
            total=_new_money_dto(
                None if errors else new_money(funds, deposits),
                [str(_owner_fields(ledger, o)["label"]) for o in _in_family_order(ledger, no_deposits)],
            ),
            mutual_funds=FundContributionsDto(
                rows=[
                    FundContributionRowDto(
                        **_owner_fields(ledger, owner), split=_split_dto(funds[owner])
                    )
                    for owner in _in_family_order(ledger, funds)
                ],
                total=_split_dto(sum_splits(funds.values())),
                metal_total=_s(metal) if metal else None,
            )
            if funds
            else None,
            us_deposits=_deposits_dto(ledger, deposits) if deposits else None,
            us_deposits_errors=list(errors),
        )

    return ledger_cache.derived(ledger, key_fn(), build, key_check=key_fn)
