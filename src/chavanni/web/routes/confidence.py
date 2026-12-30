"""The Quality page's levels: how sure each figure is, and what would raise the lowest ones."""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.date_range import date_range
from chavanni.core.bank.categories import NEEDS_REVIEW
from chavanni.core.bank.display import masked
from chavanni.core.bank.schema import bank_schema_version, get_meta
from chavanni.core.clock import today_ist
from chavanni.core.confidence.levels import MONEY_MOVED, Level, Rated
from chavanni.core.confidence.payload import (
    ConfidencePayload,
    DayPayload,
    WorkPayload,
    confidence_payload,
    days_payload,
    work_payload,
)
from chavanni.core.confidence.report import in_scope, people_names, rate_everything, worklist
from chavanni.core.confidence.worth import RATED_CHECKS
from chavanni.core.config import Config
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.settings import effective_staleness_days
from chavanni.core.tax_docs.store import load_documents
from chavanni.web.auth import require_full_session
from chavanni.web.routes.bank import OwnerQuery, bank_snapshot
from chavanni.web.routes.common import (
    DbDep,
    PeriodQuery,
    get_config,
    get_ledger_cache,
    range_dto,
    table_stamp,
)
from chavanni.web.schemas import RangeDto, SqliteId

router = APIRouter(tags=["portfolio"])


class ConfidenceResponse(BaseModel):
    range: RangeDto
    levels: ConfidencePayload
    rated_checks: list[str] = Field(description="Codes of the data checks that the levels already count.")
    days: list[DayPayload] = Field(description="One for each day it was saved, oldest first. Not for a date range.")


class ConfidenceWorkResponse(BaseModel):
    total: int = Field(description="Lines in the whole list; `items` has the first ones.")
    items: list[WorkPayload]


class DoubtDto(BaseModel):
    level: int
    reason: str
    step: str | None


class DoubtsResponse(BaseModel):
    payments: dict[int, DoubtDto] = Field(description="Of the payments asked about, those that aren't sure.")


def rated(cache: LedgerCache, conn: sqlite3.Connection, cfg: Config) -> list[Rated]:
    """The whole family's, once for each state of the data: it takes seconds."""
    bank = bank_snapshot(cache, conn)
    ledger = cache.get()

    def key():
        papers = conn.execute(
            "SELECT count(*), max(id), max(imported_at) FROM tax_documents"
        ).fetchone() if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'tax_documents'").fetchone() else ()
        return (
            "confidence", today_ist(), tuple(papers),
            get_meta(conn, "revision") if bank_schema_version(conn) else None,
            tuple(sorted(effective_staleness_days(conn, cfg).items())),
            table_stamp(conn, ("app_settings",)),
        )

    return cache.derived(
        ledger, key(),
        lambda: rate_everything(
            conn, ledger, cache.replay(ledger), bank, load_documents(conn), today=today_ist(),
            staleness=effective_staleness_days(conn, cfg),
        ),
        key_check=key,
    )


@router.get("/api/confidence", response_model=ConfidenceResponse)
def get_confidence(
    request: Request, conn: DbDep, owner: OwnerQuery = None, period: PeriodQuery = "ALL"
) -> ConfidenceResponse:
    """How much money is at each of the five levels, by area, person and year."""
    cache, cfg = get_ledger_cache(request), get_config(request)
    require_full_session(request, conn, cfg)
    days = date_range(period, today_ist())
    found = in_scope(rated(cache, conn, cfg), None, days.start, days.end)
    return ConfidenceResponse(
        range=range_dto(days, None),
        levels=confidence_payload(found, people_names(conn, bank_snapshot(cache, conn), found), owner),
        rated_checks=list(RATED_CHECKS),
        days=days_payload(conn, owner),
    )


@router.get("/api/confidence/work", response_model=ConfidenceWorkResponse)
def get_confidence_work(
    request: Request,
    conn: DbDep,
    owner: OwnerQuery = None,
    period: PeriodQuery = "ALL",
    area: Annotated[str | None, Query(max_length=20)] = None,
    level: Annotated[int | None, Query(ge=1, le=5, description="Only this level.")] = None,
    below: Annotated[int, Query(ge=2, le=6, description="Only levels under this one.")] = 4,
    limit: Annotated[int, Query(ge=1, le=200)] = 10,
) -> ConfidenceWorkResponse:
    """What to settle first: one line for everything that one answer or document would settle."""
    cache, cfg = get_ledger_cache(request), get_config(request)
    require_full_session(request, conn, cfg)
    days = date_range(period, today_ist())
    found = in_scope(rated(cache, conn, cfg), owner, days.start, days.end)
    chosen = [r for r in found if area in (None, r.area) and level in (None, int(r.level))]
    work = worklist(chosen, below if level is None else level + 1)
    names = people_names(conn, bank_snapshot(cache, conn), chosen)
    return ConfidenceWorkResponse(total=len(work), items=[work_payload(w, names) for w in work[:limit]])


@router.get("/api/confidence/doubts", response_model=DoubtsResponse)
def get_doubts(
    request: Request,
    conn: DbDep,
    payment: Annotated[list[SqliteId], Query(min_length=1, max_length=200)],
) -> DoubtsResponse:
    """The guesses and unknowns among some payments, to mark them where they are listed.

    A payment that waits for a category isn't in it: its page says so already.
    """
    cache, cfg = get_ledger_cache(request), get_config(request)
    require_full_session(request, conn, cfg)
    asked = set(payment)
    return DoubtsResponse(payments={
        i: DoubtDto(
            level=int(r.level), reason=masked(r.lowest.reason), step=r.lowest.step and masked(r.lowest.step.text)
        )
        for r in rated(cache, conn, cfg)
        if r.level <= Level.ESTIMATED and r.area in MONEY_MOVED and not (r.payee and r.payee[2] == NEEDS_REVIEW)
        for i in asked.intersection(r.txn_ids)
    })
