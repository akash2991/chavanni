"""Saves a policy's JSON file, with its documents and the bank payments it names."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field, replace
from pathlib import Path

from chavanni.core.bank.choices_file import dry_run_unless, payment_entries
from chavanni.core.bank.insurance import linkable
from chavanni.core.bank.insurance_papers import (
    FILE_KINDS,
    PaperError,
    PaperFile,
    file_name,
    load_papers,
    read_paper,
    same_policy,
    save_paper,
)
from chavanni.core.bank.summary import load_snapshot
from chavanni.core.config import Config
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.loans.entries import Entry, entries_of, text_of
from chavanni.core.loans.file import find_payment
from chavanni.core.pans import find_person
from chavanni.core.statement_files import keep_statements, store_statement

_MAX_FILE_BYTES = 50 * 1024 * 1024


@dataclass(slots=True)
class Imported:
    # "new", "changed" or "same".
    state: str
    name: str
    payments: int
    facts: int
    documents: int
    # What didn't fit; the rest is saved without it.
    missed: list[str] = field(default_factory=list)
    kept: bool = True


def read_policy_file(path: Path) -> tuple[Entry, dict[str, bytes]]:
    """The file's entry, and its documents by the path it names them with."""
    try:
        entry = json.loads(path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise PaperError("It can't be read as JSON.") from exc
    if not isinstance(entry, dict):
        raise PaperError("This isn't a file about an insurance policy.")
    documents = {}
    for e in entries_of(entry, "documents"):
        name = text_of(e, "file")
        found = path.parent / name
        if Path(name).is_absolute() or not found.is_file():
            raise PaperError("One of its documents isn't there. Give its path from this file's own folder.")
        if found.stat().st_size > _MAX_FILE_BYTES:
            raise PaperError("One of its documents is too large.")
        documents[name] = found.read_bytes()
    return entry, documents


def import_policy(
    conn: sqlite3.Connection, config: Config, entry: Entry, documents: dict[str, bytes] | None, *, apply: bool
) -> Imported:
    """Without `apply` the same is done and taken back. Without `documents` those saved before stay."""
    owner_id = find_person(conn, text_of(entry, "person"))[1]
    also = entry.get("also_covers") or []
    if not isinstance(also, list) or not all(isinstance(who, str) for who in also):
        raise PaperError("“also_covers” is a list of people.")
    entry = {**entry, "also_covers": [find_person(conn, who)[1] for who in also]}
    with dry_run_unless(apply, conn):
        if documents is None:
            files = _saved_files(conn, entry, owner_id)
        else:
            files = [_file(e, documents[text_of(e, "file")]) for e in entries_of(entry, "documents")]
        paper = read_paper(entry, owner_id, files)
        missed: list[str] = []
        snapshot = load_snapshot(conn, load_ledger(conn))
        txns = {t.id: t for t in snapshot.book.txns} if snapshot else {}
        entries, linked = payment_entries(conn), []
        for e in entries_of(entry, "payments"):
            try:
                txn_id = find_payment(entries, e, "in" if e.get("direction") == "in" else "out")
            except ValueError as exc:
                missed.append(str(exc))
                continue
            if fault := linkable(txns[txn_id]):
                missed.append(f"The payment of {txns[txn_id].posted}: {fault}")
            else:
                linked.append(txn_id)
        state = save_paper(conn, replace(paper, payments=tuple(sorted(set(linked)))))
    if apply:
        for raw in (documents or {}).values():
            store_statement(conn, config, hashlib.sha256(raw).hexdigest(), raw)
    return Imported(
        state, f"{paper.insurer}, {paper.name}", len(linked), len(paper.facts) + len(paper.covers), len(files), missed,
        kept=keep_statements(conn),
    )


def _file(entry: Entry, raw: bytes) -> PaperFile:
    kind = entry.get("kind") or "other"
    if kind not in FILE_KINDS:
        raise PaperError(f"A document's “kind” must be one of: {', '.join(FILE_KINDS)}.")
    if b"%PDF-" not in raw[:1024]:
        raise PaperError("One of its documents isn't a PDF.")
    return PaperFile(file_name(text_of(entry, "file")), kind, hashlib.sha256(raw).hexdigest())


def _saved_files(conn: sqlite3.Connection, entry: Entry, owner_id: str) -> list[PaperFile]:
    """For an answer that comes without files: it can name only documents that are here already."""
    bare = {**entry, "covers": [], "facts": [], "review": None}
    wanted = read_paper(bare, owner_id, [])
    return next((list(p.files) for p in load_papers(conn) if same_policy(p, wanted)), [])
