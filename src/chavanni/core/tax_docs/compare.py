"""One year side by side: the department's figures, the return's, and Chavanni's own.

Differences are shown as they are. A reason is given only when another figure held here explains
the amount; otherwise the difference is left as a question for the person or their CA.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.income import compute_income
from chavanni.core.bank.book import counted
from chavanni.core.bank.categories import FAMILY
from chavanni.core.bank.family_rent import rent_received
from chavanni.core.bank.summary import BankSnapshot
from chavanni.core.ledger.engine import fy_bounds
from chavanni.core.ledger.models import Ledger, ReplayResult
from chavanni.core.tax.gains import realized_gains
from chavanni.core.tax_docs.model import AIS, FORM_26AS, TIS, ZERO, TaxDocument, financial_year
from chavanni.core.tax_docs.returns import TaxYear
from chavanni.core.tax_docs.store import SavedDocument

# Each source rounds to a rupee, some for every payment, so this much is no difference.
SAME = Decimal(10)

LISTED = "listed"
NOT_LISTED = "not_listed"  # The paper is held and has no such line.
NO_PAPER = "no_paper"
NOT_REPORTED = "not_reported"  # The department never gives this figure.


@dataclass(frozen=True, slots=True)
class Value:
    state: str
    amount: Decimal | None = None


@dataclass(slots=True)
class ComparisonLine:
    code: str
    label: str
    official: Value
    filed: Value
    # None when Chavanni has no record of this kind for the year.
    ledger: Decimal | None = None
    bank: Decimal | None = None
    # Filed less official, when both are known and differ.
    difference: Decimal | None = None
    # Income the department lists that the return has less of, or doesn't have.
    filed_lower: bool = False
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class OwnFigures:
    """What Chavanni's investments and the bank statements give for a person and year."""

    ledger: dict[str, Decimal] = field(default_factory=dict)
    bank: dict[str, Decimal] = field(default_factory=dict)
    foreign_dividend: Decimal | None = None
    foreign_sales: Decimal | None = None
    # Money from the family into this person's accounts, a family transfer in Bank. The part that is
    # rent for tax is in `bank` too.
    from_family: Decimal = ZERO
    family_rent: Decimal = ZERO
    notes: list[str] = field(default_factory=list)


_GAIN_CODES = {
    "111A": "gain_short_listed",
    "SLAB": "gain_short_other",
    "50AA": "gain_short_other",
    "112A": "gain_long_listed",
    "112": "gain_long_other",
}
_BANK_CODES = {"interest": "interest_total", "dividend": "dividend", "rent_received": "rent"}


def own_figures(
    ledger: Ledger,
    replay: ReplayResult | None,
    bank: BankSnapshot | None,
    *,
    owner_id: str,
    pan: str | None,
    assessment_year: str,
) -> OwnFigures:
    fy = financial_year(assessment_year)
    own = OwnFigures()
    if pan:
        _from_ledger(own, ledger, replay, fy, pan)
    if bank:
        _from_bank(own, bank, fy, owner_id)
    return own


def _from_ledger(
    own: OwnFigures, ledger: Ledger, replay: ReplayResult | None, fy: str, pan: str
) -> None:
    income = compute_income(ledger, fy, pan=pan, replay=replay)
    dividends = [e for e in income.events if "dividend" in e.event_type.lower()]
    if dividends and income.total_dividend is not None:
        own.ledger["dividend"] = income.total_dividend
    foreign = [e for e in dividends if e.foreign is not None]
    if foreign and all(e.amount is not None for e in foreign):
        own.foreign_dividend = sum((e.amount for e in foreign if e.amount is not None), ZERO)
    if any(e.amount is None for e in income.events):
        own.notes.append("Some income in Chavanni has no amount yet, so its totals are left out.")
    if len(income.events) > len(dividends) and income.taxable_interest is not None:
        own.ledger["interest_total"] = income.taxable_interest

    gains = realized_gains(ledger, fy, pan, replay=replay)
    if gains.rows:
        own.ledger["sales"] = sum((r.sale_consideration for r in gains.rows), ZERO)
    for row in gains.rows:
        code = _GAIN_CODES.get(row.section)
        if code:
            own.ledger[code] = own.ledger.get(code, ZERO) + row.gain
    abroad = [r for r in gains.rows if r.foreign is not None]
    if abroad:
        own.foreign_sales = sum((r.sale_consideration for r in abroad), ZERO)
    if gains.excluded_sales_count:
        # A total without some of its sales would look like a real difference.
        for code in ("sales", *_GAIN_CODES.values()):
            own.ledger.pop(code, None)
        own.foreign_sales = None
        own.notes.append(
            "Some sales in Chavanni have no known cost or purchase date, so its sales and gains "
            "are left out here."
        )
    if gains.speculative_rows_count:
        own.notes.append("Chavanni also has same-day trades, which aren't in its gains here.")


