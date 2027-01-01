"""The family's own notes in the data folder, shown as pages. They are only read, never changed."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from chavanni.core.clock import today_ist
from chavanni.core.log_redaction import mask_pans_in_text
from chavanni.web.auth import require_full_session
from chavanni.web.routes.common import DbDep, get_config

router = APIRouter()

MISSING_FILE = "MISSING.md"
PLANNING_FILE = "PLANNING.md"


class OwnNoteResponse(BaseModel):
    text: str | None = Field(description="The file in the data folder as written, PANs masked, or null without one.")


class PlanningResponse(OwnNoteResponse):
    today: date = Field(description="Today in India, to count the days left to each step's date from.")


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


@router.get("/api/planning", response_model=PlanningResponse, tags=["system"])
def get_planning(request: Request, conn: DbDep) -> PlanningResponse:
    """The planning questions, their answers and what to do, `PLANNING.md`, which other pages show their part of."""
    return PlanningResponse(text=_own_note(request, conn, PLANNING_FILE).text, today=today_ist())
