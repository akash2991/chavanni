"""The Attention page: what needs someone to act, for one person or everyone."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core import attention
from chavanni.core.analytics.risk_notes import RiskNote
from chavanni.core.bank.display import masked
from chavanni.core.clock import today_ist
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.bank import bank_snapshot
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.routes.portfolio import _scope_holdings, build_overview

router = APIRouter()

# None of the items depends on the chart's period. This is the one the app starts with.
_PERIOD = "1Y"


class AttentionItemDto(BaseModel):
    key: str
    text: str
    detail: str | None
    amount: str | None
    link_label: str
    link_path: str
    note_key: str | None = Field(description="Set when it is a note, which can be dismissed or snoozed.")


class AttentionResponse(BaseModel):
    items: list[AttentionItemDto]
    undated_deposits: int = Field(
        description="Fixed deposits with no maturity date saved, so nobody can say when they are due."
    )


@router.get("/api/attention", response_model=AttentionResponse, tags=["portfolio"])
def get_attention(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    bucket: str = Query(default="all"),
) -> AttentionResponse:
    """Every open problem with where to fix it. What waits in the Inbox isn't listed again."""
    cache, cfg = get_ledger_cache(request), get_config(request)
    require_full_session(request, conn, cfg)
    pan = _scope_pan(conn, pan_id)
    today = today_ist()
    data = build_overview(cache, conn, cfg, pan, bucket, _PERIOD)
    ledger = cache.get(today)
    holdings = _scope_holdings(cache, ledger, pan, bucket)
    items = attention.figure_items(
        no_price=data.unpriced_count - data.rate_missing_count,
        no_rate=data.rate_missing_count,
        no_cost=data.cost_unknown_count,
        stale=[(c.source_kind, c.label) for c in data.freshness_chips if c.stale],
        notes=[RiskNote(**n.model_dump()) for n in data.risk_notes],
    )
    items += attention.wallet_items(ledger, pan)
    snapshot = bank_snapshot(cache, conn)
    if snapshot is not None:
        items += attention.bank_items(conn, snapshot, today, pan_id or None)
    deposits, undated = attention.deposit_items(ledger, cache.replay(ledger), holdings, pan)
    return AttentionResponse(
        items=[
            AttentionItemDto(
                key=i.key,
                text=masked(i.text),
                detail=None if i.detail is None else masked(i.detail),
                amount=_s(i.amount),
                link_label=i.link_label,
                link_path=i.link_path,
                note_key=i.note_key,
            )
            for i in items + deposits
        ],
        undated_deposits=undated,
    )
