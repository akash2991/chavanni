"""Tax returns: what is held for each person and year, and one year compared."""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from itertools import groupby
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi import Path as PathParam

from chavanni.core.bank.book import Txn
from chavanni.core.log_redaction import redact_text
from chavanni.core.tax_docs.at_filing import AtFiling, at_filing
from chavanni.core.tax_docs.compare import OwnFigures, Value, compare_year, own_figures
from chavanni.core.tax_docs.income import income_of
from chavanni.core.tax_docs.model import ACKNOWLEDGMENT, COMPUTATION, KIND_LABELS, financial_year
from chavanni.core.tax_docs.returns import Step, TaxYear, tax_years
from chavanni.core.tax_docs.store import SavedDocument, load_documents
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s
from chavanni.web.routes.bank import _snapshot
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.tax_document_schemas import (
    TaxAtFilingDto,
    TaxComparisonLineDto,
    TaxDocumentDto,
    TaxFigureDto,
    TaxProblemDto,
    TaxReturnDetailResponse,
    TaxReturnLineDto,
    TaxReturnOwnerDto,
    TaxReturnRowDto,
    TaxReturnsResponse,
)

router = APIRouter(prefix="/api/tax-returns", tags=["tax"])

# Working behind another line, or already in the comparison's own rows.
_NOT_SHOWN = {"business_receipts", "sales"}


@router.get("", response_model=TaxReturnsResponse)
def get_tax_returns(request: Request, response: Response, conn: DbDep) -> TaxReturnsResponse:
    """Every person's years, newest first."""
    documents = _documents(request, response, conn)
    owners, payments = [], _payments(request, conn)
    for _, group in groupby(tax_years(documents), key=lambda y: y.owner.id):
        years = list(group)
        owner = years[0].owner
        owners.append(
            TaxReturnOwnerDto(
                pan_id=owner.id if owner.known else None,
                label=redact_text(owner.label),
                years=[_row(year, documents, at_filing(year, payments)) for year in years],
            )
        )
    return TaxReturnsResponse(owners=owners)


@router.get("/{document_id}", response_model=TaxReturnDetailResponse)
def get_tax_return(
    document_id: Annotated[int, PathParam(ge=1, le=2**63 - 1)],
    request: Request,
    response: Response,
    conn: DbDep,
) -> TaxReturnDetailResponse:
    """The year a document belongs to: the department, the return and Chavanni side by side."""
    documents = _documents(request, response, conn)
    year = next(
        (y for y in tax_years(documents) if any(d.id == document_id for d in y.documents)), None
    )
    if year is None:
        raise HTTPException(status_code=404, detail="Chavanni doesn't have this tax document.")
    cache = get_ledger_cache(request)
    ledger = cache.get()
    pan = conn.execute("SELECT pan FROM pans WHERE pan_id = ?", (year.owner.id,)).fetchone()
    own = own_figures(
        ledger,
        cache.replay(ledger),
        _snapshot(request, conn),
        owner_id=year.owner.id,
        pan=str(pan[0]) if pan else None,
        assessment_year=year.assessment_year,
    )
    lines = compare_year(year, documents, own)
    paper = year.computation.doc if year.computation else None
    settled, income = at_filing(year, _payments(request, conn)), income_of(year)
    return TaxReturnDetailResponse(
        owner_label=redact_text(year.owner.label),
        row=_row(year, documents, settled),
        disagreements=year.disagreements,
        notes=[*year.notes, *own.notes],
        income_steps=_steps(income.steps),
        no_income_steps=income.no_steps,
        business_receipts=_s(income.receipts),
        other_exempt_income=_s(income.other_exempt),
        filing_steps=_steps(settled.steps),
        computation_paid=_s(settled.computation_paid),
        paid_in_bank_on=settled.seen_on,
        lines=[
            TaxComparisonLineDto(
                code=line.code,
                label=line.label,
                official=_figure(line.official),
                filed=_figure(line.filed),
                ledger=_s(line.ledger),
                bank=_s(line.bank),
                difference=_s(line.difference),
                filed_lower=line.filed_lower,
                notes=line.notes,
            )
            for line in lines
        ],
        return_lines=[
            TaxReturnLineDto(code=f.code, label=redact_text(f.label), amount=_s(f.amount))
            for f in (paper.figures if paper else [])
            if not f.detail and f.code not in _NOT_SHOWN
        ],
        documents=[_document(saved, year) for saved in _in_order(year)],
    )


def _documents(
    request: Request, response: Response, conn: sqlite3.Connection
) -> list[SavedDocument]:
    require_full_session(request, conn, get_config(request))
    response.headers["Cache-Control"] = "no-store"
    return load_documents(conn)


def _payments(request: Request, conn: sqlite3.Connection) -> list[Txn]:
    snapshot = _snapshot(request, conn)
    return snapshot.book.txns if snapshot else []


def _steps(steps: list[Step]) -> list[TaxReturnLineDto]:
    return [TaxReturnLineDto(code=s.code, label=s.label, amount=_s(s.amount)) for s in steps]


def _in_order(year: TaxYear) -> list[SavedDocument]:
    order = list(KIND_LABELS)
    return sorted(
        year.documents, key=lambda d: (order.index(d.doc.kind), str(d.doc.printed_on or ""), d.id)
    )


def _row(year: TaxYear, documents: list[SavedDocument], settled: AtFiling) -> TaxReturnRowDto:
    filed = year.acknowledgment.doc if year.acknowledgment else None
    paper = year.computation.doc if year.computation else None

    income = income_of(year)

    def money(code: str) -> str | None:
        value: Decimal | None = year.filed(code)
        return _s(value)

    return TaxReturnRowDto(
        id=min(d.id for d in year.documents),
        financial_year=financial_year(year.assessment_year),
        assessment_year=year.assessment_year,
        status=year.status,
        filed_on=year.filed_on,
        revised=any(d.revised for d in (filed, paper) if d),
        form=filed.form if filed else None,
        regime=year.regime(),
        regime_note=year.regime_note(),
        total_income=_s(income.total),
        total_income_note=income.note,
        taxable_income=money("total_income_rounded"),
        tax=money("tax_total"),
        at_filing=TaxAtFilingDto(
            outcome=settled.outcome, amount=_s(settled.amount), reason=settled.reason
        ),
        held=[label for kind, label in KIND_LABELS.items() if year.of_kind(kind)],
        missing=[KIND_LABELS[kind] for kind in year.missing()],
        lower_lines=sum(line.filed_lower for line in compare_year(year, documents, OwnFigures())),
        not_adding_up=sum(bool(d.doc.problems) for d in year.documents),
    )


def _figure(value: Value) -> TaxFigureDto:
    return TaxFigureDto(state=value.state, amount=_s(value.amount))


def _document(saved: SavedDocument, year: TaxYear) -> TaxDocumentDto:
    doc = saved.doc
    filed_paper = doc.kind in (COMPUTATION, ACKNOWLEDGMENT)
    shown = (
        saved in (year.computation, year.acknowledgment)
        if filed_paper
        else (saved is year.latest(doc.kind))
    )
    return TaxDocumentDto(
        file_id=f"tax-{saved.id}",
        kind=doc.kind,
        kind_label=KIND_LABELS[doc.kind],
        file_name=redact_text(saved.file_name),
        printed_on=doc.printed_on,
        filed_on=doc.filed_on,
        ack_number=doc.ack_number,
        revised=doc.revised,
        shown=shown,
        problems=[
            TaxProblemDto(
                line=redact_text(p.line), page=p.page, adds_to=_s(p.adds_to), printed=_s(p.printed)
            )
            for p in doc.problems
        ],
    )
