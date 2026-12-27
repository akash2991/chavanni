"""Money between a bank and a share broker, from the broker's own funds statement.

Share trades settle against the broker's balance, so only transfers have a bank side. The reader
takes Zerodha's "equity funds ledger"; the saved list is the same for any broker.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from chavanni.core.bank.grid import FORMULA, Grid
from chavanni.core.bank.schema import bump_revision, ensure_bank_schema, now_text
from chavanni.core.bank.statement import BankStatementError
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.models import ZERO
from chavanni.core.log_redaction import mask_pans_in_filename

# Zerodha rounds each printed figure to four decimals, so a row's balance can miss by one of the
# last. No other difference is allowed.
ROW_ROUNDING = Decimal("0.0001")

TO_BROKER = "in"
FROM_BROKER = "out"

_COLUMNS = {
    "particulars": "text", "postingdate": "date", "vouchertype": "voucher", "debit": "debit",
    "credit": "credit", "netbalance": "balance",
}
_PERIOD_RE = re.compile(r"Ledger for .* from (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})")
_REFERENCE_RE = re.compile(r"reference number\s+(\S+)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class BrokerTransfer:
    id: int
    owner_id: str
    broker: str
    paid_on: date
    amount: Decimal
    direction: str
    reference: str
    occurrence: int = 0


@dataclass(frozen=True, slots=True)
class BrokerFunds:
    """A funds statement that closes: opening + paid in - paid out - purchases + sales - charges."""

    broker: str
    period_from: date
    period_to: date
    opening: Decimal
    paid_in: Decimal
    paid_out: Decimal
    purchases: Decimal
    sales: Decimal
    # Fees, less anything the broker credited back.
    charges: Decimal
    closing: Decimal
    # What the broker's own rounding adds up to (`ROW_ROUNDING` a row at most).
    rounding: Decimal = ZERO
    # (date, amount, direction, reference)
    transfers: tuple[tuple[date, Decimal, str, str], ...] = ()
    # Each transfer's row number in the file.
    lines: tuple[int, ...] = ()

    @property
    def worked_out_closing(self) -> Decimal:
        return (
            self.opening + self.paid_in - self.paid_out - self.purchases + self.sales
            - self.charges + self.rounding
        )


@dataclass(frozen=True, slots=True)
class SavedBrokerFunds:
    owner_id: str
    funds: BrokerFunds


def _find_header(grid: Grid) -> tuple[int, dict[str, int]] | None:
    for number, cells in enumerate(grid):
        labels = [re.sub(r"\s+", "", c or "").lower() for c in cells]
        if all(name in labels for name in _COLUMNS):
            return number, {field: labels.index(name) for name, field in _COLUMNS.items()}
    return None


def is_broker_funds(grid: Grid) -> bool:
    return _find_header(grid) is not None


def parse_broker_funds(grid: Grid) -> BrokerFunds:
    """Zerodha's funds ledger. Every row's balance must follow from the one before it."""
    header = _find_header(grid)
    if header is None:
        raise BankStatementError(["This isn't a broker funds statement that Chavanni knows."])
    start, columns = header
    period = next(
        (m for cells in grid[:start] for c in cells if c and (m := _PERIOD_RE.search(c))), None
    )
    if period is None:
        raise BankStatementError(["The dates this funds statement covers are missing."])
    problems: list[str] = []
    opening: Decimal | None = None
    closing: Decimal | None = None
    before = rounding = ZERO
    totals: dict[str, Decimal] = defaultdict(Decimal)
    transfers: list[tuple[date, Decimal, str, str]] = []
    transfer_lines: list[int] = []
    for line, cells in enumerate(grid[start + 1:], start + 2):
        row = {f: (cells[i] or "").strip() if i < len(cells) else "" for f, i in columns.items()}
        if not any(row.values()):
            continue
        balance = _amount(row["balance"])
        if FORMULA in row.values() or balance is None:
            problems.append(f"Row {line}: the balance can't be read.")
            continue
        if row["text"] == "Opening Balance":
            opening = before = balance
            continue
        if row["text"] == "Closing Balance":
            closing = balance
            continue
        debit, credit = _amount(row["debit"] or "0"), _amount(row["credit"] or "0")
        if debit is None or credit is None:
            problems.append(f"Row {line}: the amount can't be read.")
            continue
        off = balance - (before - debit + credit)
        before = balance
        if abs(off) > ROW_ROUNDING:
            problems.append(f"Row {line}: the balance doesn't follow from the row before it.")
            continue
        rounding += off
        voucher = row["voucher"]
        if voucher in ("Bank Receipts", "Bank Payments"):
            try:
                day = date.fromisoformat(row["date"])
            except ValueError:
                problems.append(f"Row {line}: the date can't be read.")
                continue
            found = _REFERENCE_RE.search(row["text"])
            net = credit - debit if voucher == "Bank Receipts" else debit - credit
            direction = TO_BROKER if voucher == "Bank Receipts" else FROM_BROKER
            totals[direction] += net
            if net < ZERO:
                direction = FROM_BROKER if direction == TO_BROKER else TO_BROKER
            transfers.append((day, abs(net), direction, found[1] if found else ""))
            transfer_lines.append(line)
        elif row["text"].startswith("Net settlement"):
            totals["purchases"] += debit
            totals["sales"] += credit
        else:
            totals["charges"] += debit - credit
    if opening is None or closing is None:
        problems.append("The opening or closing balance is missing.")
    elif not problems and closing != before:
        problems.append("The closing balance doesn't match the last row.")
    if problems or opening is None or closing is None:
        raise BankStatementError(problems)
    return BrokerFunds(
        broker="Zerodha",
        period_from=date.fromisoformat(period[1]),
        period_to=date.fromisoformat(period[2]),
        opening=opening,
        paid_in=totals[TO_BROKER],
        paid_out=totals[FROM_BROKER],
        purchases=totals["purchases"],
        sales=totals["sales"],
        charges=totals["charges"],
        closing=closing,
        rounding=rounding,
        transfers=tuple(transfers),
        lines=tuple(transfer_lines),
    )


def _amount(text: str) -> Decimal | None:
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def save_broker_transfers(
    conn: sqlite3.Connection,
    owner_id: str,
    broker: str,
    transfers: Sequence[tuple[date, Decimal, str, str]],
    *,
    source_file: str,
    lines: Sequence[int] = (),
) -> int:
    """Add transfers that aren't saved yet; equal ones in one file are separate payments."""
    ensure_bank_schema(conn)
    seen: Counter[tuple[date, Decimal, str, str]] = Counter()
    added = 0
    with write_tx(conn):
        for i, transfer in enumerate(transfers):
            day, amount, direction, reference = transfer
            added += conn.execute(
                "INSERT OR IGNORE INTO bank_broker_transfers (owner_id, broker, paid_on, amount, "
                "direction, reference, source_file, occurrence, source_row) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    owner_id, broker, day.isoformat(), f"{amount.quantize(Decimal('0.01')):f}",
                    direction, reference, mask_pans_in_filename(source_file), seen[transfer],
                    lines[i] if lines else None,
                ),
            ).rowcount
            seen[transfer] += 1
        if added:
            bump_revision(conn)
    return added


