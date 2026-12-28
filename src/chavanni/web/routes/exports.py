"""Ledger export routes."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    Request,
    Response,
)
from fastapi.responses import PlainTextResponse

from chavanni.core.export_files import archive_file, transactions_file
from chavanni.web.auth import (
    require_full_session,
)
from chavanni.web.presenters import (
    _scope_pan,
)
from chavanni.web.routes.common import (
    DbDep,
    get_config,
)

router = APIRouter()


@router.get("/api/export/ledger.csv", tags=["portfolio"])
def export_ledger_csv(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
) -> PlainTextResponse:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    file = transactions_file(conn, _scope_pan(conn, pan_id), sample=cfg.sample_mode)
    return PlainTextResponse(
        content=file.content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{file.name}"'},
    )


@router.get("/api/export/ledger.zip", tags=["portfolio"])
def export_ledger_zip(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
) -> Response:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    if pan_id is not None:
        raise HTTPException(
            status_code=400,
            detail="A complete ledger archive covers the whole household; clear the person filter to export it.",
        )
    file = archive_file(conn, sample=cfg.sample_mode)
    return Response(
        content=file.content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{file.name}"'},
    )
