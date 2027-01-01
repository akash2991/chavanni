"""Loans the family owes, and the bank payments that repaid them."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request

from chavanni.core.analytics.loan_worth import loan_name, property_equity
from chavanni.core.analytics.returns import portfolio_totals
from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import Txn, unnamed_loans
from chavanni.core.bank.display import masked
from chavanni.core.clock import add_months, today_ist
from chavanni.core.ledger.engine import compute_holdings
from chavanni.core.ledger.models import ZERO, Ledger
from chavanni.core.loans import store
from chavanni.core.loans.entries import Entry
from chavanni.core.loans.find import possible_payments
from chavanni.core.loans.from_bank import BankLoan, loans_in_bank
from chavanni.core.loans.owed import (
    CLOSED,
    UNKNOWN,
    Loan,
    LoanPart,
    LoanTerms,
    explain,
    loan_payee,
    loans_in_scope,
)
from chavanni.core.loans.properties import change_owners, saved_properties, set_property_value
from chavanni.core.loans.repayment import Repayment, repayment_of
from chavanni.core.loans.schema import loan_schema_version
from chavanni.web.auth import require_full_session
from chavanni.web.loan_schemas import (
    BankLoanDto,
    LoanBalanceDto,
    LoanBalanceRequest,
    LoanBorrowerDto,
    LoanDto,
    LoanPaymentDto,
    LoanPaymentsRequest,
    LoanPaymentsResponse,
    LoanPersonDto,
    LoanPropertyDto,
    LoanRateDto,
    LoanRepaymentDto,
    LoanRequest,
    LoanSavedResponse,
    LoansResponse,
    LoanYearDto,
    PropertyCostDto,
    PropertyDetailsDto,
    PropertyOwnersRequest,
    PropertyPartDto,
    PropertyValueRequest,
    SaidPaymentDto,
    SaidPaymentRequest,
)
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.bank import bank_snapshot, friend_dtos
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.routes.friends import friend_payment_dto
from chavanni.web.schemas import LoansInNetWorthDto, SqliteId

router = APIRouter(tags=["loans"])

_MOST_FOUND = 100


@contextmanager
def _explained() -> Iterator[None]:
    try:
        yield
    except store.LoanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _paid_pct(paid: Decimal, left: Decimal) -> str | None:
    return f"{paid / (paid + left) * 100:.1f}" if paid + left else None


def _bank_loan_dto(one: BankLoan) -> BankLoanDto:
    return BankLoanDto(
        name=masked(one.name), owner_label=masked(one.owner_label), borrowed=_s(one.borrowed),
        repaid=_s(one.repaid) or "0.00", settled=one.settled,
        paid_pct=None if one.borrowed is None else _paid_pct(one.repaid, max(ZERO, one.borrowed - one.repaid)),
        repaid_count=one.repaid_count, first_day=one.first.isoformat(), last_day=one.last.isoformat(),
    )


def _repayment_dto(of: Repayment, amount: Decimal | None) -> LoanRepaymentDto:
    repaid = of.principal_repaid
    return LoanRepaymentDto(
        principal_repaid=_s(repaid),
        principal_pct=_paid_pct(repaid, amount - repaid) if repaid is not None and amount is not None else None,
        interest_paid=_s(of.interest_paid), ends_on=of.ends.isoformat() if of.ends else None,
        first_ends_on=of.first_ends.isoformat() if of.first_ends else None, months_later=of.months_later,
        years=[
            LoanYearDto(
                year=y.year, interest=_s(y.interest) or "0.00", principal=_s(y.principal) or "0.00",
                planned_interest=_s(y.planned_interest) or "0.00", planned_principal=_s(y.planned_principal) or "0.00",
            )
            for y in of.years
        ],
    )


def _loan_dto(part: LoanPart, ledger: Ledger, labels: dict[str, str]) -> LoanDto:
    loan, t = part.loan, part.loan.terms
    owed, paid = loan.owed(ledger.as_of), loan.paid(ledger.as_of)
    by_term = add_months(t.start, t.term_months) if t.start and t.term_months and not t.closed else None
    repayment = repayment_of(loan, ledger.as_of)
    ends = t.closed_on or (repayment and repayment.ends) or by_term
    rate = t.rate_on(ledger.as_of)
    in_all = loan.paid_in_all if owed and owed.how == CLOSED else None
    # In the family's view what one member lent another counts for nobody, but is listed whole.
    here = (part.owes + part.lent) or 1
    return LoanDto(
        id=loan.id, name=loan_name(part), purpose=masked(t.purpose) or None, lender=masked(t.lender) or None,
        lender_id=t.lender_id, kind=t.kind,
        amount=_s(t.amount), start_date=t.start.isoformat() if t.start else None,
        borrowers=[
            LoanBorrowerDto(pan_id=owner, label=labels.get(owner, "—"), share=f"{share.normalize():f}")
            for owner, share in t.borrowers
        ],
        co_borrowers=[LoanPersonDto(pan_id=i, label=labels.get(i, "—")) for i in t.co_borrowers],
        rates=[LoanRateDto(since=since.isoformat(), rate=f"{r:f}") for since, r in t.rates], monthly_rest=t.monthly_rest,
        repayment=repayment and _repayment_dto(repayment, t.amount),
        rate=None if rate is None else f"{rate:f}", term_months=t.term_months, emi=_s(t.emi),
        ends_on=ends.isoformat() if ends else None,
        property_id=t.property_id, note=masked(t.note),
        closed=t.closed, closed_on=t.closed_on.isoformat() if t.closed_on else None,
        balances=[
            LoanBalanceDto(as_of=day.isoformat(), balance=_s(amount) or "0.00")
            for day, amount in reversed(loan.balances)
        ],
        owed=_s(owed and owed.amount), owed_here=_s(owed and owed.amount * here),
        lent_here=bool(part.lent), in_family=t.lender_id is not None,
        owed_as_of=owed.as_of.isoformat() if owed and owed.as_of else None, how=owed.how if owed else UNKNOWN,
        estimated=owed is not None and owed.estimated, explanation=explain(loan, owed),
        paid_pct=_paid_pct(paid, owed.amount) if owed else None, paid=_s(paid) or "0.00",
        paid_count=len(loan.repaid), said_count=len(loan.said),
        start_about=t.start_about or None, store=masked(t.store) or None, price=_s(t.price),
        down_payment=_s(t.down_payment), down_payment_certain=t.down_payment_certain, all_payments=t.all_payments,
        paid_in_all=_s(in_all and in_all.amount), paid_in_all_from=in_all and in_all.how,
        paid_in_all_complete=in_all is not None and in_all.complete,
        interest_paid=_s(loan.interest_paid) if in_all else None,
        received=_s(sum((p.amount for p in loan.received), ZERO)) if loan.received else None,
        received_count=len(loan.received),
        last_paid_on=loan.payments[-1].day.isoformat() if loan.payments else None,
    )


def _details_dto(entry: Entry, labels: dict[str, str]) -> PropertyDetailsDto:
    def paid(of: Entry) -> dict[str, Any]:
        by = of["paid_by"]
        family = isinstance(by, dict)
        return {
            "day": of["date"], "amount": of["amount"], "in_family": family,
            "paid_by": labels.get(by["id"], "—") if family else by and masked(by),
        }

    def total(name: str) -> str:
        return _s(sum((Decimal(x["amount"]) for x in entry[name]), ZERO)) or "0.00"

    return PropertyDetailsDto(
        price=entry["price"],
        owners=[
            LoanBorrowerDto(pan_id=o["person"]["id"], label=labels.get(o["person"]["id"], "—"), share=o["share"])
            for o in sorted(entry["owners"], key=lambda o: Decimal(o["share"]), reverse=True)
        ],
        parts=[PropertyPartDto(**paid(p)) for p in entry["parts"]], paid=total("parts"),
        costs=[PropertyCostDto(kind=masked(c["kind"]), **paid(c)) for c in entry["costs"]],
        costs_total=total("costs"),
    )


@router.get("/api/loans", response_model=LoansResponse)
def get_loans(
    request: Request, conn: DbDep, pan_id: str | None = Query(default=None)
) -> LoansResponse:
    """Each loan of a person or the family, what is still owed, and each property's equity."""
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    cache = get_ledger_cache(request)
    ledger = cache.get(today_ist())
    replay = cache.replay(ledger)
    given = saved_properties(conn)
    labels = {info.pan_id: masked(info.label) for info in ledger.pans.values()}
    counted = loans_in_scope(ledger, pan=pan)
    listed = counted if pan else [LoanPart(loan, *loan.part(None)) for loan in ledger.loans]
    totals = portfolio_totals(ledger, compute_holdings(ledger, replay, pan=pan), pan=pan, replay=replay)
    snapshot = bank_snapshot(cache, conn)
    linked = _in_a_loan(ledger)
    return LoansResponse(
        as_of=ledger.as_of.isoformat(),
        total_assets=_s(totals.total_assets),
        loans_total=(
            LoansInNetWorthDto(owed=_s(totals.loans.owed) or "0.00", lent=_s(totals.loans.lent) or "0.00")
            if totals.loans
            else None
        ),
        net_worth=_s(totals.net_worth),
        loans=[_loan_dto(p, ledger, labels) for p in listed],
        from_bank=[
            _bank_loan_dto(one)
            for one in loans_in_bank(snapshot.book.txns if snapshot else (), linked)
            if not pan_id or one.txns[0].account.owner_id == pan_id
        ],
        friends=friend_dtos(snapshot.book, pan_id) if snapshot else [],
        unnamed=[
            friend_payment_dto(snapshot.book, t) for t in unnamed_loans(snapshot.book)
            if not pan_id or t.account.owner_id == pan_id
        ] if snapshot else [],
        properties=[
            LoanPropertyDto(
                instrument_id=p.instrument_id, name=masked(p.name), value=_s(p.value),
                value_date=p.value_date.isoformat() if p.value_date else None,
                at_purchase_price=p.at_purchase_price, owed=_s(p.owed), equity=_s(p.equity),
                details=_details_dto(given[p.instrument_id], labels) if p.instrument_id in given else None,
            )
            for p in property_equity(ledger, replay, counted, pan=pan)
        ],
        people=[LoanPersonDto(pan_id=i, label=n) for i, n in labels.items()],
    )


