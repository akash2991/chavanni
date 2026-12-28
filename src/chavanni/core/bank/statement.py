"""Read a bank's own statement file: HDFC Bank, SBI, Axis Bank and ICICI Bank, as Excel or text.

Only the bank's own columns are read, found by the bank's header row, so anything a person added
beside or around them is ignored. Every row must prove itself: the balance before it, plus or minus
its amount, is the balance the bank printed. The bank's own totals must agree too. A file that fails
any check is refused with the rows named, never imported in part.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from chavanni.core.bank.grid import FORMULA, Grid
from chavanni.core.ingest.models import IngestionError
from chavanni.core.ledger.models import ZERO

_MAX_PROBLEMS = 10
_PAISA = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class _Layout:
    bank: str
    # What a header cell must say, by field. Compared in lower case without spaces or dots.
    columns: dict[str, tuple[str, ...]]
    date_formats: tuple[str, ...]
    # ICICI carries a long narration over to a row of its own where a page ends.
    narration_wraps: bool = False
    # ICICI doesn't always print one day's transactions in the order it balanced them.
    order_within_day_varies: bool = False


_LAYOUTS = (
    _Layout(
        "HDFC Bank",
        {
            "date": ("date",),
            "narration": ("narration",),
            "reference": ("chq/refno", "chq/refnumber"),
            "value_date": ("valuedt", "valuedate"),
            "debit": ("withdrawalamt", "debitamount"),
            "credit": ("depositamt", "creditamount"),
            "balance": ("closingbalance",),
        },
        ("%d/%m/%y", "%d/%m/%Y"),
    ),
    _Layout(
        "SBI",
        {
            "date": ("date", "txndate"),
            "narration": ("details", "description"),
            "reference": ("refno/chequeno",),
            "debit": ("debit",),
            "credit": ("credit",),
            "balance": ("balance",),
        },
        ("%d/%m/%Y", "%d-%m-%Y", "%d %b %Y"),
    ),
    _Layout(
        "Axis Bank",
        {
            "serial": ("srlno",),
            "date": ("trandate",),
            "reference": ("chqno",),
            "narration": ("particulars",),
            "debit": ("dr",),
            "credit": ("cr",),
            "balance": ("bal",),
            "branch": ("sol",),
        },
        ("%d-%m-%Y", "%d/%m/%Y"),
    ),
    _Layout(
        "ICICI Bank",
        {
            "serial": ("sno",),
            "value_date": ("valuedate",),
            "date": ("transactiondate",),
            "reference": ("chequenumber",),
            "narration": ("transactionremarks",),
            "debit": ("withdrawalamount(inr)",),
            "credit": ("depositamount(inr)",),
            "balance": ("balance(inr)",),
        },
        ("%d/%m/%Y",),
        narration_wraps=True,
        order_within_day_varies=True,
    ),
)

_SUMMARY_LABELS = {
    "openingbalance": "opening", "broughtforward(₹)": "opening", "broughtforward": "opening",
    "debits": "debits", "totaldebits(₹)": "debits", "totaldebits": "debits",
    "credits": "credits", "totalcredits(₹)": "credits", "totalcredits": "credits",
    "closingbal": "closing", "closingbalance(₹)": "closing", "closingbalance": "closing",
    "drcount": "debit_count", "crcount": "credit_count",
}

_DATE = r"(\d{2}[/-]\d{2}[/-]\d{4})"
_PERIOD_RE = re.compile(rf"From\s*:?\s*{_DATE}\s*To\s*:?\s*{_DATE}", re.IGNORECASE)
_ACCOUNT_RE = re.compile(r"Account\s*(?:No\.?|Number)\s*[:-]*\s*(\d{9,18})", re.IGNORECASE)
_HOLDER_RE = re.compile(
    r"^\s*(?:Name\s*:-\s*|(?=(?:MR|MRS|MS|MISS|DR|M/S)\b))(.+)$", re.IGNORECASE
)
# ICICI prints the holder and the number together: "Transactions List - NAME - 000000000000".
_LIST_RE = re.compile(r"^Transactions List\s*-\s*(.+?)\s*-\s*(\d{9,18})\s*$", re.IGNORECASE)
_TITLE_RE = re.compile(r"^(?:MR|MRS|MS|MISS|DR|M/S)\b\.?\s*", re.IGNORECASE)
_MADE_RE = re.compile(
    r"(?:Generated On|Date of Statement)\s*:?\s*(\d{2}-(?:\d{2}|[A-Z]{3})-\d{4})?", re.IGNORECASE
)
_PAN_RE = re.compile(r"\bPAN\s*:-?\s*([A-Z]{5}[0-9]{4}[A-Z])\b")
_NO_REFERENCE_RE = re.compile(r"[0\s-]*")


class BankStatementError(IngestionError):
    """Why a statement was refused. `problems` name rows, never amounts or people."""

    def __init__(self, problems: list[str]) -> None:
        more = len(problems) - _MAX_PROBLEMS
        self.problems = problems[:_MAX_PROBLEMS] + ([f"And {more} more."] if more > 0 else [])
        super().__init__(" ".join(self.problems))


@dataclass(frozen=True, slots=True)
class BankRow:
    # The row's number in the file, for messages.
    line: int
    date: date
    value_date: date | None
    narration: str
    reference: str
    debit: Decimal
    credit: Decimal
    balance: Decimal
    # HDFC undoes a card payment as a negative withdrawal. It is money in here, but the bank's own
    # totals count it with the withdrawals.
    reversal: bool = False

    @property
    def signed(self) -> Decimal:
        return self.credit - self.debit


@dataclass(slots=True)
class BankStatement:
    bank: str
    account_number: str = field(repr=False)
    holder: str
    period_from: date
    # The last day the file can speak for: never later than the day the bank made it.
    period_to: date
    opening: Decimal
    closing: Decimal
    rows: list[BankRow]
    # The bank's own totals, as far as the file prints them.
    summary: dict[str, Decimal]
    ignored_cells: int = 0
    # Only to find the owner; never saved.
    holder_pan: str | None = field(default=None, repr=False)

    @property
    def total_debit(self) -> Decimal:
        return sum((r.debit for r in self.rows), ZERO)

    @property
    def total_credit(self) -> Decimal:
        return sum((r.credit for r in self.rows), ZERO)

    @property
    def is_huf(self) -> bool:
        return bool(re.search(r"\bHUF\b", self.holder))


def _label(cell: str | None) -> str:
    return re.sub(r"[\s.]+", "", cell or "").lower()


def _find_header(grid: Grid) -> tuple[_Layout, int, dict[str, int]] | None:
    for number, cells in enumerate(grid):
        labels = [_label(c) for c in cells]
        for layout in _LAYOUTS:
            found: dict[str, int] = {}
            for name, accepted in layout.columns.items():
                # The first match: a copy of the table pasted to the right never wins.
                column = next((i for i, text in enumerate(labels) if text in accepted), None)
                if column is not None:
                    found[name] = column
            needed = set(layout.columns) - {"branch"}
            columns = [found[n] for n in layout.columns if n in found]
            if needed <= set(found) and columns == sorted(set(columns)):
                return layout, number, found
    return None


def parse_grid(grid: Grid) -> BankStatement:
    header = _find_header(grid)
    if header is None:
        raise BankStatementError(
            [
                "This isn't a statement layout Chavanni knows. It reads the Excel statements that "
                "HDFC Bank, SBI, Axis Bank and ICICI Bank offer for download."
            ]
        )
    layout, header_row, columns = header
    own = set(columns.values())
    ignored = sum(
        1 for cells in grid for i, c in enumerate(cells) if i not in own and c and c.strip()
    )
    # From here on, only the bank's own columns exist.
    table = [
        {name: (cells[i] if i < len(cells) else None) for name, i in columns.items()}
        for cells in grid
    ]
    problems: list[str] = []
    rows, end = _read_rows(layout, table, header_row, problems)
    summary = _read_summary(table, end, problems)
    if problems:
        raise BankStatementError(problems)
    if not rows and "opening" not in summary:
        raise BankStatementError(["This statement has no transactions in it."])

    words = [c.strip() for r in table[:header_row] for c in r.values() if c and c != FORMULA]
    after = [r for r in table[end:]]
    if layout.order_within_day_varies:
        rows = _in_balance_order(rows)
    opening = summary.get("opening", rows[0].balance - rows[0].signed if rows else ZERO)
    _check_balances(rows, opening, problems)
    _check_summary(rows, opening, summary, problems)

    account = next((m[1] for w in words if (m := _ACCOUNT_RE.search(w))), None)
    holder = next((m[1] for w in words if (m := _HOLDER_RE.match(w.split("\n")[0]))), None)
    # ICICI puts each date in a cell of its own, so a whole row is read too.
    lines = [" ".join(c.strip() for c in r.values() if c and c != FORMULA) for r in table[:header_row]]
    period = next((m for w in words + lines if (m := _PERIOD_RE.search(w))), None)
    if both := next((m for w in words if (m := _LIST_RE.match(w))), None):
        holder, account = holder or both[1], account or both[2]
    if account is None:
        problems.append("The account number is missing above the table.")
    if holder is None:
        problems.append("The account holder's name is missing above the table.")
    if period is None:
        problems.append("The statement's dates (from and to) are missing above the table.")
    if problems or account is None or holder is None or period is None:
        raise BankStatementError(problems)

    start, stop = (_any_date(period[i]) for i in (1, 2))
    if start is None or stop is None or stop < start:
        raise BankStatementError(["The statement's dates (from and to) can't be read."])
    made = _made_on(words, after)
    if made is not None:
        stop = min(stop, made)
    # Year-end interest is posted the day after the statement ends, with its last day as value date.
    outside = [
        r.line for r in rows
        if not (start <= r.date <= stop or (r.value_date and start <= r.value_date <= stop))
    ]
    if outside:
        raise BankStatementError(
            [f"Row {n}: its date is outside the statement's own dates." for n in outside]
        )
    return BankStatement(
        bank=layout.bank,
        account_number=account,
        holder=" ".join(_TITLE_RE.sub("", holder.strip()).upper().split()),
        period_from=start,
        period_to=stop,
        opening=opening,
        closing=rows[-1].balance if rows else opening,
        rows=rows,
        summary=summary,
        ignored_cells=ignored,
        holder_pan=next((m[1] for w in words if (m := _PAN_RE.search(w))), None),
    )


def _read_rows(
    layout: _Layout, table: list[dict[str, str | None]], header_row: int, problems: list[str]
) -> tuple[list[BankRow], int]:
    """The transactions, and the index of the first row after them."""
    rows: list[BankRow] = []
    end: int | None = None
    # The parts of the last row's narration, with the space the bank left at a break.
    wrapped: list[str] = []
    header = {name: _label(c) for name, c in table[header_row].items()}
    first_column = next(iter(sorted(layout.columns, key=list(layout.columns).index)))
    for index in range(header_row + 1, len(table)):
        cells = table[index]
        filled = {n: c for n, c in cells.items() if c and c.strip(" *\t\r\n-")}
        if not filled or {n: _label(c) for n, c in cells.items()} == header:
            continue
        line = index + 1
        when = _parse_date(cells.get("date"), layout.date_formats)
        if end is not None:
            if when is not None and filled.keys() & {"debit", "credit"}:
                problems.append(f"Row {line}: a transaction comes after the end of the table.")
            continue
        if when is None and set(filled) == {first_column}:
            end = index  # The bank's closing notes start here.
            continue
        if layout.narration_wraps and rows and set(filled) == {"narration"}:
            wrapped.append(cells.get("narration") or "")
            rows[-1] = replace(rows[-1], narration=_tidy("".join(wrapped)))
            continue
        row = _read_row(layout, cells, line, when, problems)
        wrapped = [cells.get("narration") or ""]
        if row is not None:
            rows.append(row)
    return rows, len(table) if end is None else end


def _read_row(
    layout: _Layout,
    cells: dict[str, str | None],
    line: int,
    when: date | None,
    problems: list[str],
) -> BankRow | None:
    if FORMULA in cells.values():
        problems.append(f"Row {line}: one of the bank's own cells holds a formula.")
        return None
    amounts: dict[str, Decimal] = {}
    for name in ("debit", "credit", "balance"):
        text = cells.get(name)
        amount = _parse_amount(text)
        if amount is None and (name == "balance" or (text and text.strip(" -"))):
            problems.append(f"Row {line}: the {name} can't be read as an amount.")
            return None
        amounts[name] = amount or ZERO
    if when is None:
        problems.append(f"Row {line}: the date can't be read.")
        return None
    debit, credit = amounts["debit"], amounts["credit"]
    reversal = min(debit, credit) < ZERO and max(debit, credit) == ZERO
    if reversal:
        debit, credit = -credit, -debit
    if debit < ZERO or credit < ZERO or (debit > ZERO) == (credit > ZERO):
        problems.append(f"Row {line}: it must have money going out or coming in, and not both.")
        return None
    reference = (cells.get("reference") or "").strip()
    return BankRow(
        line=line,
        date=when,
        value_date=_parse_date(cells.get("value_date"), layout.date_formats),
        narration=_tidy(cells.get("narration") or ""),
        reference="" if _NO_REFERENCE_RE.fullmatch(reference) else reference,
        debit=debit,
        credit=credit,
        balance=amounts["balance"],
        reversal=reversal,
    )


def _tidy(text: str) -> str:
    """SBI breaks long text in the middle of a word with a line break and one space."""
    return " ".join(re.sub(r"\r?\n ", "", text).split())


def _parse_date(text: str | None, formats: tuple[str, ...]) -> date | None:
    for fmt in formats:
        try:
            return datetime.strptime((text or "").strip(), fmt).date()
        except ValueError:
            continue
    return None


def _any_date(text: str) -> date | None:
    return _parse_date(text, ("%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y"))


def _parse_amount(text: str | None) -> Decimal | None:
    """An amount in rupees and paise. "CR" and "DR" after a balance are its sign."""
    match = re.fullmatch(r"(-?[\d,]*\.?\d+)\s*(CR|DR)?", (text or "").strip(), re.IGNORECASE)
    if match is None:
        return None
    try:
        amount = Decimal(match[1].replace(",", ""))
    except InvalidOperation:
        return None
    if amount != amount.quantize(_PAISA):
        return None
    return -amount if (match[2] or "").upper() == "DR" else amount


def _read_summary(
    table: list[dict[str, str | None]], end: int, problems: list[str]
) -> dict[str, Decimal]:
    """The bank's totals: each label has its value in the cell below it."""
    summary: dict[str, Decimal] = {}
    for index in range(end, len(table) - 1):
        for column, cell in table[index].items():
            name = _SUMMARY_LABELS.get(_label(cell))
            if name is None or name in summary:
                continue
            value = _parse_amount(table[index + 1].get(column))
            if value is None:
                problems.append(f"Row {index + 2}: one of the bank's own totals can't be read.")
            else:
                summary[name] = value
    return summary


