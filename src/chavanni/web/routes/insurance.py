"""The Insurance page: policies, what they cost a year, and what insurers paid back."""

from __future__ import annotations

import secrets
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from chavanni.core.analytics.date_range import date_range
from chavanni.core.bank import insurance as work
from chavanni.core.bank import insurance_claims as claims
from chavanni.core.bank import insurance_store as ins
from chavanni.core.bank import store
from chavanni.core.bank.book import BankBook, Txn
from chavanni.core.bank.display import masked
from chavanni.core.bank.recurring import Cost
from chavanni.core.clock import today_ist
from chavanni.core.ledger.models import ZERO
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
from chavanni.web.routes.common import DbDep, PeriodQuery, get_config, range_dto
from chavanni.web.routes.recurring import RecurringCostDto, _cost, recurring_payments
from chavanni.web.schemas import RangeDto, SqliteId

router = APIRouter(tags=["bank"])

InsuranceType = Literal["health", "car", "term", "lic", "other"]
What = Literal["premium", "claim", "maturity", "premium_refund"]
ClaimStatus = Literal["sent", "part_paid", "paid", "refused"]
PremiumEvery = Literal["monthly", "quarterly", "half_yearly", "yearly", "once"]


class InsurancePaymentDto(BaseModel):
    txn_id: int | None = Field(description="The bank payment; null for a premium entered by hand.")
    premium_id: int | None = Field(description="The premium entered by hand; null for a bank payment.")
    day: str
    amount: str
    account: str = Field(description="Empty for a premium entered by hand.")
    owner_label: str


class InsurancePolicyDto(BaseModel):
    id: int = Field(description="One of its payments. Below zero when all of them were entered by hand.")
    type: InsuranceType | None = Field(description="Null when nothing says what it insures.")
    chosen: bool = Field(description="Whether a person said the type.")
    insurer: str
    last4: str
    owner_id: str
    owner_label: str
    state: Literal["current", "maybe", "not_seen", "once", "ended"] = Field(
        description="`maybe`: too few payments to count. `not_seen`: no longer in the bank, and may be paid by card. `once`: one premium entered by hand, in no yearly total."
    )
    every: str | None = Field(description="Null when its payments show no rhythm.")
    last_amount: str
    last_paid: str
    amount: str = Field(description="What each premium costs now, as far as it is known.")
    yearly: str | None
    next_expected: str | None = Field(description="Never a day that has passed.")
    due_unseen: str | None = Field(description="A day that has passed on which one was due: no payment was found, and nobody said it was paid.")
    said_month: str | None = Field(description="The month a person says it was last paid, such as 2026-01.")
    separated: bool = Field(description="Whether a person told its premiums apart from another policy's.")
    standing: Literal["on_time", "missed", "no_statement", "stopped", "unseen"] | None
    statements_end: str | None
    estimated: bool = Field(description="The amount is the last payment without the 18% GST it had.")
    payments: list[InsurancePaymentDto] = Field(description="Newest first.")


class InsuranceRowDto(InsurancePaymentDto):
    direction: Literal["in", "out"]
    what: What
    sure: bool = Field(description="False when nothing says it: then `what` is what such an insurer usually pays for.")
    type: InsuranceType | None
    chosen: bool
    insurer: str
    claim_id: int | None = Field(description="The claim it answers, as a person linked it.")


class InsuranceClaimDto(BaseModel):
    id: int
    owner_id: str
    owner_label: str
    type: InsuranceType
    insurer: str
    about: str
    day: str
    status: ClaimStatus
    amount: str | None = Field(description="Null when the amount claimed isn't known.")
    received: str | None = Field(description="Null while no bank payment is linked.")
    waiting: str | None = Field(description="What may still come; null when the amount claimed isn't known.")
    less: str | None = Field(description="How much less than claimed a settled claim brought.")
    payments: list[InsurancePaymentDto]
    suggested: list[InsurancePaymentDto] = Field(description="Payments that may belong to it. None of them is counted.")


