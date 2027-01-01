"""What a person says about one bank payment: a note, whose loan to a friend it was, and its parts."""

from __future__ import annotations

from dataclasses import replace

from fastapi import APIRouter, HTTPException, Request

from chavanni.core.bank import store
from chavanni.core.bank.book import split_fault
from chavanni.core.bank.notes import NoteError, checked_note
from chavanni.core.bank.splits import SplitError, SplitPart, checked_split
from chavanni.core.clock import today_ist
from chavanni.web.auth import require_full_session
from chavanni.web.bank_schemas import BankDoneResponse, PaymentNoteRequest, PaymentSplitRequest
from chavanni.web.routes.bank import _decide, _matches, _need_snapshot, _txn_or_404
from chavanni.web.routes.common import DbDep, get_config
from chavanni.web.routes.friends import loan_of, name_given

router = APIRouter(tags=["bank"])


@router.post("/api/bank/notes", response_model=BankDoneResponse)
def set_payment_note(body: PaymentNoteRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Save a note beside the bank's own text. It files nothing: what it suggests comes with the payment."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    t = _txn_or_404(snapshot, body.txn_id)
    try:
        note = checked_note(body.note, today_ist(), snapshot.book.notes.get(t.id))
    except NoteError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    new = store.Decisions(notes={t.id: note})
    if body.friend is not None and body.friend.strip():
        new = replace(loan_of([t], name_given(snapshot.book, body.friend)), notes=new.notes)
    elif body.friend is not None and t.id in snapshot.book.friend_rows:
        # Still a loan, but the bank's own name counts again.
        new.friend_rows = {t.id: None}
    return _decide(request, conn, new, 1)


@router.post("/api/bank/splits", response_model=BankDoneResponse)
def split_payment(body: PaymentSplitRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Say what the parts of a payment were for. The bank's row stays; only figures by category change."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    t = _txn_or_404(snapshot, body.txn_id)
    split = None
    if body.parts:
        if not t.parts and (fault := split_fault(t, matched=bool(_matches(snapshot).get(t.id)))):
            raise HTTPException(status_code=400, detail=fault)
        try:
            split = checked_split(
                [SplitPart(p.category, p.amount, p.note) for p in body.parts], t.amount, t.direction,
                snapshot.book.splits.get(t.id, ()),
            )
        except SplitError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _decide(request, conn, store.Decisions(splits={t.id: split}), 1)
