"""What was settled when a return was filed: a refund, extra tax paid, tax still to pay, or nothing.

Most tax is deducted at source or paid in advance, and filing settles the rest. An acknowledgment is made
after that payment, so it prints nothing as payable: what was paid at filing is all its taxes paid less
what the computation has as deducted and paid in advance.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.bank.book import Txn
from chavanni.core.bank.categories import NEEDS_REVIEW
from chavanni.core.tax_docs.model import ZERO, TaxDocument
from chavanni.core.tax_docs.returns import TaxYear

REFUND = "refund"
PAID = "paid"
TO_PAY = "to_pay"
NOTHING = "nothing"
NOT_KNOWN = "not_known"

# Tax is refunded and paid in tens of rupees, so less than this is only rounding.
_LEAST = Decimal(10)
# How far from the day of filing a bank payment can be.
_NEAR = timedelta(days=7)
_LAST_STEP = {REFUND: "Refund", PAID: "Extra tax paid", TO_PAY: "To pay", NOTHING: "Nothing due"}


@dataclass(frozen=True, slots=True)
class Step:
    label: str
    amount: Decimal


@dataclass(slots=True)
class AtFiling:
    outcome: str
    amount: Decimal | None = None
    # Why the outcome isn't known.
    reason: str | None = None
    # From the tax for the year to the outcome; empty when a part isn't known.
    steps: list[Step] = field(default_factory=list)
    # What the computation has as paid at filing, when the acknowledgment tells something else.
    computation_paid: Decimal | None = None
    # The day of a bank payment of exactly this amount.
    seen_on: date | None = None


def at_filing(year: TaxYear, payments: Iterable[Txn] = ()) -> AtFiling:
    """`payments` are bank transactions, anyone's."""
    filed = year.acknowledgment.doc if year.acknowledgment else None
    paper = year.computation.doc if year.computation else None
    main = filed or paper
    if main is None:
        return AtFiling(NOT_KNOWN, reason="Needs the ITR acknowledgment or the tax computation.")
    balance = main if _has(main, "refund", "payable") else paper or main
    refund, payable = balance.total("refund") or ZERO, balance.total("payable")
    due, deducted, advance = _due(main), _deducted(paper), _optional(paper, "advance_tax")
    own_paid = _optional(paper, "self_assessment_tax")
    paid, reason = _paid_at_filing(filed, due, deducted, advance, own_paid)

    if refund > 0:
        found = AtFiling(REFUND, refund)
    elif payable is not None and payable >= _LEAST:
        found = AtFiling(TO_PAY, payable)
    elif paid is None:
        return AtFiling(NOT_KNOWN, reason=reason)
    elif paid >= _LEAST:
        found = AtFiling(PAID, paid)
    elif payable is not None:
        found = AtFiling(NOTHING, ZERO)
    else:
        return AtFiling(NOT_KNOWN, reason="The papers here don't say what was due.")

    if found.outcome in (PAID, TO_PAY):
        found.seen_on = _seen_on(year, found.amount or ZERO, payments)
        if found.seen_on:
            found.outcome = PAID
    if filed and own_paid and paid is not None and abs(own_paid - paid) >= _LEAST:
        found.computation_paid = own_paid
    if due is not None and deducted is not None and advance is not None and paid is not None:
        found.steps = _steps(found, due, deducted, advance, paid)
    return found


def _paid_at_filing(
    filed: TaxDocument | None, due: Decimal | None, deducted: Decimal | None, advance: Decimal | None,
    own_paid: Decimal | None,
) -> tuple[Decimal | None, str | None]:
    """The self-assessment tax, or None and why it isn't known."""
    if filed is None:
        return own_paid, "The computation doesn't say what was paid at filing."
    paid = filed.total("taxes_paid")
    if paid is None:
        return None, "The acknowledgment's taxes paid couldn't be read."
    if ZERO in (paid, due):
        return ZERO, None
    if deducted is None or advance is None:
        return None, "Needs the tax computation. The acknowledgment doesn't say how much was deducted before filing."
    rest = paid - deducted - advance
    if rest <= -_LEAST:
        return None, "The computation has more tax deducted than the acknowledgment has paid."
    return max(rest, ZERO), None


def _steps(found: AtFiling, due: Decimal, deducted: Decimal, advance: Decimal, paid: Decimal) -> list[Step]:
    amount = found.amount or ZERO
    steps = [
        Step("Tax with interest and fee", due),
        Step("Less: tax deducted (TDS and TCS)", deducted),
        Step("Less: advance tax", advance),
    ]
    left = due - deducted - advance
    if found.outcome != PAID and paid >= _LEAST:
        steps.append(Step("Less: paid at filing", paid))
        left -= paid
    if abs(left - (-amount if found.outcome == REFUND else amount)) > _LEAST:
        # The papers have something else in it, so these steps would not lead there.
        return []
    return [*steps, Step(_LAST_STEP[found.outcome], amount)]


def _seen_on(year: TaxYear, amount: Decimal, payments: Iterable[Txn]) -> date | None:
    """One payment that can be it. Two would prove nothing."""
    filed_on = year.filed_on
    if filed_on is None:
        return None
    same = [
        t.posted for t in payments
        if t.debit == amount and t.account.owner_id == year.owner.id and t.category in ("tax", NEEDS_REVIEW)
        and abs(t.posted - filed_on) <= _NEAR
    ]
    return same[0] if len(same) == 1 else None


def _has(doc: TaxDocument, *codes: str) -> bool:
    return any(doc.total(c) is not None for c in codes)


def _due(doc: TaxDocument) -> Decimal | None:
    """The year's tax with interest and late fee."""
    if (both := doc.total("tax_interest_fee")) is not None:
        return both
    tax, fee, relief = doc.total("tax_total"), _optional(doc, "interest_fee"), _optional(doc, "relief")
    return None if tax is None or fee is None or relief is None else tax + fee - relief


def _optional(doc: TaxDocument | None, code: str) -> Decimal | None:
    """Nothing when the document has no such line, as it prints only those that apply; None when not known."""
    if doc is None:
        return None
    return doc.total(code) if any(f.code == code and not f.detail for f in doc.figures) else ZERO


def _deducted(paper: TaxDocument | None) -> Decimal | None:
    if paper is None:
        return None
    if (total := paper.total("tax_deducted")) is not None:
        return total
    parts = [_optional(paper, c) for c in ("tax_deducted", "tds_salary", "tds_other", "tcs")]
    return None if None in parts else sum((p for p in parts if p is not None), ZERO)
