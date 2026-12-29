"""Add dividends from the announced list to the ledger, and dismiss or bring back its rows (#381)."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import combinations

from chavanni.core.analytics.announced_dividends import (
    LINK_FIELD,
    AnnouncedDividend,
    announced_dividends,
    may_be_same_payment,
)
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.ledger.models import ZERO, Ledger
from chavanni.core.ledger.mutations import (
    _parse_strict_date,
    insert_manual_event,
    parse_event_decimal,
)
from chavanni.core.ledger.save_keys import (
    clean_save_key,
    find_event_rows,
    require_event_rows_active,
    save_fingerprint,
    with_save_meta,
)
from chavanni.core.rounding import to_paisa


class AnnouncedDividendMissing(LookupError):
    """The announcement or the account is no longer there."""


class AnnouncedDividendConflict(ValueError):
    """The dividend is recorded, may be recorded, was dismissed, or is now for another share."""


@dataclass(frozen=True, slots=True)
class DividendEntry:
    announcement_id: int
    account_id: int
    instrument_id: int  # The share the user saw, as a sync can change it
    received_on: str
    gross_amount: str
    confirmed_event_ids: Collection[int] = ()


def _describe(row: AnnouncedDividend) -> str:
    if row.ex_date is not None:
        return f"{row.instrument_name} (ex-date {row.ex_date.isoformat()})"
    return f"{row.instrument_name} (record date {row.record_date})"


def _check_share(ledger: Ledger, row: AnnouncedDividend, entry: DividendEntry) -> None:
    if row.instrument_id == entry.instrument_id:
        return
    seen = ledger.instruments.get(entry.instrument_id)
    raise AnnouncedDividendConflict(
        f"{_describe(row)}: the list showed this dividend for "
        f"{seen.name if seen else 'another share'}, but it has changed since. Check the list and "
        "try again. Nothing was added."
    )


def _check_status(row: AnnouncedDividend, *, confirmed: Collection[int]) -> None:
    if row.dismissed:
        raise AnnouncedDividendConflict(
            f"{_describe(row)}: this dividend was dismissed. Bring it back before you add it. "
            "Nothing was added."
        )
    if row.status == "recorded":
        raise AnnouncedDividendConflict(
            f"{_describe(row)}: this dividend is already recorded. Nothing was added."
        )
    if row.status == "possibly_recorded" and not {m.event_id for m in row.matches} <= set(confirmed):
        raise AnnouncedDividendConflict(
            f"{_describe(row)}: this dividend may already be recorded. Check each possible match "
            "and confirm that it is another payment. Nothing was added."
        )


def _received_and_gross(row: AnnouncedDividend, entry: DividendEntry) -> tuple[date, Decimal]:
    try:
        received_on = _parse_strict_date(entry.received_on, "The date received")
        gross = parse_event_decimal("gross amount", entry.gross_amount)
        if received_on > today_ist():
            raise ValueError("The date received can't be after today.")
        if row.ex_date is not None and received_on < row.ex_date:
            raise ValueError("The date received can't be before the ex-date.")
        if row.ex_date is None and row.record_date is not None and received_on < row.record_date:
            raise ValueError("The date received can't be before the record date.")
        if gross == ZERO:
            raise ValueError("The gross amount must be greater than zero.")
        if gross != to_paisa(gross):
            raise ValueError("The gross amount can have at most 2 decimal places.")
    except ValueError as exc:
        raise ValueError(f"{_describe(row)}: {exc}") from exc
    return received_on, gross


def record_announced_dividends(
    conn: sqlite3.Connection, entries: list[DividendEntry], *, save_key: str
) -> list[int]:
    """Add every entry as a DIVIDEND, or none of them. Returns the event ids in the same order.

    The list is worked out again inside the write transaction, so an old screen can't add a
    dividend twice, or to another share than the one it showed.
    """
    key = clean_save_key(save_key)
    if key is None:
        raise ValueError("save_key is required.")
    if not entries:
        raise ValueError("Choose at least one dividend to add.")
    if len({(entry.announcement_id, entry.account_id) for entry in entries}) != len(entries):
        raise ValueError("The same dividend is in the request more than once.")
    # Confirming after a lost answer is still the same save.
    fingerprint = save_fingerprint(
        {"rows": [{**asdict(entry), "confirmed_event_ids": None} for entry in entries]}
    )
    now = datetime.now(UTC).isoformat()
    with write_tx(conn):
        saved = find_event_rows(conn, key, fingerprint)
        if saved:
            require_event_rows_active(conn, saved)
            return [int(row["id"]) for row in saved]
        ledger = load_ledger(conn, as_of=today_ist())
        listed = {
            (row.announcement_id, row.account_id): row for row in announced_dividends(conn, ledger)
        }
        checked: list[tuple[AnnouncedDividend, date, Decimal]] = []
        for entry in entries:
            row = listed.get((entry.announcement_id, entry.account_id))
            if row is None:
                raise AnnouncedDividendMissing(
                    "One of these dividends is no longer in the list. Refresh the page and try "
                    "again. Nothing was added."
                )
            _check_share(ledger, row, entry)
            _check_status(row, confirmed=entry.confirmed_event_ids)
            checked.append((row, *_received_and_gross(row, entry)))
        for (one, *_), (other, *_) in combinations(checked, 2):
            if may_be_same_payment(ledger, one, other):
                raise AnnouncedDividendConflict(
                    f"{_describe(one)}: the rows for {one.account_label} and "
                    f"{other.account_label} may be the same payment. Add one of them first. Then "
                    "confirm the other if it was paid as well. Nothing was added."
                )
        event_ids: list[int] = []
        for row, received_on, gross in checked:
            link = {
                "symbol": row.symbol,
                "ex_date": row.ex_date.isoformat() if row.ex_date else None,
                "record_date": row.record_date.isoformat() if row.record_date else None,
                "raw_purpose": row.raw_purpose,
            }
            event_ids.append(
                insert_manual_event(
                    conn,
                    account_id=row.account_id,
                    instrument_id=row.instrument_id,
                    event_type="DIVIDEND",
                    trade_date=received_on,
                    # The same units and price that a dividend added by hand has.
                    quantity=Decimal(1),
                    price=Decimal(1),
                    amount=gross,
                    fees=ZERO,
                    now=now,
                    detail=with_save_meta({LINK_FIELD: link}, key, fingerprint),
                    # A share can pay two equal dividends on one day.
                    dedup_extra=f"announced|{row.announcement_id}",
                )
            )
    return event_ids


def _dismissal_keys(
    conn: sqlite3.Connection, announcement_id: int, account_id: int
) -> list[tuple[int, str, str, str]]:
    """What a dismissal of this row can be saved under, the present one first.

    NSE can give the ex-date later, so the row may have been dismissed by its record date.
    """
    row = conn.execute(
        """
        SELECT a.id, d.symbol, d.raw_purpose, d.ex_date, 'record ' || d.record_date AS record
        FROM dividend_announcements d JOIN accounts a ON a.id = ?
        WHERE d.id = ?
        """,
        (account_id, announcement_id),
    ).fetchone()
    if row is None:
        raise AnnouncedDividendMissing(
            "This dividend is no longer in the list. Refresh the page and try again."
        )
    return [
        (row["id"], row["symbol"], row["raw_purpose"], announced_for)
        for announced_for in (row["ex_date"], row["record"])
        if announced_for is not None
    ]


def dismiss_announced_dividend(
    conn: sqlite3.Connection, announcement_id: int, account_id: int
) -> None:
    """Take one row off the list. Doing it again changes nothing."""
    with write_tx(conn):
        conn.execute(
            """
            INSERT INTO dismissed_dividends (
                account_id, symbol, raw_purpose, announced_for, dismissed_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT DO NOTHING
            """,
            (
                *_dismissal_keys(conn, announcement_id, account_id)[0],
                datetime.now(UTC).isoformat(),
            ),
        )


def restore_announced_dividend(
    conn: sqlite3.Connection, announcement_id: int, account_id: int
) -> None:
    """Bring a dismissed row back. Doing it again changes nothing."""
    with write_tx(conn):
        conn.executemany(
            """
            DELETE FROM dismissed_dividends
            WHERE account_id = ? AND symbol = ? AND raw_purpose = ? AND announced_for = ?
            """,
            _dismissal_keys(conn, announcement_id, account_id),
        )
