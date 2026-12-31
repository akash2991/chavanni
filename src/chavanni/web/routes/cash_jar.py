"""Cash in hand: what came into the jar, what went out, and what still has no source."""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from chavanni.core.bank.book import Txn
from chavanni.core.bank.display import masked
from chavanni.core.bank.periods import ALL, PATTERN, PeriodError, read_period
from chavanni.core.cash_jar.file import movable, set_bank_row
from chavanni.core.cash_jar.jar import (
    DAILY_LIMIT,
    Flow,
    Jar,
    Line,
    cash_rows,
    daily_spending,
    fill_jar,
    flows,
    lines_of,
    total,
)
from chavanni.core.cash_jar.records import GoneError, Sources
from chavanni.core.cash_jar.store import ASIDE, IN, OUT, CashJarError, load_entries
from chavanni.core.clock import indian_fy, today_ist
from chavanni.core.ledger.models import ZERO
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.bank import bank_snapshot
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.schemas import SqliteId

router = APIRouter(tags=["portfolio"])


class CashUnsureDto(BaseModel):
    about: Literal["day", "amount", "purpose", "cash"]
    why: str


class CashLessDto(BaseModel):
    what: str
    amount: str


class CashEntryDto(BaseModel):
    id: str
    direction: Literal["in", "out", "not_tracked"]
    what: str
    amount: str | None = Field(description="Null isn't known, and is in no sum.")
    day: str | None = Field(description="Null isn't known: it counts in the total, but on no day.")
    owner_label: str
    known: Literal["bank", "app", "said"] = Field(
        description="How it is known: a bank statement, a record in the app, or only the person's word."
    )
    unsure: list[CashUnsureDto] = Field(description="What about it isn't confirmed.")
    less: list[CashLessDto] = Field(description="Taken off the record before the cash changed hands.")
    part_of_record: bool = Field(description="Whether it is only a part of its record.")
    problems: list[str]
    note: str
    instrument_id: int | None = Field(description="The investment its record is of.")
    txn_id: int | None = Field(description="The bank payment that is its record.")
    balance: str | None = Field(description="The family's cash after it, among entries with a day.")
    movable: bool = Field(description="Whether `/api/cash-jar/bank-row` can take it out again.")


class CashFlowDto(BaseModel):
    name: str
    amount: str
    things: int = Field(description="How many things it stands for: more than 1 for the small ones together.")
    entries: list[str] = Field(description="Their ids.")


class CashBankRowDto(BaseModel):
    txn_id: int
    direction: Literal["in", "out"]
    day: str
    amount: str
    account: str
    owner_label: str


class CashDailyDto(BaseModel):
    """Small withdrawals no entry has, assumed to be spent on daily needs. They are in no other figure here."""

    count: int
    amount: str
    limit: str = Field(description="The most one of them can be.")


class CashBankRowsDto(BaseModel):
    """Cash withdrawn from a bank, or paid into one, that isn't in the jar and isn't daily spending."""

    withdrawn: str
    paid_in: str
    rows: list[CashBankRowDto] = Field(description="Newest first.")


class CashCountDto(BaseModel):
    """The last cash in hand people entered, together."""

    amount: str
    day: str


class CashJarResponse(BaseModel):
    """Physical cash only. Bank balances and US wallets are never in it, and it changes no net worth."""

    balance: str = Field(
        description="Cash that should be in hand now, for the family: the last count and what moved since, or without "
        "one, all in less all out."
    )
    counted: CashCountDto | None = Field(description="Null when nobody entered how much cash there is.")
    missing: str = Field(
        description="What the entries can't explain. Above 0 more went out than came in: with a count, an unknown "
        "source. Below 0 it is an unknown use, or without a count, what is in hand."
    )
    unconfirmed: str = Field(description="Cash out that may not have been cash, or not as much.")
    missing_without_unconfirmed: str
    closed: bool = Field(description="Whether nothing is missing.")
    unknown: int = Field(description="Entries without an amount, which no sum has in it.")
    below_zero_from: str | None = Field(
        description="The first day more had gone out than the records show coming in by then."
    )
    years: list[str] = Field(description="Calendar years with entries, newest first.")
    financial_years: list[str]
    came: str = Field(description="Of the person and days asked for, as everything below.")
    went: str
    without_day: int = Field(description="Entries that aren't shown for these days because theirs isn't known.")
    flows_in: list[CashFlowDto]
    flows_out: list[CashFlowDto]
    entries: list[CashEntryDto] = Field(description="Without a day first, then newest first.")
    daily: CashDailyDto
    bank_rows: CashBankRowsDto
    not_tracked: list[CashEntryDto] = Field(description="Bank payments kept out of the jar, in no figure here.")


class CashBankRowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: SqliteId
    put: Literal["jar", "not_tracked"] | None = Field(description="Null takes back what was chosen.")
    note: Annotated[str, Field(max_length=500)] = Field(default="", description="Why it isn't tracked in cash.")


class CashJarSaved(BaseModel):
    balance: str


def _text(value: Decimal) -> str:
    return _s(value) or "0.00"


