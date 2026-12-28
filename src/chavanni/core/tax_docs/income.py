"""From everything a person earned in a year to the taxable income, step by step.

The computation's own "Gross Total Income" is already after the exempt salary parts, the standard
deduction and the 30% on rent, so it isn't what was earned. That is added up here from the lines
before them, and the steps must come back to the printed figures.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from chavanni.core.tax_docs.model import ZERO, TaxDocument
from chavanni.core.tax_docs.returns import Step, TaxYear

# Each head is rounded to a rupee on its own.
_ROUNDING = Decimal(10)
# These are taken as the computation has them: a business's income, not its receipts, and gains
# after the losses set off against them.
_AS_PRINTED = ("head_business", "head_capital_gains", "head_other_sources")

TOTAL = "total"
LESS = "less"
GROSS = "gross"
ROUNDING = "rounding"
TAXABLE = "taxable"


@dataclass(slots=True)
class Income:
    # Everything earned, before exemptions and deductions.
    total: Decimal | None = None
    # Why there is no total.
    note: str | None = None
    steps: list[Step] = field(default_factory=list)
    # Why there is a total and no steps.
    no_steps: str | None = None
    # What a business received. Only its income is in the total.
    receipts: Decimal | None = None
    # Exempt income that isn't part of the salary, so it isn't in the total either.
    other_exempt: Decimal | None = None


def income_of(year: TaxYear) -> Income:
    if year.computation is None:
        return Income(note="Needs the tax computation.")
    paper = year.computation.doc
    earned = _earned(paper)
    if earned is None:
        return Income(note="The computation doesn't say what was earned before exemptions.")
    total, less = earned
    found = Income(total=total, receipts=paper.total("business_receipts") or None)
    exempt = paper.total("exempt_income")
    if exempt is not None and exempt - less[0].amount > 1:
        found.other_exempt = exempt - less[0].amount
    found.steps, found.no_steps = _steps(paper, total, less, year.filed("total_income_rounded"))
    return found


def _earned(paper: TaxDocument) -> tuple[Decimal, list[Step]] | None:
    """The total, and what the computation takes off before its Gross Total Income."""
    if paper.total("gross_total_income") is None:
        return None
    total = exempt = standard = property_less = ZERO
    if _has(paper, "head_salary"):
        gross = paper.total("salary_gross")
        exempt_lines = _optional(paper, "salary_exempt")
        if gross is None or exempt_lines is None:
            return None
        # HRA is among the exempt lines on some computations, and among the deductions on others.
        total, exempt = gross + exempt_lines, exempt_lines
        for figure in paper.figures:
            if figure.code != "salary_deduction":
                continue
            if figure.amount is None:
                return None
            if "u/s 16" in figure.label:
                standard += figure.amount
            else:
                exempt += figure.amount
    if _has(paper, "head_house_property"):
        rent, less = _optional(paper, "rent"), _optional(paper, "house_property_deduction")
        if rent is None or less is None:
            return None
        total += rent
        property_less = less
    for code in _AS_PRINTED:
        head = _optional(paper, code)
        if head is None:
            return None
        total += head
    return total, [
        Step("Exempt salary, such as HRA", exempt, LESS),
        Step("Standard deduction and professional tax", standard, LESS),
        Step(_property_label(paper), property_less, LESS),
    ]


def _property_label(paper: TaxDocument) -> str:
    kinds = {"24(a)" in f.label for f in paper.figures if f.code == "house_property_deduction"}
    if kinds == {False}:
        return "Home loan interest"
    return "30% of rent" if kinds == {True} else "30% of rent and home loan interest"


def _steps(
    paper: TaxDocument, total: Decimal, less: list[Step], taxable: Decimal | None
) -> tuple[list[Step], str | None]:
    gross, deductions = paper.total("gross_total_income") or ZERO, _optional(paper, "deductions")
    if deductions is None or taxable is None:
        return [], "The computation doesn't say how much was deducted."
    before = total - sum((s.amount for s in less), ZERO)
    if abs(before - gross) > _ROUNDING:
        return [], "The computation's lines don't come to its own Gross Total Income."
    if abs(gross - deductions - taxable) > _ROUNDING:
        printed = paper.total("total_income_rounded")
        if printed is not None and printed != taxable:
            return [], "The return that was filed has another taxable income than this computation."
        return [], "The computation's lines don't come to its own taxable income."
    steps = [Step("Total income", total, TOTAL), *(s for s in less if s.amount)]
    steps += [Step("Gross Total Income", gross, GROSS), *_by_section(paper, deductions)]
    # Also what the heads were rounded by, so that every step adds up.
    if rounding := taxable - (gross - deductions) + (gross - before):
        steps.append(Step("Rounding", rounding, ROUNDING))
    return [*steps, Step("Taxable income", taxable, TAXABLE)], None


def _by_section(paper: TaxDocument, allowed: Decimal) -> list[Step]:
    sections: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for figure in paper.figures:
        if figure.code == "deduction":
            sections[figure.label.replace("Section ", "")] += figure.amount or ZERO
    if not allowed:
        return []
    if sum(sections.values(), ZERO) != allowed:
        # The new regime lists what was invested and allows only some of it.
        return [Step("Deductions", allowed, LESS)]
    return [Step(label, amount, LESS) for label, amount in sections.items() if amount]


def _has(doc: TaxDocument, code: str) -> bool:
    return any(f.code == code and not f.detail for f in doc.figures)


def _optional(doc: TaxDocument, code: str) -> Decimal | None:
    """Nothing when the computation has no such line, as it prints only those that apply."""
    return doc.total(code) if _has(doc, code) else ZERO
