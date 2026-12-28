"""Which return was filed for a year, and which of the computations held is the one behind it."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.tax_docs.model import (
    ACKNOWLEDGMENT,
    COMPUTATION,
    OFFICIAL_KINDS,
    ZERO,
    TaxDocument,
)
from chavanni.core.tax_docs.store import Owner, SavedDocument

# How sure we are that the computation shown is the return that was filed.
MATCHED = "matched"  # An acknowledgment has the same income, tax and refund.
NAMED = "named"  # No acknowledgment, but a computation gives this return's number or day.
DIFFERS = "differs"  # The acknowledgment has other figures than every computation held.
NO_COMPUTATION = "no_computation"  # Only the acknowledgment is held.
ASSUMED = "assumed"  # No acknowledgment, and only one set of figures: taken as filed.
WHICH_NOT_KNOWN = "which_not_known"  # No acknowledgment, and it may be another version.
NOT_KNOWN = "not_known"  # No acknowledgment and no computation.

_ROUNDING = Decimal(10)
# Section 115BAC, the new regime, began with assessment year 2021-22.
_FIRST_YEAR_WITH_A_CHOICE = 2021
# A revised computation is printed the day the return goes in, or just before.
_SAME_TIME = timedelta(days=3)


@dataclass(frozen=True, slots=True)
class Step:
    """One line of how a figure is reached."""

    label: str
    amount: Decimal


@dataclass(slots=True)
class TaxYear:
    owner: Owner
    assessment_year: str
    documents: list[SavedDocument]
    status: str = NOT_KNOWN
    # The computation whose figures are shown, and the acknowledgment of the filed return.
    computation: SavedDocument | None = None
    acknowledgment: SavedDocument | None = None
    filed_on: date | None = None
    # Lines where the acknowledgment and the computation shown don't agree.
    disagreements: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def of_kind(self, kind: str) -> list[SavedDocument]:
        """Oldest first."""
        found = [d for d in self.documents if d.doc.kind == kind]
        return sorted(found, key=lambda d: (d.doc.printed_on or date.min, d.id))

    def latest(self, kind: str) -> SavedDocument | None:
        found = self.of_kind(kind)
        return found[-1] if found else None

    def missing(self) -> list[str]:
        kinds = (COMPUTATION, ACKNOWLEDGMENT, *OFFICIAL_KINDS)
        return [k for k in kinds if not any(d.doc.kind == k for d in self.documents)]

    def regime(self) -> str | None:
        """`old` or `new`, as printed on the computation shown. An acknowledgment doesn't say."""
        return self.computation.doc.regime if self.computation else None

    def regime_note(self) -> str | None:
        """What to know before relying on the regime, or why there is none."""
        if int(self.assessment_year[:4]) < _FIRST_YEAR_WITH_A_CHOICE:
            return "There was only one regime that year."
        if self.computation is None:
            return "Needs the tax computation. The acknowledgment doesn't say."
        if self.regime() is None:
            return "The computation doesn't say."
        if any(d.doc.regime not in (None, self.regime()) for d in self.of_kind(COMPUTATION)):
            return "Another computation here uses the other regime."
        if self.status == DIFFERS:
            return "From a computation that isn't quite what was filed."
        if self.status == WHICH_NOT_KNOWN:
            return "From a computation that may not be what was filed."
        return None

    def gross_income(self) -> Decimal | None:
        """Income before deductions, without exempt income. Only a computation has it."""
        return self.computation.doc.total("gross_total_income") if self.computation else None

    def gross_income_note(self) -> str | None:
        """What to know before relying on the income before deductions, or why there is none."""
        if self.computation is None:
            return "Needs the tax computation."
        if self.gross_income() is None:
            return "The computation doesn't say."
        if self.status == DIFFERS:
            return "Total income is from a computation that isn't quite what was filed."
        if self.status == WHICH_NOT_KNOWN:
            return "Total income is from a computation that may not be what was filed."
        return None

    def income_steps(self) -> list[Step]:
        """From income before deductions to the taxable income that was filed; empty when they don't lead there."""
        gross, taxable = self.gross_income(), self.filed("total_income_rounded")
        if self.computation is None or gross is None or taxable is None:
            return []
        paper = self.computation.doc
        less = paper.total("deductions")
        if less is None:
            if any(f.code == "deductions" for f in paper.figures):
                return []
            less = ZERO
        rounding = taxable - (gross - less)
        if abs(rounding) > _ROUNDING:
            return []
        steps = [Step("Total income", gross), Step("Less: deductions", less)]
        if rounding:
            steps.append(Step("Rounding", rounding))
        return [*steps, Step("Taxable income", taxable)]

    def filed(self, code: str) -> Decimal | None:
        """A total of the filed return: the acknowledgment's own figure where it prints one."""
        for held in (self.acknowledgment, self.computation):
            value = held.doc.total(code) if held else None
            if value is not None:
                return value
        return None