def save_broker_funds(
    conn: sqlite3.Connection, owner_id: str, funds: BrokerFunds, *, raw: bytes, filename: str
) -> int:
    """Save a checked funds statement and its transfers; returns how many transfers were new."""
    ensure_bank_schema(conn)
    digest = hashlib.sha256(raw).hexdigest()
    with write_tx(conn):
        added = save_broker_transfers(
            conn, owner_id, funds.broker, funds.transfers, source_file=filename, lines=funds.lines
        )
        if known := conn.execute(
            "SELECT file_name FROM bank_broker_statements WHERE owner_id = ? AND file_sha256 = ?",
            (owner_id, digest),
        ).fetchone():
            fill_transfer_rows(conn, owner_id, funds, source_file=known[0])
        conn.execute(
            "INSERT OR IGNORE INTO bank_broker_statements (owner_id, broker, file_sha256, "
            "file_name, period_from, period_to, opening, paid_in, paid_out, purchases, sales, "
            "charges, closing, rounding, imported_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                owner_id, funds.broker, digest,
                mask_pans_in_filename(filename), funds.period_from.isoformat(),
                funds.period_to.isoformat(),
                *(
                    f"{v:f}"
                    for v in (
                        funds.opening, funds.paid_in, funds.paid_out, funds.purchases, funds.sales,
                        funds.charges, funds.closing, funds.rounding,
                    )
                ),
                now_text(),
            ),
        )
        bump_revision(conn)
    return added


def fill_transfer_rows(
    conn: sqlite3.Connection, owner_id: str, funds: BrokerFunds, *, source_file: str
) -> int:
    """Give transfers saved before row numbers were kept their number in this file.

    Inside the caller's transaction. Returns how many were found.
    """
    seen: Counter[tuple[date, Decimal, str, str]] = Counter()
    found = 0
    for transfer, line in zip(funds.transfers, funds.lines, strict=True):
        day, amount, direction, reference = transfer
        row = conn.execute(
            "SELECT id FROM bank_broker_transfers WHERE owner_id = ? AND broker = ? AND paid_on = ? "
            "AND amount = ? AND direction = ? AND reference = ? AND occurrence = ? "
            "AND source_file = ? AND source_row IS NULL",
            (
                owner_id, funds.broker, day.isoformat(), f"{amount.quantize(Decimal('0.01')):f}",
                direction, reference, seen[transfer], source_file,
            ),
        ).fetchone()
        seen[transfer] += 1
        if row is not None:
            found += 1
            conn.execute(
                "UPDATE bank_broker_transfers SET source_row = ? WHERE id = ?", (line, row[0])
            )
    return found


def load_broker_transfers(conn: sqlite3.Connection) -> list[BrokerTransfer]:
    return [
        BrokerTransfer(r[0], r[1], r[2], date.fromisoformat(r[3]), Decimal(r[4]), r[5], r[6], r[7])
        for r in conn.execute(
            "SELECT id, owner_id, broker, paid_on, amount, direction, reference, occurrence "
            "FROM bank_broker_transfers ORDER BY paid_on, id"
        )
    ]


def load_broker_funds(conn: sqlite3.Connection) -> list[SavedBrokerFunds]:
    """The latest saved funds statement of each person and broker."""
    latest: dict[tuple[str, str], SavedBrokerFunds] = {}
    for r in conn.execute(
        "SELECT owner_id, broker, period_from, period_to, opening, paid_in, paid_out, purchases, "
        "sales, charges, closing, rounding FROM bank_broker_statements ORDER BY period_to, id"
    ):
        latest[(r[0], r[1])] = SavedBrokerFunds(
            r[0],
            BrokerFunds(
                r[1], date.fromisoformat(r[2]), date.fromisoformat(r[3]),
                *(Decimal(v) for v in tuple(r)[4:]),
            ),
        )
    return list(latest.values())
