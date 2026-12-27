"""Saving tax documents and reading them back, with whose they are worked out each time.

A document keeps a keyed hash of its PAN, never the PAN. When the person or HUF is added in
Chavanni, their documents are theirs from then on, with nothing to update here.
"""

from __future__ import annotations

import hashlib
import hmac
import sqlite3
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.bank.schema import bank_schema_version, now_text
from chavanni.core.bank.store import is_huf_pan
from chavanni.core.config import Config
from chavanni.core.db.connect import write_tx
from chavanni.core.log_redaction import mask_pans_in_filename
from chavanni.core.statement_files import store_statement
from chavanni.core.tax_docs.model import Figure, Problem, TaxDocument
from chavanni.core.tax_docs.schema import (
    ensure_tax_docs_schema,
    get_meta,
    tax_docs_schema_version,
)

# Raise it when a reader gets better, so importing the same folder again refreshes the figures.
READER_VERSION = 1

NEW = "new"
READ_AGAIN = "read_again"
ALREADY_SAVED = "already_saved"


@dataclass(frozen=True, slots=True)
class Owner:
    # A `pan_id` for someone in Chavanni; `huf:<name>` or `taxdoc:<name>` for anyone else.
    id: str
    label: str
    known: bool


@dataclass(slots=True)
class SavedDocument:
    id: int
    file_name: str
    owner: Owner
    # Without its PAN, which isn't saved.
    doc: TaxDocument


def _pan_hash(conn: sqlite3.Connection, pan: str) -> str:
    key = bytes.fromhex(get_meta(conn, "hash_key") or "")
    return hmac.new(key, pan.encode(), hashlib.sha256).hexdigest()


def _placeholder(holder: str, is_huf: bool) -> Owner:
    """The same owner a HUF's bank statements get (`bank/store.py`), so the two are one person."""
    words = holder.replace("(", " ").replace(")", " ").split()
    name = " ".join(w for w in words if w.upper() != "HUF").title()
    if is_huf:
        return Owner(f"huf:{name.casefold()}", f"{name} HUF", False)
    return Owner(f"taxdoc:{name.casefold()}", name, False)


