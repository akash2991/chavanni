"""What the tax returns API sends. Kept apart from `schemas.py`, which upstream owns."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

FiledStatus = Literal[
    "matched", "named", "differs", "no_computation", "assumed", "which_not_known", "not_known"
]
FigureState = Literal["listed", "not_listed", "no_paper", "not_reported"]


class TaxReturnRowDto(BaseModel):
    id: int = Field(description="A document of the year, which opens it.")
    financial_year: str
    assessment_year: str
    status: FiledStatus
    filed_on: date | None
    revised: bool
    form: str | None
    regime: Literal["old", "new"] | None = Field(
        description="As printed on the tax computation; None when no paper held says it."
    )
    regime_note: str | None = Field(
        description="What to know before relying on `regime`, or why it is missing."
    )
    total_income: str | None
    tax: str | None
    refund: str | None
    payable: str | None
    held: list[str]
    missing: list[str]
    lower_lines: int = Field(
        description="Income lines where the return has less than the department."
    )
    not_adding_up: int = Field(description="Documents with a line that doesn't add up.")


class TaxReturnOwnerDto(BaseModel):
    pan_id: str | None = Field(description="None for someone whose PAN isn't in Chavanni.")
    label: str
    years: list[TaxReturnRowDto]


class TaxReturnsResponse(BaseModel):
    owners: list[TaxReturnOwnerDto]


class TaxFigureDto(BaseModel):
    state: FigureState
    amount: str | None


class TaxComparisonLineDto(BaseModel):
    code: str
    label: str
    official: TaxFigureDto
    filed: TaxFigureDto
    ledger: str | None = Field(description="From investments in Chavanni; None without any record.")
    bank: str | None = Field(description="From the bank statements; None without any record.")
    difference: str | None = Field(
        description="Filed less official, when both are known and differ."
    )
    filed_lower: bool
    notes: list[str]


class TaxReturnLineDto(BaseModel):
    code: str
    label: str
    amount: str | None


class TaxProblemDto(BaseModel):
    line: str
    page: int
    adds_to: str | None
    printed: str | None


class TaxDocumentDto(BaseModel):
    file_id: str = Field(description="For looking at the original: `tax-<id>`.")
    kind: str
    kind_label: str
    file_name: str
    printed_on: date | None
    filed_on: date | None
    ack_number: str | None
    revised: bool
    shown: bool = Field(description="Its figures are the ones in the comparison.")
    problems: list[TaxProblemDto]


class TaxReturnDetailResponse(BaseModel):
    owner_label: str
    row: TaxReturnRowDto
    # What the acknowledgment and the computation shown don't agree on.
    disagreements: list[str]
    notes: list[str]
    lines: list[TaxComparisonLineDto]
    return_lines: list[TaxReturnLineDto]
    documents: list[TaxDocumentDto]
