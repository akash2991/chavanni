"""Read a saved original to look at it. Nothing here writes, and nothing in the file is run."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from threading import Lock

from chavanni.core.config import Config
from chavanni.core.ingest.file_guidance import find_heading_row
from chavanni.core.ingest.models import IngestionError
from chavanni.core.source_files.clues import best, row_score
from chavanni.core.source_files.model import BANK, BROKER, LEDGER, ORIGINAL_CHANGED
from chavanni.core.source_files.originals import original_state
from chavanni.core.source_files.refs import OriginalRef
from chavanni.core.source_files.sheets import Sheet, Sheets, read_sheets

PDF = "pdf"
SHEET = "sheet"

ROWS_PER_PAGE = 200
MAX_FOUND = 1000
_HEADING_SEARCH_ROWS = 60
_KEEP_READ_SECONDS = 300.0


@dataclass(frozen=True, slots=True)
class SheetPage:
    sheet: str
    # Numbers count from 1, as Excel's do.
    start: int
    rows: list[list[str | None]]
    row_count: int
    column_count: int
    heading_row: int | None
    heading: list[str | None]
    # Rows that are, or may be, the transaction asked for.
    found: list[int]


class _LastRead:
    """The last workbook read, for a few minutes: turning a page shouldn't read it all again.

    The caller proves the file's hash each time, so a changed or deleted file is never served.
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._kept: tuple[str, float, Sheets] | None = None

    def get(self, sha: str, raw: bytes) -> Sheets:
        with self._lock:
            now = time.monotonic()
            if self._kept is None or self._kept[0] != sha or now - self._kept[1] > _KEEP_READ_SECONDS:
                self._kept = None
                self._kept = (sha, now, read_sheets(raw))
            return self._kept[2]


_LAST_READ = _LastRead()


def file_format(raw: bytes) -> str:
    return PDF if b"%PDF-" in raw[:1024] else SHEET


def load_original(config: Config, ref: OriginalRef) -> tuple[bytes | None, str]:
    """The bytes, or None with what is wrong and how to put it right."""
    raw, wrong = original_state(config, ref.sha256) if ref.sha256 else (None, "")
    if raw is not None:
        return raw, ""
    what = (
        "The saved copy has changed since it was imported, so it isn't shown."
        if wrong == ORIGINAL_CHANGED else "No copy of this file is kept."
    )
    again = {
        BANK: " Or import the same file again in Bank; no transaction is added twice.",
        BROKER: " Or import the same file again in Bank; no transfer is added twice.",
        LEDGER: "",
    }.get(ref.kind, "")
    return None, (
        f"{what} To bring it back, run chavanni source-files repair --from <folder> --apply, "
        f"with the folder that has the file.{again}"
    )


def sheets_of(sha: str, raw: bytes) -> Sheets:
    return _LAST_READ.get(sha, raw)


def _named(book: Sheets, name: str | None) -> Sheet:
    if not book.sheets:
        raise IngestionError("This file has no sheets to show.")
    if name is None:
        return book.sheets[0]
    found = next((s for s in book.sheets if s.name == name), None)
    if found is None:
        raise IngestionError("This file has no sheet with that name.")
    return found


def sheet_page(
    book: Sheets, ref: OriginalRef, *, name: str | None, start: int | None, row: int | None
) -> SheetPage:
    """One page of rows; without `start`, the page that has the row asked for."""
    sheet = _named(book, name)
    wanted = row or ref.row
    found = [wanted] if wanted else []
    if not found and ref.clues is not None:
        for candidate in [sheet] if name is not None else book.sheets:
            found = best((i, row_score(r, ref.clues)) for i, r in enumerate(candidate.rows, 1))
            if found:
                sheet = candidate
                break
    found = [n for n in found if n <= len(sheet.rows)][:MAX_FOUND]
    if start is None:
        start = found[0] if found else 1
    start = (max(1, min(start, len(sheet.rows) or 1)) - 1) // ROWS_PER_PAGE * ROWS_PER_PAGE
    heading = find_heading_row([[c or "" for c in r] for r in sheet.rows[:_HEADING_SEARCH_ROWS]])
    return SheetPage(
        sheet=sheet.name, start=start + 1, rows=sheet.rows[start : start + ROWS_PER_PAGE],
        row_count=len(sheet.rows), column_count=max((len(r) for r in sheet.rows), default=0),
        heading_row=None if heading is None else heading + 1,
        heading=[] if heading is None else sheet.rows[heading], found=found,
    )


def _plain(text: str) -> str:
    """So that 150000 finds 1,50,000."""
    return re.sub(r"(?<=\d),(?=\d)", "", text).casefold()


def find_text(book: Sheets, *, name: str | None, text: str) -> tuple[list[int], int]:
    """The rows with this text in a cell: the first ones, and how many there are."""
    wanted = _plain(text.strip())
    if not wanted:
        return [], 0
    rows = [
        i for i, row in enumerate(_named(book, name).rows, 1) if any(c and wanted in _plain(c) for c in row)
    ]
    return rows[:MAX_FOUND], len(rows)
