"""From everything earned to the taxable income. Every figure is made up."""

from __future__ import annotations

from decimal import Decimal

import pytest

from chavanni.core.tax_docs.income import income_of
from chavanni.core.tax_docs.model import ACKNOWLEDGMENT, COMPUTATION, TaxDocument
from chavanni.core.tax_docs.returns import TaxYear
from chavanni.core.tax_docs.store import Owner, SavedDocument
from tests.bank.world import ASHA

Lines = list[tuple[str, str, int | None]]
STANDARD = ("salary_deduction", "Standard Deduction u/s 16(ia)", 50000)
SALARY: Lines = [("head_salary", "Salary", 948000), ("salary_gross", "Gross", 1000000), STANDARD,
                 ("salary_deduction", "Professional Tax u/s 16(iii)", 2000)]


def year(lines: Lines, filed: int | None = None) -> TaxYear:
    owner = Owner("asha", "Asha", True)
    doc = TaxDocument(COMPUTATION, ASHA, "ASHA SAMPLE", "2025-26")
    for code, label, amount in lines:
        doc.add(code, label, None if amount is None else Decimal(amount), 1)
    paper = SavedDocument(1, owner, "sample.pdf", doc)
    found = TaxYear(owner, "2025-26", [paper], computation=paper)
    if filed is not None:
        ack = TaxDocument(ACKNOWLEDGMENT, ASHA, "ASHA SAMPLE", "2025-26")
        ack.add("total_income_rounded", "Total Income", Decimal(filed), 1)
        found.acknowledgment = SavedDocument(2, owner, "sample.pdf", ack)
    return found


def ends(gross: int, taxable: int, deductions: int | None = None) -> Lines:
    less: Lines = [] if deductions is None else [("deductions", "Deductions", deductions)]
    return [("gross_total_income", "Gross Total Income", gross), *less, ("total_income_rounded", "Rounded", taxable)]


@pytest.mark.parametrize(("lines", "steps"), [
    # HRA is taken off before the gross salary on this computation,
    ([*SALARY, ("salary_exempt", "Exempt part of the salary", 240000), *ends(948000, 948000)],
     [("Total income", 1240000), ("Exempt salary, such as HRA", 240000), ("Standard deduction and professional tax", 52000),
      ("Gross Total Income", 948000), ("Taxable income", 948000)]),
    # and after it on this one, with another exempt part before. Neither is counted twice.
    ([("head_salary", "Salary", 708000), ("salary_gross", "Gross", 1000000), ("salary_exempt", "Exempt part of the salary", 30000),
      *SALARY[2:], ("salary_deduction", "H.R.A. Exempt u/s 10(13A)", 240000), *ends(708000, 708000)],
     [("Total income", 1030000), ("Exempt salary, such as HRA", 270000), ("Standard deduction and professional tax", 52000),
      ("Gross Total Income", 708000), ("Taxable income", 708000)]),
    # Two homes, a business's income, gains after losses, and deductions by section.
    ([("head_house_property", "House", 120000), ("rent", "Rent", 100000), ("rent", "Rent", 200000),
      ("house_property_deduction", "Deduction u/s 24(a)", 90000), ("house_property_deduction", "Interest u/s 24(b)", 90000),
      ("head_business", "Business", 400000), ("business_receipts", "Business receipts", 800000),
      ("head_capital_gains", "Gains", 7003), ("head_other_sources", "Other", 12000),
      ("deduction", "Section 80C", 60000), ("deduction", "Section 80D", 9000), *ends(539003, 470000, 69000)],
     [("Total income", 719003), ("30% of rent and home loan interest", 180000), ("Gross Total Income", 539003),
      ("80C", 60000), ("80D", 9000), ("Rounding", -3), ("Taxable income", 470000)]),
    # The new regime lists what was invested and allows none of it, or only some.
    ([("head_other_sources", "Other", 300000), ("deduction", "Section 80C", 90000), *ends(300000, 300000, 0)],
     [("Total income", 300000), ("Gross Total Income", 300000), ("Taxable income", 300000)]),
    ([("head_other_sources", "Other", 300000), ("deduction", "Section 80C", 90000), *ends(300000, 290000, 10000)],
     [("Total income", 300000), ("Gross Total Income", 300000), ("Deductions", 10000), ("Taxable income", 290000)]),
])
def test_every_step_from_what_was_earned(lines: Lines, steps: list[tuple[str, int]]) -> None:
    got = income_of(year(lines))
    assert [(s.label, s.amount) for s in got.steps] == steps
    assert (got.total, got.note, got.no_steps) == (steps[0][1], None, None)
    sign = {"total": 1, "less": -1, "rounding": 1}
    assert sum(sign.get(s.code, 0) * s.amount for s in got.steps) == steps[-1][1]


@pytest.mark.parametrize(("label", "name"), [("Deduction u/s 24(a)", "30% of rent"), ("Interest u/s 24(b)", "Home loan interest")])
def test_what_is_taken_off_rent_is_named(label: str, name: str) -> None:
    got = income_of(year([("head_house_property", "House", 70000), ("rent", "Rent", 100000),
                          ("house_property_deduction", label, 30000), *ends(70000, 70000)]))
    assert got.steps[1].label == name


def test_receipts_and_other_exempt_income_are_told_apart_from_the_total() -> None:
    got = income_of(year([("head_business", "Business", 400000), ("business_receipts", "Business receipts", 800000),
                          ("exempt_income", "Exempt income, section 10", 15000), *ends(400000, 400000)]))
    assert (got.total, got.receipts, got.other_exempt) == (400000, 800000, 15000)
    salary = income_of(year([*SALARY, ("salary_exempt", "Exempt", 240000), ("exempt_income", "Exempt", 240000), *ends(948000, 948000)]))
    assert salary.other_exempt is None


@pytest.mark.parametrize(("lines", "filed", "total", "why"), [
    ([("head_other_sources", "Other", 300000), *ends(290000, 290000)], None, 300000, "its own Gross Total Income"),
    ([("head_other_sources", "Other", 300000), *ends(300000, 280000)], None, 300000, "its own taxable income"),
    ([("head_other_sources", "Other", 300000), *ends(300000, 300000)], 320000, 300000, "has another taxable income"),
    ([("head_other_sources", "Other", 300000), ("deductions", "Deductions", None), *ends(300000, 300000)], None, 300000, "how much was deducted"),
])
def test_steps_that_dont_add_up_are_left_out_with_the_reason(lines: Lines, filed: int | None, total: int, why: str) -> None:
    got = income_of(year(lines, filed))
    assert (got.total, got.steps) == (total, [])
    assert why in (got.no_steps or "")


@pytest.mark.parametrize("lines", [
    [("head_other_sources", "Other", 300000)],
    [("head_salary", "Salary", 948000), *ends(948000, 948000)],
    [*SALARY, ("salary_exempt", "Exempt part of the salary", None), *ends(948000, 948000)],
    [*SALARY, ("salary_deduction", "H.R.A. Exempt u/s 10(13A)", None), *ends(948000, 948000)],
    [("head_house_property", "House", 70000), ("rent", "Rent", None), *ends(70000, 70000)],
    [("head_business", "Business", None), *ends(70000, 70000)],
])
def test_a_missing_part_means_no_total(lines: Lines) -> None:
    got = income_of(year(lines))
    assert (got.total, got.steps) == (None, [])
    assert "doesn't say what was earned" in (got.note or "")


def test_an_acknowledgment_alone_has_no_total() -> None:
    alone = year([], 300000)
    alone.computation = None
    assert income_of(alone).note == "Needs the tax computation."
