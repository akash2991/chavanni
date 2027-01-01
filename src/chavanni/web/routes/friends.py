"""Money lent to friends: which bank payments belong to a loan, and what came back in cash."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from chavanni.core.bank import categories as cat
from chavanni.core.bank import store
from chavanni.core.bank.book import (
    BankBook,
    FriendBalance,
    Txn,
    friend_balances,
    loan_friend,
    rule_payee,
)
from chavanni.core.bank.display import masked
from chavanni.core.bank.friend_store import (
    FriendCash,
    FriendLoanError,
    checked_cash,
    checked_friend,
)
from chavanni.core.bank.narration import payee_key
from chavanni.core.clock import today_ist
from chavanni.core.loans.find import possible_friend_payments
from chavanni.web.auth import require_full_session
from chavanni.web.bank_schemas import BankDoneResponse
from chavanni.web.loan_schemas import (
    FriendCashRequest,
    FriendPaymentDto,
    FriendPaymentsRequest,
    FriendPaymentsResponse,
)
from chavanni.web.routes.bank import (
    _decide,
    _need_snapshot,
    _text,
    _txn_or_404,
    friend_id,
    payment_about,
)
from chavanni.web.routes.common import DbDep, get_config
from chavanni.web.schemas import SqliteId

router = APIRouter(tags=["loans"])

_MOST_FOUND = 100


def friend_payment_dto(book: BankBook, t: Txn) -> FriendPaymentDto:
    return FriendPaymentDto(
        txn_id=t.id, day=t.posted.isoformat(), direction=t.direction, account=t.account.label,
        owner_label=masked(t.account.owner_label), payee=masked(t.party.name or t.party.upi_id or t.narration),
        amount=_text(t.amount), said=t.id in book.friend_rows and loan_friend(book, t) != rule_payee(t),
        about=payment_about(book, t),
    )


def _friend_or_404(book: BankBook, wanted: str) -> FriendBalance:
    found = next((f for f in friend_balances(book) if f.confirmed and friend_id(f) == wanted), None)
    if found is None:
        raise HTTPException(status_code=404, detail="This loan isn't here any more.")
    return found


def _saved_name(f: FriendBalance) -> str:
    """How the friend is written down; the key where the name shown is spelled differently."""
    return f.name if payee_key(f.name) == f.payee else f.payee


def loan_of(txns: list[Txn], name: str | None) -> store.Decisions:
    """What to save when payments were for this friend's loan; None takes them off any."""
    if name is not None and any(t.part(*cat.FRIEND_LOANS) is None for t in txns):
        raise HTTPException(status_code=400, detail="This payment is split, and none of its parts is a loan to a friend.")
    # A split payment says it with one of its parts.
    categories = {
        t.id: None if name is None else cat.LENT if t.debit else cat.LOAN_RETURNED for t in txns if not t.parts
    }
    return store.Decisions(
        choices=categories, friend_rows={t.id: name for t in txns},
        confirmed={store.payment_said(i): c for i, c in categories.items()},
    )


def name_given(book: BankBook, name: str) -> str:
    """A friend picked from the list comes back as it was shown, with long numbers masked."""
    shown = [f for f in friend_balances(book) if f.confirmed and masked(f.name) == name.strip()]
    try:
        return _saved_name(shown[0]) if len(shown) == 1 else checked_friend(name)
    except FriendLoanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/friends/{friend}/payments", response_model=FriendPaymentsResponse)
def get_friend_payments(
    friend: str, request: Request, conn: DbDep,
    find: Annotated[str, Query(max_length=100)] = "",
) -> FriendPaymentsResponse:
    """The payments of a loan to a friend, and others that may be part of it."""
    require_full_session(request, conn, get_config(request))
    book = _need_snapshot(request, conn).book
    one = _friend_or_404(book, friend)
    by_id = {t.id: p for t in book.txns if (p := t.part(*cat.FRIEND_LOANS))}
    found = possible_friend_payments(book, one.payee, find)
    return FriendPaymentsResponse(
        linked=[friend_payment_dto(book, by_id[i]) for i in reversed(one.txn_ids)],
        found=[friend_payment_dto(book, t) for t in found[:_MOST_FOUND]],
        found_count=len(found),
    )


@router.post("/api/friends/payments", response_model=BankDoneResponse)
def set_friend_payments(body: FriendPaymentsRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Say who payments were really for. They get the category of a loan; taken off, the automatic one."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    book = snapshot.book
    txns = [_txn_or_404(snapshot, i) for i in dict.fromkeys(body.txn_ids)]
    if body.friend_id is not None and body.name is not None:
        raise HTTPException(status_code=400, detail="Give the friend's id or name, not both.")
    name = None
    if body.friend_id is not None:
        name = _saved_name(_friend_or_404(book, body.friend_id))
    elif body.name is not None:
        name = name_given(book, body.name)
    return _decide(request, conn, loan_of(txns, name), len(txns))


@router.post("/api/friends/{friend}/cash", response_model=BankDoneResponse)
def add_friend_cash(friend: str, body: FriendCashRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """A part of the loan that came back in cash. No balance and no net worth counts it."""
    require_full_session(request, conn, get_config(request))
    one = _friend_or_404(_need_snapshot(request, conn).book, friend)
    name = _saved_name(one)
    try:
        cash = checked_cash(FriendCash(body.amount, body.paid_on, body.note, name), today_ist())
    except FriendLoanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _decide(request, conn, store.Decisions(friend_cash={name: (*one.cash, cash)}), 1)


@router.post("/api/friends/{friend}/cash/{cash_id}/remove", response_model=BankDoneResponse)
def remove_friend_cash(friend: str, cash_id: SqliteId, request: Request, conn: DbDep) -> BankDoneResponse:
    require_full_session(request, conn, get_config(request))
    one = _friend_or_404(_need_snapshot(request, conn).book, friend)
    rest = tuple(c for c in one.cash if c.id != cash_id)
    if len(rest) == len(one.cash):
        raise HTTPException(status_code=404, detail="This cash isn't here any more.")
    return _decide(request, conn, store.Decisions(friend_cash={_saved_name(one): rest}), 1)