def _from_bank(own: OwnFigures, bank: BankSnapshot, fy: str, owner_id: str) -> None:
    # The payer's statement shows it too, so this needs none of the receiver's.
    if rent := rent_received(bank.book, owner_id, fy):
        own.family_rent = own.bank["rent"] = rent
    accounts = {a.id for a in bank.book.accounts if a.owner_id == owner_id}
    start, end = fy_bounds(fy)
    covered = [
        c
        for c in bank.book.coverage
        if c.account_id in accounts and c.start <= end and c.end >= start
    ]
    if not covered:
        if rent:
            own.notes.append(
                "No bank statement of this person covers this year, so the only rent here is what the "
                "family paid."
            )
        return
    for txn in counted(bank.book.txns):
        if txn.account.id not in accounts or txn.fy != fy:
            continue
        code = _BANK_CODES.get(txn.category)
        if code:
            own.bank[code] = own.bank.get(code, ZERO) + txn.credit
        elif txn.category == FAMILY:
            own.from_family += txn.credit
    if own.bank and not all(
        _covers([(c.start, c.end) for c in covered if c.account_id == a], start, end)
        for a in {c.account_id for c in covered}
    ):
        own.notes.append("The bank statements cover only a part of this year.")


def _covers(periods: list[tuple[date, date]], start: date, end: date) -> bool:
    reached = start.toordinal()
    for first, last in sorted(periods):
        if first.toordinal() > reached:
            return False
        reached = max(reached, last.toordinal() + 1)
    return reached > end.toordinal()


def compare_year(
    year: TaxYear, all_documents: list[SavedDocument], own: OwnFigures
) -> list[ComparisonLine]:
    """Every line at least one side has a figure for."""
    tis = _doc(year.latest(TIS))
    form = _doc(year.latest(FORM_26AS))
    paper = _doc(year.computation)
    lines = [
        _income(year, "salary", "Salary, before exemptions", tis, ("salary_gross",), _salary),
        _income(year, "interest_savings", "Savings account interest", tis),
        _income(
            year,
            "interest_rest",
            "Deposit and other interest",
            tis,
            ("interest_deposits", "interest_other"),
        ),
        _income(
            year,
            "interest_total",
            "All interest",
            tis,
            ("interest_savings", "interest_deposits", "interest_other"),
        ),
        _income(year, "dividend", "Dividends", tis),
        _income(year, "rent", "Rent received", tis),
        _income(year, "business_receipts", "Business or professional receipts", tis),
        _income(year, "sales", "Shares and funds sold, sale value", tis),
        _income(year, "virtual_asset_receipts", "Virtual assets sold, sale value", tis),
    ]
    for code, label in (
        ("gain_short_listed", "Short-term gain, listed (STT paid)"),
        ("gain_short_other", "Short-term gain, other"),
        ("gain_long_listed", "Long-term gain, listed (section 112A)"),
        ("gain_long_other", "Long-term gain, other"),
        ("gain_virtual_assets", "Gain on virtual assets"),
        ("other_income", "Other income"),
    ):
        lines.append(ComparisonLine(code, label, Value(NOT_REPORTED), _total(paper, (code,))))
    lines += [
        ComparisonLine(
            "tds",
            "Tax deducted (TDS)",
            _total(form, ("tax_deducted",)),
            _total(paper, ("tds_salary", "tds_other")),
        ),
        ComparisonLine(
            "tcs", "Tax collected (TCS)", _total(form, ("tax_collected",)), _total(paper, ("tcs",))
        ),
        ComparisonLine("refund", "Refund", _refund_paid(year, all_documents), _filed_refund(year)),
    ]
    for line in lines:
        line.ledger = own.ledger.get(line.code)
        line.bank = own.bank.get(line.code)
        official, filed = line.official.amount, line.filed.amount
        if official is not None and filed is not None and abs(filed - official) > SAME:
            line.difference = filed - official
    _explain({line.code: line for line in lines}, year, own)
    return [line for line in lines if _has_figure(line)]


def _has_figure(line: ComparisonLine) -> bool:
    return any(
        value not in (None, ZERO)
        for value in (line.official.amount, line.filed.amount, line.ledger, line.bank)
    )


def _doc(saved: SavedDocument | None) -> TaxDocument | None:
    return saved.doc if saved else None


def _total(doc: TaxDocument | None, codes: tuple[str, ...]) -> Value:
    if doc is None:
        return Value(NO_PAPER)
    found = [f for f in doc.figures if f.code in codes and not f.detail]
    if not found:
        return Value(NOT_LISTED)
    if any(f.amount is None for f in found):
        return Value(LISTED)
    return Value(LISTED, sum((f.amount for f in found if f.amount is not None), ZERO))


def _income(
    year: TaxYear,
    code: str,
    label: str,
    tis: TaxDocument | None,
    codes: tuple[str, ...] = (),
    filed_from: Callable[[TaxDocument | None], Value] | None = None,
) -> ComparisonLine:
    """An income line. Less in the return than the department has is marked, however small a line."""
    paper = _doc(year.computation)
    official = _total(tis, codes or (code,))
    filed = filed_from(paper) if filed_from else _total(paper, codes or (code,))
    line = ComparisonLine(code, label, official, filed)
    if official.amount is not None and filed.state != NO_PAPER:
        line.filed_lower = official.amount - (filed.amount or ZERO) > SAME
    return line


