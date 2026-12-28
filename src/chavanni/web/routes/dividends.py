"""Dividends announced on shares the user held: the list, adding them, and dismissing rows (#381)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from fastapi import APIRouter, HTTPException, Query, Request

from chavanni.core.analytics.announced_dividends import (
    AnnouncedDividend,
    announced_dividends,
    dividend_coverage,
)
from chavanni.core.analytics.overview import _s
from chavanni.core.ledger.announced_dividend_entries import (
    AnnouncedDividendConflict,
    AnnouncedDividendMissing,
    DividendEntry,
    dismiss_announced_dividend,
    record_announced_dividends,
    restore_announced_dividend,
)
from chavanni.core.ledger.models import Ledger
from chavanni.core.ledger.save_keys import SaveKeyGone
from chavanni.core.number_format import plain_decimal
from chavanni.core.pans import pan_id_for
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _scope_pan
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache, table_stamp
from chavanni.web.schemas import (
    AnnouncedDividendDto,
    AnnouncedDividendRef,
    AnnouncedDividendsResponse,
    DividendCoverageDto,
    DividendCoverageGapDto,
    MatchedDividendDto,
    RecordAnnouncedDividendsRequest,
    RecordAnnouncedDividendsResponse,
)

router = APIRouter()

_STAMPED_TABLES = (
    "dividend_announcements",
    "dividend_announcement_files",
    "dividend_symbols",
    "dismissed_dividends",
)


def _day(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _row_dto(ledger: Ledger, row: AnnouncedDividend) -> AnnouncedDividendDto:
    per_share = row.amount_per_share
    return AnnouncedDividendDto(
        announcement_id=row.announcement_id,
        account_id=row.account_id,
        account_label=row.account_label,
        pan_id=pan_id_for(ledger, row.owner_pan),
        instrument_id=row.instrument_id,
        instrument_name=row.instrument_name,
        symbol=row.symbol,
        ex_date=_day(row.ex_date),
        record_date=_day(row.record_date),
        raw_purpose=row.raw_purpose,
        units=plain_decimal(row.units) if row.units is not None else None,
        amount_per_share=plain_decimal(per_share) if per_share is not None else None,
        gross_amount=_s(row.gross_amount),
        unknown_reason=row.unknown_reason,
        may_need_approval=row.may_need_approval,
        status=row.status,
        dismissed=row.dismissed,
        matches=[
            MatchedDividendDto(
                event_id=match.event_id,
                received_on=match.received_on.isoformat(),
                amount=_s(match.amount) or "0.00",
                account_id=match.account_id,
            )
            for match in row.matches
        ],
    )


@router.get(
    "/api/dividend-announcements", response_model=AnnouncedDividendsResponse, tags=["tax"]
)
def get_announced_dividends(
    request: Request, conn: DbDep, pan_id: str | None = Query(default=None)
) -> AnnouncedDividendsResponse:
    cfg = get_config(request)
    ledger_cache = get_ledger_cache(request)
    require_full_session(request, conn, cfg)
    pan = _scope_pan(conn, pan_id)
    ledger = ledger_cache.get()

    def key() -> tuple[object, ...]:
        return ("announced_dividends", pan, table_stamp(conn, _STAMPED_TABLES))

    def build() -> AnnouncedDividendsResponse:
        coverage = dividend_coverage(conn)
        return AnnouncedDividendsResponse(
            coverage=DividendCoverageDto(
                starts_on=_day(coverage.starts_on),
                last_file_on=_day(coverage.last_file_on),
                gaps=[
                    DividendCoverageGapDto(after=after.isoformat(), before=before.isoformat())
                    for after, before in coverage.gaps
                ],
            ),
            rows=[_row_dto(ledger, row) for row in announced_dividends(conn, ledger, pan=pan)],
        )

    return ledger_cache.derived(ledger, key(), build, key_check=key)


@router.post(
    "/api/dividend-announcements/record",
    response_model=RecordAnnouncedDividendsResponse,
    tags=["tax"],
)
def record_dividends(
    body: RecordAnnouncedDividendsRequest, request: Request, conn: DbDep
) -> RecordAnnouncedDividendsResponse:
    require_full_session(request, conn, get_config(request))
    try:
        event_ids = record_announced_dividends(
            conn,
            [DividendEntry(**row.model_dump()) for row in body.rows],
            save_key=body.save_key,
        )
    except AnnouncedDividendMissing as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (AnnouncedDividendConflict, SaveKeyGone) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RecordAnnouncedDividendsResponse(event_ids=event_ids)


def _change_row(
    change: Callable[..., None], body: AnnouncedDividendRef, request: Request, conn: DbDep
) -> None:
    require_full_session(request, conn, get_config(request))
    try:
        change(conn, body.announcement_id, body.account_id)
    except AnnouncedDividendMissing as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/dividend-announcements/dismiss", status_code=204, tags=["tax"])
def dismiss_dividend(body: AnnouncedDividendRef, request: Request, conn: DbDep) -> None:
    _change_row(dismiss_announced_dividend, body, request, conn)


@router.post("/api/dividend-announcements/restore", status_code=204, tags=["tax"])
def restore_dividend(body: AnnouncedDividendRef, request: Request, conn: DbDep) -> None:
    _change_row(restore_announced_dividend, body, request, conn)