@router.put("/api/loans/properties/{instrument_id}/owners", response_model=LoanSavedResponse)
def change_property_owners(
    instrument_id: SqliteId, body: PropertyOwnersRequest, request: Request, conn: DbDep
) -> LoanSavedResponse:
    """Split a property loaded from a file among other owners, from its first purchase on."""
    require_full_session(request, conn, get_config(request))
    with _explained():
        change_owners(conn, instrument_id, [(o.pan_id, o.share) for o in body.owners])
    return LoanSavedResponse(id=instrument_id)


@router.post("/api/loans/properties/{instrument_id}/value", response_model=LoanSavedResponse)
def value_property(
    instrument_id: SqliteId, body: PropertyValueRequest, request: Request, conn: DbDep
) -> LoanSavedResponse:
    """What the whole property is worth on a day. It counts for every owner by share."""
    require_full_session(request, conn, get_config(request))
    with _explained():
        set_property_value(conn, instrument_id, body.as_of, body.value)
    return LoanSavedResponse(id=instrument_id)


def _terms(body: LoanRequest) -> LoanTerms:
    return LoanTerms(
        lender=body.lender, lender_id=body.lender_id, kind=body.kind, amount=body.amount,
        start=body.start_date, borrowers=tuple((b.pan_id, b.share) for b in body.borrowers),
        co_borrowers=tuple(body.co_borrowers), monthly_rest=body.monthly_rest,
        rates=tuple(sorted((r.since, r.rate) for r in body.rates)),
        rate=body.rate, term_months=body.term_months, emi=body.emi, property_id=body.property_id,
        note=body.note, closed_on=body.closed_on, closed=body.closed, purpose=body.purpose,
        start_about=body.start_about, store=body.store, price=body.price, down_payment=body.down_payment,
        down_payment_certain=body.down_payment_certain, all_payments=body.all_payments,
    )


