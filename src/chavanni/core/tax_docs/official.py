"""The tax department's own papers: Form 26AS, the AIS and the TIS.

They overlap. The AIS lists every report about a person, so one income can be there twice (as TDS
and again as an SFT); the TIS counts it once. So only the TIS has totals for a kind of income, and
the AIS and 26AS give the reports behind them, which are never added across codes here.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from chavanni.core.ingest.models import IngestionError
from chavanni.core.tax_docs.model import (
    AIS,
    FORM_26AS,
    PAN,
    TIS,
    ZERO,
    TaxDocument,
    assessment_year,
    parse_amount,
    parse_day,
    plain_source,
)
from chavanni.core.tax_docs.pdf_text import Cell, Line

# The department's category names, in the codes a computation's lines use where they mean the same.
_CATEGORIES = {
    "Salary": "salary_gross",
    "Dividend": "dividend",
    "Interest from savings bank": "interest_savings",
    "Interest from deposit": "interest_deposits",
    "Interest from others": "interest_other",
    "Rent received": "rent",
    "Business receipts": "business_receipts",
    "Sale of securities and units of mutual fund": "sales",
    "Receipts on transfer of virtual digital asset": "virtual_asset_receipts",
    "Purchase of securities and units of mutual funds": "purchases",
    "Purchase of time deposits": "time_deposits",
    "Rent payment": "rent_paid",
    "Outward foreign remittance/purchase of foreign currency": "foreign_remittance",
    "Miscellaneous payment": "card_payments",
}
_AIS_CODE = re.compile(r"^(TDS|TCS|SFT|OTH|EXC|GST|DEM|REF)[-\w]")


def category_code(label: str) -> str:
    """Our code for a category; one we haven't met keeps its own name, so it is never dropped."""
    known = _CATEGORIES.get(label)
    return known or "official_" + re.sub(r"\W+", "_", label.lower()).strip("_")


def _header(kind: str, lines: list[Line], pan: str | None, name: str) -> TaxDocument:
    year = _printed_year(lines, "Assessment Year")
    if year is None:
        # Papers from FY 2025-26 on name only the financial year.
        year = _after(_printed_year(lines, "Financial Year"))
    if not pan or not PAN.fullmatch(pan) or not year:
        raise IngestionError("This is a tax department document, but its PAN or year is missing.")
    return TaxDocument(kind, pan, name, year)


def _printed_year(lines: list[Line], heading: str) -> str | None:
    """The two-part year printed after a heading near the top."""
    for line in lines[:20]:
        for i, cell in enumerate(line.cells):
            if heading in cell.text:
                found = assessment_year(" ".join(c.text for c in line.cells[i : i + 2]))
                if found:
                    return found
    return None


def _after(year: str | None) -> str | None:
    """The year after: a financial year's assessment year."""
    return f"{int(year[:4]) + 1}-{(int(year[:4]) + 2) % 100:02d}" if year else None


def _person(lines: list[Line]) -> tuple[str | None, str]:
    """The PAN and name under the AIS's and TIS's heading row."""
    for heading, values in zip(lines, lines[1:], strict=False):
        if heading.text.startswith("Permanent Account Number (PAN)"):
            return values.cells[0].text, values.cells[-1].text
    return None, ""


def _generated(lines: list[Line]) -> date | None:
    for line in lines:
        match = re.search(r"Generation Date\s*:\s*(\S+?),", line.text)
        if match:
            return parse_day(match[1])
    return None


def _is_number(cell: Cell) -> bool:
    return cell.text.isdigit()


