"""How sure the lines of a tax return are. All figures are made up."""

from __future__ import annotations

from decimal import Decimal

import pytest

from chavanni.core.confidence.levels import Level, Rated
from chavanni.core.confidence.papers import rate_year
from chavanni.core.tax_docs import returns as ret
from chavanni.core.tax_docs.compare import LISTED, NO_PAPER, ComparisonLine, Value
from chavanni.core.tax_docs.model import FORM_26AS, TaxDocument
from chavanni.core.tax_docs.returns import TaxYear
from chavanni.core.tax_docs.store import Owner, SavedDocument

OWNER = Owner("o1", "Asha", known=True)


def value(amount: int | None) -> Value:
    return Value(NO_PAPER) if amount is None else Value(LISTED, Decimal(amount))


def line(code: str, official: int | None, filed: int | None, *, bank: int | None = None, note: str = "") -> ComparisonLine:
    apart = Decimal(filed - official) if None not in (official, filed) and filed != official else None
    return ComparisonLine(
        code, code, value(official), value(filed), bank=None if bank is None else Decimal(bank),
        difference=apart, notes=[note] if note else [],
    )


def rate(found: ComparisonLine, status: str = ret.MATCHED) -> Rated:
    paper = SavedDocument(1, "26as.pdf", OWNER, TaxDocument(FORM_26AS, "", "Asha", "2025-26"))
    (rated,) = [r for r in rate_year(TaxYear(OWNER, "2025-26", [paper], status), [found]) if r.name.startswith(found.code)]
    return rated


@pytest.mark.parametrize(
    ("found", "level"),
    [
        # A return is made from the department's list, so agreeing with it proves nothing.
        (line("salary", 900000, 900000), Level.DOCUMENTED),
        (line("dividend", 5000, 5000, bank=5000), Level.PROVEN),
        # The bank reported this interest itself: the same source twice.
        (line("interest", 5000, 5000, bank=5000), Level.DOCUMENTED),
        (line("salary", 900000, 850000), Level.UNKNOWN),
        (line("salary", 900000, 850000, note="Part of it is exempt."), Level.INFERRED),
        (line("refund", 1200, 1200), Level.PROVEN),
        (line("salary", 900000, None), Level.DOCUMENTED),
    ],
)
def test_a_line_is_as_sure_as_its_separate_sources(found: ComparisonLine, level: Level) -> None:
    assert rate(found).level is level


def test_only_the_difference_is_in_doubt() -> None:
    found = rate(line("salary", 900000, 850000))
    assert (found.amount, abs(found.stake)) == (850000, 50000)


@pytest.mark.parametrize(
    ("status", "level"),
    [
        (ret.NO_COMPUTATION, Level.DOCUMENTED), (ret.ASSUMED, Level.INFERRED), (ret.WHICH_NOT_KNOWN, Level.ESTIMATED),
        (ret.DIFFERS, Level.UNKNOWN),
    ],
)
def test_what_only_the_computation_has_is_as_sure_as_the_return(status: str, level: Level) -> None:
    assert rate(line("deductions", None, 40000), status).level is level