@router.post("/api/loans", response_model=LoanSavedResponse)
def add_loan(body: LoanRequest, request: Request, conn: DbDep) -> LoanSavedResponse:
    require_full_session(request, conn, get_config(request))
    with _explained():
        return LoanSavedResponse(id=store.save_loan(conn, _terms(body)))


@router.put("/api/loans/{loan_id}", response_model=LoanSavedResponse)
def change_loan(
    loan_id: SqliteId, body: LoanRequest, request: Request, conn: DbDep
) -> LoanSavedResponse:
    """Replace everything said about a loan. Its balances and payments stay."""
    require_full_session(request, conn, get_config(request))
    saved = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone() if (
        loan_schema_version(conn)
    ) else None
    terms = _terms(body)
    if saved:
        # The page got them with long numbers masked, which mustn't replace the numbers.
        kept = {n: saved[n] for n in ("lender", "note", "purpose", "store")
                if n in saved.keys() and getattr(terms, n) == masked(saved[n])}
        terms = replace(terms, **kept)
    with _explained():
        return LoanSavedResponse(id=store.save_loan(conn, terms, loan_id))


@router.delete("/api/loans/{loan_id}", response_model=LoanSavedResponse)
def delete_loan(loan_id: SqliteId, request: Request, conn: DbDep) -> LoanSavedResponse:
    require_full_session(request, conn, get_config(request))
    with _explained():
        store.delete_loan(conn, loan_id)
    return LoanSavedResponse(id=loan_id)


