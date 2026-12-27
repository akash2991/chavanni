"""Bank and broker funds statements against the rows saved from them."""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal

from chavanni.core.bank.broker_funds import BrokerFunds
from chavanni.core.bank.intake import read_file
from chavanni.core.bank.statement import BankRow, BankStatement
from chavanni.core.bank.store import RowKey, number_hash, row_keys
from chavanni.core.config import Config
from chavanni.core.ingest.models import IngestionError
from chavanni.core.ledger.models import ZERO
from chavanni.core.source_files.model import (
    BANK,
    BROKER,
    MONEY,
    PRIVATE,
    UNREADABLE,
    Compared,
    FileCheck,
    day_text,
    plain,
)
from chavanni.core.source_files.originals import take_original

_IN_FILE_ONLY = "This row of the file isn't in the database."
_SAVED_ONLY = "This row is in the database but not in the file."
_CHANGED = "This row isn't the same in the file and in the database."


def check_bank_files(conn: sqlite3.Connection, config: Config) -> list[FileCheck]:
    checks = []
    for s in conn.execute(
        "SELECT s.*, a.bank, a.last4, a.owner_label, a.number_hash FROM bank_statements s "
        "JOIN bank_accounts a ON a.id = s.account_id ORDER BY a.id, s.period_from"
    ).fetchall():
        check = FileCheck(
            BANK, s["file_name"], s["owner_label"], f"{s['bank']} ••{s['last4']}",
            s["imported_at"], s["period_from"], s["period_to"],
        )
        check.file_id = f"bank-{s['id']}"
        check.rows_saved = conn.execute(
            "SELECT count(*) FROM bank_transactions WHERE statement_id = ?", (s["id"],)
        ).fetchone()[0]
        checks.append(check)
        statement = _read(config, s["file_sha256"], check, BankStatement)
        if statement is not None:
            _compare_statement(conn, s, statement, check)
        check.settle()
    return checks


def check_broker_files(
    conn: sqlite3.Connection, config: Config, owners: Mapping[str, str]
) -> list[FileCheck]:
    checks = []
    for s in conn.execute("SELECT * FROM bank_broker_statements ORDER BY owner_id, period_from").fetchall():
        check = FileCheck(
            BROKER, s["file_name"], owners.get(s["owner_id"], ""), f"{s['broker']} funds statement",
            s["imported_at"], s["period_from"], s["period_to"],
        )
        check.file_id = f"broker-{s['id']}"
        checks.append(check)
        funds = _read(config, s["file_sha256"], check, BrokerFunds)
        if funds is not None:
            _compare_funds(conn, s, funds, check)
        check.settle()
    return checks


def _read[T](config: Config, sha: str, check: FileCheck, wanted: type[T]) -> T | None:
    raw = take_original(config, sha, check)
    if raw is None:
        return None
    try:
        found = read_file(raw)
    except IngestionError as exc:
        # A row that no longer adds up is named here by the reader.
        check.status, check.why = UNREADABLE, str(exc)
        return None
    if not isinstance(found, wanted):
        check.status, check.why = UNREADABLE, "The reader now takes this for another kind of file."
        return None
    return found


def _money(name: str, file: Decimal | None, saved: str | None) -> Compared:
    return Compared(
        name, None if file is None else plain(file), None if saved is None else plain(Decimal(saved)), MONEY
    )


def _heading(check: FileCheck, pairs: Sequence[Compared]) -> None:
    if any(p.file != p.database for p in pairs):
        check.differ("The statement's own dates or totals differ.", *pairs)


def _row_values(row: BankRow | None, saved: sqlite3.Row | None) -> list[Compared]:
    def of(name: str, show: str, file: Callable[[BankRow], str], column: str) -> Compared:
        value = None if saved is None else saved[column] or ""
        if show == MONEY and value is not None:
            value = plain(Decimal(value))
        return Compared(name, None if row is None else file(row), value, show)

    return [
        of("Date", "text", lambda r: day_text(r.date), "txn_date"),
        of("Value date", "text", lambda r: day_text(r.value_date), "value_date"),
        of("Money out", MONEY, lambda r: plain(r.debit), "debit"),
        of("Money in", MONEY, lambda r: plain(r.credit), "credit"),
        of("Balance", MONEY, lambda r: plain(r.balance), "balance"),
        of("Narration", PRIVATE, lambda r: r.narration, "narration"),
        of("Reference", PRIVATE, lambda r: r.reference, "reference"),
    ]


