"""What a tax document says: who and which year, its figures, and any lines that don't add up."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

COMPUTATION = "computation"
ACKNOWLEDGMENT = "itr_v"
AIS = "ais"
TIS = "tis"
FORM_26AS = "26as"

KIND_LABELS = {
    COMPUTATION: "Tax computation",
    ACKNOWLEDGMENT: "ITR acknowledgment",
    AIS: "AIS",
    TIS: "TIS",
    FORM_26AS: "Form 26AS",
}
OFFICIAL_KINDS = (FORM_26AS, AIS, TIS)
FILED_KINDS = (COMPUTATION, ACKNOWLEDGMENT)

PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_AMOUNT = re.compile(r"^(?:\((?P<sign>[+-])\)\s*)?(?P<minus>-)?(?P<digits>\d[\d,]*(?:\.\d+)?)$")
ZERO = Decimal(0)


def parse_amount(text: str) -> Decimal | None:
    """A printed amount, with or without commas. None when the text isn't one."""
    text = text.strip()
    if text.lower() == "nil":
        return ZERO
    match = _AMOUNT.match(text)
    if not match:
        return None
    value = Decimal(match["digits"].replace(",", ""))
    return -value if match["minus"] or match["sign"] == "-" else value


def parse_day(text: str) -> date | None:
    for pattern in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(text.strip(), pattern).date()
        except ValueError:
            continue
    return None


def financial_year(assessment_year: str) -> str:
    """`2024-25` for assessment year `2025-26`."""
    start = int(assessment_year[:4]) - 1
    return f"{start}-{(start + 1) % 100:02d}"


def assessment_year(text: str) -> str | None:
    """`2025-26` from either `2025-26` or `2025-2026`, if the two years follow each other."""
    match = re.search(r"\b(20\d\d)-(?:20)?(\d\d)\b", text)
    if not match or (int(match[1]) + 1) % 100 != int(match[2]):
        return None
    return f"{match[1]}-{match[2]}"


@dataclass(frozen=True, slots=True)
class Figure:
    code: str
    label: str
    amount: Decimal | None
    page: int
    # A row behind a figure (one payer's interest), never to be added to the figure itself.
    detail: bool = False
    source: str | None = None
    # What the source reported and what the department counted, where the document prints them.
    reported: Decimal | None = None
    processed: Decimal | None = None
    tds: Decimal | None = None


@dataclass(frozen=True, slots=True)
class Problem:
    """A line that doesn't add up: what the parts come to, and what the document prints."""

    line: str
    page: int
    adds_to: Decimal | None
    printed: Decimal | None


@dataclass(slots=True)
class TaxDocument:
    kind: str
    pan: str
    name: str
    assessment_year: str
    form: str | None = None
    regime: str | None = None
    # On a computation: the return it says was filed. On an acknowledgment: its own number.
    ack_number: str | None = None
    filed_on: date | None = None
    # A computation for a revised return names the original it replaces.
    revised: bool = False
    # The day the paper was made, to put versions in order.
    printed_on: date | None = None
    # The return a computation says was filed for the year before.
    previous_ack: str | None = None
    previous_filed_on: date | None = None
    figures: list[Figure] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)

    def add(self, code: str, label: str, amount: Decimal | None, page: int, **more: object) -> None:
        self.figures.append(Figure(code, label, amount, page, **more))  # type: ignore[arg-type]

    def total(self, code: str) -> Decimal | None:
        """The sum of the figures with this code, or None when the document has none."""
        found = [f.amount for f in self.figures if f.code == code and not f.detail]
        if not found or any(a is None for a in found):
            return None
        return sum((a for a in found if a is not None), ZERO)

    def check(
        self,
        line: str,
        page: int,
        adds_to: Decimal | None,
        printed: Decimal | None,
        tolerance: Decimal = Decimal(1),
    ) -> None:
        """Note the line if its parts don't come to what is printed. Rounding to a rupee is fine."""
        if adds_to is None or printed is None or abs(adds_to - printed) > tolerance:
            self.problems.append(Problem(line, page, adds_to, printed))


def plain_source(text: str) -> str:
    """A payer's name without the TAN or PAN printed after it."""
    text = re.sub(r"\s*\([A-Z0-9.]{8,}\)?", "", text)
    return PAN.sub("", text).strip(" -")