def tax_years(documents: list[SavedDocument]) -> list[TaxYear]:
    """One entry for each owner and year with a document, newest year first."""
    groups: dict[tuple[str, str], list[SavedDocument]] = defaultdict(list)
    for saved in documents:
        groups[saved.owner.id, saved.doc.assessment_year].append(saved)
    years = []
    for (owner_id, year), held in groups.items():
        entry = TaxYear(held[0].owner, year, held)
        next_year = f"{int(year[:4]) + 1}-{(int(year[:4]) + 2) % 100:02d}"
        _settle(entry, groups.get((owner_id, next_year), []))
        years.append(entry)
    return sorted(years, key=lambda y: (y.owner.label.casefold(), -int(y.assessment_year[:4])))


def _settle(year: TaxYear, following: list[SavedDocument]) -> None:
    papers = year.of_kind(COMPUTATION)
    year.computation = papers[-1] if papers else None
    acknowledgments = sorted(
        year.of_kind(ACKNOWLEDGMENT), key=lambda d: (d.doc.filed_on or date.min, d.id)
    )
    # The last filed return replaces the ones before it.
    year.acknowledgment = acknowledgments[-1] if acknowledgments else None
    if year.acknowledgment:
        _settle_by_acknowledgment(year, year.acknowledgment.doc, papers)
        return
    if papers:
        _settle_by_mentions(year, papers, following)
        if year.status == NOT_KNOWN:
            shown = year.computation
            other = any(
                p is not shown and shown and disagreements(shown.doc, p.doc) for p in papers
            )
            year.status = WHICH_NOT_KNOWN if other else ASSUMED


def _settle_by_acknowledgment(
    year: TaxYear, filed: TaxDocument, papers: list[SavedDocument]
) -> None:
    year.filed_on = filed.filed_on
    if not papers:
        year.status = NO_COMPUTATION
        return
    same = [p for p in papers if not disagreements(filed, p.doc)]
    year.computation = (same or papers)[-1]
    year.status = MATCHED if same else DIFFERS
    if not same:
        year.disagreements = disagreements(filed, papers[-1].doc)


def disagreements(filed: TaxDocument, paper: TaxDocument) -> list[str]:
    """Which totals differ between an acknowledgment and a computation."""
    found = []
    for code, label in (("total_income_rounded", "taxable income"), ("tax_total", "tax")):
        a, b = filed.total(code), paper.total(code)
        if a is None or b is None or abs(a - b) > 1:
            found.append(label)
    # What was still to pay isn't compared: a computation is often printed before the payment.
    a, b = filed.total("refund") or ZERO, paper.total("refund") or ZERO
    if abs(a - b) > _ROUNDING:
        found.append("refund")
    return found


def _settle_by_mentions(
    year: TaxYear, papers: list[SavedDocument], following: list[SavedDocument]
) -> None:
    """Without an acknowledgment: what this year's and next year's computations say was filed."""
    later = [
        (d.doc.previous_ack, d.doc.previous_filed_on)
        for d in sorted(following, key=lambda d: (d.doc.printed_on or date.min, d.id))
        if d.doc.kind == COMPUTATION and (d.doc.previous_ack or d.doc.previous_filed_on)
    ]
    number, day = later[-1] if later else (None, None)
    if day:
        year.filed_on = day
        year.notes.append("The next year's computation says a return for this year was filed.")
    by_number = [p for p in papers if p.doc.ack_number and p.doc.ack_number == number]
    revised = [
        p
        for p in papers
        if p.doc.revised and day and p.doc.printed_on and abs(day - p.doc.printed_on) <= _SAME_TIME
    ]
    itself = [p for p in papers if p.doc.ack_number]
    if by_number:
        year.computation, year.status = by_number[-1], NAMED
    elif number and any(p.doc.ack_number not in (None, number) for p in papers):
        # A later return than the one these computations name.
        year.status = WHICH_NOT_KNOWN
        if revised:
            year.computation, year.status = revised[-1], NAMED
        year.notes.append("Its number isn't the first return's, so the return was revised.")
    elif itself and not number:
        year.computation, year.status = itself[-1], NAMED
        year.filed_on = itself[-1].doc.filed_on
        if papers[-1] is not itself[-1]:
            year.status = NOT_KNOWN
    elif len(papers) == 1 and day:
        year.computation, year.status = papers[0], NAMED
