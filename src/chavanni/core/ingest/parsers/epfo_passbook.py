"""EPFO member passbook PDF: one member ID, one financial year.

The passbook prints a table with employee, employer and pension columns, then the year's totals,
interest and closing balance. Its Hindi is in an old font that reads as other letters, so only the
English is used. The pension (EPS) column is not provident fund money and is left out.

Every figure is checked before anything is returned: the rows must add up to the printed totals, or
the file is refused. When EPFO's own closing balance isn't what its rows add up to, the difference
becomes a row of its own that says so. How rows of several passbooks add up to one balance is in
`core/ledger/epf_passbook.py`.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import NoReturn

from chavanni.core.clock import indian_fy
from chavanni.core.ingest.accounts import account_key
from chavanni.core.ingest.models import (
    ChildBusyError,
    ChildTimeoutError,
    IngestionError,
    ParsedAccount,
    ParsedEvent,
    ParsedInstrument,
    ParsedStatement,
    compute_dedup_key,
)
from chavanni.core.ingest.parsers.interface import Detection, Parser
from chavanni.core.ledger.epf_passbook import (
    CONTRIBUTION,
    INTEREST,
    OPENING,
    PASSBOOK_KEY,
    TRANSFER_IN,
    TRANSFER_OUT,
    UNLISTED,
    UNPRINTED_INTEREST,
    WITHDRAWAL,
    event_type_of,
)
from chavanni.core.number_format import format_inr
from chavanni.core.secrets import mask_pran
from chavanni.core.tax_docs.pdf_text import Line, read_lines

NAME = "epfo_passbook"
PARSER_VERSION = "epfo-passbook-1"
INSTITUTION = "EPFO"
INSTRUMENT_KEY = "EPF:EPFO"
INSTRUMENT_NAME = "Employees' Provident Fund"
ZERO = Decimal(0)

_NUM = r"-?[\d,]+(?:\.\d+)?"
_DAY = r"\d\d[-/]\d\d[-/]\d{4}"
_THREE = rf"({_NUM}) ({_NUM}) ({_NUM})$"
_MEMBER = r"[A-Z]{5}\d{17}"
_MEMBER_RE = re.compile(rf"({_MEMBER})\s*/\s*(.*)")
_EMPLOYER_RE = re.compile(r"\S+\s*/\s*(.*)")
_UAN_RE = re.compile(r"\bUAN\s+(\d{12})\b")
_YEAR_RE = re.compile(r"EPF Passbook \[ Financial Year - (\d{4})-(\d{4}) \]")
_OPENING_RE = re.compile(rf"OB Int\. Updated upto {_DAY} {_THREE}")
_INTEREST_RE = re.compile(rf"^Int\. Updated upto ({_DAY}) {_THREE}")
_CLOSING_RE = re.compile(rf"Closing Balance as on ({_DAY}) {_THREE}")
_TOTAL_RES = {
    CONTRIBUTION: re.compile(rf"Total Contributions for the year \[ \d{{4}} \] {_THREE}"),
    TRANSFER_IN: re.compile(rf"Total Transfer-Ins/VDRs for the year \[ \d{{4}} \] {_THREE}"),
    WITHDRAWAL: re.compile(rf"Total Withdrawals for the year \[ \d{{4}} \] {_THREE}"),
}
_PRINTED_RE = re.compile(r"Printed On : (\d\d-\d\d-\d{4})")
_ROW_RE = re.compile(
    rf"^(?:([A-Z][a-z]{{2}}-\d{{4}}) )?({_DAY}) (CR|DR)(?: (.*?))? ({_NUM}) ({_NUM}) {_THREE}"
)
_ROW_START_RE = re.compile(rf"^(?:[A-Z][a-z]{{2}}-\d{{4}} )?{_DAY} (?:CR|DR)\b")
_OLD_MEMBER_RE = re.compile(rf"Old Member\s*Id-?\s*:?\s*({_MEMBER})", re.I)
_PARA_RE = re.compile(r"PARA\s*(\d+[A-Z]*(?:\s*\([^)]*\))*)", re.I)
# Paragraph 57 of the EPF Scheme 1952 moves a balance to the member's new account. Newer
# passbooks print 43(1)(i) for it: seen on accounts emptied into the same person's next member ID.
_TRANSFER_PARAS = ("57", "43(1)(I)")
# Advances and settlements paid to the member: 68 (advances), 69 and 72 (settlement), 70 (death),
# and 46(3), which newer passbooks print for a part withdrawal.
_WITHDRAWAL_PARAS = ("68", "69", "70", "72", "46(3)")


@dataclass(frozen=True, slots=True)
class _Row:
    wage_month: str
    day: date
    credit: bool
    text: str
    employee: Decimal
    employer: Decimal

    @property
    def amount(self) -> Decimal:
        return self.employee + self.employer


def _money(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _day(text: str) -> date:
    try:
        return datetime.strptime(text.replace("/", "-"), "%d-%m-%Y").date()
    except ValueError:
        _refuse("it has a date that doesn't exist")


def _refuse(why: str) -> NoReturn:
    raise IngestionError(
        f"This EPF passbook wasn't imported: {why}. Download it again from EPFO's passbook site. If "
        "it still doesn't work, report the layout without posting the file."
    )


def _ref(kind: str, number: str) -> str:
    """A stable stand-in for a UAN or member ID, so the number itself isn't saved with each row."""
    return hashlib.sha256(f"epfo:{kind}:{number}".encode()).hexdigest()[:16]


