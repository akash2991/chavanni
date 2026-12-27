"""Bank files as plain rows of text, read inside the limited child process.

A cell is its text, or None when empty. Numbers are written out exactly as Excel shows them, never
as binary floats, and a formula is replaced by `FORMULA`: a bank's own cells never hold one.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal

from chavanni.core.ingest.limited_child import XLSX_REFUSAL, run_limited_job
from chavanni.core.ingest.models import IngestionError

FORMULA = "\x00formula"
MAX_BANK_FILE_BYTES = 20 * 1024 * 1024
MAX_ROWS = 50_000
MAX_COLUMNS = 256
_XLS_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")

Grid = list[list[str | None]]


def read_grid(raw: bytes) -> Grid:
    """Every row of the only sheet (or of the first one) of an .xlsx, .xls, .csv or .txt file."""
    if not raw:
        raise IngestionError("This file is empty.")
    if len(raw) > MAX_BANK_FILE_BYTES:
        raise IngestionError("This file is over 20 MB. Download a shorter period from your bank.")
    if raw.startswith(b"PK\x03\x04") or raw.startswith(_XLS_MAGIC):
        return run_limited_job("bank_grid", raw, refusal_message=XLSX_REFUSAL)
    return _read_text(raw)


def read_workbook_in_child(raw: bytes) -> Grid:
    return _read_xls(raw) if raw.startswith(_XLS_MAGIC) else _read_xlsx(raw)


def _number_text(value: float | int) -> str:
    # repr() gives the shortest text that means the same number: 1234.56, not 1234.5599999999999.
    text = f"{Decimal(repr(value)):f}"
    return text.removesuffix(".0")


def _cell_text(value: object) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (datetime, date)):
        return f"{value:%d/%m/%Y}"
    if isinstance(value, (int, float)):
        return _number_text(value)
    text = str(value)
    return text if text.strip() else None


def _read_xlsx(raw: bytes) -> Grid:
    import openpyxl

    from chavanni.core.ingest.xlsx_workbook import open_xlsx_checked

    # Checks the unpacked size and each sheet's dimensions before any cell is read.
    checked = open_xlsx_checked(raw, all_sheets=True)
    if checked.workbook is not None:
        checked.workbook.close()
    book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=False)
    try:
        rows: Grid = []
        sheet = book.worksheets[0]
        # Some exports declare a size of one cell; the real size was checked above.
        sheet.reset_dimensions()
        for row in sheet.iter_rows():
            rows.append([FORMULA if c.data_type == "f" else _cell_text(c.value) for c in row])
        return rows
    finally:
        book.close()


def _read_xls(raw: bytes) -> Grid:
    import xlrd

    if "_VBA_PROJECT".encode("utf-16-le") in raw:
        raise IngestionError("This Excel file has macros in it, so it was refused.")
    try:
        # xlrd prints its warnings to stdout by default, which is this process's answer.
        book = xlrd.open_workbook(file_contents=raw, logfile=io.StringIO(), on_demand=True)
        sheet = book.sheet_by_index(0)
    except MemoryError:
        raise
    except Exception as exc:  # noqa: BLE001 - damaged workbook gets a plain refusal
        raise IngestionError("Could not read the Excel file: it is damaged or locked.") from exc
    if sheet.nrows > MAX_ROWS or sheet.ncols > MAX_COLUMNS:
        raise IngestionError(XLSX_REFUSAL)
    rows: Grid = []
    for i in range(sheet.nrows):
        cells: list[str | None] = []
        for cell in sheet.row(i):
            if cell.ctype == xlrd.XL_CELL_DATE:
                cells.append(_cell_text(xlrd.xldate_as_datetime(cell.value, book.datemode)))
            elif cell.ctype in (xlrd.XL_CELL_TEXT, xlrd.XL_CELL_NUMBER):
                cells.append(_cell_text(cell.value))
            else:
                cells.append(None)
        rows.append(cells)
    return rows


def _read_text(raw: bytes) -> Grid:
    if b"\x00" in raw[:4096]:
        raise IngestionError("This isn't an Excel or CSV file that Chavanni can read.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionError(
            "This text file isn't UTF-8. Download the statement as Excel instead."
        ) from exc
    lines = text.splitlines()
    delimiter = max(",\t;|", key=lambda d: max((line.count(d) for line in lines), default=0))
    rows: Grid = []
    try:
        for cells in csv.reader(io.StringIO(text), delimiter=delimiter):
            if len(rows) >= MAX_ROWS or len(cells) > MAX_COLUMNS:
                raise IngestionError("This file has too many rows or columns for a bank statement.")
            rows.append([c if c.strip() else None for c in cells])
    except csv.Error as exc:
        raise IngestionError("Could not read this CSV file: a line in it is damaged.") from exc
    return rows