class Owners:
    """Whose document it is: by PAN, or by a link a person made between a HUF and its PAN."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        people = conn.execute("SELECT pan, pan_id, label FROM pans").fetchall()
        self._by_id = {str(r[1]): Owner(str(r[1]), str(r[2]), True) for r in people}
        self._by_hash = (
            {_pan_hash(conn, str(r[0])): self._by_id[str(r[1])] for r in people}
            if tax_docs_schema_version(conn)
            else {}
        )
        self._by_pan = {str(r[0]): self._by_id[str(r[1])] for r in people}
        self._linked: dict[str, str] = {}
        if bank_schema_version(conn) >= 3:
            self._linked = {
                str(r[0]): str(r[1])
                for r in conn.execute("SELECT huf_id, pan_id FROM bank_huf_links")
            }

    def of_document(self, doc: TaxDocument) -> Owner:
        return self._by_pan.get(doc.pan) or self._unmatched(doc.name, is_huf_pan(doc.pan))

    def of_saved(self, pan_hash: str, holder: str, is_huf: bool) -> Owner:
        return self._by_hash.get(pan_hash) or self._unmatched(holder, is_huf)

    def _unmatched(self, holder: str, is_huf: bool) -> Owner:
        owner = _placeholder(holder, is_huf)
        return self._by_id.get(self._linked.get(owner.id, ""), owner)


def saved_state(conn: sqlite3.Connection, sha: str) -> str:
    """Whether importing the file would add it, read it again, or do nothing."""
    if not tax_docs_schema_version(conn):
        return NEW
    row = conn.execute(
        "SELECT reader_version FROM tax_documents WHERE file_sha256 = ?", (sha,)
    ).fetchone()
    if row is None:
        return NEW
    return READ_AGAIN if row[0] < READER_VERSION else ALREADY_SAVED


def save_document(
    conn: sqlite3.Connection, config: Config, file_name: str, raw: bytes, doc: TaxDocument
) -> str:
    """Save a document and its figures in one transaction, then its original in `imports/`."""
    ensure_tax_docs_schema(conn)
    sha = hashlib.sha256(raw).hexdigest()
    with write_tx(conn):
        state = saved_state(conn, sha)
        if state != ALREADY_SAVED:
            document_id = _write_document(conn, sha, file_name, doc)
            _write_lines(conn, document_id, doc)
    # Also for a file already saved: its original may have gone missing since.
    store_statement(conn, config, sha, raw)
    return state


def _write_document(conn: sqlite3.Connection, sha: str, file_name: str, doc: TaxDocument) -> int:
    known = [str(r[0]) for r in conn.execute("SELECT pan FROM pans")]
    values = {
        "file_name": mask_pans_in_filename(file_name, [*known, doc.pan]),
        "kind": doc.kind,
        "pan_hash": _pan_hash(conn, doc.pan),
        "holder": doc.name,
        "is_huf": int(is_huf_pan(doc.pan)),
        "assessment_year": doc.assessment_year,
        "form": doc.form,
        "regime": doc.regime,
        "ack_number": doc.ack_number,
        "filed_on": _day(doc.filed_on),
        "revised": int(doc.revised),
        "printed_on": _day(doc.printed_on),
        "previous_ack": doc.previous_ack,
        "previous_filed_on": _day(doc.previous_filed_on),
        "reader_version": READER_VERSION,
        "imported_at": now_text(),
    }
    names = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    changes = ", ".join(f"{name} = excluded.{name}" for name in values if name != "imported_at")
    row = conn.execute(
        f"INSERT INTO tax_documents (file_sha256, {names}) VALUES (?, {marks}) "
        f"ON CONFLICT(file_sha256) DO UPDATE SET {changes} RETURNING id",
        (sha, *values.values()),
    ).fetchone()
    return int(row[0])


def _write_lines(conn: sqlite3.Connection, document_id: int, doc: TaxDocument) -> None:
    for table in ("tax_document_figures", "tax_document_problems"):
        conn.execute(f"DELETE FROM {table} WHERE document_id = ?", (document_id,))
    conn.executemany(
        "INSERT INTO tax_document_figures (document_id, position, code, label, amount, page, "
        "is_detail, source, reported, processed, tds) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                document_id,
                i,
                f.code,
                f.label,
                _text(f.amount),
                f.page,
                int(f.detail),
                f.source,
                _text(f.reported),
                _text(f.processed),
                _text(f.tds),
            )
            for i, f in enumerate(doc.figures)
        ],
    )
    conn.executemany(
        "INSERT INTO tax_document_problems (document_id, position, line, page, adds_to, printed) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            (document_id, i, p.line, p.page, _text(p.adds_to), _text(p.printed))
            for i, p in enumerate(doc.problems)
        ],
    )


def load_documents(conn: sqlite3.Connection) -> list[SavedDocument]:
    if not tax_docs_schema_version(conn):
        return []
    ensure_tax_docs_schema(conn)
    owners = Owners(conn)
    saved: dict[int, SavedDocument] = {}
    for r in conn.execute("SELECT * FROM tax_documents ORDER BY id"):
        saved[r["id"]] = SavedDocument(
            r["id"],
            r["file_name"],
            owners.of_saved(r["pan_hash"], r["holder"], bool(r["is_huf"])),
            TaxDocument(
                kind=r["kind"],
                pan="",
                name=r["holder"],
                assessment_year=r["assessment_year"],
                form=r["form"],
                regime=r["regime"],
                ack_number=r["ack_number"],
                filed_on=_date(r["filed_on"]),
                revised=bool(r["revised"]),
                printed_on=_date(r["printed_on"]),
                previous_ack=r["previous_ack"],
                previous_filed_on=_date(r["previous_filed_on"]),
            ),
        )
    for r in conn.execute("SELECT * FROM tax_document_figures ORDER BY document_id, position"):
        saved[r["document_id"]].doc.figures.append(
            Figure(
                r["code"],
                r["label"],
                _amount(r["amount"]),
                r["page"],
                bool(r["is_detail"]),
                r["source"],
                _amount(r["reported"]),
                _amount(r["processed"]),
                _amount(r["tds"]),
            )
        )
    for r in conn.execute("SELECT * FROM tax_document_problems ORDER BY document_id, position"):
        saved[r["document_id"]].doc.problems.append(
            Problem(r["line"], r["page"], _amount(r["adds_to"]), _amount(r["printed"]))
        )
    return list(saved.values())


def _text(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:f}"


def _amount(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


def _day(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _date(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)
