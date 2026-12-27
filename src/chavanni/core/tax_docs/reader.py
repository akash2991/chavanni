"""Which kind of tax document a PDF is, from its text. File names are never trusted for this."""

from __future__ import annotations

from collections.abc import Callable

from chavanni.core.ingest.models import IngestionError
from chavanni.core.tax_docs.acknowledgment import read_acknowledgment
from chavanni.core.tax_docs.computation import read_computation
from chavanni.core.tax_docs.model import TaxDocument
from chavanni.core.tax_docs.official import read_26as, read_ais, read_tis
from chavanni.core.tax_docs.pdf_text import Line, read_lines

SCANNED = "This PDF has no text in it, so it is probably a scan. Chavanni can't read it."
UNKNOWN = (
    "This isn't a tax document Chavanni can read. It reads Form 26AS, AIS, TIS, ITR "
    "acknowledgments and CompuTax computations."
)

_KINDS: tuple[tuple[str, Callable[[list[Line]], TaxDocument]], ...] = (
    # First: a computation can list the TIS as an annexure.
    ("Computation of Total Income", read_computation),
    ("INDIAN INCOME TAX RETURN ACKNOWLEDGEMENT", read_acknowledgment),
    ("Annual Information Statement (AIS)", read_ais),
    ("Taxpayer Information Summary (TIS)", read_tis),
    ("Annual Tax Statement", read_26as),
)


def read_tax_document(raw: bytes) -> TaxDocument:
    return read_document_lines(read_lines(raw))


def read_document_lines(lines: list[Line]) -> TaxDocument:
    if not any(line.text.strip() for line in lines):
        raise IngestionError(SCANNED)
    first = [line.text for line in lines if line.page <= 2]
    for heading, read in _KINDS:
        if any(heading in text for text in first):
            return read(lines)
    raise IngestionError(UNKNOWN)
