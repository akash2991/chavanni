"""The files people download: built here once, so the app and the command line give the same ones."""

from __future__ import annotations

import csv
import io
import re
import sqlite3
from dataclasses import dataclass

from chavanni.core.analytics.income import compute_income, export_income_csv
from chavanni.core.bank.display import masked
from chavanni.core.bank.insurance import find_payments
from chavanni.core.bank.schema import bank_tables_readable
from chavanni.core.bank.summary import load_snapshot
from chavanni.core.clock import today_ist
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.ledger_export import export_ledger_archive, export_ledger_csv
from chavanni.core.log_redaction import masking_known_pans
from chavanni.core.tax.foreign_assets import ForeignAssetsWorksheet, foreign_assets_worksheet
from chavanni.core.tax.gains import _csv_safe, export_schedule_112a_csv, realized_gains
from chavanni.core.tax.pack import build_tax_pack

_PAN_SHAPED_RE = re.compile(r"[A-Za-z]{5}[0-9]{4}[A-Za-z]")


@dataclass(frozen=True, slots=True)
class ExportFile:
    # Never has a PAN in it.
    name: str
    content: bytes
    # Sales left out of the totals because a cost or purchase date is unknown.
    excluded_sales: int = 0
    # Things the tax pack still needs before it is complete.
    missing: int = 0


def _name_part(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", text) or "export"


def _person_part(conn: sqlite3.Connection, pan: str | None) -> str:
    """The label of a person, never the PAN itself."""
    if pan is None:
        return "family"
    row = conn.execute("SELECT label, pan_id FROM pans WHERE pan = ?", (pan,)).fetchone()
    if row is None:
        return "pan"
    label = _name_part(str(row["label"]).replace(" ", "_"))
    if label == "export" or _PAN_SHAPED_RE.search(label):
        return _name_part(str(row["pan_id"]))
    return label


def _year_name(conn: sqlite3.Connection, kind: str, pan: str | None, fy: str, sample: bool) -> str:
    return f"{kind}_{'sample_' if sample else ''}{_person_part(conn, pan)}_{_name_part(fy)}.csv"


def transactions_file(conn: sqlite3.Connection, pan: str | None, *, sample: bool) -> ExportFile:
    name = "chavanni_sample_ledger.csv" if sample else "chavanni_ledger.csv"
    return ExportFile(name, export_ledger_csv(conn, pan).encode())


def archive_file(conn: sqlite3.Connection, *, sample: bool) -> ExportFile:
    name = "chavanni_sample_ledger.zip" if sample else "chavanni_ledger.zip"
    return ExportFile(name, export_ledger_archive(conn))


def income_file(
    conn: sqlite3.Connection, cache: LedgerCache, fy: str, pan: str | None, *, sample: bool
) -> ExportFile:
    ledger = cache.get()
    report = compute_income(ledger, fy, pan=pan, replay=cache.replay(ledger))
    return ExportFile(_year_name(conn, "income", pan, fy, sample), export_income_csv(report).encode())


def schedule_112a_file(
    conn: sqlite3.Connection, cache: LedgerCache, fy: str, pan: str, *, sample: bool
) -> ExportFile:
    ledger = cache.get()
    report = realized_gains(ledger, fy, pan, replay=cache.replay(ledger))
    with masking_known_pans(ledger.pans):
        content = export_schedule_112a_csv(report)
    return ExportFile(
        _year_name(conn, "schedule_112a", pan, fy, sample),
        content.encode(),
        excluded_sales=report.excluded_sales_count,
    )


def recurring_file(conn: sqlite3.Connection, pan: str | None, *, sample: bool) -> ExportFile:
    """Every payment that repeats, may repeat or has stopped, one row each."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([
        "Status", "Payee", "Group", "Kind", "Person", "Every", "Latest amount", "Average amount",
        "Cost a month", "Cost a year", "Estimated", "Last paid", "Next expected",
    ])
    if bank_tables_readable(conn):
        book = load_snapshot(conn, load_ledger(conn)).book
        found = find_payments(conn, book, today_ist())
        names = book.family.labels | {a.owner_id: a.owner_label for a in book.accounts}
        owner = conn.execute("SELECT pan_id FROM pans WHERE pan = ?", (pan,)).fetchone() if pan else None
        for status, items in (
            ("current", found.items), ("maybe", found.maybe), ("maybe by card", found.by_card), ("stopped", found.stopped),
        ):
            for i in items:
                if owner is not None and i.owner_id != str(owner[0]):
                    continue
                writer.writerow([
                    status if status != "current" else i.standing, _csv_safe(masked(i.name)), i.group, i.kind,
                    _csv_safe(masked(names.get(i.owner_id, ""))), i.every.key, f"{i.latest:.2f}",
                    "" if i.average is None else f"{i.average:.2f}", f"{i.yearly / 12:.2f}", f"{i.yearly:.2f}",
                    i.estimated,
                    i.last.isoformat(), i.next.isoformat() if i.next else "",
                ])
    name = f"recurring_{'sample_' if sample else ''}{_person_part(conn, pan)}.csv"
    return ExportFile(name, out.getvalue().encode())


def tax_pack_file(cache: LedgerCache, fy: str, pan: str) -> ExportFile:
    """One ledger load and one replay for every file in it."""
    ledger = cache.get()
    replay = cache.replay(ledger)
    pack = build_tax_pack(
        ledger=ledger,
        gains=realized_gains(ledger, fy, pan, replay=replay),
        income=compute_income(ledger, fy, pan=pan, replay=replay),
        foreign_assets=foreign_assets_for(cache, fy, pan),
    )
    return ExportFile(pack.filename, pack.zip_bytes, missing=0 if pack.complete else pack.missing_count)


def foreign_assets_for(cache: LedgerCache, fy: str, pan: str) -> ForeignAssetsWorksheet | None:
    book, native = cache.get_with_native()
    if native is None:
        return None
    return cache.derived(
        book,
        ("foreign_assets", fy, pan),
        lambda: foreign_assets_worksheet(book, native, fy, pan, cache.replay(book)),
    )