def member_label(member_id: str) -> str:
    return f"{member_id[:5]}…{member_id[-4:]}"


def _find(texts: list[str], pattern: re.Pattern[str], what: str) -> re.Match[str]:
    for text in texts:
        if m := pattern.search(text):
            return m
    _refuse(f"its {what} is missing")


def _header(lines: list[Line], label: str, pattern: re.Pattern[str]) -> re.Match[str]:
    """The value beside a heading. A long name wraps onto lines just above and below it."""
    for line in lines:
        at = next((c for c in line.cells if label in c.text), None)
        if at is None:
            continue
        near = sorted((ln for ln in lines if ln.page == line.page and abs(ln.y - line.y) < 7), key=lambda n: -n.y)
        value = " ".join(c.text for ln in near for c in ln.cells if c.x0 > at.x1)
        if m := pattern.fullmatch(value):
            return m
    _refuse(f"its {label} is missing")


def _two(m: re.Match[str], first: int) -> tuple[Decimal, Decimal]:
    return _money(m[first]), _money(m[first + 1])


def _descriptions(lines: list[Line], left: float, right: float) -> list[list[Line]]:
    """Each row's description, top to bottom. Its lines are 9 points apart, and rows 15."""
    blocks: list[list[Line]] = []
    for line in sorted(lines, key=lambda ln: (ln.page, -ln.y)):
        inside = [c for c in line.cells if c.x0 >= left and c.x1 <= right]
        row = bool(_ROW_RE.match(line.text))
        if not inside or (len(inside) < len(line.cells) and not row):
            continue
        last = blocks[-1][-1] if blocks else None
        if last and last.page == line.page and last.y - line.y < 12:
            blocks[-1].append(line)
        else:
            blocks.append([line])
    return blocks