def _made_on(words: list[str], after: list[dict[str, str | None]]) -> date | None:
    """The day the bank made the file: a statement can't cover the days after it."""
    for word in words:
        if (m := _MADE_RE.search(word)) and m[1]:
            return _any_date(m[1])
    for cells in after:
        values = [c for c in cells.values() if c]
        for label, value in zip(values, values[1:], strict=False):
            if _MADE_RE.match(label.strip()):
                return _any_date(value.strip()[:11])
    return None


def _in_balance_order(rows: list[BankRow]) -> list[BankRow]:
    """Each day's rows in the order the bank balanced them, which its own balances prove.

    A day whose rows fit in no order is left as printed, for the balance check to refuse.
    """
    ordered = rows[:1]
    start = 1
    while start < len(rows):
        end = start + 1
        while end < len(rows) and rows[end].date == rows[start].date:
            end += 1
        left = rows[start:end]
        while left:
            before = ordered[-1].balance
            following = next((r for r in left if before + r.signed == r.balance), None)
            if following is None:
                return ordered + left + rows[end:]
            left.remove(following)
            ordered.append(following)
        start = end
    return ordered


def _check_balances(rows: list[BankRow], opening: Decimal, problems: list[str]) -> None:
    before = opening
    for row in rows:
        if before + row.signed != row.balance:
            problems.append(
                f"Row {row.line} ({row.date:%d %b %Y}): the balance before it and its amount don't "
                "add up to its balance. A row was changed, moved or deleted here."
            )
        before = row.balance
    for earlier, later in zip(rows, rows[1:], strict=False):
        if later.date < earlier.date:
            problems.append(f"Row {later.line}: its date is before the row above it.")


def _check_summary(
    rows: list[BankRow], opening: Decimal, summary: dict[str, Decimal], problems: list[str]
) -> None:
    counts = Counter("debit" if bool(r.debit) != r.reversal else "credit" for r in rows)
    undone = sum((r.debit + r.credit for r in rows if r.reversal), ZERO)
    worked_out = {
        "debits": ("total money out", sum((r.debit for r in rows), ZERO) - undone),
        "credits": ("total money in", sum((r.credit for r in rows), ZERO) - undone),
        "closing": ("closing balance", rows[-1].balance if rows else opening),
        "debit_count": ("number of payments", Decimal(counts["debit"])),
        "credit_count": ("number of receipts", Decimal(counts["credit"])),
    }
    for name, (words, value) in worked_out.items():
        if name in summary and summary[name] != value:
            problems.append(f"The bank's own {words} doesn't match the rows in this file.")