class InsuranceCostDto(RecurringCostDto):
    type: InsuranceType | None


class InsuranceOwnerDto(RecurringCostDto):
    owner_id: str
    owner_label: str


class InsuranceSumDto(BaseModel):
    """Payments of the chosen days. `type` is `all`, a type, or `none` for those without one."""

    type: Literal["all", "none"] | InsuranceType
    premium: str
    claim: str
    maturity: str
    premium_refund: str
    received: str = Field(description="Claims, maturity money and premiums given back.")
    count: int


class HandPremiumDto(BaseModel):
    id: int
    owner_label: str
    type: InsuranceType
    insurer: str
    amount: str
    day: str
    in_bank: bool = Field(description="The bank payment for it was found, so this one isn't counted.")


class InsurancePersonDto(BaseModel):
    pan_id: str
    label: str


class InsuranceResponse(BaseModel):
    has_statements: bool
    range: RangeDto
    # Null when no policy is known to be current: that isn't nothing.
    total: RecurringCostDto | None = Field(description="Premiums of current policies, as on the Recurring page.")
    types: list[InsuranceCostDto]
    owners: list[InsuranceOwnerDto]
    policies: list[InsurancePolicyDto]
    rows: list[InsuranceRowDto] = Field(description="Every payment of the chosen days, newest first.")
    sums: list[InsuranceSumDto]
    needs_type: list[InsuranceRowDto] = Field(
        description="The newest payment of each policy, and each payment from an insurer, that nothing says the type of."
    )
    by_hand: list[HandPremiumDto]
    claims: list[InsuranceClaimDto] = Field(description="All of them, newest first.")
    people: list[InsurancePersonDto] = Field(description="Whom a premium can be entered for.")


class InsuranceAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: SqliteId
    # null leaves it as it is.
    type: InsuranceType | None = None
    # Only for money from an insurer.
    kind: Literal["claim", "maturity", "premium_refund"] | None = None
    all_of_payee: bool = Field(default=False, description="The type is for everything with this insurer.")
    clear: bool = Field(default=False, description="Take back what was said about this payment, or its policy.")


class SeparatePoliciesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_ids: Annotated[list[SqliteId], Field(min_length=1, max_length=500)] = Field(
        description="Premiums of one policy that belong to another one."
    )
    clear: bool = Field(default=False, description="Take back what was said about the policies these are in.")


class HandPremiumRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pan_id: Annotated[str, Field(min_length=1, max_length=64)]
    type: InsuranceType
    insurer: Annotated[str, Field(min_length=1, max_length=80)]
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    day: date
    every: PremiumEvery
    last4: str = Field(default="", max_length=4, description="At most the last 4 characters of the policy number.")


class ClaimRequest(BaseModel):
    """A claim as a whole: with an `id` it replaces that one, its payments too."""

    model_config = ConfigDict(extra="forbid")

    id: SqliteId | None = None
    pan_id: Annotated[str, Field(min_length=1, max_length=64)]
    type: InsuranceType
    insurer: Annotated[str, Field(min_length=1, max_length=80)]
    about: Annotated[str, Field(min_length=1, max_length=200)]
    day: date
    amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    status: ClaimStatus
    payments: Annotated[list[SqliteId], Field(max_length=50)] = Field(
        default_factory=list, description="The bank payments that answered it."
    )


class HandPremiumIdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: SqliteId


class ClaimIdRequest(HandPremiumIdRequest):
    pass


def _load(request: Request, conn: DbDep, book: BankBook) -> work.Insurance:
    return work.work_out(book, recurring_payments(request, conn, book), work.load_said(conn))


