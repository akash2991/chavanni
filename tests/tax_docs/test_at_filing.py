"""What was settled when a return was filed. Every figure is made up."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.tax_docs.at_filing import AtFiling, at_filing
from chavanni.core.tax_docs.model import ACKNOWLEDGMENT, COMPUTATION, TaxDocument
from chavanni.core.tax_docs.returns import TaxYear
from chavanni.core.tax_docs.store import Owner, SavedDocument
from tests.bank.world import ASHA, World

FILED = date(2025, 7, 20)


def paper(kind: str, **figures: int | None) -> SavedDocument:
    doc = TaxDocument(kind, ASHA, "ASHA SAMPLE", "2025-26")
    for code, amount in figures.items():
        doc.add(code, code, None if amount is None else Decimal(amount), 1)
    return SavedDocument(1, Owner("asha", "Asha", True), "sample.pdf", doc)


def acknowledgment(due: int, paid: int, **balance: int) -> SavedDocument:
    return paper(ACKNOWLEDGMENT, tax_total=due, interest_fee=0, tax_interest_fee=due, taxes_paid=paid, **balance)


def settled(ack: SavedDocument | None, comp: SavedDocument | None, owner: Owner | None = None, payments: list = []) -> AtFiling:  # noqa: B006
    held = [d for d in (ack, comp) if d]
    year = TaxYear(owner or Owner("asha", "Asha", True), "2025-26", held, computation=comp, acknowledgment=ack, filed_on=FILED)
    return at_filing(year, payments)


def comp(tax: int, **more: int | None) -> SavedDocument:
    return paper(COMPUTATION, tax_total=tax, **more)


@pytest.mark.parametrize(("ack", "computation", "outcome", "amount"), [
    # More was deducted than due.
    (acknowledgment(70000, 78000, refund=8000), comp(70000, tax_deducted=78000, refund=8000), "refund", 8000),
    (None, comp(70000, tax_deducted=78000, refund=8000), "refund", 8000),
    # An acknowledgment made after the payment has nothing left to pay.
    (acknowledgment(70000, 70000, payable=0), comp(70000, tax_deducted=61000, advance_tax=2500, payable=6500), "paid", 6500),
    (None, comp(70000, tax_deducted=61000, self_assessment_tax=9000, payable=0), "paid", 9000),
    # Interest and late fee are paid with it.
    (None, comp(70000, interest_fee=700, tax_deducted=61000, self_assessment_tax=0, payable=9700), "to_pay", 9700),
    (acknowledgment(70000, 61000, payable=9000), comp(70000, tax_deducted=61000, payable=9000), "to_pay", 9000),
    # Paid in part.
    (None, comp(70000, tax_deducted=61000, self_assessment_tax=4000, payable=5000), "to_pay", 5000),
    # A few rupees are only rounding.
    (acknowledgment(70000, 70003, payable=0), comp(70000, tax_deducted=70003, payable=0), "nothing", 0),
    (None, comp(0, payable=0), "nothing", 0),
    # Without any tax, nobody needs to know what was deducted.
    (acknowledgment(0, 0, payable=0), None, "nothing", 0),
])
def test_what_filing_settled(ack: SavedDocument | None, computation: SavedDocument | None, outcome: str, amount: int) -> None:
    got = settled(ack, computation)
    assert (got.outcome, got.amount, got.reason) == (outcome, amount, None)
    if computation:
        # The steps lead to the outcome.
        first, *less, last = [s.amount for s in got.steps]
        assert abs(first - sum(less)) == pytest.approx(last, abs=3)


@pytest.mark.parametrize(("ack", "computation", "why"), [
    (None, None, "Needs the ITR acknowledgment or"),
    (acknowledgment(70000, 70000, payable=0), None, "doesn't say how much was deducted"),
    (acknowledgment(70000, 70000, payable=0), comp(70000, tax_deducted=None), "doesn't say how much was deducted"),
    (acknowledgment(70000, 70000, payable=0), comp(71000, tax_deducted=75000), "more tax deducted"),
    (None, comp(70000, tax_deducted=61000), "don't say what was due"),
])
def test_what_isnt_known_isnt_guessed(ack: SavedDocument | None, computation: SavedDocument | None, why: str) -> None:
    got = settled(ack, computation)
    assert (got.outcome, got.amount, got.steps) == ("not_known", None, [])
    assert got.reason and why in got.reason


def test_the_acknowledgment_wins_over_the_computations_own_payment() -> None:
    filed = acknowledgment(70000, 70000, payable=0)
    got = settled(filed, comp(70600, tax_deducted=61000, self_assessment_tax=9600, payable=0))
    assert (got.outcome, got.amount, got.computation_paid) == ("paid", 9000, 9600)
    same = settled(filed, comp(70000, tax_deducted=61000, self_assessment_tax=9000, payable=0))
    assert same.computation_paid is None


def test_steps_that_would_not_lead_to_the_outcome_are_left_out() -> None:
    got = settled(None, comp(70000, tax_deducted=61000, payable=5000))
    assert (got.outcome, got.amount, got.steps) == ("to_pay", 5000, [])


@pytest.mark.parametrize(("rows", "seen"), [
    ([("2025-07-19", "9000")], date(2025, 7, 19)),
    ([("2025-07-19", "9001")], None),
    ([("2025-06-19", "9000")], None),
    # Two such payments prove nothing.
    ([("2025-07-18", "9000"), ("2025-07-19", "9000")], None),
])
def test_a_bank_payment_of_the_same_amount_is_proof(world: World, rows: list[tuple[str, str]], seen: date | None) -> None:
    world.bank([(day, f"UPI-CBDT-CBDT.SAMPLE@OKBANK-UTIB0000001-{n}", "", amount, "") for n, (day, amount) in enumerate(rows)], start="2025-04-01", end="2025-08-31", opening="90000")
    payments = world.book().txns
    unpaid = comp(70000, tax_deducted=61000, payable=9000)
    got = settled(None, unpaid, Owner(world.ids["Asha"], "Asha", True), payments)
    assert (got.outcome, got.seen_on) == ("paid" if seen else "to_pay", seen)
    # Another person's payment is no proof.
    assert settled(None, unpaid, Owner(world.ids["Ravi"], "Ravi", True), payments).seen_on is None


@pytest.mark.parametrize(("ack", "computation", "status", "steps", "note"), [
    (None, comp(0, gross_total_income=812344, deductions=52000, total_income_rounded=760340), "assumed",
     [("Total income", 812344), ("Less: deductions", 52000), ("Rounding", -4), ("Taxable income", 760340)], None),
    # A computation prints no deductions when there are none.
    (None, comp(0, gross_total_income=300000, total_income_rounded=300000), "assumed",
     [("Total income", 300000), ("Less: deductions", 0), ("Taxable income", 300000)], None),
    (None, comp(0, gross_total_income=300000, deductions=None, total_income_rounded=300000), "assumed", [], None),
    # The return that was filed has another income, so these parts don't lead to it.
    (paper(ACKNOWLEDGMENT, total_income_rounded=790000), comp(0, gross_total_income=812344, deductions=52000, total_income_rounded=760340),
     "differs", [], "isn't quite what was filed"),
    (None, comp(0, gross_total_income=300000, total_income_rounded=300000), "which_not_known",
     [("Total income", 300000), ("Less: deductions", 0), ("Taxable income", 300000)], "may not be what was filed"),
    (paper(ACKNOWLEDGMENT, total_income_rounded=790000), None, "no_computation", [], "Needs the tax computation"),
    (None, comp(0, total_income_rounded=300000), "assumed", [], "doesn't say"),
])
def test_how_total_income_becomes_taxable_income(
    ack: SavedDocument | None, computation: SavedDocument | None, status: str, steps: list[tuple[str, int]], note: str | None,
) -> None:
    year = TaxYear(Owner("asha", "Asha", True), "2025-26", [], status=status, computation=computation, acknowledgment=ack)
    assert [(s.label, s.amount) for s in year.income_steps()] == steps
    said = year.gross_income_note()
    assert said is None if note is None else note in (said or "")
