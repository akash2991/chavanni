"""What to know about net worth: old balances that money has moved from since, and the US account."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.us_account_returns import UsAccountReturns, us_account_returns
from chavanni.core.analytics.yearly_worth import year_name, yearly_worth
from chavanni.core.bank.display import masked
from chavanni.core.bank.money import UnsureBalance, bank_in_scope, unsure_balances, untold_transfers
from chavanni.core.clock import today_ist
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.bank import bank_snapshot
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache

router = APIRouter()


class UntoldTransferDto(BaseModel):
    day: str
    other_owner: str
    other_account: str
    amount: str
    left: bool = Field(description="True when it left the old account, false when it reached it.")


class UnsureBalanceDto(BaseModel):
    """A person's old bank balance with family transfers since, so what it is now isn't known.

    Other money may have moved too, so the transfers don't say how wrong net worth is.
    """

    owner: str
    accounts: list[str] = Field(
        description="More than one when it isn't printed which of them a transfer was with."
    )
    as_of: str = Field(description="The day of the balance, or of the oldest of them.")
    balance: str | None
    left: str | None = Field(description="Sent to family accounts since. Null when nothing was.")
    reached: str | None = Field(description="Received from family accounts since. Null when nothing was.")
    too_high_by_at_most: str | None = Field(
        description="The most net worth can count too much, unless the account was overdrawn. "
        "Null when the old balance isn't more than 0."
    )
    transfers: list[UntoldTransferDto]


class UsAccountDto(BaseModel):
    """Shares and dollar cash together, in rupees. Money goes in when it leaves the bank."""

    put_in: str = Field(description="GST and charges included; tax collected at source isn't.")
    taken_out: str
    value: str
    gain: str = Field(description="value + taken_out - put_in, and the sum of the three parts.")
    shares_gain: str
    cash_gain: str = Field(description="From the dollar's rate, on the cash still there.")
    currency_gain: str = Field(description="The same, on dollars already spent or sent back.")
    cash_value: str
    cash_cost: str
    xirr_pct: str | None
    xirr_annualised: bool


class NetWorthNotesResponse(BaseModel):
    unsure_balances: list[UnsureBalanceDto]
    us_account: UsAccountDto | None = Field(
        description="Null without a counted US wallet, or when a part of the account isn't known."
    )


def _unsure_dto(u: UnsureBalance) -> UnsureBalanceDto:
    return UnsureBalanceDto(
        owner=masked(u.owner_label),
        accounts=[b.account.label for b in u.accounts],
        as_of=u.as_of.isoformat(),
        balance=_s(u.balance),
        left=_s(u.left) if u.left else None,
        reached=_s(u.reached) if u.reached else None,
        too_high_by_at_most=_s(u.too_high_by_at_most),
        transfers=[
            UntoldTransferDto(
                day=t.day.isoformat(),
                other_owner=masked(t.other_owner),
                other_account=t.other_account,
                amount=_s(abs(t.amount)) or "0.00",
                left=t.amount > 0,
            )
            for t in u.transfers
        ],
    )


def _account_dto(r: UsAccountReturns) -> UsAccountDto:
    figures = (
        "put_in", "taken_out", "value", "gain", "shares_gain", "cash_gain", "currency_gain",
        "cash_value", "cash_cost",
    )
    return UsAccountDto(
        **{name: _s(getattr(r, name)) or "0.00" for name in figures},
        xirr_pct=_s(r.xirr.rate_pct, 1),
        xirr_annualised=r.xirr.annualised,
    )


@router.get("/api/net-worth-notes", response_model=NetWorthNotesResponse, tags=["portfolio"])
def get_net_worth_notes(
    request: Request, conn: DbDep, pan_id: str | None = Query(default=None)
) -> NetWorthNotesResponse:
    cache = get_ledger_cache(request)
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    ledger = cache.get(today_ist())
    snapshot = bank_snapshot(cache, conn) if ledger.bank_money else None
    mine = bank_in_scope(ledger, pan=pan)
    owners = {b.account.owner_id for b in mine}
    found = untold_transfers(snapshot.book, ledger.bank_money) if snapshot is not None else []
    # For one person, only what makes that person's own balance wrong.
    found = [t for t in found if t.owner_id in owners]
    account = cache.derived(
        ledger,
        ("us-account", pan),
        lambda: (us_account_returns(ledger, cache.replay(ledger), pan=pan),),
    )[0]
    return NetWorthNotesResponse(
        unsure_balances=[_unsure_dto(u) for u in unsure_balances(found)],
        us_account=_account_dto(account) if account is not None else None,
    )


class YearWorthDto(BaseModel):
    year: str = Field(description="The calendar year, or the financial year written with both of its years.")
    as_of: str = Field(description="31 December or 31 March, or today in the current year.")
    net_worth: str | None = Field(description="Null when a holding can't be valued that day.")
    first_counted: str = Field(
        description="Money that was there before: opening balances of bank accounts whose statements "
        "begin in the year, and cash first counted in it. Not in `added`."
    )
    added: str | None = Field(
        description="Change since the year before, less `first_counted`. Null for the first year."
    )


class YearlyWorthResponse(BaseModel):
    current_year: str
    years: list[YearWorthDto] = Field(description="Oldest first.")


@router.get("/api/net-worth-by-year", response_model=YearlyWorthResponse, tags=["portfolio"])
def get_net_worth_by_year(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    kind: Literal["calendar", "financial"] = Query(default="calendar"),
) -> YearlyWorthResponse:
    cache = get_ledger_cache(request)
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    ledger = cache.get(today_ist())
    years = cache.derived(ledger, ("net-worth-by-year", pan, kind), lambda: yearly_worth(ledger, kind, pan=pan))
    return YearlyWorthResponse(
        current_year=year_name(today_ist(), kind),
        years=[
            YearWorthDto(
                year=y.year,
                as_of=y.as_of.isoformat(),
                net_worth=_s(y.net_worth),
                first_counted=_s(y.first_counted) or "0.00",
                added=_s(y.added),
            )
            for y in years
        ],
    )
