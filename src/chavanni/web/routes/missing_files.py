"""The family's own list of files still to add. Temporary: the page and this route go together."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from chavanni.core.log_redaction import mask_pans_in_text
from chavanni.web.auth import require_full_session
from chavanni.web.routes.common import DbDep, get_config

router = APIRouter()

FILE_NAME = "MISSING.md"


class MissingFilesResponse(BaseModel):
    text: str | None = Field(description="`MISSING.md` in the data folder, or null without one.")


@router.get("/api/missing-files", response_model=MissingFilesResponse, tags=["system"])
def get_missing_files(request: Request, conn: DbDep) -> MissingFilesResponse:
    """The list as written. It is only read, never changed."""
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    path = cfg.data_dir / FILE_NAME
    if not path.is_file():
        return MissingFilesResponse(text=None)
    # Dots in place of the masker's asterisks, which would read as bold.
    text = mask_pans_in_text(path.read_text(encoding="utf-8")).replace("******", "••••••")
    return MissingFilesResponse(text=text)
