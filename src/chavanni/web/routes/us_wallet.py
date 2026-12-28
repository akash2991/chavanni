"""Dollar cash at US brokers: balances, what they are made of, and the dated statement."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from chavanni.core.analytics.date_range import date_range
from chavanni.core.clock import today_ist
from chavanni.core.ledger.engine import compute_holdings
from chavanni.core.ledger.models import ZERO, Ledger
from chavanni.core.ledger.us_wallet import (
    UsWallet,
    WalletEntry,
    WalletTotals,
    wallet_totals,
    wallets_in_scope,
)
from chavanni.core.log_redaction import redact_text
from chavanni.core.rounding import to_paisa
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _scope_pan
from chavanni.web.routes.common import DbDep, PeriodQuery, get_config, get_ledger_cache, range_dto
from chavanni.web.routes.contributions import _in_family_order, _owner_fields
from chavanni.web.schemas import (
    SqliteId,
    UsWalletCashDto,
    UsWalletDto,
    UsWalletEntryDto,
    UsWalletPartsDto,
    UsWalletsResponse,
    UsWalletStatementResponse,
)

router = APIRouter()


def _wallet_dto(ledger: Ledger, w: UsWallet) -> UsWalletDto:
    fx = ledger.fx_store.lookup("USD", ledger.as_of) if ledger.fx_store is not None else None
    return UsWalletDto(
        **_owner_fields(ledger, w.owner_pan),
        broker=redact_text(w.broker),
        instrument_id=w.instrument_id,
        balance=f"{to_paisa(w.balance):.2f}",
        balance_inr=f"{to_paisa(w.balance * fx.rate):.2f}" if fx is not None else None,
        last_entry=w.last_day.isoformat(),
        counted=w.counted,
        problems=[redact_text(p) for p in w.problems],
        replaced=[
            UsWalletCashDto(instrument_id=c.instrument_id, name=redact_text(c.name))
            for c in w.replaced
        ],
        **_parts(w.totals),
        entry_count=len(w.entries),
    )


def _parts(t: WalletTotals) -> dict[str, str]:
    return {n: f"{to_paisa(getattr(t, n)):.2f}" for n in UsWalletPartsDto.model_fields}


def _entry_dto(e: WalletEntry) -> UsWalletEntryDto:
    return UsWalletEntryDto(
        day=e.day.isoformat(),
        kind=e.kind,
        name=redact_text(e.name) if e.name else None,
        money_in=f"{to_paisa(e.amount):.2f}" if e.amount is not None and e.amount >= ZERO else None,
        money_out=f"{to_paisa(-e.amount):.2f}" if e.amount is not None and e.amount < ZERO else None,
        fees=f"{to_paisa(e.fees):.2f}",
        tax_withheld=f"{to_paisa(e.tax_withheld):.2f}",
        balance=f"{to_paisa(e.balance):.2f}",
    )


@router.get("/api/us-wallet", response_model=UsWalletsResponse, tags=["portfolio"])
def get_us_wallets(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    bucket: str = Query(default="all"),
) -> UsWalletsResponse:
    """Dollar cash at US brokers, worked out from saved transfers and the ledger's trades."""
    ledger_cache = get_ledger_cache(request)
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    # The wallet pays for US stocks, so that filter shows it too, though it counts as cash.
    if bucket == "us_stocks":
        bucket = "all"
    ledger = ledger_cache.get(today_ist())

    def build() -> UsWalletsResponse:
        wallets = wallets_in_scope(ledger, pan=pan, bucket=bucket)
        order = _in_family_order(ledger, {w.owner_pan for w in wallets})
        wallets.sort(key=lambda w: (order.index(w.owner_pan), w.broker.casefold()))
        # The totals are the holdings' own, so this card and net worth can't differ.
        held = [
            h
            for h in compute_holdings(ledger, ledger_cache.replay(ledger), pan=pan, bucket=bucket)
            if h.us_wallet
        ]
        values = [h.market_value for h in held]
        usd = [max(w.balance, ZERO) for w in wallets if w.counted]
        rate = next((h for h in held if h.fx_rate is not None), None)
        known = [v for v in values if v is not None]
        return UsWalletsResponse(
            wallets=[_wallet_dto(ledger, w) for w in wallets],
            total=f"{to_paisa(sum(usd, ZERO)):.2f}" if usd else None,
            total_inr=(
                f"{to_paisa(sum(known, ZERO)):.2f}" if usd and len(known) == len(values) else None
            ),
            fx_rate=f"{rate.fx_rate:.4f}" if rate is not None else None,
            fx_rate_date=rate.fx_rate_date.isoformat() if rate is not None and rate.fx_rate_date else None,
            errors=[redact_text(e) for e in ledger.us_wallet_errors],
        )

    return ledger_cache.derived(ledger, ("us-wallet", pan, bucket), build)


@router.get(
    "/api/us-wallet/statement", response_model=UsWalletStatementResponse, tags=["portfolio"]
)
def get_us_wallet_statement(
    request: Request,
    conn: DbDep,
    pan_id: str,
    instrument_id: SqliteId,
    limit: int = Query(default=25, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    period: PeriodQuery = "ALL",
) -> UsWalletStatementResponse:
    """What moved one wallet's dollars in a period, latest first, with the balance after each entry."""
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    ledger = get_ledger_cache(request).get(today_ist())
    wallet = next(
        (w for w in ledger.us_wallets if (w.owner_pan, w.instrument_id) == (pan, instrument_id)),
        None,
    )
    if wallet is None:
        raise HTTPException(status_code=404, detail="No US wallet for this person and broker.")
    days = date_range(period, today_ist())
    latest_first = [e for e in wallet.entries[::-1] if days.has(e.day)]
    before = [e for e in wallet.entries if days.start is not None and e.day < days.start]
    return UsWalletStatementResponse(
        entries=[_entry_dto(e) for e in latest_first[offset : offset + limit]],
        total_count=len(latest_first),
        range=range_dto(days, wallet.entries[0].day),
        opening=f"{to_paisa(before[-1].balance):.2f}" if before else None,
        parts=UsWalletPartsDto(**_parts(wallet_totals(latest_first))),
    )