def read_tis(lines: list[Line]) -> TaxDocument:
    pan, name = _person(lines)
    doc = _header(TIS, lines, pan, name)
    doc.printed_on = _generated(lines)
    annexure = next(
        (i for i, ln in enumerate(lines) if "Annexure to Taxpayer Information" in ln.text),
        len(lines),
    )
    counted: dict[str, Decimal | None] = {}
    for line in lines[:annexure]:
        cells = line.cells
        if len(cells) != 4 or not _is_number(cells[0]):
            continue
        processed, accepted = parse_amount(cells[2].text), parse_amount(cells[3].text)
        code = category_code(cells[1].text)
        doc.add(code, cells[1].text, accepted, line.page, processed=processed)
        counted[cells[1].text] = accepted
        if accepted is None:
            doc.check(cells[1].text, line.page, None, None)
    category: str | None = None
    sums: dict[str, Decimal] = {}
    rows = lines[annexure:]
    for i, line in enumerate(rows):
        cells = line.cells
        if len(cells) == 4 and _is_number(cells[0]) and cells[1].text in counted:
            category = cells[1].text
            sums.setdefault(category, ZERO)
        elif category and len(cells) >= 7 and _is_number(cells[0]):
            reported, processed, accepted = (_counted(c.text) for c in cells[-3:])
            source = _wrapped(rows, i, cells[3])
            # A dash is a report the department didn't count, most often a repeat.
            doc.add(
                category_code(category),
                cells[2].text,
                accepted,
                line.page,
                detail=True,
                source=source,
                reported=reported,
                processed=processed,
            )
            sums[category] += accepted or ZERO
    for label, total in counted.items():
        page = next(f.page for f in doc.figures if f.label == label)
        doc.check(label, page, sums.get(label), total)
    return doc


def _counted(text: str) -> Decimal | None:
    return None if text.strip() == "-" else parse_amount(text)


def _wrapped(rows: list[Line], at: int, cell: Cell) -> str:
    """A payer's name that runs on to the next lines of its column, without its TAN or PAN."""
    parts = [cell.text]
    for line in rows[at + 1 : at + 5]:
        first = line.cells[0]
        if (
            _is_number(first)
            or re.match(r"SR\. ?NO", first.text)
            or first.text.startswith("Download")
        ):
            break
        parts += [c.text for c in line.cells if abs(c.x0 - cell.x0) < 3]
    return plain_source(" ".join(parts))


def read_ais(lines: list[Line]) -> TaxDocument:
    pan, name = _person(lines)
    doc = _header(AIS, lines, pan, name)
    doc.printed_on = _generated(lines)
    category = ""
    columns: list[Cell] = []
    current: _Report | None = None
    reports: list[_Report] = []
    for i, line in enumerate(lines):
        cells = line.cells
        text = line.text
        if text.startswith("Part B"):
            category, current, columns = "", None, []
        elif len(cells) == 1 and cells[0].x0 < 14:
            if text in _CATEGORIES or (
                i + 1 < len(lines) and "INFORMATION CODE" in lines[i + 1].text
            ):
                category = text
        elif re.match(r"SR\. ?NO\.", text):
            columns = list(cells)
            if "INFORMATION CODE" in text:
                current = None
        elif len(cells) >= 5 and _is_number(cells[0]) and _AIS_CODE.match(cells[1].text):
            current = _Report(line, category or "Other", _wrapped(lines, i, cells[-3]))
            reports.append(current)
        elif current and _is_number(cells[0]) and len(cells) > 3:
            current.add(cells, columns)
        elif len(columns) > 4 and columns[-1].text == "DATE OF PAYMENT":
            _refund(doc, line, columns)
    for report in reports:
        cells = report.line.cells
        amount = parse_amount(cells[-1].text)
        doc.add(
            category_code(report.category),
            f"{cells[1].text} {' '.join(c.text for c in cells[2:-3])}".replace("â", "-"),
            amount,
            report.line.page,
            detail=True,
            source=report.source,
            reported=amount,
            tds=report.tds,
        )
        report.check(doc, amount, cells[-2].text)
    return doc


def _refund(doc: TaxDocument, line: Line, columns: list[Cell]) -> None:
    """A refund the department says it paid, filed under the assessment year it was for."""
    cells = line.cells
    if len(cells) < 6 or not _is_number(cells[0]):
        return
    year = assessment_year(cells[1].text)
    if "FINANCIAL" in columns[1].text:
        year = _after(year)
    amount = parse_amount(cells[-2].text)
    if year and amount is not None:
        doc.add("refund_paid", year, amount, line.page, detail=True, source=cells[-1].text)


