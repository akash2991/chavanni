"""Import statement files from disk, oldest first, through the same steps as the Bank page."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from chavanni.core.bank import intake
from chavanni.core.bank.broker_funds import BrokerFunds
from chavanni.core.bank.display import masked
from chavanni.core.bank.statement import BankStatementError
from chavanni.core.config import Config
from chavanni.core.ingest.models import IngestionError
from chavanni.core.log_redaction import mask_pans_in_filename

SUFFIXES = {".xlsx", ".xls", ".csv", ".txt"}
NOT_KEPT = (
    "Its transactions were saved, but a copy of the file couldn't be kept. Check the free disk space "
    "and import it again."
)


@dataclass(frozen=True, slots=True)
class FileResult:
    # The file's name, with any PAN masked.
    name: str
    statement: intake.Statement | None = None
    found: intake.Check | None = None
    # Why it wasn't imported, or wasn't kept.
    problems: list[str] = field(default_factory=list)


def statement_files(paths: Iterable[Path]) -> list[Path]:
    """The files named, and every statement-like file inside the folders named, each once."""
    found: dict[Path, None] = {}
    for path in paths:
        if not path.is_dir():
            found[path] = None
            continue
        for inside in sorted(path.rglob("*")):
            hidden = any(part.startswith(".") for part in inside.relative_to(path).parts)
            if inside.suffix.lower() in SUFFIXES and inside.is_file() and not (hidden or inside.is_symlink()):
                found[inside] = None
    return list(found)


def try_out_copy(conn: sqlite3.Connection) -> sqlite3.Connection:
    """The database in memory, so a check can go through every step and leave nothing on disk."""
    copy = sqlite3.connect(":memory:", isolation_level=None)
    conn.backup(copy)
    copy.row_factory = sqlite3.Row
    copy.execute("PRAGMA foreign_keys = ON")
    return copy


def import_files(
    conn: sqlite3.Connection, config: Config | None, paths: Iterable[Path], *, owner_id: str | None
) -> Iterator[FileResult]:
    """One result per file. Without `config`, files aren't kept, as for a `try_out_copy`."""
    read: list[tuple[str, Path, bytes, intake.Statement]] = []
    for path in paths:
        name = mask_pans_in_filename(path.name)
        try:
            with path.open("rb") as f:
                raw = f.read(intake.MAX_FILE_BYTES + 1)
            if len(raw) > intake.MAX_FILE_BYTES:
                raise BankStatementError([intake.TOO_LARGE])
            read.append((name, path, raw, intake.read_file(raw)))
        except (IngestionError, OSError) as exc:
            yield FileResult(name, problems=_why(exc))
    # Oldest first, so each opening balance follows from the statement before it.
    for name, path, raw, statement in sorted(read, key=lambda r: r[3].period_from):
        try:
            if isinstance(statement, BrokerFunds) and owner_id is None:
                raise BankStatementError(["This doesn't say whose account it is. Add --owner."])
            done = intake.save(
                conn, statement, raw=raw, filename=path.name, owner_id=owner_id, config=config
            )
        except OSError:
            yield FileResult(name, statement, problems=[NOT_KEPT])
        except IngestionError as exc:
            yield FileResult(name, statement, problems=_why(exc))
        else:
            yield FileResult(name, statement, done)


def _why(exc: IngestionError | OSError) -> list[str]:
    if isinstance(exc, BankStatementError):
        return [masked(p) for p in exc.problems]
    if isinstance(exc, OSError):
        return [exc.strerror or "The file couldn't be read."]
    return [masked(str(exc))]
