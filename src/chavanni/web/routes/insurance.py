"""The Insurance page: policies, what they cost a year, and what insurers paid back."""

from __future__ import annotations

import secrets
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from chavanni.core.analytics.date_range import date_range
from chavanni.core.bank import insurance as work
from chavanni.core.bank import insurance_claims as claims
from chavanni.core.bank import insurance_papers as papers
from chavanni.core.bank import insurance_store as ins
from chavanni.core.bank import store
from chavanni.core.bank.book import BankBook, Txn
from chavanni.core.bank.display import masked
from chavanni.core.bank.insurance_import import import_policy
from chavanni.core.bank.recurring import Cost
from chavanni.core.bank.schema import bank_schema_version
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


class PaperPointDto(BaseModel):
    text: str
    document: str | None
    file_id: str | None = Field(description="For `GET /api/originals/{file_id}`.")
    page: int | None


class PaperFactDto(PaperPointDto):
    key: str = Field(description="As in the policy file, such as `room_rent`. A key can come more than once.")
    money: bool = Field(description="The text is an amount in rupees.")


class PaperCoverDto(BaseModel):
    name: str
    start: str | None
    end: str | None
    sum_insured: str | None
    document: str | None
    file_id: str | None
    page: int | None


class PaperReviewDto(BaseModel):
    """A reading of the papers by a person or their assistant, not professional advice."""

    date: str
    by: str
    covers: list[PaperPointDto]
    watch: list[PaperPointDto]
    alternatives: list[PaperPointDto]


class PaperPremiumDto(BaseModel):
    amount: str | None
    every: PremiumEvery
    first_due: str | None
    last_due: str | None


class PaperFileDto(BaseModel):
    file_id: str
    name: str
    kind: Literal["schedule", "terms", "renewal", "receipt", "proposal", "other"]


class CoveredPersonDto(BaseModel):
    id: str
    label: str


class InsurancePaperDto(BaseModel):
    """What the policy's papers say, and what that comes to with its linked bank payments."""

    id: int
    name: str
    insured_id: str
    insured_label: str
    also_covers: list[CoveredPersonDto] = Field(description="Others it covers. Its cost counts only for `insured_id`.")
    source: Literal["policy", "proposal", "wording", "notes"]
    premium: PaperPremiumDto | None
    covers: list[PaperCoverDto]
    facts: list[PaperFactDto]
    review: PaperReviewDto | None
    files: list[PaperFileDto]
    due_count: int = Field(description="Premiums due so far by the papers.")
    due_total: str | None = Field(description="What those come to by the papers; null when they don't say.")
    seen_count: int = Field(description="Premiums linked to it in the bank.")
    seen_total: str
    missing_years: list[int] = Field(description="Years whose premium neither the papers nor the bank tell.")
    received: str | None = Field(description="Null while no money from the insurer is linked.")
    gain: str | None = Field(description="Only once it has matured and every premium is known.")
    matured: bool = Field(description="The policy itself says so, not only a proposal.")
    finished: Literal["", "matured", "all_paid", "last_unseen"] = Field(
        description="Why no more premiums are due, by the policy itself. `last_unseen`: the last one's day passed and no payment was found."
    )
    cover_ended: str | None = Field(description="The last day of any cover, when that has passed.")
    later_policy: bool = Field(description="Whether another policy of this type covers the same person now.")


class InsurancePolicyDto(BaseModel):
    id: int | None = Field(description="One of its payments. Below zero when all of them were entered by hand; null when it is known only from its papers.")
    type: InsuranceType | None = Field(description="Null when nothing says what it insures.")
    chosen: bool = Field(description="Whether a person said the type.")
    insurer: str
    last4: str
    owner_id: str
    owner_label: str
    state: Literal["current", "maybe", "not_seen", "once", "ended", "paper"] = Field(
        description="`maybe`: too few payments to count. `not_seen`: no longer in the bank, and may be paid by card. `once`: one premium entered by hand, in no yearly total. `paper`: known only from its papers."
    )
    paper: InsurancePaperDto | None
    every: str | None = Field(description="Null when its payments show no rhythm.")
    last_amount: str | None
    last_paid: str | None
    amount: str | None = Field(description="What each premium costs now, as far as it is known.")
    yearly: str | None
    next_expected: str | None = Field(description="Never a day that has passed.")
    due_exact: bool = Field(description="Whether the days due are the papers' own, not worked out from payments.")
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


class PolicyPaperIdRequest(HandPremiumIdRequest):
    pass


class PolicyPaperRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy: dict[str, Any] = Field(description="A policy file, as in docs/cli-and-mcp.md. Its documents must be saved already: only the command adds some.")
    apply: bool = Field(default=False, description="Without it, only says what it would save.")


class PolicyPaperResponse(BaseModel):
    state: Literal["new", "changed", "same"]
    payments: int
    missed: list[str] = Field(description="Payments that didn't fit. The rest is saved without them.")


def _load(request: Request, conn: DbDep, book: BankBook) -> work.Insurance:
    return work.work_out(book, recurring_payments(request, conn, book), work.load_said(conn), today_ist())


def _known(value: Decimal | None) -> str | None:
    return None if value is None else _text(value)


