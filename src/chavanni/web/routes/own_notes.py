"""The family's own notes in the data folder, shown as pages. They are only read, never changed."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from chavanni.core.log_redaction import mask_pans_in_text
from chavanni.web.auth import require_full_session
from chavanni.web.routes.common import DbDep, get_config

router = APIRouter()

MISSING_FILE = "MISSING.md"
PLANNING_FILE = "PLANNING.md"


class OwnNoteResponse(BaseModel):
    text: str | None = Field(description="The file in the data folder as written, PANs masked, or null without one.")


def _own_note(request: Request, conn: DbDep, name: str) -> OwnNoteResponse:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    path = cfg.data_dir / name
    if not path.is_file():
        return OwnNoteResponse(text=None)
    # Dots in place of the masker's asterisks, which would read as bold.
    text = mask_pans_in_text(path.read_text(encoding="utf-8")).replace("******", "••••••")
    return OwnNoteResponse(text=text)


@router.get("/api/missing-files", response_model=OwnNoteResponse, tags=["system"])
def get_missing_files(request: Request, conn: DbDep) -> OwnNoteResponse:
    """The list of files still to add, `MISSING.md`. Temporary: the page and this route go together."""
    return _own_note(request, conn, MISSING_FILE)


@router.get("/api/planning", response_model=OwnNoteResponse, tags=["system"])
def get_planning(request: Request, conn: DbDep) -> OwnNoteResponse:
    """The planning questions, their answers and what to do, `PLANNING.md`."""
    return _own_note(request, conn, PLANNING_FILE)