def _compare_statement(
    conn: sqlite3.Connection, s: sqlite3.Row, statement: BankStatement, check: FileCheck
) -> None:
    check.rows_in_file = len(statement.rows)
    if number_hash(conn, statement.bank, statement.account_number) != s["number_hash"]:
        check.differ("The file is for another account number than the database says.")
    _heading(
        check,
        [
            Compared("From", day_text(statement.period_from), s["period_from"]),
            Compared("To", day_text(statement.period_to), s["period_to"]),
            _money("Opening balance", statement.opening, s["opening"]),
            _money("Closing balance", statement.closing, s["closing"]),
            Compared("Number of rows", str(len(statement.rows)), str(s["row_count"])),
        ],
    )
    in_file = row_keys(statement)
    saved: dict[RowKey, sqlite3.Row] = {
        (r["txn_date"], r["debit"], r["credit"], r["balance"], r["occurrence"]): r
        for r in conn.execute(
            "SELECT * FROM bank_transactions WHERE account_id = ? ORDER BY txn_date, day_position, id",
            (s["account_id"],),
        )
    }
    found = {key: saved[key] for key in in_file if key in saved}
    start, end = s["period_from"], s["period_to"]
    # As on import: the last day may have been cut short, and a row posted late belongs to the
    # statement of its value date.
    extra = [
        r for key, r in saved.items()
        if key not in in_file and (
            r["statement_id"] == s["id"]
            or (start <= r["txn_date"] < end and not (r["value_date"] and r["value_date"] < start))
        )
    ]
    by_line = {r["source_row"]: r for r in extra if r["statement_id"] == s["id"] and r["source_row"]}
    paired = []
    for row in (row for key, row in in_file.items() if key not in saved):
        twin = by_line.get(row.line) or next(
            (r for r in extra if (r["narration"], r["reference"]) == (row.narration, row.reference)
             and r["statement_id"] == s["id"] and r["source_row"] in (None, row.line)), None
        )
        if twin is None:
            check.differ(_IN_FILE_ONLY, *_row_values(row, None), row=row.line)
            continue
        extra.remove(twin)
        paired.append(twin)
        check.differ(_CHANGED, *_row_values(row, twin), row=row.line)
    for r in extra:
        check.differ(_SAVED_ONLY, *_row_values(None, r), row=r["source_row"])

    other_words = without_row = 0
    for key, r in found.items():
        row = in_file[key]
        values = _row_values(row, r)
        if r["statement_id"] != s["id"]:
            # The first file to bring a payment gives its text; banks print it differently next time.
            other_words += any(v.file != v.database for v in values)
            continue
        without_row += r["source_row"] is None
        if r["source_row"] not in (None, row.line):
            values.append(Compared("Row number", str(row.line), str(r["source_row"])))
        if any(v.file != v.database for v in values):
            check.differ(_CHANGED, *values, row=row.line)

    rows = [*found.values(), *paired, *(r for r in extra if r["statement_id"] == s["id"])]
    worked_out = Decimal(s["opening"]) + sum(
        (Decimal(r["credit"]) - Decimal(r["debit"]) for r in rows), ZERO
    )
    if worked_out != Decimal(s["closing"]):
        check.differ(
            "In the database, the opening balance plus money in less money out isn't the closing balance.",
            _money("Closing balance", statement.closing, str(worked_out)),
        )
    own = sum(r["statement_id"] == s["id"] for r in rows)
    if own != s["added_count"]:
        check.differ(
            "The database doesn't have as many rows from this file as it added.",
            Compared("Rows added", str(s["added_count"]), str(own)),
        )
    check.rows_saved = len(found)
    if other_words:
        check.notes.append(
            f"{other_words} of its rows came first from another file, with the bank's text printed "
            "differently. That text was kept."
        )
    if without_row:
        check.notes.append(f"{without_row} rows have no row number saved yet.")


def _compare_funds(
    conn: sqlite3.Connection, s: sqlite3.Row, funds: BrokerFunds, check: FileCheck
) -> None:
    check.rows_in_file = len(funds.transfers)
    _heading(
        check,
        [
            Compared("From", day_text(funds.period_from), s["period_from"]),
            Compared("To", day_text(funds.period_to), s["period_to"]),
            *(
                _money(label, getattr(funds, name), s[name])
                for name, label in (
                    ("opening", "Opening balance"), ("paid_in", "Money added"),
                    ("paid_out", "Money withdrawn"), ("purchases", "Purchases"), ("sales", "Sales"),
                    ("charges", "Charges"), ("closing", "Closing balance"), ("rounding", "Rounding"),
                )
            ),
        ],
    )
    if funds.worked_out_closing != funds.closing:
        check.differ("The file's own figures don't add up to its closing balance.")
    saved = {
        (r["paid_on"], Decimal(r["amount"]), r["direction"], r["reference"], r["occurrence"]): r
        for r in conn.execute(
            "SELECT * FROM bank_broker_transfers WHERE owner_id = ? AND broker = ?",
            (s["owner_id"], s["broker"]),
        )
    }
    seen: Counter[tuple[object, ...]] = Counter()
    keys = set()
    for transfer, line in zip(funds.transfers, funds.lines, strict=True):
        day, amount, direction, reference = transfer
        key = (day.isoformat(), amount.quantize(Decimal("0.01")), direction, reference, seen[transfer])
        seen[transfer] += 1
        keys.add(key)
        if key not in saved:
            check.differ(_IN_FILE_ONLY, *_transfer_values(key, file=True), row=line)
    for key, r in saved.items():
        if key not in keys and s["period_from"] <= r["paid_on"] <= s["period_to"]:
            check.differ(_SAVED_ONLY, *_transfer_values(key, file=False), row=r["source_row"])
    check.rows_saved = len(keys & saved.keys())


def _transfer_values(key: tuple[object, ...], *, file: bool) -> list[Compared]:
    day, amount, direction, reference, _ = key
    values = (
        ("Date", str(day), "text"), ("Amount", plain(Decimal(str(amount))), MONEY),
        ("Direction", "Added" if direction == "in" else "Withdrawn", "text"),
        ("Reference", str(reference), PRIVATE),
    )
    return [Compared(n, v if file else None, None if file else v, show) for n, v, show in values]
