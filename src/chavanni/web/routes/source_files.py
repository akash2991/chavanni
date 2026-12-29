"""The source files check: the last result, and running it again."""

from __future__ import annotations

import dataclasses
import sqlite3
from threading import Lock

from fastapi import APIRouter, HTTPException, Request

from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.log_redaction import redact_text
from chavanni.core.source_files.model import SourceReport
from chavanni.core.source_files.saved import saved_files
from chavanni.core.source_files.verify import data_state, last_report, save_report, verify
from chavanni.core.statement_files import keep_statements
from chavanni.web.auth import require_full_session
from chavanni.web.bank_schemas import (
    SavedFileDto,
    SourceFileDto,
    SourceFilesResponse,
    SourceTypedDto,
)
from chavanni.web.routes.common import DbDep, get_config

router = APIRouter(tags=["source-files"])

# Every file is read again, one at a time; a second check at once would only slow both.
_CHECKING = Lock()


def _safe(value: object) -> object:
    """No PAN in anything shown, also inside a difference in the bank's text."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: _safe(v) for k, v in value.items()}
    return [_safe(v) for v in value] if isinstance(value, (list, tuple)) else value


def _response(
    conn: sqlite3.Connection, report: SourceReport | None, *, changed_since: bool
) -> SourceFilesResponse:
    keeps_originals = keep_statements(conn)
    saved = [SavedFileDto.model_validate(_safe(dataclasses.asdict(f))) for f in saved_files(conn)]
    if report is None:
        return SourceFilesResponse(
            checked_at=None, changed_since=False, keeps_originals=keeps_originals, files=[],
            saved=saved, typed_by_hand=[],
        )
    return SourceFilesResponse(
        checked_at=report.checked_at, changed_since=changed_since, keeps_originals=keeps_originals,
        files=[SourceFileDto.model_validate(_safe(dataclasses.asdict(f))) for f in report.files],
        saved=saved,
        typed_by_hand=[
            SourceTypedDto.model_validate(_safe(dataclasses.asdict(t))) for t in report.typed_by_hand
        ],
    )


@router.get("/api/source-files", response_model=SourceFilesResponse)
def get_source_files(request: Request, conn: DbDep) -> SourceFilesResponse:
    """Every file, and what the last check found. Reads no file."""
    require_full_session(request, conn, get_config(request))
    report = last_report(conn)
    return _response(
        conn, report, changed_since=report is not None and report.state != data_state(conn)
    )


@router.post("/api/source-files/verify", response_model=SourceFilesResponse)
def verify_source_files(request: Request, conn: DbDep) -> SourceFilesResponse:
    """Read every saved original again and compare it with the database. Repairs nothing."""
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    if not _CHECKING.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A check is already running. Try again in a minute.")
    try:
        ensure_bank_schema(conn)
        report = verify(conn, cfg)
        save_report(conn, report)
    finally:
        _CHECKING.release()
    return _response(conn, report, changed_since=False)
