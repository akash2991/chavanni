"""What to know about net worth: money that may count twice, and the US account as a whole."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.us_account_returns import UsAccountReturns, us_account_returns
from chavanni.core.bank.display import masked
from chavanni.core.bank.money import UntoldTransfer, bank_in_scope, untold_transfers
from chavanni.core.clock import today_ist
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.bank import bank_snapshot
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache

router = APIRouter()


class UntoldTransferDto(BaseModel):
    """A family transfer dated after an old balance, which only the other account's statement has."""

    old_owner: str
    old_accounts: list[str] = Field(description="More than one when it isn't printed which it was.")
    balance_as_of: str
    other_owner: str
    other_account: str
    day: str
    amount: str
    counted_twice: bool = Field(
        description="True when the money is in both balances, false when it is in neither."
    )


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
    untold_transfers: list[UntoldTransferDto]
    counted_twice: str | None = Field(description="What such transfers may add to net worth.")
    counted_nowhere: str | None = Field(description="What they may leave out of it.")
    us_account: UsAccountDto | None = Field(
        description="Null without a counted US wallet, or when a part of the account isn't known."
    )


def _transfer_dto(t: UntoldTransfer) -> UntoldTransferDto:
    return UntoldTransferDto(
        old_owner=masked(t.owner_label),
        old_accounts=list(t.old_accounts),
        balance_as_of=t.balance_as_of.isoformat(),
        other_owner=masked(t.other_owner),
        other_account=t.other_account,
        day=t.day.isoformat(),
        amount=_s(abs(t.amount)) or "0.00",
        counted_twice=t.amount > 0,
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
    twice = sum((t.amount for t in found if t.amount > 0), Decimal(0))
    nowhere = -sum((t.amount for t in found if t.amount < 0), Decimal(0))
    account = cache.derived(
        ledger,
        ("us-account", pan),
        lambda: (us_account_returns(ledger, cache.replay(ledger), pan=pan),),
    )[0]
    return NetWorthNotesResponse(
        untold_transfers=[_transfer_dto(t) for t in found],
        counted_twice=_s(twice) if twice else None,
        counted_nowhere=_s(nowhere) if nowhere else None,
        us_account=_account_dto(account) if account is not None else None,
    )
