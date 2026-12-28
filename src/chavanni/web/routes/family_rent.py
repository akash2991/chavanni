"""Family transfers that are rent for tax: say which, and see them by financial year."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from chavanni.core.bank import categories as cat
from chavanni.core.bank import family_rent as rent
from chavanni.core.bank import store
from chavanni.core.bank.book import BankBook, family_ends
from chavanni.core.bank.display import masked
from chavanni.core.clock import today_ist
from chavanni.web.auth import require_full_session
from chavanni.web.bank_schemas import BankDoneResponse
from chavanni.web.routes.bank import (
    OwnerQuery,
    _decide,
    _need_snapshot,
    _snapshot,
    _text,
    _txn_or_404,
)
from chavanni.web.routes.common import DbDep, get_config
from chavanni.web.schemas import SqliteId

router = APIRouter(tags=["bank"])

OwnerId = Annotated[str, Field(max_length=200)]


class FamilyRentRuleKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payer_id: OwnerId
    receiver_id: OwnerId
    start: date


class FamilyRentRuleRequest(FamilyRentRuleKey):
    # The last day; null while it goes on.
    end: date | None = None
    # Only payments of exactly this much; null takes any amount.
    amount: Annotated[Decimal, Field(gt=0, max_digits=15, decimal_places=2)] | None = None


class FamilyRentChoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: SqliteId
    # null goes back to the rules and the bank's text.
    is_rent: bool | None


class FamilyRentRuleDto(BaseModel):
    payer_id: str
    payer_label: str
    receiver_id: str
    receiver_label: str
    start: str
    end: str | None
    amount: str | None


class FamilyRentYearDto(BaseModel):
    fy: str
    payer_id: str
    payer_label: str
    receiver_id: str
    receiver_label: str
    amount: str | None = Field(description="None when no payment was seen and a month has no statement.")
    count: int
    paid_months: list[str]
    unpaid_months: list[str] = Field(description="The statements cover them and have no payment.")
    unknown_months: list[str] = Field(description="No payment seen, and the statements don't cover them.")


class FamilyRentPersonDto(BaseModel):
    fy: str
    owner_id: str
    owner_label: str
    paid: str | None = Field(description="None when a part isn't known.")
    received: str | None


class FamilyRentResponse(BaseModel):
    years: list[FamilyRentYearDto]
    people: list[FamilyRentPersonDto]
    rules: list[FamilyRentRuleDto]


def _label(book: BankBook, owner_id: str) -> str:
    return masked(book.family.labels.get(owner_id, "Someone no longer here"))


def _months(months: Iterable[date]) -> list[str]:
    return [f"{m:%Y-%m}" for m in months]


@router.get("/api/bank/family-rent", response_model=FamilyRentResponse)
def get_family_rent(request: Request, conn: DbDep, owner: OwnerQuery = None) -> FamilyRentResponse:
    """Rent one family member pays another, by financial year, newest first."""
    require_full_session(request, conn, get_config(request))
    snapshot = _snapshot(request, conn)
    if snapshot is None:
        return FamilyRentResponse(years=[], people=[], rules=[])
    book = snapshot.book
    years = rent.rent_years(book, today_ist(), owner)
    return FamilyRentResponse(
        years=[
            FamilyRentYearDto(
                fy=y.fy, payer_id=y.payer, payer_label=_label(book, y.payer), receiver_id=y.receiver,
                receiver_label=_label(book, y.receiver), amount=None if y.amount is None else _text(y.amount),
                count=y.count, paid_months=_months(y.paid), unpaid_months=_months(y.unpaid),
                unknown_months=_months(y.unknown),
            )
            for y in years
        ],
        people=[
            FamilyRentPersonDto(
                fy=p.fy, owner_id=p.owner, owner_label=_label(book, p.owner),
                paid=None if p.paid is None else _text(p.paid),
                received=None if p.received is None else _text(p.received),
            )
            for p in rent.rent_by_person(years) if not owner or p.owner == owner
        ],
        rules=[
            FamilyRentRuleDto(
                payer_id=r.payer, payer_label=_label(book, r.payer), receiver_id=r.receiver,
                receiver_label=_label(book, r.receiver), start=r.start.isoformat(),
                end=r.end and r.end.isoformat(), amount=None if r.amount is None else _text(r.amount),
            )
            for r in book.rent_rules if not owner or owner in (r.payer, r.receiver)
        ],
    )


@router.post("/api/bank/family-rent", response_model=BankDoneResponse)
def choose_family_rent(body: FamilyRentChoiceRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Say that one family transfer is rent for tax, or isn't. Both of its sides follow."""
    require_full_session(request, conn, get_config(request))
    t = _txn_or_404(_need_snapshot(request, conn), body.txn_id)
    if family_ends(t) is None or t.category != cat.FAMILY:
        raise HTTPException(status_code=400, detail="Only a transfer between two family members can be this.")
    choices: dict[int, bool | None] = {t.id: body.is_rent}
    if t.pair_id is not None:
        choices[t.pair_id] = None
    return _decide(request, conn, store.Decisions(rent=choices), 1)


@router.post("/api/bank/family-rent/rules", response_model=BankDoneResponse)
def save_family_rent_rule(body: FamilyRentRuleRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Transfers from one person to another are rent for tax. `changed` is how many fit so far."""
    require_full_session(request, conn, get_config(request))
    book = _need_snapshot(request, conn).book
    if not {body.payer_id, body.receiver_id} <= book.family.labels.keys():
        raise HTTPException(status_code=404, detail="This family member doesn't exist.")
    try:
        rule = rent.checked_rule(body.payer_id, body.receiver_id, body.start, body.end, body.amount)
    except rent.RentRuleError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _decide(
        request, conn, store.Decisions(rent_rules={rule.key: rule}), rent.payments_that_fit(book, rule)
    )


@router.post("/api/bank/family-rent/rules/remove", response_model=BankDoneResponse)
def remove_family_rent_rule(body: FamilyRentRuleKey, request: Request, conn: DbDep) -> BankDoneResponse:
    require_full_session(request, conn, get_config(request))
    book = _need_snapshot(request, conn).book
    key = (body.payer_id, body.receiver_id, body.start)
    rule = next((r for r in book.rent_rules if r.key == key), None)
    if rule is None:
        raise HTTPException(status_code=404, detail="This rule isn't there any more.")
    return _decide(
        request, conn, store.Decisions(rent_rules={key: None}), rent.payments_that_fit(book, rule)
    )