@router.post("/api/loans/{loan_id}/balances", response_model=LoanSavedResponse)
def set_loan_balance(
    loan_id: SqliteId, body: LoanBalanceRequest, request: Request, conn: DbDep
) -> LoanSavedResponse:
    """What the lender's statement says is owed at the end of a day."""
    require_full_session(request, conn, get_config(request))
    with _explained():
        store.set_balance(conn, loan_id, body.as_of, body.balance)
    return LoanSavedResponse(id=loan_id)


def _in_a_loan(ledger: Ledger) -> set[int]:
    """Every bank payment that a saved loan has, borrowed or paid back."""
    return {p.txn_id for loan in ledger.loans for p in (*loan.received, *loan.payments)}


def _need_loan(ledger: Ledger, loan_id: int) -> Loan:
    found = next((loan for loan in ledger.loans if loan.id == loan_id), None)
    if found is None:
        raise HTTPException(status_code=404, detail="This loan isn't here any more.")
    return found


def _payment_dtos(txns: list[Txn], singles: Collection[int] = ()) -> list[LoanPaymentDto]:
    payees = Counter(loan_payee(t.narration) for t in txns if t.debit)
    return [
        LoanPaymentDto(
            txn_id=t.id, day=t.posted.isoformat(), account=t.account.label,
            owner_label=masked(t.account.owner_label),
            payee=masked(t.party.name or t.party.upi_id or t.narration), amount=_s(t.amount) or "0.00",
            direction=t.direction, can_always=bool(payee and t.debit), payee_count=payees[payee],
            by_payee=t.id not in singles,
        )
        for t in txns
        for payee in (loan_payee(t.narration),)
    ]