def _day_text(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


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
    page = work.of_owner(
        _load(request, conn, book) if bank_schema_version(conn) else work.Insurance([], [], {}, []), owner
    )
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

    def paper(f: work.PaperFigures) -> InsurancePaperDto:
        p, ids = f.paper, {file.name: f"policy-{file.id}" for file in f.paper.files}

        def place(x: papers.Point | papers.Cover) -> dict[str, Any]:
            return {"document": x.document, "file_id": ids.get(x.document or ""), "page": x.page}

        def points(found: tuple[papers.Point, ...]) -> list[PaperPointDto]:
            return [PaperPointDto(text=masked(x.text), **place(x)) for x in found]

        premium, review = p.premium, p.review
        return InsurancePaperDto(
            id=p.id, name=masked(p.name), insured_id=p.owner_id, insured_label=labels.get(p.owner_id, ""), source=p.source,
            also_covers=[CoveredPersonDto(id=i, label=labels.get(i, "")) for i in p.also_covers],
            premium=premium and PaperPremiumDto(
                amount=_known(premium.amount), every=premium.every, first_due=_day_text(premium.first_due),
                last_due=_day_text(premium.last_due),
            ),
            covers=[
                PaperCoverDto(
                    name=c.name, start=_day_text(c.start), end=_day_text(c.end), sum_insured=_known(c.sum_insured), **place(c)
                )
                for c in p.covers
            ],
            facts=[
                PaperFactDto(key=x.key, money=x.key in papers.AMOUNT_FACTS, text=masked(x.value.text), **place(x.value))
                for x in p.facts
            ],
            review=review and PaperReviewDto(
                date=review.day.isoformat(), by=masked(review.by), covers=points(review.covers),
                watch=points(review.watch), alternatives=points(review.alternatives),
            ),
            files=[PaperFileDto(file_id=ids[x.name], name=x.name, kind=x.kind) for x in p.files],
            due_count=f.due_count, due_total=_known(f.due_total), seen_count=f.seen_count, seen_total=_text(f.seen_total),
            missing_years=f.missing_years, received=_known(f.received), gain=_known(f.gain), matured=f.matured, finished=f.finished,
            cover_ended=_day_text(f.cover_ended), later_policy=f.later_policy,
        )

    def policy(p: work.Policy) -> InsurancePolicyDto:
        i, last = p.item, p.payments[0] if p.payments else None
        by_paper, unseen = p.paper is not None and p.paper.dues_known, p.due_unseen(today)
        # A proposal's dates can be over while premiums go on.
        following = (p.paper and by_paper and p.paper.next_due) or (i and i.next)
        return InsurancePolicyDto(
            id=p.id, type=p.type or None, chosen=p.chosen, insurer=masked(p.name),
            last4=p.paper.paper.last4 if p.paper else next((n for t in p.payments if (n := last4.get(-t.id))), ""),
            owner_id=p.owner_id, owner_label=labels.get(p.owner_id, ""), state=p.state,
            every=i and i.every.key, last_amount=last and _text(last.amount), last_paid=last and last.posted.isoformat(),
            amount=_text(i.amount) if i else last and _text(last.amount), paper=p.paper and paper(p.paper), yearly=_text(i.yearly) if i else None,
            next_expected=_day_text(following) if following and following >= today else None,
            due_exact=p.paper is not None and (by_paper or bool(p.paper.finished)) and bool(unseen or p.paper.next_due), due_unseen=_day_text(unseen), said_month=(i and i.said_month) or None,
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
        c = o.claim
        return InsuranceClaimDto(
            id=c.id, owner_id=c.owner_id, owner_label=labels.get(c.owner_id, ""), type=c.type, insurer=masked(c.insurer),
            about=masked(c.about), day=c.made_on.isoformat(), status=c.status, amount=_known(c.amount),
            received=_known(o.received), waiting=_known(o.waiting), less=_known(o.less),
            payments=[InsurancePaymentDto(**payment(t)) for t in o.payments],
            suggested=[InsurancePaymentDto(**payment(t)) for t in o.suggested],
        )

    def costs(by: dict[str, Cost]) -> list[tuple[str, dict[str, object]]]:
        return [(k, _cost(c).model_dump()) for k, c in sorted(by.items(), key=lambda x: (-x[1].yearly, x[0]))]

    rows = [r for r in page.rows if days.has(r.txn.posted)]
    by_type, yearly = work.sums(rows), page.yearly()
    newest = {p.payments[0].id for p in page.policies if p.payments}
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
    if body.type and not body.all_of_payee and everything.paper_of([t]):
        raise HTTPException(status_code=400, detail="This policy's papers say what it insures. Change its file and import it again.")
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
    if policy.paper:
        raise HTTPException(status_code=400, detail="This policy's papers say which premiums are its own. Change its file and import it again.")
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


@router.post("/api/bank/insurance/policies", response_model=PolicyPaperResponse)
def save_policy_paper(body: PolicyPaperRequest, request: Request, conn: DbDep) -> PolicyPaperResponse:
    """Save what a policy's papers say, or a new review of them. It replaces what is saved about that policy."""
    config = get_config(request)
    require_full_session(request, conn, config)
    try:
        done = import_policy(conn, config, body.policy, None, apply=body.apply)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return PolicyPaperResponse(state=done.state, payments=done.payments, missed=done.missed)


@router.post("/api/bank/insurance/policies/remove", response_model=BankDoneResponse)
def remove_policy_paper(body: PolicyPaperIdRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Forget what the papers said. The saved originals and the bank payments stay."""
    require_full_session(request, conn, get_config(request))
    if not papers.remove_paper(conn, body.id):
        raise HTTPException(status_code=404, detail="This policy isn't here any more.")
    return BankDoneResponse(changed=1)
