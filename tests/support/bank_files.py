"""Made-up bank statements in each bank's layout. Nobody's real data."""

from __future__ import annotations

import io
import struct
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

import openpyxl

# (date, narration, reference, money out, money in)
Row = tuple[str, str, str, str, str]
Cells = list[list[object]]


def with_balances(opening: str, rows: Sequence[Row]) -> list[tuple[Row, Decimal]]:
    balance = Decimal(opening)
    out = []
    for row in rows:
        balance += Decimal(row[4] or "0") - Decimal(row[3] or "0")
        out.append((row, balance))
    return out


def _day(iso: str, style: str) -> str:
    return date.fromisoformat(iso).strftime(style)


def hdfc_cells(
    rows: Sequence[Row], *, opening: str = "10000", start: str = "2025-04-01",
    end: str = "2026-03-31", number: str = "50100000001111", holder: str = "MR ASHA SHARMA",
) -> Cells:
    lines = with_balances(opening, rows)
    out = sum((Decimal(r[3] or "0") for r in rows), Decimal(0))
    into = sum((Decimal(r[4] or "0") for r in rows), Decimal(0))
    closing = lines[-1][1] if lines else Decimal(opening)
    return [
        ["HDFC BANK Ltd.", None, None, None, "Statement of accounts"],
        [holder, None, None, None, f"Account No :{number}"],
        [f"Statement From : {_day(start, '%d/%m/%Y')} To : {_day(end, '%d/%m/%Y')}"],
        ["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.",
         "Closing Balance"],
        ["********"] * 7,
        *(
            [
                _day(r[0], "%d/%m/%y"), r[1], r[2], _day(r[0], "%d/%m/%y"),
                float(r[3]) if r[3] else None, float(r[4]) if r[4] else None, float(balance),
            ]
            for r, balance in lines
        ),
        ["********"],
        ["STATEMENT SUMMARY  :-"],
        ["Opening Balance", None, None, None, "Debits", "Credits", "Closing Bal"],
        [float(opening), None, None, None, float(out), float(into), float(closing)],
        ["Dr Count", "Cr Count"],
        [sum(1 for r in rows if r[3]), sum(1 for r in rows if r[4])],
    ]


def sbi_cells(
    rows: Sequence[Row], *, opening: str = "10000", start: str = "2025-04-01",
    end: str = "2026-03-31", number: str = "20000000002222", holder: str = "Mr. RAVI SHARMA",
) -> Cells:
    return [
        [f"Account Number : {number}"],
        [holder],
        [f"Statement From : {_day(start, '%d-%m-%Y')} to {_day(end, '%d-%m-%Y')}"],
        ["Date", "Details", "Ref No/Cheque No", "Debit", "Credit", "Balance"],
        *(
            [_day(r[0], "%d/%m/%Y"), r[1], r[2], r[3] or None, r[4] or None, f"{balance:,.2f}"]
            for r, balance in with_balances(opening, rows)
        ),
    ]


def axis_cells(
    rows: Sequence[Row], *, opening: str = "10000", start: str = "2025-04-01",
    end: str = "2026-03-31", number: str = "920000000003333", holder: str = "RAVI SHARMA HUF",
) -> Cells:
    return [
        [f"Name :- {holder}"],
        [
            f"Statement of Account No - {number} for the period (From : {_day(start, '%d-%m-%Y')} "
            f"To : {_day(end, '%d-%m-%Y')})"
        ],
        ["SRL NO", "Tran Date", "CHQNO", "PARTICULARS", "DR", "CR", "BAL", "SOL"],
        *(
            [
                str(i), _day(r[0], "%d-%m-%Y"), r[2] or "-", r[1], r[3] or " ", r[4] or " ",
                f"{balance:.2f}", "1234",
            ]
            for i, (r, balance) in enumerate(with_balances(opening, rows), 1)
        ),
    ]


def icici_cells(
    rows: Sequence[Row], *, opening: str = "10000", start: str = "2025-04-01",
    end: str = "2026-03-31", number: str = "300000004444", holder: str = "RAVI SHARMA",
) -> Cells:
    """A narration with a line break in it goes on in a row of its own, as at the end of a page."""
    lines: Cells = [
        [None, "DETAILED STATEMENT"],
        [None, "Account Number", None, f"{number} ( INR )  - {holder}"],
        [None, "Transaction Date from", None, _day(start, "%d/%m/%Y"), "to", _day(end, "%d/%m/%Y")],
        [None, "Transaction Period", None, "NA"],
        [None, f"Transactions List - {holder} - {number}"],
        [None, "S No.", "Value Date", "Transaction Date", "Cheque Number", "Transaction Remarks",
         "Withdrawal Amount(INR)", "Deposit Amount(INR)", "Balance(INR)"],
    ]
    for i, (r, balance) in enumerate(with_balances(opening, rows), 1):
        text, *more = r[1].split("\n")
        day = _day(r[0], "%d/%m/%Y")
        lines.append(
            [None, str(i), day, day, r[2] or None, text, f"{Decimal(r[3] or 0):.2f}",
             f"{Decimal(r[4] or 0):.2f}", f"{balance:.2f}"]
        )
        lines += [[None, None, None, None, None, rest] for rest in more]
    return [*lines, [None, "Legends Used in Account Statement"], [None, "1. INFT - Internal Fund Transfer"]]


