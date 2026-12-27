"""Read a folder of tax PDFs, and save them when asked. Without `save`, nothing is written."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from chavanni.core.config import Config
from chavanni.core.ingest.models import IngestionError
from chavanni.core.log_redaction import mask_pans_in_filename
from chavanni.core.tax_docs.model import TaxDocument
from chavanni.core.tax_docs.reader import read_tax_document
from chavanni.core.tax_docs.store import (
    Owner,
    Owners,
    save_document,
    saved_state,
)

MAX_FILE_BYTES = 40 * 1024 * 1024
SAME_FILE = "same_file"
NOT_READ = "not_read"


@dataclass(frozen=True, slots=True)
class FileResult:
    # The path inside the folder, with any PAN masked.
    name: str
    state: str
    doc: TaxDocument | None = None
    owner: Owner | None = None
    # Why it couldn't be read.
    problem: str = ""


def import_folder(
    conn: sqlite3.Connection, config: Config, folder: Path, *, save: bool
) -> Iterator[FileResult]:
    """One result per PDF, in name order. Running it again changes nothing already saved."""
    known = [str(r[0]) for r in conn.execute("SELECT pan FROM pans")]
    owners = Owners(conn)
    seen: set[str] = set()
    for path in sorted(folder.rglob("*")):
        inside = path.relative_to(folder)
        if path.suffix.lower() != ".pdf" or any(part.startswith(".") for part in inside.parts):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        name = mask_pans_in_filename(str(inside), known)
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise IngestionError("The file is larger than 40 MB.")
            raw = path.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            if sha in seen:
                yield FileResult(name, SAME_FILE)
                continue
            seen.add(sha)
            doc = read_tax_document(raw)
        except (IngestionError, OSError) as exc:
            yield FileResult(name, NOT_READ, problem=mask_pans_in_filename(str(exc), known))
            continue
        state = save_document(conn, config, path.name, raw, doc) if save else saved_state(conn, sha)
        yield FileResult(name, state, doc, owners.of_document(doc))
