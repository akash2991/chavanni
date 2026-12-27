"""One page of a PDF as a picture, drawn in the limited child process.

The browser's own PDF viewer can't be used: Chrome refuses it in a sandboxed frame, and the app
allows no frames or plugins. A picture has no links, scripts or forms to run.
"""

from __future__ import annotations

import base64
import io
import struct
import zlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from chavanni.core.ingest.limited_child import run_limited_job
from chavanni.core.ingest.models import IngestionError, PasswordRequiredError
from chavanni.core.source_files.clues import Clues, best, line_score

_SCALE = 2.0
# A page may claim to be metres wide.
_MAX_SIDE = 2400
_CANT_DRAW = "This PDF page can't be shown here. Download the original to open it."


@dataclass(frozen=True, slots=True)
class PdfPage:
    page: int
    pages: int
    png_base64: str
    # Pages that may have the transaction asked for; empty when none or not asked.
    found: list[int]


def draw_page(raw: bytes, page: int | None, password: str | None, clues: Clues | None) -> PdfPage:
    """`page` counts from 1; None opens the one page that has the clues, or the first."""
    looked_for = None if clues is None or page is not None else {
        "day": clues.day.isoformat(), "figures": [str(f) for f in clues.figures],
    }
    found = run_limited_job(
        "view_pdf", raw, password=password, options={"page": page, "clues": looked_for},
        refusal_message=_CANT_DRAW,
    )
    return PdfPage(**found)


def page_in_child(raw: bytes, password: str | None, options: dict[str, Any]) -> dict[str, Any]:
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_raw

    if password and "\x00" in password:
        raise PasswordRequiredError("Wrong password.")
    try:
        doc = pdfium.PdfDocument(io.BytesIO(raw), password=password or "")
    except pdfium.PdfiumError as exc:
        if getattr(exc, "err_code", None) == pdfium_raw.FPDF_ERR_PASSWORD:
            raise PasswordRequiredError("Wrong password.") from exc
        raise IngestionError("This PDF is damaged, so it can't be shown here. Download the original.") from exc
    try:
        found = _pages_with(doc, options["clues"]) if options["clues"] else []
        number = options["page"] or (found[0] if found else 1)
        if not 1 <= number <= len(doc):
            raise IngestionError(f"This PDF has {len(doc)} pages.")
        page = doc[number - 1]
        width, height = page.get_size()
        scale = min(_SCALE, _MAX_SIDE / max(width, height, 1))
        bitmap = page.render(scale=scale, rev_byteorder=True)
        rows = memoryview(bitmap.buffer).cast("B")
        png = _png(bitmap.width, bitmap.height, bitmap.stride, bitmap.n_channels, rows)
        return {
            "page": number, "pages": len(doc), "png_base64": base64.b64encode(png).decode("ascii"),
            "found": found,
        }
    finally:
        doc.close()


def _pages_with(doc: Any, clues: dict[str, Any]) -> list[int]:
    wanted = Clues(date.fromisoformat(clues["day"]), tuple(Decimal(f) for f in clues["figures"]))
    pages = [doc[i].get_textpage().get_text_range().splitlines() for i in range(len(doc))]
    # A long description pushes the figures one or two lines below the date.
    for lines in (1, 3):
        found = best(
            (n, max((line_score(" ".join(page[i : i + lines]), wanted) for i in range(len(page))), default=0))
            for n, page in enumerate(pages, 1)
        )
        if found:
            return found
    return []


def _png(width: int, height: int, stride: int, channels: int, rows: memoryview) -> bytes:
    """The pixels as a PNG, whose rows each start with a 0 for "no filter"."""
    lines = b"".join(b"\0" + bytes(rows[y * stride : y * stride + width * channels]) for y in range(height))

    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    colour = {1: 0, 3: 2, 4: 6}[channels]
    head = struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(lines)) + chunk(b"IEND", b"")