def funds_cells(
    entries: Sequence[tuple[str, str, str, str, str]], *, start: str = "2025-04-01",
    end: str = "2026-03-31", rounding: str = "0",
) -> Cells:
    """Zerodha's funds ledger: (text, date, voucher type, debit, credit)."""
    balance = Decimal(0)
    lines: Cells = [
        [None, "Client ID", "AB1234"],
        [None, f"Ledger for Equity from {start} to {end}"],
        [None, "Particulars", "Posting Date", "Cost Center", "Voucher Type", "Debit", "Credit",
         "Net Balance"],
        [None, "Opening Balance", None, None, None, "0", "0", "0"],
    ]
    for text, day, voucher, debit, credit in entries:
        balance += Decimal(credit) - Decimal(debit) + Decimal(rounding)
        lines.append([None, text, day, "NSE-EQ - Z", voucher, debit, credit, str(balance)])
    return [*lines, [None, "Closing Balance", None, None, None, "0", "0", str(balance)]]


def xlsx(cells: Cells) -> bytes:
    book = openpyxl.Workbook()
    for row in cells:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _record(kind: int, body: bytes) -> bytes:
    return struct.pack("<HH", kind, len(body)) + body


def xls(cells: Cells) -> bytes:
    """A small Excel 97 file: one sheet of text and numbers in an OLE container."""
    sheet = _record(0x0809, struct.pack("<HHHHII", 0x0600, 0x0010, 0, 0, 0, 0x0600))
    for r, row in enumerate(cells):
        for c, value in enumerate(row):
            if isinstance(value, (int, float)):
                sheet += _record(0x0203, struct.pack("<HHHd", r, c, 0, float(value)))
            elif value is not None:
                text = str(value).encode("utf-16-le")
                sheet += _record(
                    0x0204, struct.pack("<HHHHB", r, c, 0, len(str(value)), 1) + text
                )
    sheet += _record(0x000A, b"")
    head = _record(0x0809, struct.pack("<HHHHII", 0x0600, 0x0005, 0, 0, 0, 0x0600))
    # The position of the sheet: after the head, this 16-byte record and the end mark.
    name = b"Sheet1"
    bound = 4 + 8 + len(name)
    head += _record(
        0x0085, struct.pack("<IBBBB", len(head) + bound + 4, 0, 0, len(name), 0) + name
    )
    stream = head + _record(0x000A, b"") + sheet
    return _ole(stream.ljust(4096, b"\0"))


def _ole(stream: bytes) -> bytes:
    size = 512
    stream = stream.ljust(-(-len(stream) // size) * size, b"\0")
    count = len(stream) // size
    # Sector 0 is the table, sector 1 the directory, and the stream follows.
    table = [0xFFFFFFFD, 0xFFFFFFFE, *(i + 3 for i in range(count - 1)), 0xFFFFFFFE]
    assert len(table) <= size // 4, "the made-up file is too big for one table sector"
    fat = b"".join(struct.pack("<I", n) for n in table).ljust(size, b"\xff")

    def entry(name: str, kind: int, child: int, first: int, length: int) -> bytes:
        raw = name.encode("utf-16-le") + b"\0\0"
        return (
            raw.ljust(64, b"\0") + struct.pack("<HBB", len(raw), kind, 1)
            + struct.pack("<III", 0xFFFFFFFF, 0xFFFFFFFF, child) + b"\0" * 36
            + struct.pack("<III", first, length, 0)
        )

    directory = (
        entry("Root Entry", 5, 1, 0xFFFFFFFE, 0) + entry("Workbook", 2, 0xFFFFFFFF, 2, len(stream))
    ).ljust(size, b"\0")
    header = (
        bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 16
        + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 6
        + struct.pack("<IIIIIIIII", 0, 1, 1, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0)
        + struct.pack("<I", 0) + b"\xff" * (108 * 4)
    )
    return header + fat + directory + stream