def _rows(lines: list[Line]) -> list[_Row]:
    """The table's rows. A row's description can wrap onto lines above and below its figures."""
    mains: list[tuple[Line, re.Match[str]]] = []
    for line in lines:
        if m := _ROW_RE.match(line.text):
            mains.append((line, m))
        elif _ROW_START_RE.match(line.text):
            _refuse("one of its rows can't be read")
    if not mains:
        return []
    column = min(c.x1 for line, _ in mains for c in line.cells if c.text in ("CR", "DR"))
    figures = min(line.cells[-5].x0 for line, _ in mains)
    wrapped: dict[int, list[Line]] = defaultdict(list)
    for block in _descriptions(lines, column, figures):
        # A description is centred on its row's figures. Its own first line can be nearer to the
        # row above, so a row inside the whole description wins over the nearest one.
        middle = (block[0].y + block[-1].y) / 2
        near = [
            (not block[-1].y - 1 <= main.y <= block[0].y + 1, abs(main.y - middle), i)
            for i, (main, _) in enumerate(mains) if main.page == block[0].page
        ]
        if near and min(near)[1] < 40:
            i = min(near)[2]
            wrapped[i].extend(line for line in block if line is not mains[i][0])
    out = []
    for i, (main, m) in enumerate(mains):
        parts = [(ln.y, ln.text) for ln in wrapped[i]] + [(main.y, m[4] or "")]
        text = " ".join(t for _, t in sorted(parts, key=lambda p: -p[0]) if t)
        out.append(_Row(m[1] or "", _day(m[2]), m[3] == "CR", text, _money(m[7]), _money(m[8])))
    return out


def _role(row: _Row, warnings: list[str]) -> str:
    if row.credit:
        return TRANSFER_IN if re.search(r"TRANSFER|VDR", row.text, re.I) else CONTRIBUTION
    m = _PARA_RE.search(row.text)
    para = re.sub(r"\s", "", m[1]).upper() if m else ""

    def under(paras: tuple[str, ...]) -> bool:
        return any(re.match(rf"{re.escape(p)}(?!\d)", para) for p in paras)

    if under(_TRANSFER_PARAS):
        return TRANSFER_OUT
    if not under(_WITHDRAWAL_PARAS) and not re.search(r"WITHDRAWAL|ADVANCE|SETTLEMENT", row.text, re.I):
        warnings.append(
            f"{format_inr(row.amount)} left on {row.day:%d %b %Y} under a rule Chavanni doesn't know"
            f"{f' (para {para})' if para else ''}. It is counted as a withdrawal. If it went to "
            "another EPF account of yours, skip this row."
        )
    return WITHDRAWAL


