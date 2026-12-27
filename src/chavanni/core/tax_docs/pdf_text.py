"""The text of a tax PDF as lines of positioned cells, read in the limited child process.

Tax documents are tables, and which column a figure is in matters as much as the figure. So a line
is a list of cells with their left and right edges, not a string. A gap wider than about a
character starts a new cell.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from chavanni.core.ingest.limited_child import PDF_CHILD_WALL_SECONDS, run_limited_job
from chavanni.core.ingest.models import IngestionError, PasswordRequiredError

MAX_PAGES = 400
MAX_CHARS = 5_000_000
PASSWORD_NEEDED = (
    "This PDF needs a password. Download it again without one, or remove the password, "
    "then import it."
)
REFUSED = "This PDF couldn't be opened. It may be damaged, or too large to read safely."


@dataclass(frozen=True, slots=True)
class Cell:
    x0: float
    x1: float
    text: str


@dataclass(frozen=True, slots=True)
class Line:
    page: int
    y: float
    cells: tuple[Cell, ...]

    @property
    def text(self) -> str:
        return " ".join(c.text for c in self.cells)


def read_lines(raw: bytes) -> list[Line]:
    """Every line of the PDF, top to bottom. Raises for a locked, damaged or oversized file."""
    pages = run_limited_job("tax_pdf", raw, refusal_message=REFUSED, timeout=PDF_CHILD_WALL_SECONDS)
    return [
        Line(int(page), float(y), tuple(Cell(float(a), float(b), str(t)) for a, b, t in cells))
        for page, y, cells in pages
    ]


def read_in_child(data: bytes) -> list[list[Any]]:
    """The child's side of `read_lines`: plain lists, `[page, y, [[x0, x1, text], ...]]`."""
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise PasswordRequiredError(PASSWORD_NEEDED) from None
        raise IngestionError(REFUSED) from None
    try:
        if len(doc) > MAX_PAGES:
            raise IngestionError(f"This PDF has more than {MAX_PAGES} pages.")
        out: list[list[Any]] = []
        total = 0
        for number in range(len(doc)):
            chars = _page_chars(doc[number])
            total += len(chars)
            if total > MAX_CHARS:
                raise IngestionError(REFUSED)
            out.extend([number + 1, y, cells] for y, cells in _lines(chars))
        return out
    finally:
        doc.close()


def _page_chars(page: Any) -> list[tuple[float, float, float, float, str]]:
    """(x0, x1, middle, height, character) for everything printed upright on the page."""
    text = page.get_textpage()
    try:
        found = []
        for i in range(text.count_chars()):
            char = text.get_text_range(i, 1)
            if not char or not char.strip():
                continue
            left, bottom, right, top = text.get_charbox(i, loose=True)
            found.append((left, right, (bottom + top) / 2, max(top - bottom, 1.0), char))
        return found
    finally:
        text.close()
        page.close()


def _lines(
    chars: list[tuple[float, float, float, float, str]],
) -> list[tuple[float, list[list[Any]]]]:
    rows: list[list[tuple[float, float, float, float, str]]] = []
    for char in sorted(chars, key=lambda c: -c[2]):
        if rows and abs(rows[-1][0][2] - char[2]) <= min(rows[-1][0][3], char[3]) * 0.35:
            rows[-1].append(char)
        else:
            rows.append([char])
    return [(round(row[0][2], 1), _cells(sorted(row))) for row in rows]


def _cells(row: list[tuple[float, float, float, float, str]]) -> list[list[Any]]:
    cells: list[list[Any]] = []
    for x0, x1, _mid, height, char in row:
        gap = x0 - cells[-1][1] if cells else 0.0
        if not cells or gap > height * 0.6:
            cells.append([x0, x1, char])
        else:
            # Printed twice in the same place to look bold.
            if cells[-1][2].endswith(char) and x1 - cells[-1][1] < (x1 - x0) * 0.3:
                continue
            cells[-1][2] += (" " if gap > height * 0.12 else "") + char
            cells[-1][1] = max(cells[-1][1], x1)
    return [[round(a, 1), round(b, 1), t] for a, b, t in cells]
