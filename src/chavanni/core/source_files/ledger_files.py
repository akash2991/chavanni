"""Ledger imports (fund PDFs, trades, dividends) against the live transactions made from them.

Every transaction keeps the number of the import and of the row it came from (`origin`), so each
row is followed, never searched for. Two comparisons make the chain: the file as today's reader
reads it against what was read when it was imported, and that against the ledger. A row you edited
or deleted, or that another file already had, is named with its reason and isn't a difference.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from decimal import Decimal

from chavanni.core.bank.display import masked
from chavanni.core.config import Config
from chavanni.core.ingest.models import (
    IngestionError,
    ParsedEvent,
    ParsedInstrument,
    ParsedStatement,
    PasswordRequiredError,
)
from chavanni.core.ingest.pipeline.common import _is_depository_event
from chavanni.core.ingest.pipeline.preview import parse_import_with_auto_unlock
from chavanni.core.ingest.pipeline.undo import _load_commit, _StoredCommit
from chavanni.core.ledger.cash import DEPOSIT_TDS_KEY
from chavanni.core.source_files.model import (
    LEDGER,
    MONEY,
    UNREADABLE,
    Compared,
    FileCheck,
    Finding,
    day_text,
    plain,
)
from chavanni.core.source_files.originals import take_original

_EVENT_FIELDS = (
    ("Type", "event_type", "text"), ("Date", "trade_date", "text"),
    ("Settlement date", "settle_date", "text"), ("Quantity", "quantity", "text"),
    ("Price", "price", MONEY), ("Amount", "amount", MONEY), ("Fees", "fees", MONEY),
    ("Currency", "currency", "text"),
)
# The tax a bank held back on a deposit's payout, which the ledger keeps in the event's detail.
_TDS = "tds"
_COMPARED = (*_EVENT_FIELDS, ("Tax held back", _TDS, MONEY))
_ORIGIN_RE = re.compile(r"c(\d+):(\d+)")


class _Ledger:
    """The rows of the ledger by where they came from, and why any are no longer counted."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.by_origin: dict[str, list[sqlite3.Row]] = defaultdict(list)
        self.by_file: dict[int, list[sqlite3.Row]] = defaultdict(list)
        self.edits: dict[int, sqlite3.Row] = {}
        self.reversal: dict[int, dict[str, object]] = {}
        for r in conn.execute("SELECT * FROM ledger_events ORDER BY id"):
            if r["event_type"] == "REVERSAL":
                if r["related_event_id"] is not None:
                    self.reversal.setdefault(r["related_event_id"], json.loads(r["detail"]))
                continue
            if r["origin"]:
                self.by_origin[r["origin"]].append(r)
            if r["import_file_id"] is not None:
                self.by_file[r["import_file_id"]].append(r)
            if (before := json.loads(r["detail"]).get("edited_from_event_id")) is not None:
                self.edits[int(before)] = r
        self.instruments = {r[0]: str(r[1]) for r in conn.execute("SELECT id, name FROM instruments")}

    def live(self, rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
        return [r for r in rows if r["id"] not in self.reversal]

    def why_gone(self, row: sqlite3.Row) -> str | None:
        """What you, or another file you imported, did to a row; None when nothing explains it."""
        how = self.reversal.get(row["id"], {})
        if how.get("user_deleted"):
            return "You deleted this row"
        if how.get("user_edited"):
            after = self.edits.get(row["id"])
            while after is not None and after["id"] in self.reversal:
                if self.reversal[after["id"]].get("user_deleted"):
                    return "You edited this row, then deleted it"
                after = self.edits.get(after["id"])
            return "You edited this row" if after is not None else None
        return {
            "replace_existing": "You chose another file's row in its place",
            "cancelled_by_statement": "A later statement reverses this row",
        }.get(str(how.get("reason")))


def check_ledger_files(conn: sqlite3.Connection, config: Config) -> list[FileCheck]:
    ledger = _Ledger(conn)
    checks = []
    for f in conn.execute("SELECT * FROM import_files WHERE status = 'committed' ORDER BY id").fetchall():
        check = FileCheck(LEDGER, f["filename"], "", f["source_kind"], f["imported_at"])
        check.file_id = f"import-{f['id']}"
        check.rows_saved = len(ledger.live(ledger.by_file[f["id"]]))
        checks.append(check)
        _check_file(conn, config, ledger, f, check)
        check.settle()
    return checks


def _check_file(
    conn: sqlite3.Connection, config: Config, ledger: _Ledger, f: sqlite3.Row, check: FileCheck
) -> None:
    raw = take_original(config, f["sha256"], check)
    commits = conn.execute(
        "SELECT * FROM import_commits WHERE import_file_id = ? ORDER BY seq", (f["id"],)
    ).fetchall()
    if not commits:
        if not check.why:
            check.status, check.why = UNREADABLE, "What was read when it was imported wasn't kept."
        return
    try:
        stored = [_load_commit(conn, c) for c in commits]
    except IngestionError as exc:
        check.differ(str(exc))
        return
    owners = {
        str(r[0]): str(r[1]) for r in conn.execute("SELECT pan, label FROM pans")
    }
    accounts = {i for c in stored for i in c.account_ids.values()}
    pans = {r["id"]: r["owner_pan"] for r in conn.execute("SELECT id, owner_pan FROM accounts")}
    check.owner = ", ".join(sorted({owners[pans[i]] for i in accounts if pans.get(i) in owners}))
    days = [e.trade_date for c in stored for e in c.statement.events]
    if days:
        check.period_from, check.period_to = min(days).isoformat(), max(days).isoformat()
    for c in stored:
        _compare_with_ledger(ledger, c, check)
    _find_strays(ledger, f["id"], stored, check)
    _compare_balances(conn, f["id"], stored, check)
    if raw is None:
        return
    try:
        read, _, _ = parse_import_with_auto_unlock(
            conn, config, raw, f["filename"], mapping=stored[-1].mapping
        )
    except PasswordRequiredError:
        check.status, check.why = UNREADABLE, (
            "It needs its password. Save it in Settings → Security & Secrets and check again. Until "
            "then, the ledger was only compared with what was read when the file was imported."
        )
        return
    except IngestionError as exc:
        check.status, check.why = UNREADABLE, str(exc)
        return
    check.rows_in_file = len(read.events)
    _compare_reading(stored[-1].statement, read, check)


def _event_name(ev: ParsedEvent, instruments: dict[str, ParsedInstrument]) -> str:
    inst = instruments.get(ev.instrument_key)
    return f"{ev.event_type} of {masked(inst.name) if inst else 'unknown'} on {ev.trade_date:%d %b %Y}"


def _held_back(detail: Mapping[str, object]) -> str:
    return plain(Decimal(str(detail.get(DEPOSIT_TDS_KEY) or 0)))


def _event_value(ev: ParsedEvent, column: str) -> str:
    if column == _TDS:
        return _held_back(ev.detail)
    value = getattr(ev, column)
    if isinstance(value, Decimal):
        return plain(value)
    return day_text(value) if column.endswith("_date") else str(value)


def _saved_value(row: sqlite3.Row, column: str) -> str:
    if column == _TDS:
        return _held_back(json.loads(row["detail"]))
    value = row[column] or ""
    return plain(Decimal(value)) if column in ("quantity", "price", "amount", "fees") else str(value)


def _compare_with_ledger(ledger: _Ledger, commit: _StoredCommit, check: FileCheck) -> None:
    instruments = commit.statement.instruments

    def explain(ev: ParsedEvent, why: str) -> None:
        check.explained.append(Finding(f"{why}: {_event_name(ev, instruments)}."))

    for index, ev in enumerate(commit.statement.events):
        rows = ledger.by_origin.get(f"c{commit.seq}:{index}", [])
        live = ledger.live(rows)
        name = _event_name(ev, instruments)
        if len(live) > 1:
            check.differ(f"This row is in the ledger {len(live)} times: {name}.")
        if live:
            row = live[-1]
            values = [
                Compared(label, _event_value(ev, column), _saved_value(row, column), show)
                for label, column, show in _COMPARED
            ]
            wanted = commit.instrument_ids.get(ev.instrument_key)
            if wanted != row["instrument_id"]:
                values.append(
                    Compared(
                        "Holding", ledger.instruments.get(wanted or 0, "—"),
                        ledger.instruments.get(row["instrument_id"], "—"),
                    )
                )
            if commit.account_ids.get(ev.account_key) != row["account_id"]:
                values.append(Compared("Account", "As imported", "Another account"))
            if any(v.file != v.database for v in values):
                check.differ(f"The ledger differs from the file: {name}.", *values)
        elif rows:
            why = ledger.why_gone(rows[-1])
            if why:
                explain(ev, why)
            else:
                check.differ(f"This row was taken out of the ledger, and nothing says why: {name}.")
        elif why := _why_never_added(ledger, commit, index, ev):
            explain(ev, why)
        else:
            check.differ(f"This row of the file isn't in the ledger: {name}.")


def _why_never_added(
    ledger: _Ledger, commit: _StoredCommit, index: int, ev: ParsedEvent
) -> str | None:
    if (holder := commit.held.get(index)) is not None:
        rows = ledger.by_origin.get(holder, [])
        if ledger.live(rows) or (rows and ledger.why_gone(rows[-1])):
            return "Another file already had this row"
        return None
    if ev.account_key in commit.joint_copies:
        return "The first holder's statement has this row"
    if commit.resolutions.get(str(index)) == "skip":
        return "You chose to skip this row"
    if index in commit.skipped_problems:
        return "The import skipped this row because of a problem it named"
    if ev.instrument_key not in commit.instrument_ids:
        return "You ignore this holding"
    if _is_depository_event(ev):
        return "Your broker's trades already have these units"
    return None


def _find_strays(
    ledger: _Ledger, file_id: int, stored: list[_StoredCommit], check: FileCheck
) -> None:
    """Live rows that say they came from this file, but from no row in it."""
    sizes = {c.seq: len(c.statement.events) for c in stored}
    for row in ledger.live(ledger.by_file[file_id]):
        origin = _ORIGIN_RE.fullmatch(row["origin"] or "")
        if origin and int(origin[2]) < sizes.get(int(origin[1]), 0):
            continue
        if "edited_from_event_id" in json.loads(row["detail"]):
            continue  # Named with the row it replaced.
        name = masked(ledger.instruments.get(row["instrument_id"], "—"))
        check.differ(
            "This row is in the ledger but not in the file: "
            f"{row['event_type']} of {name} on {row['trade_date']}.",
            *(Compared(label, None, _saved_value(row, c), show) for label, c, show in _COMPARED),
        )


def _compare_balances(
    conn: sqlite3.Connection, file_id: int, stored: list[_StoredCommit], check: FileCheck
) -> None:
    """The closing units a statement prints, which Reconcile checks the ledger against."""
    def number(value: object) -> str:
        return "" if value is None else plain(Decimal(str(value)))

    in_file = Counter(
        (
            c.account_ids.get(s.account_key), c.instrument_ids.get(s.instrument_key),
            s.as_of.isoformat(), number(s.reported_units), number(s.reported_value),
        )
        for c in stored for s in c.statement.snapshots if s.account_key not in c.joint_copies
    )
    saved = Counter(
        (r["account_id"], r["instrument_id"], r["as_of"], number(r["reported_units"]), number(r["reported_value"]))
        for r in conn.execute("SELECT * FROM statement_snapshots WHERE import_file_id = ?", (file_id,))
    )
    names = {r[0]: masked(str(r[1])) for r in conn.execute("SELECT id, name FROM instruments")}
    for side, only in ((True, in_file - saved), (False, saved - in_file)):
        for (_, instrument, day, units, value) in only.elements():
            check.differ(
                f"The closing balance of {names.get(instrument, '—')} on {day} is only in the "
                f"{'file' if side else 'database'}.",
                *(
                    Compared(label, v if side else None, None if side else v, show)
                    for label, v, show in (("Units", units, "text"), ("Value", value, MONEY))
                ),
            )


def _compare_reading(before: ParsedStatement, now: ParsedStatement, check: FileCheck) -> None:
    """What was read at import against what today's reader reads from the same file."""
    def identity(statement: ParsedStatement) -> Callable[[ParsedEvent], tuple[object, ...]]:
        def key(ev: ParsedEvent) -> tuple[object, ...]:
            inst = statement.instruments.get(ev.instrument_key)
            share = (inst.isin or inst.ticker or inst.name) if inst else ev.instrument_key
            return (ev.account_key, share, *(_event_value(ev, c) for _, c, _ in _COMPARED))

        return key

    old_key, new_key = identity(before), identity(now)
    missing = Counter(old_key(e) for e in before.events) - Counter(new_key(e) for e in now.events)
    added = Counter(new_key(e) for e in now.events) - Counter(old_key(e) for e in before.events)

    def only(
        events: list[ParsedEvent], left: Counter[tuple[object, ...]], key: Callable[[ParsedEvent], tuple[object, ...]]
    ) -> list[ParsedEvent]:
        found = []
        for ev in events:
            if left[key(ev)] > 0:
                left[key(ev)] -= 1
                found.append(ev)
        return found

    gone, new = only(before.events, missing, old_key), only(now.events, added, new_key)
    for ev in gone:
        # The same row read differently: same account, holding, kind and day.
        same = next(
            (n for n in new if new_key(n)[:4] == old_key(ev)[:4]), None
        )
        if same is not None:
            new.remove(same)
        check.differ(
            f"Reading the file today gives {'other figures' if same else 'no such row'}: "
            f"{_event_name(ev, before.instruments)}.",
            *(
                Compared(label, _event_value(same, c) if same else None, _event_value(ev, c), show)
                for label, c, show in _COMPARED
            ),
        )
    for ev in new:
        check.differ(
            f"Reading the file today gives a row that wasn't imported: {_event_name(ev, now.instruments)}.",
            *(Compared(label, _event_value(ev, c), None, show) for label, c, show in _COMPARED),
        )

    def balances(statement: ParsedStatement) -> Counter[tuple[object, ...]]:
        return Counter(
            (
                s.account_key, s.instrument_key, s.as_of, plain(s.reported_units),
                None if s.reported_value is None else plain(s.reported_value),
            )
            for s in statement.snapshots
        )

    if balances(before) != balances(now):
        check.differ("Reading the file today gives other closing balances than when it was imported.")