def parse_lines(lines: list[Line]) -> ParsedStatement:
    texts = [line.text for line in lines]
    year = _find(texts, _YEAR_RE, "financial year")
    fy = int(year[1])
    member = _header(lines, "Member ID/Name", _MEMBER_RE)
    member_id, holder = member[1], member[2].strip()
    uan = _find(texts, _UAN_RE, "UAN")[1]
    employer_name = _header(lines, "Establishment ID/Name", _EMPLOYER_RE)[1].strip()
    opening = _two(_find(texts, _OPENING_RE, "opening balance"), 1)
    interest_line = _find(texts, _INTEREST_RE, "interest")
    interest, interest_day = _two(interest_line, 2), _day(interest_line[1])
    closing_line = _find(texts, _CLOSING_RE, "closing balance")
    closing = _two(closing_line, 2)
    printed = _day(_find(texts, _PRINTED_RE, "print date")[1])
    warnings: list[str] = []
    notes: list[str] = []
    label = member_label(member_id)
    title = f"{label}, FY {fy}-{(fy + 1) % 100:02d}"

    rows = _rows(lines)
    roles = [_role(r, warnings) for r in rows]
    for kind, pattern in _TOTAL_RES.items():
        total = _two(_find(texts, pattern, f"total for {kind.replace('_', ' ')}s"), 1)
        kinds = (WITHDRAWAL, TRANSFER_OUT) if kind == WITHDRAWAL else (kind,)
        found = [r for r, role in zip(rows, roles, strict=True) if role in kinds]
        if (sum((r.employee for r in found), ZERO), sum((r.employer for r in found), ZERO)) != total:
            _refuse(f"its rows don't add up to the total it prints for {kind.replace('_', ' ')}s")
    if any(r.employee < 0 or r.employer < 0 for r in rows) or min(interest) < 0:
        _refuse("it takes back an earlier amount, which Chavanni can't read yet")
    fy_label = f"{fy}-{(fy + 1) % 100:02d}"
    if any(indian_fy(r.day) != fy_label for r in rows):
        _refuse("it has a row dated in another financial year")

    base = {"uan": _ref("uan", uan), "member": _ref("member", member_id), "member_label": label,
            "employer": employer_name, "fy": fy}
    account = account_key("fixed_income", INSTITUTION, mask_pran(uan))
    events: list[ParsedEvent] = []

    def add(role: str, day: date, parts: tuple[Decimal, Decimal], text: str, **more: str) -> None:
        amount = parts[0] + parts[1]
        if amount <= ZERO:
            return
        event_type = event_type_of(role)
        detail: dict[str, object] = {
            "description": f"{text} · {employer_name}",
            PASSBOOK_KEY: {**base, "role": role, "employee": str(parts[0]), "employer_part": str(parts[1]), **more},
        }
        if event_type == "CONTRIBUTION":
            detail |= {"employee_amount": str(parts[0]), "employer_amount": str(parts[1])}
        opens = role == OPENING
        quantity = Decimal(1) if opens else ZERO
        events.append(
            ParsedEvent(
                account_key=account, instrument_key=INSTRUMENT_KEY, event_type=event_type,
                trade_date=day, settle_date=None, quantity=quantity,
                price=amount if opens else ZERO, amount=amount, detail=detail,
                description=str(detail["description"]),
                dedup_key=compute_dedup_key(
                    event_type=event_type, instrument_key=INSTRUMENT_KEY, trade_date=day,
                    quantity=quantity, amount=amount,
                    external_ref="|".join(
                        (base["uan"], base["member"], str(fy), role, str(parts[0]), str(parts[1]),
                         more.get("wage_month", ""), more.get("source", ""))
                    ),
                ),
            )
        )

    year_start, year_end = date(fy, 4, 1), min(date(fy + 1, 3, 31), printed)
    add(OPENING, year_start, opening, "Balance brought forward")
    names = {
        CONTRIBUTION: "Contribution", TRANSFER_IN: "Transfer in", TRANSFER_OUT: "Transfer out",
        WITHDRAWAL: "Withdrawal",
    }
    for row, role in zip(rows, roles, strict=True):
        more = {"wage_month": row.wage_month} if row.wage_month else {}
        text = names[role] + (f" for {row.wage_month}" if role == CONTRIBUTION and row.wage_month else "")
        if role == TRANSFER_IN and (old := _OLD_MEMBER_RE.search(row.text)):
            more["source"] = _ref("member", old[1])
            more["source_label"] = member_label(old[1])
            text += f" from {member_label(old[1])}"
        add(role, row.day, (row.employee, row.employer), text, **more)

    # EPFO dates the year's interest 31 March, but pays it with a settlement during the year.
    paid_on = min(interest_day, year_end)
    balance = sum(opening, ZERO)
    for row in sorted(rows, key=lambda r: (r.day, not r.credit)):
        balance += row.amount if row.credit else -row.amount
        if balance < ZERO <= balance + sum(interest, ZERO):
            paid_on = min(paid_on, row.day)
            break
    add(INTEREST, paid_on, interest, f"Interest for FY {fy_label}")

    sums = []
    for i in (0, 1):
        moved = sum(((r.employee, r.employer)[i] * (1 if r.credit else -1) for r in rows), ZERO)
        sums.append(opening[i] + moved + interest[i])
    gap = (closing[0] - sums[0], closing[1] - sums[1])
    if min(gap) >= ZERO and max(gap) > ZERO:
        add(UNLISTED, year_end, gap, "In the closing balance, but not listed", closing=str(sum(closing, ZERO)))
        warnings.append(
            f"{title}: the closing balance is {format_inr(sum(gap, ZERO))} more than the passbook's own rows "
            "add up to, and it doesn't say why. The difference is added as a contribution so that the "
            "balance is the passbook's."
        )
    elif gap != (ZERO, ZERO):
        warnings.append(
            f"{title}: the passbook's rows add up to {format_inr(sum(sums, ZERO))}, but it prints a closing "
            f"balance of {format_inr(sum(closing, ZERO))} and doesn't say why. The rows are counted as printed."
        )

    short = (max(ZERO, -closing[0]), max(ZERO, -closing[1]))
    if sum(short, ZERO) > ZERO:
        debits = [r.day for r in rows if not r.credit]
        if debits:
            add(UNPRINTED_INTEREST, max(debits), short, "Interest paid but not printed")
            warnings.append(
                f"{title}: it closes at {format_inr(sum(closing, ZERO))} because {format_inr(sum(short, ZERO))} "
                "more was paid out than its rows add up to. You don't owe this. Contributions and "
                "transfers are always listed, so it is added as interest EPFO paid but didn't print."
            )
        else:
            notes.append(
                f"{title}: the balance below zero is carried from an earlier year. You don't owe it, and "
                "it isn't counted."
            )
    if not any(interest) and printed <= date(fy + 1, 3, 31):
        notes.append(f"{title}: EPFO hasn't added this year's interest yet.")
    notes.append(
        f"{title}: a passbook of {holder}, UAN ending {uan[-4:]}, printed on {printed:%d %b %Y}. Its "
        "pension (EPS) column isn't provident fund money, so it is left out."
    )
    return ParsedStatement(
        source_kind=NAME,
        parser_version=PARSER_VERSION,
        accounts=[
            ParsedAccount(
                account_key=account, kind="fixed_income", institution=INSTITUTION,
                external_id=mask_pran(uan), detected_pan=None, holder_names=(holder,),
                coverage_start=year_start, coverage_end=year_end,
            )
        ],
        instruments={
            INSTRUMENT_KEY: ParsedInstrument(
                instrument_key=INSTRUMENT_KEY, kind="epf", isin=None, amfi_code=None, ticker=None,
                exchange=None, name=INSTRUMENT_NAME,
            )
        },
        events=_numbered(events),
        snapshots=[],
        warnings=[*warnings, *notes],
        info_notes=notes,
        source_facts={PASSBOOK_KEY: {**base, "closing": str(sum(closing, ZERO))}},
    )


