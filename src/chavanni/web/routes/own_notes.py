"""The family's own notes in the data folder, shown as pages. They are only read, never changed."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from chavanni.core.bank.todo import TodoError, TodoState, checked_state, load_todo, set_todo
from chavanni.core.clock import today_ist
from chavanni.core.log_redaction import mask_pans_in_text
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _validate_note_key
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


class TodoSaid(BaseModel):
    state: Literal["open", "done", "not_needed", "later"] = Field(
        description="`later` is put off until `until`; from that day the row is given as `open` again."
    )
    until: date | None = Field(default=None, description="The day a row put off comes back. Only with `later`.")
    pinned: bool = Field(default=False, description="Kept at the top of the list.")


class TodoRow(TodoSaid):
    key: str = Field(description="The step or question of PLANNING.md this is about, as the page names it.")


class TodoResponse(BaseModel):
    today: date = Field(description="Today in India, which decides whether a row put off is back.")
    rows: list[TodoRow] = Field(description="Only rows something was said about and still holds today.")


def _row(key: str, said: TodoState) -> TodoRow:
    return TodoRow(key=key, state=said.state, until=said.until, pinned=said.pinned)  # type: ignore[arg-type]


@router.get("/api/todo", response_model=TodoResponse, tags=["system"])
def get_todo(request: Request, conn: DbDep) -> TodoResponse:
    """What was said about the rows of the To do page: done, not needed, put off, pinned."""
    require_full_session(request, conn, get_config(request))
    today = today_ist()
    rows = [_row(key, said.on(today)) for key, said in load_todo(conn).items()]
    return TodoResponse(today=today, rows=[r for r in rows if r.state != "open" or r.pinned])


@router.put("/api/todo/{key:path}", response_model=TodoRow, tags=["system"])
def put_todo(key: str, body: TodoSaid, request: Request, conn: DbDep) -> TodoRow:
    """Say one thing about a row. `open` without a pin forgets the row, which is how anything is undone."""
    require_full_session(request, conn, get_config(request))
    _validate_note_key(conn, key)
    try:
        said = checked_state(key, body.state, body.until, body.pinned, today_ist())
    except TodoError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    set_todo(conn, key, said)
    return _row(key, said)
