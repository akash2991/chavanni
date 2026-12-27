"""ITR-V: the one-page acknowledgment of a filed return. It has totals and no schedules."""

from __future__ import annotations

import re
from decimal import Decimal

from chavanni.core.ingest.models import IngestionError
from chavanni.core.tax_docs.model import (
    ACKNOWLEDGMENT,
    PAN,
    TaxDocument,
    assessment_year,
    parse_amount,
    parse_day,
)
from chavanni.core.tax_docs.pdf_text import Line

# Rows 9 to 14 are about trusts' accreted income.
_ROWS = {
    "Total Income": "total_income_rounded",
    "Net tax payable": "tax_total",
    "Interest and Fee Payable": "interest_fee",
    "Total tax, interest and Fee payable": "tax_interest_fee",
    "Taxes Paid": "taxes_paid",
}


def read_acknowledgment(lines: list[Line]) -> TaxDocument:
    # The newer layout prints headings sideways, so single letters land between the real lines.
    rows = [(ln, [c for c in ln.cells if len(c.text) > 1 or c.text.isdigit()]) for ln in lines]
    text = "\n".join(" ".join(c.text for c in cells) for _, cells in rows)

    def after(label: str) -> str | None:
        for _, cells in rows:
            for i, cell in enumerate(cells[:-1]):
                if cell.text == label:
                    return cells[i + 1].text
        return None

    # The person who verified the return has a PAN on the page too; only the one in the PAN row is
    # the taxpayer's.
    pan = after("PAN")
    heading = text.split("Address", 1)[0]
    years = [y for y in (assessment_year(ln) for ln in heading.splitlines()) if y]
    number = re.search(r"Acknowledgement Number\s*:\s*(\d{12,})", text)
    if not pan or not PAN.fullmatch(pan) or not years or not number:
        raise IngestionError(
            "This looks like an ITR acknowledgment, but its PAN or year is missing."
        )
    filed = re.search(r"Date of filing\s*:\s*(\S+)", text)
    section = after("Filed u/s") or ""
    doc = TaxDocument(
        ACKNOWLEDGMENT,
        pan,
        after("Name") or "",
        years[0],
        form=after("Form Number"),
        ack_number=number[1],
        filed_on=parse_day(filed[1]) if filed else None,
        revised="139(5)" in section,
    )
    doc.printed_on = doc.filed_on
    for line, cells in rows:
        label = cells[0].text if cells else ""
        amount = parse_amount(cells[-1].text) if len(cells) > 1 else None
        if amount is None:
            continue
        if cells[-2].text == "(-)":
            amount = -amount
        if label in _ROWS and doc.total(_ROWS[label]) is None:
            doc.add(_ROWS[label], label, amount, line.page)
        elif "Refundable (6-7)" in label:
            doc.add("payable" if amount >= 0 else "refund", label, abs(amount), line.page)
    _check(doc)
    return doc


def _check(doc: TaxDocument) -> None:
    tax, fee, both = (doc.total(c) for c in ("tax_total", "interest_fee", "tax_interest_fee"))
    paid = doc.total("taxes_paid")
    if doc.total("total_income_rounded") is None:
        doc.check("Total Income", 1, None, None)
    doc.check(
        "Total tax, interest and fee",
        1,
        tax + fee if tax is not None and fee is not None else None,
        both,
    )
    refund, payable = doc.total("refund"), doc.total("payable")
    printed = -refund if refund is not None else payable
    # The balance is rounded to ten rupees.
    doc.check(
        "Payable or refundable",
        1,
        both - paid if both is not None and paid is not None else None,
        printed,
        tolerance=Decimal(5),
    )