def _sum_dto(kind: str, sums: list[work.Sums]) -> InsuranceSumDto:
    def of(what: str) -> Decimal:
        return sum((s.by_what[what].yearly for s in sums if what in s.by_what), ZERO)

    return InsuranceSumDto(
        type=kind, premium=_text(of(ins.PREMIUM)), claim=_text(of(ins.CLAIM)), maturity=_text(of(ins.MATURITY)),
        premium_refund=_text(of(ins.PREMIUM_REFUND)), received=_text(sum(map(of, ins.RECEIVED), ZERO)),
        count=sum(c.count for s in sums for c in s.by_what.values()),
    )


@router.get("/api/bank/insurance", response_model=InsuranceResponse)
def get_insurance(
    request: Request, conn: DbDep, owner: OwnerQuery = None, period: PeriodQuery = "1Y",
) -> InsuranceResponse:
    """Every insurance payment. The dates are for the list of payments and `sums`; policies show all of theirs."""
    require_full_session(request, conn, get_config(request))
    today = today_ist()
    snapshot, days = _snapshot(request, conn), date_range(period, today)
    book = snapshot.book if snapshot else BankBook()
    page = work.of_owner(_load(request, conn, book) if snapshot else work.Insurance([], [], {}, []), owner)
    people = {str(r[0]): masked(str(r[1])) for r in conn.execute("SELECT pan_id, label FROM pans ORDER BY rowid")}
    labels = {a.owner_id: masked(a.owner_label) for a in book.accounts} | people
    last4 = {p.id: p.last4 for p in page.premiums}
    in_claim = {i: c.id for c in claims.load_claims(conn) for i in c.payments}
    parts = ins.load_policy_parts(conn)

    def payment(t: Txn) -> dict[str, object]:
        by_hand = t.id < 0
        return {
            "txn_id": None if by_hand else t.id, "premium_id": -t.id if by_hand else None,
            "day": t.posted.isoformat(), "amount": _text(t.amount), "account": "" if by_hand else t.account.label,
            "owner_label": labels.get(t.account.owner_id, ""),
        }

    def policy(p: work.Policy) -> InsurancePolicyDto:
        i, last = p.item, p.payments[0]
        return InsurancePolicyDto(
            id=p.id, type=p.type or None, chosen=p.chosen, insurer=masked(p.name),
            last4=next((n for t in p.payments if (n := last4.get(-t.id))), ""),
            owner_id=p.owner_id, owner_label=labels.get(p.owner_id, ""), state=p.state,
            every=i and i.every.key, last_amount=_text(last.amount), last_paid=last.posted.isoformat(),
            amount=_text(i.amount if i else last.amount), yearly=_text(i.yearly) if i else None,
            next_expected=i.next.isoformat() if i and i.next and i.next >= today else None,
            due_unseen=due.isoformat() if (due := p.due_unseen(today)) else None, said_month=(i and i.said_month) or None,
            separated=any(t.id in parts for t in p.payments),
            standing=i and i.standing,
            statements_end=i.statements_end.isoformat() if i and i.statements_end else None,
            estimated=bool(i and i.estimated), payments=[InsurancePaymentDto(**payment(t)) for t in p.payments],
        )

    def row(r: work.Row) -> InsuranceRowDto:
        return InsuranceRowDto(
            **payment(r.txn), direction=r.txn.direction, what=r.what, sure=r.sure, type=r.type or None,
            chosen=r.chosen, insurer=masked(r.name), claim_id=in_claim.get(r.txn.id),
        )

    def claim(o: claims.Outcome) -> InsuranceClaimDto:
        def money(value: Decimal | None) -> str | None:
            return None if value is None else _text(value)

        c = o.claim
        return InsuranceClaimDto(
            id=c.id, owner_id=c.owner_id, owner_label=labels.get(c.owner_id, ""), type=c.type, insurer=masked(c.insurer),
            about=masked(c.about), day=c.made_on.isoformat(), status=c.status, amount=money(c.amount),
            received=money(o.received), waiting=money(o.waiting), less=money(o.less),
            payments=[InsurancePaymentDto(**payment(t)) for t in o.payments],
            suggested=[InsurancePaymentDto(**payment(t)) for t in o.suggested],
        )

    def costs(by: dict[str, Cost]) -> list[tuple[str, dict[str, object]]]:
        return [(k, _cost(c).model_dump()) for k, c in sorted(by.items(), key=lambda x: (-x[1].yearly, x[0]))]

    rows = [r for r in page.rows if days.has(r.txn.posted)]
    by_type, yearly = work.sums(rows), page.yearly()
    newest = {p.payments[0].id for p in page.policies}
    total = Cost(sum((c.yearly for c in yearly.values()), ZERO), sum(c.count for c in yearly.values()))
    return InsuranceResponse(
        has_statements=bool(book.accounts), range=range_dto(days, days.first(r.txn.posted for r in page.rows)),
        total=_cost(total) if total.count else None,
        types=[InsuranceCostDto(type=k or None, **c) for k, c in costs(yearly)],
        owners=[InsuranceOwnerDto(owner_id=k, owner_label=labels.get(k, ""), **c) for k, c in costs(page.yearly_by_owner())],
        policies=[policy(p) for p in page.policies],
        rows=[row(r) for r in rows],
        sums=[_sum_dto("all", list(by_type.values())), *(_sum_dto(k or "none", [s]) for k, s in by_type.items())],
        needs_type=[row(r) for r in page.rows if not r.type and (r.txn.credit or r.txn.id in newest)],
        by_hand=[
            HandPremiumDto(
                id=p.id, owner_label=labels.get(p.owner_id, ""), type=p.type, insurer=masked(p.insurer),
                amount=_text(p.amount), day=p.paid_on.isoformat(), in_bank=p.id in page.seen_in_bank,
            )
            for p in reversed(page.premiums)
        ],
        claims=[claim(o) for o in page.claims],
        people=[InsurancePersonDto(pan_id=i, label=n) for i, n in people.items()],
    )


