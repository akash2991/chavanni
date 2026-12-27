"""Save what older imports didn't keep: the original files, and each bank row's number in its file.

Files are found by content (SHA-256), whatever they are called now. Only a file that was imported is
saved, and a row number only when the file has a row with exactly the saved figures and text.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from chavanni.core.bank.broker_funds import BrokerFunds, fill_transfer_rows
from chavanni.core.bank.intake import read_file
from chavanni.core.bank.schema import bank_schema_version, ensure_bank_schema
from chavanni.core.bank.statement import BankStatement
from chavanni.core.bank.store import fill_source_rows
from chavanni.core.config import Config
from chavanni.core.db.connect import write_tx
from chavanni.core.ingest.models import IngestionError
from chavanni.core.source_files.originals import original_state, sha256_of
from chavanni.core.statement_files import keep_statements, store_statement

_MAX_BYTES = 100 * 1024 * 1024


@dataclass(slots=True)
class RepairResult:
    already_kept: int = 0
    # Names of the files whose originals were saved, or would be.
    saved: list[str] = field(default_factory=list)
    # Names of imported files that are neither kept nor in the folder.
    not_found: list[str] = field(default_factory=list)
    rows_numbered: int = 0
    rows_left: int = 0
    problems: list[str] = field(default_factory=list)


def imported_files(conn: sqlite3.Connection) -> dict[str, str]:
    """SHA-256 and name of every file whose rows are in the database."""
    found = {
        str(r[0]): str(r[1])
        for r in conn.execute("SELECT sha256, filename FROM import_files WHERE status = 'committed' ORDER BY id")
    }
    if bank_schema_version(conn):
        for table in ("bank_statements", "bank_broker_statements"):
            found.update(
                (str(r[0]), str(r[1])) for r in conn.execute(f"SELECT file_sha256, file_name FROM {table}")
            )
    return found


def _files_in(folder: Path) -> Iterator[Path]:
    for where, _, names in os.walk(folder, followlinks=False):
        for name in sorted(names):
            path = Path(where) / name
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= _MAX_BYTES:
                yield path


def repair(
    conn: sqlite3.Connection, config: Config, folder: Path | None, *, save: bool
) -> RepairResult:
    """Without `save`, only say what would be done; nothing is written."""
    result = RepairResult()
    wanted = imported_files(conn)
    kept: dict[str, bytes] = {}
    for sha in wanted:
        raw, _ = original_state(config, sha)
        if raw is not None:
            kept[sha] = raw
    result.already_kept = len(kept)
    if folder is not None:
        for path in _files_in(folder):
            raw = path.read_bytes()
            sha = sha256_of(raw)
            if sha in wanted and sha not in kept:
                kept[sha] = raw
                result.saved.append(wanted[sha])
                if save:
                    store_statement(conn, config, sha, raw)
    if result.saved and not keep_statements(conn):
        result.problems.append(
            "Keeping original files is turned off in Settings, so none were saved: "
            f"{len(result.saved)} would be."
        )
        result.saved = []
    result.not_found = [name for sha, name in wanted.items() if sha not in kept]
    if bank_schema_version(conn):
        if save:
            _number_rows(conn, kept, result)
        else:
            # Done for real on a copy in memory, so what it says is what saving does.
            copy = sqlite3.connect(":memory:", isolation_level=None)
            try:
                conn.backup(copy)
                copy.row_factory = sqlite3.Row
                _number_rows(copy, kept, result)
            finally:
                copy.close()
    return result


def _number_rows(
    conn: sqlite3.Connection, originals: dict[str, bytes], result: RepairResult
) -> None:
    ensure_bank_schema(conn)
    for r in conn.execute("SELECT id, file_sha256, file_name FROM bank_statements ORDER BY id").fetchall():
        statement = _reread(originals.get(r["file_sha256"]), r["file_name"], result)
        if isinstance(statement, BankStatement):
            with write_tx(conn):
                found = fill_source_rows(conn, r["id"], statement)
            result.rows_numbered += found
    for r in conn.execute(
        "SELECT owner_id, file_sha256, file_name FROM bank_broker_statements ORDER BY id"
    ).fetchall():
        funds = _reread(originals.get(r["file_sha256"]), r["file_name"], result)
        if isinstance(funds, BrokerFunds):
            with write_tx(conn):
                result.rows_numbered += fill_transfer_rows(
                    conn, r["owner_id"], funds, source_file=r["file_name"]
                )
    result.rows_left = sum(
        conn.execute(f"SELECT count(*) FROM {table} WHERE source_row IS NULL").fetchone()[0]
        for table in ("bank_transactions", "bank_broker_transfers")
    )


def _reread(raw: bytes | None, name: str, result: RepairResult) -> BankStatement | BrokerFunds | None:
    if raw is None:
        return None
    try:
        return read_file(raw)
    except IngestionError as exc:
        result.problems.append(f"{name}: {exc}")
        return None