def _numbered(events: list[ParsedEvent]) -> list[ParsedEvent]:
    from chavanni.core.ingest.pipeline.common import number_repeated_rows

    return number_repeated_rows(events, {})


def _is_passbook(lines: list[Line]) -> bool:
    texts = [line.text for line in lines[:40]]
    return any(_YEAR_RE.search(t) for t in texts) and any("Member ID/Name" in t for t in texts)


def detect(data: bytes, filename: str, source_kind: str | None = None) -> Detection | None:
    if source_kind is not None:
        return Detection(NAME, f"source_kind is '{source_kind}'", 1.0) if source_kind == NAME else None
    # EPFO's PDFs have no password and fund and demat statements do, so few others are opened here.
    if data.lstrip()[:5] != b"%PDF-" or b"startxref" not in data or b"/Encrypt" in data:
        return None
    try:
        found = _is_passbook(read_lines(data))
    except (ChildBusyError, ChildTimeoutError):
        raise
    except IngestionError:
        return None
    return Detection(NAME, "PDF headed EPF Passbook", 0.95) if found else None


def parse(
    data: bytes, filename: str | None = None, password: str | None = None, source_kind: str | None = None
) -> ParsedStatement:
    lines = read_lines(data)
    if not _is_passbook(lines):
        raise IngestionError("This PDF isn't an EPFO member passbook.")
    return parse_lines(lines)


PARSER = Parser(NAME, detect, parse)
