"""The tax computation an accountant's program (CompuTax) prints for a return.

The column an amount is in says what it is: the rightmost holds each head's total, the next one the
lines within a head, and further left the working behind a line. Taxes come after total income, in
a column of their own, as a running sum that is checked at every subtotal.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal

from chavanni.core.ingest.models import IngestionError
from chavanni.core.tax_docs.model import (
    COMPUTATION,
    PAN,
    ZERO,
    TaxDocument,
    assessment_year,
    parse_amount,
    parse_day,
)
from chavanni.core.tax_docs.pdf_text import Line

TOTAL_COLUMN = 560.0
LINE_COLUMN = 480.0
TAX_COLUMN = (455.0, 480.0)

_HEADS = {
    "A": "head_salary",
    "C": "head_house_property",
    "D": "head_business",
    "E": "head_capital_gains",
    "F": "head_other_sources",
}
_HEAD = re.compile(r"\(Chapter IV ([A-F])\)")
_CONTINUES = re.compile(r"^(Details Attached|after \d\d\.|\d\d\.\d\d\.\d{4}\)|Loss$)")
_PAGE_FURNITURE = re.compile(r"^(NAME OF ASSESSEE\b|Page \d+$)")
# The computation ends and its annexures start.
_END = re.compile(
    r"^(Due Date for filing|Interest calculated up|Bank Account Detail|Details of|Statement of"
    r"|Tax Calculation on Capital Gain)",
    re.IGNORECASE,
)

_OTHER_SOURCES = (
    (re.compile(r"^Interest From Saving Bank", re.I), "interest_savings"),
    (re.compile(r"^Interest on F\.?D\.?R", re.I), "interest_deposits"),
    (re.compile(r"^(Interest From|Int\. on)", re.I), "interest_other"),
    (re.compile(r"^Dividend", re.I), "dividend"),
)
# Sign: what each printed line does to the running tax.
_TAX_LINES = (
    (re.compile(r"^Tax Due"), "tax_on_income", 1),
    (re.compile(r"^(Short|Long) Term Capital Gain|^Tax on (Long|Short) Term"), "tax_on_gains", 1),
    (re.compile(r"^Tax on Special Rate"), "tax_on_special_income", 1),
    (re.compile(r"^Rebate"), "rebate", -1),
    (re.compile(r"^Surcharge"), "surcharge", 1),
    (re.compile(r"^Marginal Relief", re.I), "marginal_relief", -1),
    (re.compile(r"^Health & Education Cess"), "cess", 1),
    (re.compile(r"^Relief|^Less: Relief"), "relief", -1),
    (re.compile(r"^T\.D\.S\./T\.C\.S"), "tax_deducted", -1),
    (re.compile(r"^Advance Tax", re.I), "advance_tax", -1),
    (re.compile(r"^Interest u/s 234"), "interest_fee", 1),
    (re.compile(r"^Fee", re.I), "interest_fee", 1),
    (re.compile(r"^Deposit u/s 140A"), "self_assessment_tax", -1),
)
_DEDUCTED_FROM = (
    ("Non-Salary", "tds_other", "TDS, other than salary"),
    ("Salary", "tds_salary", "TDS on salary"),
    ("T.C.S.", "tcs", "TCS"),
)
_ANNEXURES = (
    (re.compile(r"^Details of Interest From Bank", re.I), "interest_savings"),
    (re.compile(r"^Details of Interest on F\.?D\.?R", re.I), "interest_deposits"),
    (re.compile(r"^Details of Interest From", re.I), "interest_other"),
    (re.compile(r"^Details of Dividend", re.I), "dividend"),
    (re.compile(r"^Details of T\.D\.S\. on Salary"), "tds_salary"),
    (re.compile(r"^Details of T\.D\.S\. on Non-Salary"), "tds_other"),
    (re.compile(r"^Details of T\.C\.S"), "tcs"),
)


@dataclass(frozen=True, slots=True)
class _Row:
    page: int
    label: str
    amount: Decimal | None
    right: float
    line: Line


def _rows(lines: list[Line]) -> Iterator[_Row]:
    """Each line as a label and the amount at its right. A wrapped label is joined up."""
    held: _Row | None = None
    for line in lines:
        text = line.text
        if _PAGE_FURNITURE.match(text):
            continue
        amount = parse_amount(line.cells[-1].text)
        words = line.cells[:-1] if amount is not None else line.cells
        label = " ".join(c.text for c in words).strip()
        if held and amount is None and _CONTINUES.match(label):
            held = _Row(held.page, f"{held.label} {label}", held.amount, held.right, held.line)
            continue
        if held:
            yield held
        held = _Row(line.page, label, amount, line.cells[-1].x1, line)
    if held:
        yield held


def read_computation(lines: list[Line]) -> TaxDocument:
    start = next(
        (i for i, ln in enumerate(lines) if "Computation of Total Income" in ln.text), len(lines)
    )
    doc = _header(lines[:start], lines[start:])
    rows = list(_rows(lines[start:]))
    end = next((i for i, r in enumerate(rows) if _END.match(r.label)), len(rows))
    main = rows[:end]
    split = next((i for i, r in enumerate(main) if r.label.startswith("Round off u/s 288 A")), None)
    if split is None:
        raise IngestionError("This tax computation has no total income line.")
    _income(doc, main[: split + 1])
    _tax(doc, main[split + 1 :])
    _annexures(doc, rows[split + 1 :])
    return doc


def _header(lines: list[Line], rest: list[Line]) -> TaxDocument:
    def after(label: str, following: str | None = None) -> str | None:
        for line in lines:
            texts = [c.text for c in line.cells]
            for i, text in enumerate(texts):
                if text.startswith(label):
                    tail = texts[i + 1 :]
                    if following is None:
                        return " ".join(tail[:1]) or None
                    for j, other in enumerate(tail[:-1]):
                        if other.startswith(following):
                            return tail[j + 1]
        return None

    pan, year = after("PAN"), assessment_year(after("Assessment Year") or "")
    if not pan or not PAN.fullmatch(pan) or not year:
        raise IngestionError("This looks like a tax computation, but its PAN or year is missing.")
    name = next((ln for ln in lines if ln.text.startswith("Name of Assessee")), None)
    heading = rest[0].text if rest else ""
    doc = TaxDocument(
        COMPUTATION,
        pan,
        " ".join(c.text for c in name.cells[1:]) if name else "",
        year,
        regime="new" if "115BAC" in heading else "old" if "Normal" in heading else None,
        revised="(revised)" in heading.lower(),
    )
    # `Original Return` names the return a revised one replaces, not the one this paper is for.
    doc.ack_number = after("Return Filed On", "Acknowledgement")
    doc.filed_on = parse_day(after("Return Filed On") or "")
    if after("Original Return"):
        doc.revised = True
    if doc.revised:
        doc.ack_number = doc.filed_on = None
    # The program's own number, before acknowledgment numbers were printed, isn't kept.
    doc.previous_ack = after("Last Year Return Filed On", "Acknowledgement")
    doc.previous_filed_on = parse_day(after("Last Year Return Filed On") or "")
    printed = [m for m in (re.match(r"Date-(\S+)", ln.text) for ln in rest) if m]
    doc.printed_on = parse_day(printed[-1][1]) if printed else None
    return doc


def _income(doc: TaxDocument, rows: list[_Row]) -> None:
    head: str | None = None
    block: list[_Row] = []
    heads = ZERO

    for row in rows:
        chapter = _HEAD.search(row.label)
        if chapter and row.right >= TOTAL_COLUMN and row.amount is not None:
            _head_lines(doc, head, block)
            head, block = _HEADS.get(chapter[1], "head_other"), [row]
            heads += row.amount
            doc.add(head, row.label.split(" (Chapter")[0], row.amount, row.page)
        elif row.label == "Gross Total Income":
            _head_lines(doc, head, block)
            head, block = None, []
            doc.add("gross_total_income", row.label, row.amount, row.page)
            doc.check("Gross total income", row.page, heads, row.amount)
        elif row.label.startswith("Less: Deductions (Chapter VI-A)"):
            head, block = "deductions", [row]
        elif row.label == "Total Income":
            _head_lines(doc, head, block)
            head, block = None, []
            doc.add("total_income", row.label, row.amount, row.page)
            gross, less = doc.total("gross_total_income"), doc.total("deductions")
            doc.check(
                "Total income",
                row.page,
                gross - less if gross is not None and less is not None else gross,
                row.amount,
            )
        elif row.label.startswith("Round off u/s 288 A"):
            doc.add("total_income_rounded", "Total income, rounded", row.amount, row.page)
            doc.check(
                "Total income, rounded", row.page, doc.total("total_income"), row.amount, Decimal(5)
            )
        else:
            block.append(row)


def _head_lines(doc: TaxDocument, head: str | None, block: list[_Row]) -> None:
    if not head or not block:
        return
    title, body = block[0], block[1:]
    reader = {
        "head_salary": _salary,
        "head_house_property": _house_property,
        "head_capital_gains": _capital_gains,
        "deductions": _deductions,
    }.get(head)
    if reader:
        reader(doc, title, body)
        return
    # Business and other sources: a list of lines that come to the head's total.
    total = ZERO
    for row in body:
        if row.amount is None or not LINE_COLUMN <= row.right < TOTAL_COLUMN:
            continue
        if not row.label or row.label == "Total":
            doc.check(f"{title.label}, subtotal", row.page, total, row.amount)
            continue
        code = "business_income" if head == "head_business" else "other_income"
        if head == "head_other_sources":
            code = next((c for p, c in _OTHER_SOURCES if p.match(row.label)), code)
        doc.add(code, _clean(row.label), row.amount, row.page)
        total += row.amount
    doc.check(title.label, title.page, total, title.amount)


def _clean(label: str) -> str:
    return re.sub(r"\s*\(as per Annexure\)", "", label).strip()


def _salary(doc: TaxDocument, title: _Row, body: list[_Row]) -> None:
    gross: Decimal | None = None
    less: list[_Row] = []
    named = exempt = ZERO
    taking_exempt = False
    for row in body:
        if row.amount is None:
            taking_exempt = taking_exempt or row.label == "Less:"
            continue
        if taking_exempt and row.label and "u/s 16" not in row.label:
            exempt += row.amount
            continue
        # The exempt lines' own sum ends them.
        taking_exempt = False
        if less or "u/s 16" in row.label:
            # From the standard deduction on, every named line is taken off, whichever column.
            if row.label:
                less.append(row)
        elif row.right < LINE_COLUMN:
            continue
        elif not row.label or row.label == "Gross Salary":
            gross = row.amount
        else:
            named += row.amount
    if gross is None:
        gross = named
    doc.add("salary_gross", "Salary before section 16 deductions", gross, title.page)
    if exempt:
        doc.add("salary_exempt", "Exempt part of the salary", exempt, title.page)
    for row in less:
        doc.add("salary_deduction", row.label.removeprefix("Less: "), row.amount, row.page)
    taken = sum((r.amount for r in less if r.amount is not None), ZERO)
    doc.check(title.label, title.page, gross - taken, title.amount)


def _house_property(doc: TaxDocument, title: _Row, body: list[_Row]) -> None:
    rent = less = ZERO
    for row in body:
        if row.amount is None:
            # `Rent Receivable 480000` is one run of text, with no column of its own.
            continue
        if row.label.startswith("Annual Rental Value"):
            doc.add("rent", "Rent for the year", row.amount, row.page)
            rent += row.amount
        elif re.match(r"^(Deduction|Interest).*u/s 24", row.label) or "24(b)" in row.label:
            doc.add("house_property_deduction", row.label, row.amount, row.page)
            less += row.amount
    doc.check(title.label, title.page, rent - less, title.amount)


def _capital_gains(doc: TaxDocument, title: _Row, body: list[_Row]) -> None:
    long_term = False
    total = ZERO
    for row in body:
        if row.label in ("Short Term Capital Gain", "Long Term Capital Gain"):
            long_term = row.label.startswith("Long")
        lost = re.search(r"Capital Loss Rs\.\s*([\d,]+)", row.label)
        if lost:
            carried = parse_amount(lost[1]) or ZERO
            doc.add("loss_not_set_off", "Loss that can't be set off this year", carried, row.page)
            total += carried
        if row.amount is None or not LINE_COLUMN <= row.right < TOTAL_COLUMN or not row.label:
            continue
        doc.add(_gain_code(row.label, long_term), _clean(row.label), row.amount, row.page)
        total += row.amount
    doc.check(title.label, title.page, total, title.amount)


def _gain_code(label: str, long_term: bool) -> str:
    if label.startswith("Brought Forward"):
        return "loss_brought_forward"
    if "virtual digital" in label:
        return "gain_virtual_assets"
    if "112A" in label:
        return "gain_long_listed"
    if long_term:
        return "gain_long_other"
    return "gain_short_listed" if "(stt)" in label else "gain_short_other"


def _deductions(doc: TaxDocument, title: _Row, body: list[_Row]) -> None:
    section: tuple[str, int] | None = None
    parts = ZERO
    total: _Row | None = None
    for row in body:
        found = re.match(r"^u/s\s*(\d+\s*[A-Z]+(?:\s*\(\w+\))?)", row.label, re.I)
        if found:
            section = (re.sub(r"\s", "", found[1]).upper(), row.page)
        if row.amount is None:
            continue
        if row.right >= TOTAL_COLUMN:
            total = row
        elif row.right >= LINE_COLUMN and section:
            doc.add("deduction", f"Section {section[0]}", row.amount, row.page)
            parts += row.amount
    if total is None:
        doc.check(title.label, title.page, parts, None)
        return
    doc.add("deductions", "Deductions", total.amount, total.page)
    # The new regime lists what was invested and then allows none of it.
    if not total.label.startswith("Allowable Deduction"):
        doc.check("Deductions", total.page, parts, total.amount)


def _tax(doc: TaxDocument, rows: list[_Row]) -> None:
    running = ZERO
    deducted_from = False
    for row in rows:
        if "T.D.S./ T.C.S. From" in row.label:
            deducted_from = True
            continue
        if deducted_from:
            _deducted_from(doc, row)
            continue
        if row.label.startswith("Income Exempt u/s 10") and row.amount is not None:
            doc.add("exempt_income", "Exempt income, section 10", row.amount, row.page)
            continue
        if row.amount is None or not TAX_COLUMN[0] <= row.right < TAX_COLUMN[1]:
            continue
        found = next(((c, s) for p, c, s in _TAX_LINES if p.match(row.label)), None)
        if found:
            code, sign = found
            doc.add(code, row.label, row.amount, row.page)
            running += sign * row.amount
            if code == "cess":
                doc.add("tax_total", "Tax with surcharge and cess", running, row.page)
        elif row.label.startswith("Refundable"):
            doc.check("Refund", row.page, -running, row.amount, Decimal(5))
            doc.add("refund", "Refund", row.amount, row.page)
        elif row.label.startswith("Tax Payable"):
            doc.check("Tax payable", row.page, running, row.amount, Decimal(5))
            doc.add("payable", "Tax payable", row.amount, row.page)
        else:
            if row.label.startswith("Round off"):
                doc.check(row.label, row.page, running, row.amount, Decimal(5))
                running = row.amount
            else:
                doc.check(row.label or "Tax, subtotal", row.page, running, row.amount)
                if row.label and row.label != "Total Tax":
                    doc.check(f"Unknown tax line: {row.label}", row.page, None, row.amount)
    if doc.total("tax_total") is None:
        # No cess is printed when there is no tax to charge it on.
        parts = [doc.total(c) for c in ("tax_on_income", "tax_on_gains", "tax_on_special_income")]
        due = sum((p for p in parts if p is not None), ZERO) - (doc.total("rebate") or ZERO)
        doc.add("tax_total", "Tax with surcharge and cess", due, rows[-1].page if rows else 1)
        doc.check("Tax without cess", 1, due, ZERO)
    if doc.total("refund") is None and doc.total("payable") is None:
        doc.check("Refund or tax payable", 1, running, ZERO)
    named = [doc.total(c) for c in ("tds_salary", "tds_other", "tcs")]
    if any(n is not None for n in named) or doc.total("tax_deducted") is not None:
        doc.check(
            "TDS and TCS",
            rows[-1].page,
            sum((n for n in named if n is not None), ZERO),
            doc.total("tax_deducted"),
        )


def _deducted_from(doc: TaxDocument, row: _Row) -> None:
    """`Interest Charged` and `T.D.S./T.C.S. From` are side by side, as label and amount pairs."""
    label = ""
    for cell in row.line.cells:
        amount = parse_amount(cell.text)
        if amount is None:
            label = cell.text
            continue
        for start, code, name in _DEDUCTED_FROM:
            if label.startswith(start) and doc.total(code) is None:
                doc.add(code, name, amount, row.page)
                break
        label = ""


def _annexures(doc: TaxDocument, rows: list[_Row]) -> None:
    code: str | None = None
    parts: list[tuple[str, Decimal, int]] = []
    statement: str | None = None
    for row in rows:
        text = row.line.text
        # Under section 44ADA the receipts are declared; with books they are only in a summary.
        receipts = re.match(r"^(?:Gross Receipts|A/c :)\s*([\d,]+(?:\.\d+)?)", text)
        if receipts and doc.total("business_receipts") is None:
            received = parse_amount(receipts[1])
            doc.add("business_receipts", "Business receipts", received, row.page)
        if re.match(r"^(Details of|Statement of)", text):
            code = next((c for p, c in _ANNEXURES if p.match(text)), None)
            statement = text if text.startswith("Statement of") else None
            parts = []
            continue
        amounts = [a for a in (parse_amount(c.text) for c in row.line.cells[1:]) if a is not None]
        if code:
            _annexure_row(doc, code, parts, row, amounts)
        elif statement:
            _statement_row(doc, statement, row, amounts)
        if re.match(r"^total\b", text, re.I):
            code = statement = None


def _annexure_row(
    doc: TaxDocument,
    code: str,
    parts: list[tuple[str, Decimal, int]],
    row: _Row,
    amounts: list[Decimal],
) -> None:
    cells = row.line.cells
    if re.match(r"^total\b", row.line.text, re.I) and amounts:
        for name, amount, page in parts:
            doc.add(code, name, amount, page, detail=True, source=name)
        added = sum((a for _, a, _ in parts), ZERO)
        doc.check(f"{code}: list of payers", row.page, added, amounts[-1])
        if amounts[-1] or doc.total(code) is not None:
            doc.check(f"{code}: list and headline", row.page, amounts[-1], doc.total(code))
    elif re.fullmatch(r"\d+", cells[0].text) and amounts and len(cells) > 2:
        parts.append((cells[1].text, amounts[-1], row.page))
    elif parts and not amounts and len(cells) == 1 and len(cells[0].text) > 2:
        name, amount, page = parts[-1]
        parts[-1] = (f"{name} {cells[0].text}", amount, page)


def _statement_row(doc: TaxDocument, statement: str, row: _Row, amounts: list[Decimal]) -> None:
    if not re.match(r"^total\b", row.line.text, re.I) or not amounts:
        return
    if "Brought/Carried" in statement:
        term = "long" if "Long term" in statement else "short"
        doc.add(
            f"loss_carried_{term}",
            f"{term.title()}-term loss carried forward",
            amounts[-1],
            row.page,
        )
    else:
        doc.add("sales", statement.removeprefix("Statement of "), amounts[0], row.page)
