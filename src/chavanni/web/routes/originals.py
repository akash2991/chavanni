"""Look at a saved original file, or download it.

Every address has only an id of a database row (`source_files/refs.py`), so the server's log holds no
file name and no hash. A search and a password come in the body, never the address.
"""

from __future__ import annotations

import sqlite3
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from chavanni.core.config import Config
from chavanni.core.ingest.models import ChildBusyError, IngestionError, PasswordRequiredError
from chavanni.core.log_redaction import mask_pans_in_filename
from chavanni.core.source_files.pdf_pages import draw_page
from chavanni.core.source_files.refs import OriginalRef, TypedByHand, find_original
from chavanni.core.source_files.viewer import (
    PDF,
    file_format,
    find_text,
    load_original,
    sheet_page,
    sheets_of,
)
from chavanni.web.auth import require_full_session
from chavanni.web.routes.common import DbDep, get_config

router = APIRouter(prefix="/api/originals", tags=["source-files"])

FileId = Annotated[str, PathParam(max_length=64)]
_NO_SUCH_FILE = "Chavanni doesn't know this file."
# Even if a browser were to show the download, nothing in it could run or load.
_DOWNLOAD_POLICY = "default-src 'none'; frame-ancestors 'none'; sandbox"


class OriginalInfoDto(BaseModel):
    # Null for a transaction that was typed by hand.
    file_name: str | None
    format: Literal["pdf", "sheet"] | None
    size_bytes: int | None
    # Why there is nothing to show, and how to bring it back; "" when the file is here.
    problem: str


class OriginalRowsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sheet: Annotated[str, Field(max_length=200)] | None = None
    # The first row of the page; without it, the page with the row asked for.
    start: Annotated[int, Field(ge=1, le=10_000_000)] | None = None
    row: Annotated[int, Field(ge=1, le=10_000_000)] | None = None


class OriginalRowsDto(BaseModel):
    sheets: list[str]
    sheet: str
    start: int
    rows: list[list[str | None]]
    row_count: int
    column_count: int
    heading_row: int | None
    heading: list[str | None]
    # The rows asked for. More than one when several fit the transaction equally well.
    found: list[int]
    has_macros: bool


class OriginalFindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sheet: Annotated[str, Field(max_length=200)] | None = None
    text: Annotated[str, Field(max_length=200)]


class OriginalFindDto(BaseModel):
    rows: list[int]
    total: int


class OriginalPageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: Annotated[int, Field(ge=1, le=100_000)] | None = None
    # For this one answer only: never saved, and hidden if the request is ever printed.
    password: Annotated[SecretStr, Field(max_length=200)] | None = None


class OriginalPageDto(BaseModel):
    needs_password: bool
    page: int | None = None
    pages: int | None = None
    png_base64: str | None = None
    # Pages that may have the transaction asked for.
    found: list[int]


def _ref(request: Request, conn: sqlite3.Connection, file_id: str) -> tuple[Config, OriginalRef | TypedByHand]:
    config = get_config(request)
    require_full_session(request, conn, config)
    ref = find_original(conn, file_id)
    if ref is None:
        raise HTTPException(status_code=404, detail=_NO_SUCH_FILE)
    return config, ref


def _open(request: Request, conn: sqlite3.Connection, file_id: str) -> tuple[OriginalRef, bytes]:
    config, ref = _ref(request, conn, file_id)
    if isinstance(ref, TypedByHand):
        raise HTTPException(status_code=404, detail=_NO_SUCH_FILE)
    raw, problem = load_original(config, ref)
    if raw is None:
        raise HTTPException(status_code=409, detail=problem)
    return ref, raw


def _shown_name(conn: sqlite3.Connection, ref: OriginalRef) -> str:
    return mask_pans_in_filename(ref.file_name, [str(r[0]) for r in conn.execute("SELECT pan FROM pans")])


