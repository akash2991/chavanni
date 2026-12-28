"""What the tax returns API sends. Kept apart from `schemas.py`, which upstream owns."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

FiledStatus = Literal[
    "matched", "named", "differs", "no_computation", "assumed", "which_not_known", "not_known"
]
Outcome = Literal["refund", "paid", "to_pay", "nothing", "not_known"]
FigureState = Literal["listed", "not_listed", "no_paper", "not_reported"]


class TaxAtFilingDto(BaseModel):
    """How the tax deducted and paid in advance was settled when the return was filed."""

    outcome: Outcome = Field(
        description="`paid`: extra tax was paid. `to_pay`: it was due, and nothing here shows that it was paid."
    )
    amount: str | None
    reason: str | None = Field(description="Why it isn't known.")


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
    total_income: str | None = Field(
        description="Everything earned, before exemptions and deductions, from the tax computation."
    )
    total_income_note: str | None = Field(description="Why it isn't known.")
    taxable_income: str | None = Field(description="After deductions. A return calls it “Total income”.")
    tax: str | None
    at_filing: TaxAtFilingDto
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
    income_steps: list[TaxReturnLineDto] = Field(
        description="From total to taxable income, by code: `total`, `less`, `gross` (the computation's own Gross "
        "Total Income), `rounding`, `taxable`. Empty when they don't lead there."
    )
    no_income_steps: str | None = Field(description="Why there is a total income and no steps.")
    business_receipts: str | None = Field(description="What a business received. Only its income is in the total.")
    other_exempt_income: str | None = Field(description="Exempt income that isn't part of the total income.")
    filing_steps: list[TaxReturnLineDto] = Field(
        description="From the year's tax to what was settled at filing; empty when a part isn't known."
    )
    computation_paid: str | None = Field(
        description="What the computation has as paid at filing, when the acknowledgment tells something else."
    )
    paid_in_bank_on: date | None = Field(
        description="The day of a bank payment of exactly the extra tax, near the day of filing."
    )
    lines: list[TaxComparisonLineDto]
    return_lines: list[TaxReturnLineDto]
    documents: list[TaxDocumentDto]
