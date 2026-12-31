"""Made-up EPFO member passbooks, laid out like the real PDF: same headings, columns and wrapping."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from tests.support.mfcentral_pdf_builder import build_positioned_pdf

UAN = "100000004321"
HOLDER = "ASHA EXAMPLE"
OLD_JOB = "AAAAA00000010000000011"
NEW_JOB = "BBBBB00000020000000022"

Three = tuple[int, int, int]
_SIZE = 7.0
_COLUMNS = (300.0, 356.0, 415.0, 474.0, 535.0)


@dataclass(frozen=True)
class Entry:
    """A row: wage month, date, CR or DR, wrapped description, then employee, employer, pension."""

    wage_month: str
    day: str
    kind: str
    text: Sequence[str]
    employee: int
    employer: int
    pension: int = 0
    wages: int = 0


def contribution(wage_month: str, day: str, employee: int, employer: int, pension: int = 1250) -> Entry:
    text = ("Cont. for the Due-Month", day[6:] + day[3:5])
    return Entry(wage_month, day, "CR", text, employee, employer, pension, 15000)


def transfer_in(wage_month: str, day: str, employee: int, employer: int, old_member: str = OLD_JOB) -> Entry:
    text = ("TRANSFER IN - SAME OFFICE", "(Old Member Id-", f":{old_member}", ")")
    return Entry(wage_month, day, "CR", text, employee, employer)


def transferred_interest(wage_month: str, day: str, employee: int, employer: int, old_member: str = OLD_JOB) -> Entry:
    text = ("TRANSFER IN - INTEREST", "AMOUNT ONLY (Old Member", "Id-", f":{old_member}", ")")
    return Entry(wage_month, day, "CR", text, employee, employer)


def debit(wage_month: str, day: str, employee: int, employer: int, text: str) -> Entry:
    return Entry(wage_month, day, "DR", (text,), employee, employer)


def inr(value: int) -> str:
    digits, sign = str(abs(value)), "-" if value < 0 else ""
    head, tail = digits[:-3], digits[-3:]
    while head:
        tail, head = f"{head[-2:]},{tail}", head[:-2]
    return sign + tail


def build_passbook(
    year: int,
    entries: Sequence[Entry] = (),
    *,
    member: str = OLD_JOB,
    opening: Three = (0, 0, 0),
    interest: Three = (0, 0, 0),
    closing: Three | None = None,
    contributions: Three | None = None,
    employer: Sequence[str] = ("MADE UP SOFTWARE PRIVATE LIMITED",),
    printed: str = "05-06-2026",
    uan: str = UAN,
    rows_on_first_page: int = 12,
) -> bytes:
    """One passbook. Totals and the closing balance are worked out unless given."""
    def total(want: str) -> Three:
        found = [
            e for e in entries
            if {"in": e.text[0].startswith("TRANSFER"), "out": e.kind == "DR"}.get(
                want, e.kind == "CR" and not e.text[0].startswith("TRANSFER")
            )
        ]
        return (sum(e.employee for e in found), sum(e.employer for e in found), sum(e.pension for e in found))

    paid_in = total("contributions")
    came, left = total("in"), total("out")
    if closing is None:
        closing = tuple(  # type: ignore[assignment]
            opening[i] + paid_in[i] + came[i] - left[i] + interest[i] for i in range(3)
        )
    assert closing is not None
    page: list[tuple[float, float, str, float]] = []
    pages = [page]

    def figures(y: float, values: Sequence[int]) -> None:
        for x, value in zip(_COLUMNS[-len(values):], values, strict=True):
            page.append((x, y, inr(value), _SIZE))

    def heading(y: float, label: str, value: Sequence[str]) -> None:
        page.append((113, y, f"| {label}", _SIZE))
        top = y + 4.5 * (len(value) - 1)
        page.extend((256, top - 9 * i, line, _SIZE) for i, line in enumerate(value))

    page.append((226, 735, "lnL; iklcqd / Member Passbook", _SIZE))
    heading(709, "Establishment ID/Name", (f"{member[:12]}000 / {employer[0]}", *employer[1:]))
    heading(690, "Member ID/Name", (f"{member} / {HOLDER}",))
    heading(676, "Date of Birth", ("01-01-1990",))
    heading(662, "UAN", (uan,))
    page.append((122, 634, f"iklcqd / EPF Passbook [ Financial Year - {year}-{year + 1} ]", _SIZE))
    page.append((27, 587, f"OB Int. Updated upto 31/03/{year}", _SIZE))
    figures(587, opening)
    y = 560.0
    if not entries:
        page.append((200, y, "---No Transactions available for the this year.---", _SIZE))
        y -= 15
    for n, entry in enumerate(entries):
        if n == rows_on_first_page:
            page.append((27, 10, member, _SIZE))
            page = []
            pages.append(page)
            page.append((226, 735, "lnL; iklcqd / Member Passbook", _SIZE))
            y = 710.0
        half = 4.5 * (len(entry.text) - 1)
        y -= half
        page.append((46, y, f"{entry.wage_month} {entry.day}", _SIZE))
        page.append((141, y, entry.kind, _SIZE))
        page.extend((170, y + half - 9 * i, line, _SIZE) for i, line in enumerate(entry.text))
        figures(y, (entry.wages, entry.wages, entry.employee, entry.employer, entry.pension))
        y -= half + 15
    for label, values in (
        ("Contributions", contributions or paid_in), ("Transfer-Ins/VDRs", came), ("Withdrawals", left)
    ):
        page.append((230, y, f"Total {label} for the year [ {year} ]", _SIZE))
        figures(y, values)
        y -= 15
    page.append((27, y, f"Int. Updated upto 31/03/{year + 1}", _SIZE))
    figures(y, interest)
    page.append((27, y - 15, f"Closing Balance as on 31/03/{year + 1}", _SIZE))
    figures(y - 15, closing)
    page.append((400, y - 45, f"Printed On : {printed} 10:00:00", _SIZE))
    page.append((27, 10, member, _SIZE))
    return build_positioned_pdf(pages)
