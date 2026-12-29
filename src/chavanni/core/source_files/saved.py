"""Every file that data was imported from, as the database names it. Reads no file and checks none."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from chavanni.core.bank.display import masked
from chavanni.core.bank.schema import bank_schema_version, has_table
from chavanni.core.source_files.deposit_files import deposit_groups, deposit_key
from chavanni.core.source_files.model import BANK, BROKER, DEPOSITS, INSURANCE, LEDGER, TAX
from chavanni.core.tax_docs.model import KIND_LABELS
from chavanni.core.tax_docs.store import load_documents


@dataclass(frozen=True, slots=True)
class SavedFile:
    """Named as in `FileCheck`, so the two can be put side by side by `file_id`."""

    kind: str
    # Opens the original (`refs.py`).
    file_id: str
    file_name: str
    owner: str
    source: str
    # None when that wasn't kept.
    imported_at: str | None = None
    period_from: str | None = None
    period_to: str | None = None


def saved_files(conn: sqlite3.Connection) -> list[SavedFile]:
    """Undone imports too: their file is still known."""
    labels = {str(r[0]): str(r[1]) for r in conn.execute("SELECT pan_id, label FROM pans")}
    return [*_ledger(conn), *_bank(conn, labels), *_tax(conn)]


def _ledger(conn: sqlite3.Connection) -> list[SavedFile]:
    owners: dict[int, set[str]] = {}
    for file_id, label in conn.execute(
        "SELECT DISTINCT u.import_file_id, p.label FROM ("
        "SELECT import_file_id, account_id FROM ledger_events WHERE event_type != 'REVERSAL' "
        "UNION SELECT import_file_id, account_id FROM import_file_coverage) u "
        "JOIN accounts a ON a.id = u.account_id JOIN pans p ON p.pan = a.owner_pan "
        "WHERE u.import_file_id IS NOT NULL"
    ):
        owners.setdefault(file_id, set()).add(str(label))
    return [
        SavedFile(
            LEDGER, f"import-{r['id']}", r["filename"], ", ".join(sorted(owners.get(r["id"], ()))),
            r["source_kind"], r["imported_at"], r["first"], r["last"],
        )
        for r in conn.execute(
            "SELECT f.id, f.filename, f.source_kind, f.imported_at, min(e.trade_date) AS first, "
            "max(e.trade_date) AS last FROM import_files f LEFT JOIN ledger_events e "
            "ON e.import_file_id = f.id AND e.event_type != 'REVERSAL' GROUP BY f.id ORDER BY f.id"
        )
    ]


def _bank(conn: sqlite3.Connection, labels: dict[str, str]) -> list[SavedFile]:
    if not bank_schema_version(conn):
        return []
    found = [
        SavedFile(
            BANK, f"bank-{r['id']}", r["file_name"], r["owner_label"], f"{r['bank']} ••{r['last4']}",
            r["imported_at"], r["period_from"], r["period_to"],
        )
        for r in conn.execute(
            "SELECT s.*, a.bank, a.last4, a.owner_label FROM bank_statements s "
            "JOIN bank_accounts a ON a.id = s.account_id ORDER BY s.id"
        )
    ]
    found += [
        SavedFile(
            BROKER, f"broker-{r['id']}", r["file_name"], labels.get(r["owner_id"], ""),
            f"{r['broker']} funds statement", r["imported_at"], r["period_from"], r["period_to"],
        )
        for r in conn.execute("SELECT * FROM bank_broker_statements ORDER BY id")
    ]
    for group, rows in deposit_groups(conn).items():
        days = sorted(d.paid_on.isoformat() for d in rows)
        found.append(
            SavedFile(
                DEPOSITS, f"deposits-{deposit_key(conn, group)}", masked(group[2]), masked(rows[0].owner_label),
                f"{group[1]} deposits", None, days[0], days[-1],
            )
        )
    if has_table(conn, "bank_policy_files"):
        # A HUF without a PAN here is known by its bank accounts.
        owners = {
            str(r[0]): str(r[1]) for r in conn.execute("SELECT owner_id, owner_label FROM bank_accounts")
        } | labels
        found += [
            SavedFile(
                INSURANCE, f"policy-{r['id']}", r["file_name"], owners.get(r["owner_id"], ""),
                "Policy papers", r["imported_at"],
            )
            for r in conn.execute(
                "SELECT f.id, f.file_name, p.owner_id, p.imported_at FROM bank_policy_files f "
                "JOIN bank_policies p ON p.id = f.policy_id ORDER BY f.id"
            )
        ]
    return found


def _tax(conn: sqlite3.Connection) -> list[SavedFile]:
    documents = load_documents(conn)
    if not documents:
        return []
    added = {r[0]: r[1] for r in conn.execute("SELECT id, imported_at FROM tax_documents")}
    found = []
    for d in documents:
        # A paper is about the financial year before its assessment year.
        end = int(d.doc.assessment_year[:4])
        found.append(
            SavedFile(
                TAX, f"tax-{d.id}", d.file_name, d.owner.label, KIND_LABELS[d.doc.kind], added[d.id],
                f"{end - 1}-04-01", f"{end}-03-31",
            )
        )
    return found