def _salary(paper: TaxDocument | None) -> Value:
    """Salary as the employer reports it: the head's total with everything taken off added back."""
    head = _total(paper, ("head_salary",))
    if paper is None or head.amount is None:
        return head
    taken_off = sum(
        (paper.total(code) or ZERO for code in ("salary_deduction", "salary_exempt")), ZERO
    )
    return Value(LISTED, head.amount + taken_off)


def _filed_refund(year: TaxYear) -> Value:
    if year.acknowledgment is None and year.computation is None:
        return Value(NO_PAPER)
    amount = year.filed("refund")
    return Value(NOT_LISTED) if amount is None else Value(LISTED, amount)


def _refund_paid(year: TaxYear, all_documents: list[SavedDocument]) -> Value:
    """A refund is in the AIS of the year it was paid in, under the assessment year it was for."""
    papers = [d for d in all_documents if d.owner.id == year.owner.id and d.doc.kind == AIS]
    if not papers:
        return Value(NO_PAPER)
    # The same payment is in every AIS downloaded since, so take one of each.
    paid = {
        (f.source, f.amount)
        for d in papers
        for f in d.doc.figures
        if f.code == "refund_paid" and f.label == year.assessment_year and f.amount is not None
    }
    if not paid:
        return Value(NOT_LISTED)
    return Value(LISTED, sum((amount for _, amount in paid if amount is not None), ZERO))


def _explain(lines: dict[str, ComparisonLine], year: TaxYear, own: OwnFigures) -> None:
    _explain_foreign(lines["dividend"], own.foreign_dividend, "foreign dividends")
    _explain_foreign(lines["sales"], own.foreign_sales, "sales of foreign shares")
    receipts = lines["virtual_asset_receipts"]
    if receipts.filed_lower and lines["gain_virtual_assets"].filed.amount is not None:
        receipts.filed_lower = False
        receipts.notes.append("The return has the gain, not what was received.")
    _explain_gains(lines)
    rent = lines["rent"]
    if own.family_rent:
        rent.notes.append(
            "The bank figure includes rent from family, which Bank shows as a family transfer."
        )
    if (
        own.from_family > own.family_rent
        and (rent.filed.amount or ZERO) - (rent.bank or ZERO) > SAME
    ):
        rent.notes.append("Money from family counts as rent only when the payment says rent, or you marked it in Bank.")
    business = lines["business_receipts"]
    if business.filed.state == NOT_LISTED and year.computation:
        if year.computation.doc.total("head_business") is not None:
            business.filed_lower = False
            business.notes.append("The computation gives the profit, not what was received.")
    refund = lines["refund"]
    if refund.difference is not None and refund.difference < 0:
        refund.notes.append("A refund can include interest from the department.")
    ais, form = year.latest(AIS), year.latest(FORM_26AS)
    tcs = lines["tcs"]
    if tcs.difference is not None and ais and form:
        collected = [
            f.tds for f in ais.doc.figures if f.label.startswith("TCS-") and f.tds is not None
        ]
        newer = (ais.doc.printed_on or date.min) > (form.doc.printed_on or date.min)
        if newer and collected and abs(sum(collected, ZERO) - (tcs.filed.amount or ZERO)) <= SAME:
            tcs.notes.append(
                "The AIS is newer than the Form 26AS here, and its tax collected equals the return's."
            )


def _explain_foreign(line: ComparisonLine, foreign: Decimal | None, what: str) -> None:
    if not foreign or line.filed.state == NO_PAPER or line.official.state == NO_PAPER:
        return
    extra = (line.filed.amount or ZERO) - (line.official.amount or ZERO)
    room = max(SAME, abs(foreign) * Decimal("0.02"))
    if abs(extra - foreign) <= room:
        line.notes.append(
            f"The difference is about what Chavanni has as {what}, which the TIS doesn't list."
        )
    elif abs(extra) <= SAME:
        line.notes.append(
            f"Chavanni has {what} for this year, but the return has only what the TIS lists."
        )
    elif extra < foreign:
        line.notes.append(f"Chavanni has more in {what} than the return adds to the TIS figure.")


def _explain_gains(lines: dict[str, ComparisonLine]) -> None:
    """The same gains under another heading are a question of the tax rate, not of the amount."""
    gains = [lines[code] for code in dict.fromkeys(_GAIN_CODES.values())]
    if not any(line.ledger is not None for line in gains):
        return
    filed = [line.filed.amount or ZERO for line in gains]
    own = [line.ledger or ZERO for line in gains]
    if abs(sum(filed, ZERO) - sum(own, ZERO)) > SAME:
        return
    for line, a, b in zip(gains, filed, own, strict=True):
        if abs(a - b) > SAME:
            line.notes.append(
                "All gains together are the same, but Chavanni puts some under another kind, which "
                "can have another tax rate."
            )
