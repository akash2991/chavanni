"""Every sheet of an Excel or CSV original as rows of text, only to be looked at.

It uses the bank reader's limits and number texts, but keeps everything: all sheets, TRUE and
FALSE, times and formulas. A formula is shown as its text with the result Excel saved, and is never
worked out. Macros are never read.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, time
from typing import Any

from chavanni.core.bank.grid import MAX_COLUMNS, Grid, cell_text
from chavanni.core.ingest.file_guidance import (
    XLSX_MAX_ROWS,
    decode_csv_text,
    detect_csv_delimiter,
)
from chavanni.core.ingest.limited_child import run_limited_job
from chavanni.core.ingest.models import IngestionError

XLS_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")
_ZIP_MAGIC = b"PK\x03\x04"
_FORMULA_RE = re.compile(rb"<(?:\w+:)?f[ >/]")
TOO_BIG = "This file is too large to show here. Download the original to open it."


@dataclass(frozen=True, slots=True)
class Sheet:
    name: str
    rows: Grid


@dataclass(frozen=True, slots=True)
class Sheets:
    sheets: list[Sheet]
    has_macros: bool = False


def read_sheets(raw: bytes) -> Sheets:
    if raw.startswith((_ZIP_MAGIC, XLS_MAGIC)):
        found = run_limited_job("view_sheets", raw, refusal_message=TOO_BIG)
        return Sheets([Sheet(s["name"], s["rows"]) for s in found["sheets"]], found["has_macros"])
    return Sheets([Sheet("", _read_text(raw))])


def sheets_in_child(raw: bytes) -> dict[str, Any]:
    read = _read_xls if raw.startswith(XLS_MAGIC) else _read_xlsx
    sheets, has_macros = read(raw)
    return {"sheets": [{"name": n, "rows": _trimmed(r)} for n, r in sheets], "has_macros": has_macros}


def _trimmed(rows: Iterable[list[str | None]]) -> Grid:
    """Without the empty cells and rows at the end, which a sheet may have thousands of."""
    out: Grid = []
    for row in rows:
        while row and row[-1] is None:
            row.pop()
        out.append(row)
    while out and not out[-1]:
        out.pop()
    return out


def _shown(value: object) -> str | None:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime) and value.time() != time():
        return f"{value:%d/%m/%Y %H:%M:%S}"
    return cell_text(value)


def _read_xlsx(raw: bytes) -> tuple[list[tuple[str, Grid]], bool]:
    import openpyxl

    from chavanni.core.ingest.xlsx_workbook import open_xlsx_checked

    # Checks the unpacked size and each sheet's dimensions before any cell is read.
    checked = open_xlsx_checked(raw, all_sheets=True)
    book = checked.workbook
    if book is None:
        raise IngestionError("Could not read the Excel file: it has no sheets.")
    sheets: list[tuple[str, Grid]] = []
    for sheet in book.worksheets:
        # Some exports declare a size of one cell; the real size was checked above.
        sheet.reset_dimensions()
        sheets.append((sheet.title, [[_shown(c.value) for c in row] for row in sheet.iter_rows()]))
    book.close()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        has_macros = any(n.lower().endswith("vbaproject.bin") for n in names)
        has_formulas = any(
            _FORMULA_RE.search(archive.read(n)) for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml")
        )
    if has_formulas:
        # That was each formula's saved result; its text needs a second reading.
        book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=False)
        for sheet, (_, rows) in zip(book.worksheets, sheets, strict=True):
            sheet.reset_dimensions()
            for cells, shown in zip(sheet.iter_rows(), rows, strict=True):
                for i, cell in enumerate(cells):
                    if cell.data_type == "f":
                        text = str(getattr(cell.value, "text", None) or cell.value)
                        result = shown[i]
                        shown[i] = text if result is None else f"{text} (saved result: {result})"
        book.close()
    return sheets, has_macros


def _read_xls(raw: bytes) -> tuple[list[tuple[str, Grid]], bool]:
    import xlrd

    try:
        # xlrd prints its warnings to stdout by default, which is this process's answer.
        book = xlrd.open_workbook(file_contents=raw, logfile=io.StringIO(), on_demand=True)
    except MemoryError:
        raise
    except Exception as exc:  # noqa: BLE001 - damaged workbook gets a plain refusal
        raise IngestionError(
            "This Excel file is locked with a password or damaged, so it can't be shown here. "
            "Download the original to open it."
        ) from exc

    def shown(cell: Any) -> str | None:
        if cell.ctype == xlrd.XL_CELL_DATE:
            try:
                return _shown(xlrd.xldate_as_datetime(cell.value, book.datemode))
            except (ValueError, OverflowError):
                return cell_text(cell.value)
        if cell.ctype == xlrd.XL_CELL_BOOLEAN:
            return _shown(bool(cell.value))
        if cell.ctype == xlrd.XL_CELL_ERROR:
            return xlrd.error_text_from_code.get(cell.value, "#ERROR")
        return cell_text(cell.value)

    sheets = []
    for name in book.sheet_names():
        sheet = book.sheet_by_name(name)
        if sheet.ncols > MAX_COLUMNS:
            raise IngestionError(TOO_BIG)
        sheets.append((name, [[shown(c) for c in sheet.row(i)] for i in range(sheet.nrows)]))
        book.unload_sheet(name)
    return sheets, "_VBA_PROJECT".encode("utf-16-le") in raw


def _read_text(raw: bytes) -> Grid:
    text = decode_csv_text(raw)
    if "\x00" in text:
        raise IngestionError("Chavanni can't show this kind of file. Download the original to open it.")
    rows: Grid = []
    try:
        for cells in csv.reader(io.StringIO(text, newline=""), delimiter=detect_csv_delimiter(text)):
            if len(rows) >= XLSX_MAX_ROWS or len(cells) > MAX_COLUMNS:
                raise IngestionError(TOO_BIG)
            rows.append([c if c.strip() else None for c in cells])
    except csv.Error as exc:
        raise IngestionError(
            "A line of this CSV file is damaged, so it can't be shown here. Download the original to open it."
        ) from exc
    return _trimmed(rows)