def _entry_dto(line: Line) -> CashEntryDto:
    e = line.entry
    return CashEntryDto(
        id=e.id, direction=e.direction, what=masked(line.what), amount=_s(line.amount),  # type: ignore[arg-type]
        day=line.day.isoformat() if line.day else None, owner_label=masked(line.owner_label), known=line.known,  # type: ignore[arg-type]
        unsure=[CashUnsureDto(about=about, why=masked(why)) for about, why in e.unsure.items()],  # type: ignore[arg-type]
        less=[CashLessDto(what=masked(what), amount=_text(amount)) for what, amount in e.less],
        part_of_record=e.part is not None, problems=[masked(p) for p in line.problems], note=masked(e.note),
        instrument_id=line.instrument_id, txn_id=line.txn_id, balance=_s(line.balance),
        movable=movable(e),
    )


def _flow_dto(flow: Flow) -> CashFlowDto:
    return CashFlowDto(
        name=masked(flow.name), amount=_text(flow.amount), things=flow.things, entries=[x.entry.id for x in flow.lines]
    )


def _row_dto(t: Txn) -> CashBankRowDto:
    return CashBankRowDto(
        txn_id=t.id, direction=_way(t), day=t.posted.isoformat(), amount=_text(t.moved), account=t.account.label,
        owner_label=masked(t.account.owner_label),
    )


def _way(t: Txn) -> Literal["in", "out"]:
    """Out of the bank is into the jar."""
    return IN if t.debit else OUT  # type: ignore[return-value]


def _sources(request: Request, conn: sqlite3.Connection) -> Sources:
    cache = get_ledger_cache(request)
    snapshot = bank_snapshot(cache, conn)
    return Sources(conn, cache.get(), snapshot.book if snapshot else None)


def _jar(of: Sources) -> Jar:
    return fill_jar(of, load_entries(of.conn))


@router.get("/api/cash-jar", response_model=CashJarResponse)
def get_cash_jar(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    period: Annotated[str, Query(pattern=PATTERN)] = ALL,
) -> CashJarResponse:
    """Cash in hand as one jar. Which cash paid for what isn't worked out: it is one pool."""
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    try:
        days = read_period(period, [], [], today_ist())
    except PeriodError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    of = _sources(request, conn)
    jar = _jar(of)
    owner = of.ledger.pans[pan].pan_id if pan else None
    lines, without_day = lines_of(jar.lines, owner, days)

    def asked_for(rows: list[Txn]) -> list[Txn]:
        return [t for t in rows if owner in (None, t.account.owner_id) and days.has(t.posted)]

    rows = asked_for(cash_rows(of.book, jar)) if of.book else []
    daily = asked_for(daily_spending(of.book, jar)) if of.book else []
    dated = [line.day for line in jar.lines if line.day]
    below = jar.below_zero
    return CashJarResponse(
        balance=_text(jar.balance), missing=_text(jar.missing), unconfirmed=_text(jar.unconfirmed),
        missing_without_unconfirmed=_text(jar.missing - jar.unconfirmed),
        counted=CashCountDto(amount=_text(jar.count.amount), day=jar.count.day.isoformat()) if jar.count else None,
        closed=jar.closed, unknown=jar.unknown,
        below_zero_from=below.day.isoformat() if below and below.day else None,
        years=sorted({str(day.year) for day in dated}, reverse=True),
        financial_years=sorted({indian_fy(day) for day in dated}, reverse=True),
        came=_text(total(lines, is_in=True)), went=_text(total(lines, is_in=False)), without_day=without_day,
        flows_in=[_flow_dto(f) for f in flows(lines, is_in=True)],
        flows_out=[_flow_dto(f) for f in flows(lines, is_in=False)],
        entries=[_entry_dto(line) for line in reversed(lines)],
        daily=CashDailyDto(
            count=len(daily), amount=_text(sum((t.moved for t in daily), ZERO)), limit=_text(DAILY_LIMIT)
        ),
        bank_rows=CashBankRowsDto(
            withdrawn=_text(sum((t.moved for t in rows if t.debit), ZERO)),
            paid_in=_text(sum((t.moved for t in rows if t.credit), ZERO)), rows=[_row_dto(t) for t in rows],
        ),
        not_tracked=[_entry_dto(line) for line in lines_of(jar.aside, owner, days)[0]],
    )


@router.post("/api/cash-jar/bank-row", response_model=CashJarSaved)
def post_cash_bank_row(body: CashBankRowRequest, request: Request, conn: DbDep) -> CashJarSaved:
    """Put cash withdrawn from a bank, or paid into one, in the jar, say it isn't tracked, or take either back."""
    require_full_session(request, conn, get_config(request))
    of = _sources(request, conn)
    t = of.txns.get(body.txn_id)
    if t is None:
        raise HTTPException(status_code=404, detail="This payment isn't in your bank statements.")
    if body.put and t not in cash_rows(of.book, _jar(of)):  # type: ignore[arg-type]
        raise HTTPException(status_code=400, detail="This payment has been answered already, or isn't cash.")
    way = {None: None, "jar": _way(t), "not_tracked": ASIDE}[body.put]
    try:
        set_bank_row(conn, of, t.id, way, body.note if way == ASIDE else "")
    except (CashJarError, GoneError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return CashJarSaved(balance=_text(_jar(of).balance))