@router.post("/api/bank/insurance", response_model=BankDoneResponse)
def answer_insurance(body: InsuranceAnswerRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Say what a payment insures, or what money from an insurer was. A premium's answer holds for its policy."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    t = _txn_or_404(snapshot, body.txn_id)
    given = ins.InsuranceAnswer(body.type or "", body.kind or "")
    if fault := work.answer_fault(t, given):
        raise HTTPException(status_code=400, detail=fault)
    if not body.clear and not (given.type or given.kind):
        raise HTTPException(status_code=400, detail="Say what it is.")
    page = _load(request, conn, snapshot.book)
    everything = work.load_said(conn)
    said = everything.payments
    if given.kind not in ("", ins.CLAIM) and everything.claim_of(t):
        raise HTTPException(status_code=400, detail="This payment belongs to a claim. Take it off the claim first.")
    payee = next(r.payee for r in page.rows if r.txn.id == t.id)
    if body.all_of_payee:
        if body.clear or not (given.type and payee):
            raise HTTPException(status_code=400, detail="The bank doesn't name who this was paid to.")
        # Their own types would hide the one for all.
        theirs = [r.txn.id for r in page.rows if r.payee == payee and r.txn.id in said]
        new = store.Decisions(insurers={payee: given.type})
        new.insurance = {i: ins.InsuranceAnswer("", said[i].kind) for i in theirs}
        if given.kind:
            new.insurance[t.id] = ins.InsuranceAnswer("", given.kind)
        return _decide(request, conn, new, sum(r.payee == payee for r in page.rows))
    # One answer for a policy: older ones about its other payments go.
    ids = {p.id for p in work.same_policy(page, t.id)} or {t.id}
    new = store.Decisions(insurance={i: None for i in ids if i in said})
    new.insurance[t.id] = None if body.clear else work.merged(said, t.id, given)
    return _decide(request, conn, new, len(ids))


@router.post("/api/bank/insurance/separate", response_model=BankDoneResponse)
def separate_policies(body: SeparatePoliciesRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Say that premiums shown as one policy are of two. Later ones join the policy they fit."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    chosen = {_txn_or_404(snapshot, i).id for i in body.txn_ids}
    page, said = _load(request, conn, snapshot.book), work.load_said(conn)
    policy = next((p for p in page.policies if chosen <= {t.id for t in p.payments}), None)
    if policy is None:
        raise HTTPException(status_code=400, detail="These premiums aren't shown as one policy.")
    ids = {t.id for t in policy.payments if t.id > 0}
    if body.clear:
        return _decide(request, conn, store.Decisions(policy_parts=dict.fromkeys(ids & said.parts.keys())), len(ids))
    if chosen == ids:
        raise HTTPException(status_code=400, detail="Leave at least one premium in this policy.")
    new = store.Decisions(policy_parts=work.parts_after_split(
        policy.payments, chosen, secrets.token_hex(8), secrets.token_hex(8)
    ))
    if policy.chosen and policy.type:
        # What was said about the one policy still holds for both.
        for part in (chosen, ids - chosen):
            if not any((a := said.payments.get(i)) and a.type for i in part):
                new.insurance[max(part)] = ins.InsuranceAnswer(policy.type)
    return _decide(request, conn, new, len(chosen))
def _need_person(conn: DbDep, pan_id: str) -> None:
    if not conn.execute("SELECT 1 FROM pans WHERE pan_id = ?", (pan_id,)).fetchone():
        raise HTTPException(status_code=404, detail="This person isn't here.")


@router.post("/api/bank/insurance/premiums", response_model=BankDoneResponse)
def add_hand_premium(body: HandPremiumRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Add a premium that no statement here shows. It is never a bank payment."""
    require_full_session(request, conn, get_config(request))
    _need_person(conn, body.pan_id)
    try:
        premium = ins.checked_premium(
            ins.HandPremium(body.pan_id, body.type, body.insurer, body.amount, body.day, body.every, body.last4),
            today_ist(),
        )
    except ins.InsuranceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ins.add_premium(conn, premium)
    return BankDoneResponse(changed=1)


@router.post("/api/bank/insurance/premiums/remove", response_model=BankDoneResponse)
def remove_hand_premium(body: HandPremiumIdRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    require_full_session(request, conn, get_config(request))
    if not ins.remove_premium(conn, body.id):
        raise HTTPException(status_code=404, detail="This premium isn't here any more.")
    return BankDoneResponse(changed=1)


@router.post("/api/bank/insurance/claims", response_model=BankDoneResponse)
def save_claim(body: ClaimRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Record a claim, or change it. Its payments must be money from an insurer."""
    require_full_session(request, conn, get_config(request))
    _need_person(conn, body.pan_id)
    before = {i for c in claims.load_claims(conn) if c.id == body.id for i in c.payments}
    if new := set(body.payments) - before:
        snapshot = _need_snapshot(request, conn)
        for txn_id in new:
            if fault := work.answer_fault(_txn_or_404(snapshot, txn_id), ins.InsuranceAnswer(kind=ins.CLAIM)):
                raise HTTPException(status_code=400, detail=fault)
    try:
        claims.save_claim(conn, claims.checked_claim(
            claims.Claim(
                body.pan_id, body.type, body.insurer, body.about, body.day, body.amount, body.status,
                tuple(body.payments), body.id or 0,
            ),
            today_ist(),
        ))
    except ins.InsuranceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BankDoneResponse(changed=1)


@router.post("/api/bank/insurance/claims/remove", response_model=BankDoneResponse)
def remove_claim(body: ClaimIdRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Forget a claim. Its bank payments stay."""
    require_full_session(request, conn, get_config(request))
    if not claims.remove_claim(conn, body.id):
        raise HTTPException(status_code=404, detail="This claim isn't here any more.")
    return BankDoneResponse(changed=1)
