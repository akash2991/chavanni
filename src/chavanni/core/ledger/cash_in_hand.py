"""Rupees someone keeps outside a bank, as they last counted them.

It is a custom asset named or marked as cash. Each entry says how much there is on its day, and a new
amount is a new entry. It counts in net worth only: its rows leave the ledger's events while loading,
so nothing takes them for a purchase, a payment in, income or a sale.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.asset_types import CASH, save_asset_type
from chavanni.core.ledger.models import ZERO, Account, Instrument, Ledger, LedgerEvent
from chavanni.core.pans import pan_for_id

NAME = "Cash in hand"
_ADDS = frozenset({"BUY", "OPENING_LOT", "TRANSFER_IN"})
_TAKES = frozenset({"SELL", "REDEMPTION", "TRANSFER_OUT"})


@dataclass(frozen=True, slots=True)
class CashInHand:
    instrument_id: int
    account_id: int
    owner_pan: str | None
    # Oldest first: the days it was entered for, and how much there was. None when more was taken
    # out than there was.
    days: tuple[date, ...]
    amounts: tuple[Decimal | None, ...]

    @property
    def balance(self) -> Decimal | None:
        return self.amounts[-1]

    @property
    def as_of(self) -> date:
        return self.days[-1]

    def on(self, day: date) -> Decimal | None:
        at = bisect_right(self.days, day)
        return self.amounts[at - 1] if at else None


def cash_in_hand_rows(
    instruments: Mapping[int, Instrument], events: Iterable[LedgerEvent]
) -> dict[int, LedgerEvent]:
    """The entries of cash in hand, by id."""
    cash = {i for i, inst in instruments.items() if inst.is_cash_in_hand}
    return {ev.id: ev for ev in events if ev.instrument_id in cash}


def build_cash_in_hand(
    rows: Iterable[LedgerEvent], accounts: Mapping[int, Account]
) -> tuple[CashInHand, ...]:
    by_place: dict[tuple[int, int], list[LedgerEvent]] = defaultdict(list)
    for ev in rows:
        by_place[ev.instrument_id, ev.account_id].append(ev)
    out = []
    for (instrument_id, account_id), own in sorted(by_place.items()):
        known: dict[date, Decimal | None] = {}
        held: Decimal | None = ZERO
        # Of two entries for a day, the one entered last says how much there is.
        for ev in sorted(own, key=lambda e: (e.trade_date, e.id)):
            if ev.event_type == "VALUATION":
                held = ev.amount
            elif ev.event_type in _ADDS:
                held = None if held is None else held + ev.amount
            elif ev.event_type in _TAKES:
                held = None if held is None or ev.amount > held else held - ev.amount
            else:
                continue
            known[ev.trade_date] = held
        if known:
            out.append(
                CashInHand(
                    instrument_id, account_id, accounts[account_id].owner_pan, tuple(known),
                    tuple(known.values()),
                )
            )
    return tuple(out)


def cash_in_hand_in_scope(
    ledger: Ledger, *, pan: str | None = None, bucket: str | None = None
) -> list[CashInHand]:
    return [
        c
        for c in ledger.cash_in_hand
        if (pan is None or c.owner_pan == pan)
        and ledger.instruments[c.instrument_id].matches_bucket(bucket)
    ]


def cash_in_hand_on(cash: Iterable[CashInHand], day: date) -> Decimal | None:
    """What is known of it on a day. None before the first entry."""
    known = [amount for c in cash if (amount := c.on(day)) is not None]
    return sum(known, ZERO) if known else None


def set_cash_in_hand(
    conn: sqlite3.Connection, pan_id: str, day: date, amount: Decimal, instrument_id: int | None = None
) -> int:
    """Say how much cash someone has on a day. It adds an entry and changes none. Returns its asset."""
    from chavanni.core.ingest.accounts import resolve_manual_account
    from chavanni.core.ledger.mutations import custom_valuation_price, insert_manual_event

    if not amount.is_finite() or amount < ZERO:
        raise ValueError("The amount can't be less than 0.")
    if amount != round(amount, 2):
        raise ValueError("Enter the amount in rupees and paise.")
    if day > today_ist():
        raise ValueError("The date can't be in the future.")
    pan = pan_for_id(conn, pan_id)
    if pan is None:
        raise LookupError("This person isn't in your records.")
    now = datetime.now(UTC).isoformat()
    with write_tx(conn):
        found = _named(conn) if instrument_id is None else instrument_id
        account_id = _place(conn, found, pan)
        if account_id is None and instrument_id is not None:
            raise LookupError("This cash isn't in your records.")
        if account_id is None:
            _parsed, account = resolve_manual_account(conn, pan=pan, inst_kind="custom", now=now)
            assert account is not None
            account_id = int(account["id"])  # type: ignore[call-overload]
        insert_manual_event(
            conn, account_id=account_id, instrument_id=found, event_type="VALUATION", trade_date=day,
            quantity=Decimal(1), price=custom_valuation_price(amount, Decimal(1)), amount=amount,
            fees=ZERO, now=now,
        )
    return found


def _named(conn: sqlite3.Connection) -> int:
    """The asset that everyone's cash in hand is saved under, unless they named their own."""
    row = conn.execute(
        "SELECT id FROM instruments WHERE kind = 'custom' AND name = ? COLLATE NOCASE "
        "AND currency = 'INR' ORDER BY id",
        (NAME,),
    ).fetchone()
    found = (
        int(row["id"])
        if row is not None
        else conn.execute(
            "INSERT INTO instruments (kind, name, currency, metadata) VALUES ('custom', ?, 'INR', '{}')",
            (NAME,),
        ).lastrowid
    )
    assert found is not None
    save_asset_type(conn, found, CASH)
    return found


def _place(conn: sqlite3.Connection, instrument_id: int, pan: str) -> int | None:
    """The account this person's cash is already in, so that a new amount replaces it there."""
    row = conn.execute(
        "SELECT le.account_id FROM ledger_events le JOIN accounts a ON a.id = le.account_id "
        "JOIN instruments i ON i.id = le.instrument_id AND i.kind = 'custom' AND i.currency = 'INR' "
        "WHERE le.instrument_id = ? AND a.owner_pan = ? AND le.event_type != 'REVERSAL' "
        "AND NOT EXISTS (SELECT 1 FROM ledger_events rev WHERE rev.event_type = 'REVERSAL' "
        "AND rev.related_event_id = le.id) ORDER BY le.id DESC LIMIT 1",
        (instrument_id, pan),
    ).fetchone()
    return None if row is None else int(row["account_id"])