def _refusal(exc: IngestionError) -> HTTPException:
    return HTTPException(status_code=503 if isinstance(exc, ChildBusyError) else 422, detail=str(exc))


def attachment(name: str) -> str:
    """A `Content-Disposition` that no file name can break out of (RFC 6266)."""
    plain = "".join(c if c.isascii() and (c.isalnum() or c in " .-_()") else "_" for c in name)
    safe = "".join(c for c in name if c.isprintable() and c not in '/\\*:"<>|?').encode("utf-8", "replace")
    return f"attachment; filename=\"{plain or 'original'}\"; filename*=UTF-8''{quote(safe, safe='')}"


@router.get("/{file_id}", response_model=OriginalInfoDto)
def get_original(file_id: FileId, request: Request, conn: DbDep) -> OriginalInfoDto:
    """What the file is, and whether its saved copy is still the one that was imported."""
    config, ref = _ref(request, conn, file_id)
    if isinstance(ref, TypedByHand):
        return OriginalInfoDto(
            file_name=None, format=None, size_bytes=None,
            problem="This transaction was typed by hand, so there is no file for it.",
        )
    raw, problem = load_original(config, ref)
    return OriginalInfoDto(
        file_name=_shown_name(conn, ref), format=None if raw is None else file_format(raw),
        size_bytes=None if raw is None else len(raw), problem=problem,
    )


@router.get("/{file_id}/download", response_class=Response)
def download_original(file_id: FileId, request: Request, conn: DbDep) -> Response:
    """The file, byte for byte."""
    ref, raw = _open(request, conn, file_id)
    return Response(
        content=raw, media_type="application/octet-stream",
        headers={
            "Content-Disposition": attachment(_shown_name(conn, ref)),
            "Content-Security-Policy": _DOWNLOAD_POLICY,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{file_id}/rows", response_model=OriginalRowsDto)
def original_rows(
    file_id: FileId, body: OriginalRowsRequest, request: Request, conn: DbDep
) -> OriginalRowsDto:
    """One page of a sheet's rows, as text."""
    ref, raw = _open(request, conn, file_id)
    try:
        book = sheets_of(ref.sha256 or "", raw)
        page = sheet_page(book, ref, name=body.sheet, start=body.start, row=body.row)
    except IngestionError as exc:
        raise _refusal(exc) from exc
    return OriginalRowsDto(
        sheets=[s.name for s in book.sheets], sheet=page.sheet, start=page.start, rows=page.rows,
        row_count=page.row_count, column_count=page.column_count, heading_row=page.heading_row,
        heading=page.heading, found=page.found, has_macros=book.has_macros,
    )


@router.post("/{file_id}/find", response_model=OriginalFindDto)
def find_in_original(
    file_id: FileId, body: OriginalFindRequest, request: Request, conn: DbDep
) -> OriginalFindDto:
    ref, raw = _open(request, conn, file_id)
    try:
        rows, total = find_text(sheets_of(ref.sha256 or "", raw), name=body.sheet, text=body.text)
    except IngestionError as exc:
        raise _refusal(exc) from exc
    return OriginalFindDto(rows=rows, total=total)


@router.post("/{file_id}/page", response_model=OriginalPageDto)
def original_page(
    file_id: FileId, body: OriginalPageRequest, request: Request, conn: DbDep
) -> OriginalPageDto:
    """One page of a PDF, as a picture."""
    ref, raw = _open(request, conn, file_id)
    if file_format(raw) != PDF:
        raise HTTPException(status_code=422, detail="This file isn't a PDF.")
    password = body.password.get_secret_value() if body.password else None
    try:
        page = draw_page(raw, body.page, password, ref.clues)
    except PasswordRequiredError:
        return OriginalPageDto(needs_password=True, found=[])
    except IngestionError as exc:
        raise _refusal(exc) from exc
    return OriginalPageDto(
        needs_password=False, page=page.page, pages=page.pages, png_base64=page.png_base64, found=page.found
    )