@router.get("/api/loans/{loan_id}/payments", response_model=LoanPaymentsResponse)
def get_loan_payments(
    loan_id: SqliteId, request: Request, conn: DbDep,
    find: Annotated[str, Query(max_length=100)] = "",
) -> LoanPaymentsResponse:
    """The payments a loan came in by and was repaid with, and others that may be part of it."""
    require_full_session(request, conn, get_config(request))
    cache = get_ledger_cache(request)
    ledger = cache.get(today_ist())
    loan = _need_loan(ledger, loan_id)
    snapshot = bank_snapshot(cache, conn)
    said = [
        SaidPaymentDto(
            id=s.id, amount=_s(s.amount) or "0.00", paid_on=s.paid_on.isoformat() if s.paid_on else None,
            note=masked(s.note),
        )
        for s in loan.said
    ]
    if snapshot is None:
        return LoanPaymentsResponse(has_bank=False, said=said, linked=[], found=[], found_count=0)
    # Of a split payment, the part that is the loan's.
    by_id = {t.id: p for t in snapshot.book.txns if (p := t.part(cat.BORROWED, cat.LOAN_REPAYMENT))}
    singles = {
        int(r[0])
        for r in conn.execute("SELECT txn_id FROM loan_payments WHERE loan_id = ? AND linked", (loan_id,))
    }
    found = possible_payments(snapshot.book, loan.terms, _in_a_loan(ledger), find)
    return LoanPaymentsResponse(
        has_bank=True, said=said,
        linked=_payment_dtos([by_id[p.txn_id] for p in reversed((*loan.received, *loan.payments)) if p.txn_id in by_id], singles),
        found=_payment_dtos(found)[:_MOST_FOUND],
        found_count=len(found),
    )


@router.post("/api/loans/{loan_id}/payments", response_model=LoanSavedResponse)
def link_loan_payments(
    loan_id: SqliteId, body: LoanPaymentsRequest, request: Request, conn: DbDep
) -> LoanSavedResponse:
    """Say which bank payments are part of the loan, or that they aren't."""
    require_full_session(request, conn, get_config(request))
    snapshot = bank_snapshot(get_ledger_cache(request), conn)
    by_id = snapshot.book.by_id() if snapshot is not None else {}
    if not all(i in by_id for i in body.txn_ids):
        raise HTTPException(status_code=404, detail="This payment isn't here any more.")
    with _explained():
        if body.always:
            if any(by_id[i].credit for i in body.txn_ids):
                raise store.LoanError("Only payments you made can be linked by payee.")
            payees = {loan_payee(by_id[i].narration) for i in body.txn_ids}
            if len(payees) != 1:
                raise store.LoanError("These payments aren't all with one payee.")
            store.set_payee(conn, loan_id, payees.pop(), body.linked)
        else:
            store.set_payments(conn, loan_id, body.txn_ids, body.linked)
    return LoanSavedResponse(id=loan_id)


@router.post("/api/loans/{loan_id}/said-payments", response_model=LoanSavedResponse)
def add_said_payment(loan_id: SqliteId, body: SaidPaymentRequest, request: Request, conn: DbDep) -> LoanSavedResponse:
    """A payment back that no bank row shows, such as by card or in cash."""
    require_full_session(request, conn, get_config(request))
    with _explained():
        store.add_said_payment(conn, loan_id, store.checked_said(body.amount, body.paid_on, body.note, today_ist()))
    return LoanSavedResponse(id=loan_id)


@router.post("/api/loans/{loan_id}/said-payments/{payment_id}/remove", response_model=LoanSavedResponse)
def remove_said_payment(loan_id: SqliteId, payment_id: SqliteId, request: Request, conn: DbDep) -> LoanSavedResponse:
    require_full_session(request, conn, get_config(request))
    with _explained():
        store.remove_said_payment(conn, loan_id, payment_id)
    return LoanSavedResponse(id=loan_id)
