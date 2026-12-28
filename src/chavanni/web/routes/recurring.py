"""The Recurring page: payments that repeat, and the least a month costs."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from chavanni.core.bank import recurring as rec
from chavanni.core.bank import store
from chavanni.core.bank.display import masked
from chavanni.core.bank.insurance import find_payments
from chavanni.core.bank.recurring_payees import COMMITTED, GROUPS
from chavanni.core.bank.schema import get_meta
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
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.schemas import SqliteId

router = APIRouter(tags=["bank"])

Group = Literal["rent", "loan", "insurance", "bills", "house_help", "subscriptions", "help", "other"]
Every = Literal["monthly", "two_monthly", "quarterly", "half_yearly", "yearly", "irregular"]

# The payments listed under one item; `payment_count` has all of them.
_MAX_PAYMENTS = 36
# Statements end a few days before today even when they are new.
_BEHIND_DAYS = 35


class RecurringPaymentDto(BaseModel):
    txn_id: int = Field(description="Below zero for a premium entered by hand on the Insurance page.")
    day: str
    amount: str
    account: str
    owner_label: str


class RecurringItemDto(BaseModel):
    id: int = Field(
        description="Its newest payment. Send it back to answer about this item. Below zero when all were entered by hand."
    )
    name: str
    group: Group
    kind: str = Field(description="What a policy covers, where the payments say; else empty.")
    every: Every
    latest: str
    average: str | None = Field(description="Set when the amount changes each time; the cost then uses it.")
    several_a_month: bool
    amount: str = Field(
        description="What each time costs. With `irregular`, all of a year; for a policy no longer seen, the last known."
    )
    estimated: Literal["", "part_year", "tax_removed"] = Field(
        description="`part_year`: scaled up from fewer months. `tax_removed`: without the 18% GST the bank payment had."
    )
    counted: int = Field(description="With `irregular`: how many payments the amount adds up.")
    covered_months: int = Field(description="With `irregular`: how many of the 12 months have statements.")
    said_month: str = Field(description="The month a person says it was last paid, such as 2026-01; else empty.")
    monthly_cost: str
    yearly_cost: str
    first_paid: str
    last_paid: str
    next_expected: str | None
    standing: Literal["on_time", "missed", "no_statement", "stopped", "unseen"]
    statements_end: str | None = Field(
        description="With `no_statement`: the last day of the statements that would show the payment."
    )
    owner_id: str
    owner_label: str
    last_owner_label: str = Field(description="Who made the last payment, which can be a relative.")
    confirmed: bool
    finished: Literal["", "matured", "all_paid", "last_unseen"] = Field(
        description="Why nothing more is due, by an insurance policy's own papers."
    )
    why: Literal["", "too_few", "own_account", "maybe_family", "old_statement", "unclear"]
    card_since: bool = Field(description="It stopped, and this person paid card bills since.")
    payment_count: int
    payments: list[RecurringPaymentDto]


class RecurringCostDto(BaseModel):
    monthly: str
    yearly: str
    count: int


class RecurringGroupDto(RecurringCostDto):
    group: Group
    committed: bool


class RecurringOwnerDto(RecurringCostDto):
    owner_id: str
    owner_label: str


class RecurringDueDto(BaseModel):
    id: int
    name: str
    group: Group
    day: str
    amount: str


class RecurringMonthDto(BaseModel):
    month: str
    total: str
    by_group: dict[str, str]
    dues: list[RecurringDueDto] = Field(description="What isn't paid every month.")


class RecurringCardDto(BaseModel):
    monthly: str
    yearly: str
    months: int


class RecurringBehindDto(BaseModel):
    account: str
    owner_label: str
    statements_end: str


class RecurringResponse(BaseModel):
    has_statements: bool = Field(description="Whether this person, or anyone, has a bank statement here.")
    # null when nothing repeats: the least isn't known, which is not nothing.
    total: RecurringCostDto | None
    committed: RecurringCostDto | None
    regular: RecurringCostDto | None
    groups: list[RecurringGroupDto]
    people: list[RecurringOwnerDto]
    months: list[RecurringMonthDto]
    card: RecurringCardDto | None = Field(description="Average card bills a month. They hide what was bought.")
    behind: list[RecurringBehindDto] = Field(description="Accounts whose statements end too early to show new payments.")
    items: list[RecurringItemDto]
    maybe: list[RecurringItemDto]
    by_card: list[RecurringItemDto] = Field(
        description="Yearly ones the bank no longer shows, whose payer has card bills. Not in any total."
    )
    by_card_cost: RecurringCostDto | None = Field(description="What `by_card` would add.")
    stopped: list[RecurringItemDto]
    dismissed: list[RecurringItemDto]


class RecurringAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: SqliteId
    # null goes back to working it out.
    kind: Group | Literal["not_recurring"] | None
    # Needed with a group.
    every: Every | None = None
    # For one that no longer shows in the bank, with what was last paid and when, where known.
    unseen: Literal["", "paying", "ended"] = ""
    amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    paid_month: str = Field(default="", max_length=7)


def _cost(c: rec.Cost) -> RecurringCostDto:
    return RecurringCostDto(monthly=_text(c.monthly), yearly=_text(c.yearly), count=c.count)


def recurring_payments(request: Request, conn: DbDep, book: rec.BankBook) -> rec.Found:
    cache, today = get_ledger_cache(request), today_ist()

    def key():
        return ("recurring", get_meta(conn, "revision"), today, book.small_amount)

    return cache.derived(
        cache.get(), key(), lambda: find_payments(conn, book, today), key_check=key
    )


@router.get("/api/bank/recurring", response_model=RecurringResponse)
def get_recurring(request: Request, conn: DbDep, owner: OwnerQuery = None) -> RecurringResponse:
    """What is paid again and again, what may be, what stopped, and what it adds up to."""
    require_full_session(request, conn, get_config(request))
    snapshot = _snapshot(request, conn)
    has = snapshot is not None and any(not owner or a.owner_id == owner for a in snapshot.book.accounts)
    # Someone without a statement can have premiums entered by hand.
    if snapshot is None or not (has or any(i.owner_id == owner for i in recurring_payments(request, conn, snapshot.book).items)):
        return RecurringResponse(
            has_statements=False, total=None, committed=None, regular=None, groups=[], people=[], months=[],
            card=None, behind=[], items=[], maybe=[], by_card=[], by_card_cost=None, stopped=[], dismissed=[],
        )
    book, today = snapshot.book, today_ist()
    found = recurring_payments(request, conn, book)
    labels = {i: masked(n) for i, n in book.family.labels.items()} | {
        a.owner_id: masked(a.owner_label) for a in book.accounts
    }

    def of_owner(items: list[rec.Item]) -> list[rec.Item]:
        return [i for i in items if not owner or i.owner_id == owner]

    def dto(i: rec.Item) -> RecurringItemDto:
        return RecurringItemDto(
            id=i.id, name=masked(i.name), group=i.group, kind=i.kind, every=i.every.key, latest=_text(i.latest),
            average=None if i.average is None else _text(i.average), several_a_month=i.summed, amount=_text(i.amount), estimated=i.estimated, counted=i.counted,
            covered_months=i.covered_months, said_month=i.said_month,
            monthly_cost=_text(i.yearly / 12), yearly_cost=_text(i.yearly), first_paid=i.first.isoformat(),
            last_paid=i.last.isoformat(), next_expected=i.next and i.next.isoformat(), standing=i.standing,
            statements_end=i.statements_end and i.statements_end.isoformat(), owner_id=i.owner_id,
            owner_label=labels[i.owner_id], last_owner_label=labels[i.last_owner_id], confirmed=i.confirmed,
            finished=i.finished, why=i.why, card_since=i.card_since, payment_count=len(i.payments),
            payments=[
                RecurringPaymentDto(
                    txn_id=t.id, day=t.posted.isoformat(), amount=_text(t.debit), account=t.account.label if t.id > 0 else t.account.bank,
                    owner_label=labels[t.account.owner_id],
                )
                for t in i.payments[:_MAX_PAYMENTS]
            ],
        )

    items, by_card = of_owner(found.items), of_owner(found.by_card)
    floor = rec.work_out_floor(book, items, owner, today)
    ends = {a.id: max((c.end for c in book.coverage if c.account_id == a.id), default=None) for a in book.accounts}
    return RecurringResponse(
        has_statements=True,
        total=_cost(floor.total) if items else None, committed=_cost(floor.committed) if items else None,
        regular=_cost(floor.regular) if items else None,
        groups=[
            RecurringGroupDto(group=g, committed=g in COMMITTED, **_cost(floor.by_group[g]).model_dump())
            for g in GROUPS if g in floor.by_group
        ],
        people=[
            RecurringOwnerDto(owner_id=o, owner_label=labels[o], **_cost(c).model_dump())
            for o, c in sorted(floor.by_owner.items(), key=lambda p: (-p[1].yearly, p[0]))
        ],
        months=[
            RecurringMonthDto(
                month=f"{m.month:%Y-%m}", total=_text(m.total), by_group={g: _text(v) for g, v in m.by_group.items()},
                dues=[
                    RecurringDueDto(
                        id=i.id, name=masked(i.name), group=i.group, day=day.isoformat(), amount=_text(i.amount)
                    )
                    for day, i in m.dues
                ],
            )
            for m in floor.months
        ],
        card=floor.card and RecurringCardDto(
            monthly=_text(floor.card.monthly), yearly=_text(floor.card.monthly * 12), months=floor.card.months),
        behind=[
            RecurringBehindDto(
                account=a.label, owner_label=labels[a.owner_id], statements_end=end.isoformat()
            )
            for a in book.accounts if (not owner or a.owner_id == owner)
            and (end := ends[a.id]) is not None and today - end > timedelta(days=_BEHIND_DAYS)
        ],
        items=[dto(i) for i in items], maybe=[dto(i) for i in of_owner(found.maybe)],
        by_card=[dto(i) for i in by_card], by_card_cost=_cost(rec.cost_of(by_card)) if by_card else None,
        stopped=[dto(i) for i in of_owner(found.stopped)], dismissed=[dto(i) for i in of_owner(found.dismissed)],
    )


@router.post("/api/bank/recurring", response_model=BankDoneResponse)
def answer_recurring(body: RecurringAnswerRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Say that a payment repeats, as what and how often, or that it doesn't. It holds for its series."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    t = _txn_or_404(snapshot, body.txn_id)
    if not rec.can_repeat(t):
        raise HTTPException(status_code=400, detail="This payment can't be counted as recurring.")
    answer = None if body.kind is None else store.RecurringAnswer(
        body.kind, body.every or "", body.unseen, body.amount, body.paid_month
    )
    if answer and (fault := rec.answer_fault(answer, today_ist())):
        raise HTTPException(status_code=400, detail=fault)
    found = recurring_payments(request, conn, snapshot.book)
    series = next(
        (
            i for i in (*found.items, *found.maybe, *found.by_card, *found.stopped, *found.dismissed)
            if any(p.id == t.id for p in i.payments)
        ),
        None,
    )
    # One answer for a series: older ones about its other payments go.
    ids = {p.id for p in series.payments} if series else {t.id}
    new: dict[int, store.RecurringAnswer | None] = {i: None for i in store.load_recurring(conn) if i in ids}
    new[t.id] = answer
    return _decide(request, conn, store.Decisions(recurring=new), len(ids))
