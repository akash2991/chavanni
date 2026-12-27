"""Check every source file against the database. Reads only: SQLite itself refuses a write here."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from collections import defaultdict
from decimal import Decimal

from chavanni.core.bank.display import masked
from chavanni.core.bank.schema import (
    bank_schema_version,
    ensure_bank_schema,
    get_meta,
    now_text,
    set_meta,
)
from chavanni.core.broker_deposits import (
    BROKER_DEPOSITS_KEY,
    BrokerDepositsError,
    load_broker_deposits,
)
from chavanni.core.config import Config
from chavanni.core.db.connect import write_tx
from chavanni.core.source_files.bank_files import check_bank_files, check_broker_files
from chavanni.core.source_files.deposit_files import (
    DEPOSIT_ORIGINALS_KEY,
    deposit_key,
    kept_deposit_files,
)
from chavanni.core.source_files.ledger_files import check_ledger_files
from chavanni.core.source_files.model import (
    DEPOSITS,
    NOT_RECHECKED,
    Compared,
    FileCheck,
    Finding,
    SourceReport,
    TypedEntry,
    plain,
)
from chavanni.core.source_files.originals import original_state

_LAST_REPORT_KEY = "last_source_check"


def verify(conn: sqlite3.Connection, config: Config) -> SourceReport:
    """Read every saved original again and compare it with what is stored.

    The bank tables must exist or be absent altogether; `ensure_bank_schema` is the caller's.
    """
    before = conn.execute("PRAGMA query_only").fetchone()[0]
    conn.execute("PRAGMA query_only = ON")
    # One view of the data for the whole check, even if a file is imported meanwhile.
    conn.execute("BEGIN")
    try:
        owners = {str(r[0]): str(r[1]) for r in conn.execute("SELECT pan_id, label FROM pans")}
        files = check_ledger_files(conn, config)
        if bank_schema_version(conn):
            files += check_bank_files(conn, config) + check_broker_files(conn, config, owners)
        deposits, typed = _deposits(conn, config)
        return SourceReport(now_text(), data_state(conn), files + deposits, _typed_by_hand(conn) + typed)
    finally:
        conn.execute("ROLLBACK")
        conn.execute(f"PRAGMA query_only = {before}")


def data_state(conn: sqlite3.Connection) -> str:
    """Changes whenever an import, an edit or a new deposit does."""
    parts: list[object] = [
        *conn.execute("SELECT count(*), max(id) FROM ledger_events").fetchone(),
        *conn.execute("SELECT count(*), max(id) FROM import_files").fetchone(),
        *conn.execute(
            "SELECT max(updated_at) FROM app_settings WHERE key = ?", (BROKER_DEPOSITS_KEY,)
        ).fetchone(),
    ]
    if bank_schema_version(conn):
        parts += conn.execute("SELECT count(*), max(id) FROM bank_transactions").fetchone()
        parts += conn.execute("SELECT count(*), max(id) FROM bank_statements").fetchone()
        parts += conn.execute("SELECT count(*), max(id) FROM bank_broker_transfers").fetchone()
        parts.append(get_meta(conn, DEPOSIT_ORIGINALS_KEY) or "")
    return "|".join(str(p) for p in parts)


def _deposits(conn: sqlite3.Connection, config: Config) -> tuple[list[FileCheck], list[TypedEntry]]:
    """Deposits to a US broker name their file, but nothing here can read that file."""
    try:
        saved = load_broker_deposits(conn)
    except BrokerDepositsError as exc:
        damaged = FileCheck(DEPOSITS, "Saved US deposits", "", "US broker deposits")
        damaged.differ(str(exc))
        return [damaged.settle()], []
    groups = defaultdict(list)
    typed = []
    for d in saved:
        if d.source_file:
            groups[(d.owner_id, d.broker, d.source_file)].append(d)
        else:
            what = f"{d.broker} {'withdrawal' if d.is_withdrawal else 'deposit'}"
            typed.append(TypedEntry(d.paid_on.isoformat(), masked(d.owner_label), what, plain(d.amount_inr)))
    has_ids = bank_schema_version(conn) > 0
    kept = kept_deposit_files(conn)
    checks = []
    for group, rows in groups.items():
        check = FileCheck(
            DEPOSITS, masked(group[2]), masked(rows[0].owner_label), f"{group[1]} deposits", status=NOT_RECHECKED,
            why="Chavanni has no reader for this file, so its deposits weren't compared with it.",
            period_from=rows[0].paid_on.isoformat(), period_to=rows[-1].paid_on.isoformat(),
            rows_saved=len(rows),
        )
        if has_ids:
            key = deposit_key(conn, group)
            check.file_id = f"deposits-{key}"
            check.original_kept = key in kept and original_state(config, kept[key])[0] is not None
        checks.append(check)
    return checks, typed


def _typed_by_hand(conn: sqlite3.Connection) -> list[TypedEntry]:
    found = [
        TypedEntry(
            r["trade_date"], masked(r["label"] or ""),
            f"{r['event_type'].replace('_', ' ').capitalize()}: {masked(r['name'])}",
            plain(Decimal(r["amount"])),
        )
        for r in conn.execute(
            "SELECT e.trade_date, e.event_type, e.amount, i.name, p.label FROM ledger_events e "
            "JOIN instruments i ON i.id = e.instrument_id JOIN accounts a ON a.id = e.account_id "
            "LEFT JOIN pans p ON p.pan = a.owner_pan "
            "WHERE e.import_file_id IS NULL AND e.event_type != 'REVERSAL' AND NOT EXISTS ("
            "SELECT 1 FROM ledger_events r WHERE r.event_type = 'REVERSAL' "
            "AND r.related_event_id = e.id) ORDER BY e.trade_date, e.id"
        )
    ]
    return found + [
        TypedEntry(r["ex_date"], "", f"{r['action_kind'].replace('_', ' ').capitalize()}: {masked(r['name'])}")
        for r in conn.execute(
            "SELECT c.ex_date, c.action_kind, i.name FROM corporate_actions c "
            "JOIN instruments i ON i.id = c.instrument_id "
            "WHERE c.retired_at IS NULL AND c.source = 'manual' ORDER BY c.ex_date, c.id"
        )
    ]


def save_report(conn: sqlite3.Connection, report: SourceReport) -> None:
    """Remember the last check, so the page can say when it was and what it found."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        set_meta(conn, _LAST_REPORT_KEY, json.dumps(dataclasses.asdict(report)))


def last_report(conn: sqlite3.Connection) -> SourceReport | None:
    if bank_schema_version(conn) == 0 or not (text := get_meta(conn, _LAST_REPORT_KEY)):
        return None
    saved = json.loads(text)

    def finding(f: dict) -> Finding:
        return Finding(f["text"], f["row"], [Compared(**v) for v in f["values"]])

    return SourceReport(
        saved["checked_at"], saved["state"],
        [
            FileCheck(
                **{
                    **f,
                    "differences": [finding(d) for d in f["differences"]],
                    "explained": [finding(d) for d in f["explained"]],
                }
            )
            for f in saved["files"]
        ],
        [TypedEntry(**t) for t in saved["typed_by_hand"]],
    )