class _Report:
    """One line of the AIS and the transactions listed under it."""

    def __init__(self, line: Line, category: str, source: str) -> None:
        self.line = line
        self.category = category
        self.source = source
        self.tds: Decimal | None = None
        self.rows = 0
        self.active = 0
        self.sums: dict[int, Decimal] = {}

    def add(self, cells: tuple[Cell, ...], columns: list[Cell]) -> None:
        self.rows += 1
        if cells[-1].text == "Inactive":
            # Withdrawn or replaced by its source: listed, but not in the total.
            return
        self.active += 1
        for cell in cells[1:]:
            amount = parse_amount(cell.text)
            if amount is None:
                continue
            heading = next((c for c in columns if abs(c.x1 - cell.x1) < 4), None)
            if heading and heading.text in ("TDS DEDUCTED", "TCS COLLECTED", "TAX COLLECTED"):
                self.tds = (self.tds or ZERO) + amount
            edge = round(cell.x1 / 4)
            for near in (edge - 1, edge, edge + 1):
                if near in self.sums:
                    edge = near
                    break
            self.sums[edge] = self.sums.get(edge, ZERO) + amount

    def check(self, doc: TaxDocument, amount: Decimal | None, count: str) -> None:
        line = f"{self.line.cells[1].text}, {self.category.lower()}"
        if amount is None or count not in (str(self.rows), str(self.active)):
            doc.check(
                f"{line}: number of rows", self.line.page, Decimal(self.rows), parse_amount(count)
            )
        # Whichever column is the amount, one of them must come to the printed total. Each row is
        # rounded to a rupee, so allow one for every few rows.
        room = Decimal(1) + Decimal(self.rows) / 2
        if amount is not None and not any(abs(s - amount) <= room for s in self.sums.values()):
            closest = min(self.sums.values(), key=lambda s: abs(s - amount), default=None)
            doc.check(line, self.line.page, closest, amount)


def read_26as(lines: list[Line]) -> TaxDocument:
    pan = name = None
    for line in lines[:12]:
        texts = [c.text for c in line.cells]
        if texts[0].startswith("Permanent Account Number") and len(texts) > 1:
            pan = texts[1]
        elif texts[0] == "Name of Assessee" and len(texts) > 1:
            name = texts[1]
    doc = _header(FORM_26AS, lines, pan, name or "")
    updated = re.search(r"Data updated till\s*(\S+)", "\n".join(ln.text for ln in lines[:12]))
    doc.printed_on = parse_day(updated[1]) if updated else None
    part = ""
    party: tuple[str, int, list[Decimal]] | None = None
    sections: set[str] = set()
    sums = [ZERO, ZERO, ZERO]

    def close() -> None:
        nonlocal party, sums, sections
        if party:
            who, page, printed = party
            collected = part == "VI"
            paid, tax, deposited = printed
            doc.add(
                "tax_collected" if collected else "tax_deducted",
                "Section " + ", ".join(sorted(sections)) if sections else "Tax deducted",
                paid,
                page,
                detail=True,
                source=who,
                reported=paid,
                tds=tax,
            )
            for label, added, total in zip(
                ("amount", "tax", "tax deposited"), sums, printed, strict=True
            ):
                doc.check(f"{who}: {label}", page, added, total, Decimal(2))
            doc.check(f"{who}: tax not yet deposited", page, deposited, tax)
        party, sums, sections = None, [ZERO, ZERO, ZERO], set()

    for line in lines:
        cells = line.cells
        heading = re.match(r"^PART-([IVX]+)", line.text)
        if heading:
            close()
            part = heading[1]
            continue
        if not _is_number(cells[0]) or len(cells) < 6:
            continue
        numbers = [parse_amount(c.text) for c in cells[-3:]]
        if part in ("I", "II", "VI"):
            if len(cells) == 6 and None not in numbers:
                close()
                party = (cells[1].text, line.page, [n for n in numbers if n is not None])
            elif party and len(cells) >= 8 and None not in numbers:
                sections.add(cells[1].text)
                sums = [a + (n or ZERO) for a, n in zip(sums, numbers, strict=True)]
        elif part in ("IV", "VIII") and PAN.fullmatch(cells[3].text):
            paid, tax = parse_amount(cells[5].text), parse_amount(cells[6].text)
            doc.add(
                "rent" if part == "IV" else "rent_paid",
                "Rent, tax deducted by the tenant" if part == "IV" else "Rent paid, tax deducted",
                paid,
                line.page,
                detail=True,
                source=cells[2].text,
                reported=paid,
                tds=tax,
            )
    close()
    for code, label in (
        ("tax_deducted", "TDS in Form 26AS"),
        ("tax_collected", "TCS in Form 26AS"),
    ):
        rows = [
            f
            for f in doc.figures
            if f.detail and (f.code == code or (code == "tax_deducted" and f.code == "rent"))
        ]
        doc.add(code, label, sum((f.tds or ZERO for f in rows), ZERO), 1)
    return doc
