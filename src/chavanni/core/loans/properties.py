"""A property as an entry of the loans file: who owns it, what it cost, and who paid which part when.

The ledger gets ordinary purchases: each owner's units are their share of the property, so 0.6 of a flat
is 0.6 units at the whole flat's price, and buying costs are fees. The entry itself is kept too, as the
ledger has no place for who paid or for the kind of a cost. A changed entry reverses its old purchases.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.ingest.accounts import resolve_manual_account
from chavanni.core.ledger.asset_types import PROPERTY, save_asset_type
from chavanni.core.ledger.models import HUNDRED, ZERO
from chavanni.core.ledger.mutations import (
    custom_valuation_price,
    delete_events_detailed,
    insert_manual_event,
    validate_event_values,
)
from chavanni.core.loans.entries import Entry, day_of, entries_of, number_of, text_of
from chavanni.core.loans.schema import ensure_loan_schema, loan_schema_version
from chavanni.core.loans.store import LoanError, check_amount
from chavanni.core.pans import pan_for_id

FindPerson = Callable[[object], str | None]
# In the detail of each ledger row an entry made.
FROM_FILE = "property_from_file"
_PAISA = Decimal("0.01")
_UNITS = Decimal("0.00000001")
# A row `le` that isn't reversed.
_STANDS = (
    "le.event_type != 'REVERSAL' AND NOT EXISTS (SELECT 1 FROM ledger_events rev "
    "WHERE rev.event_type = 'REVERSAL' AND rev.related_event_id = le.id)"
)


def export_properties(conn: sqlite3.Connection, people: Mapping[str, Entry]) -> list[Entry]:
    def named(payer: object) -> object:
        return people.get(payer["id"], payer) if isinstance(payer, dict) else payer

    out = []
    for entry in saved_properties(conn).values():
        for owner in entry["owners"]:
            owner["person"] = named(owner["person"])
        for paid in (*entry["parts"], *entry["costs"]):
            paid["paid_by"] = named(paid["paid_by"])
        out.append(entry)
    return out


def saved_properties(conn: sqlite3.Connection) -> dict[int, Entry]:
    """What a file said about each property whose purchases are still there, by instrument."""
    if loan_schema_version(conn) < 2:
        return {}
    return {
        int(r[0]): json.loads(r[1])
        for r in conn.execute("SELECT instrument_id, entry FROM property_entries ORDER BY instrument_id").fetchall()
        if _from_file(conn, r[0])
    }


def load_property(conn: sqlite3.Connection, e: Entry, find_person: FindPerson) -> tuple[Entry | None, Entry]:
    """Save one entry. Returns what was saved of it before and after."""
    with write_tx(conn):
        ensure_loan_schema(conn)
        entry = _checked(e, find_person)
        # By the file's name first: the property may have another name in the app by now.
        known = (i for i, s in saved_properties(conn).items() if s["name"].casefold() == entry["name"].casefold())
        instrument_id = next(known, None) or _instrument(conn, entry["name"])
        return _save(conn, instrument_id, entry), entry


def change_owners(conn: sqlite3.Connection, instrument_id: int, owners: list[tuple[str, Decimal]]) -> None:
    """Split a property loaded from a file among other owners, from its first purchase on."""
    entry = saved_properties(conn).get(instrument_id)
    if entry is None:
        raise LoanError("This property wasn't loaded from a file. Change its purchases in Holdings.")

    def person(who: object) -> str | None:
        return str(who["id"]) if isinstance(who, dict) and pan_for_id(conn, str(who["id"])) else None

    changed = {**entry, "owners": [{"person": {"id": o}, "share": f"{s:f}"} for o, s in owners]}
    with write_tx(conn):
        _save(conn, instrument_id, _checked(changed, person))


def set_property_value(conn: sqlite3.Connection, instrument_id: int, day: date, value: Decimal) -> None:
    """What the whole property is worth on a day, for all its owners. It replaces a value of that day."""
    check_amount(value, "The value")
    with write_tx(conn):
        rows = conn.execute(
            "SELECT le.id, le.event_type, le.account_id, le.trade_date, le.quantity FROM ledger_events le "
            "JOIN instruments i ON i.id = le.instrument_id AND i.kind = 'custom' "
            f"WHERE le.instrument_id = ? AND {_STANDS} ORDER BY le.trade_date, le.id",
            (instrument_id,),
        ).fetchall()
        bought = [r for r in rows if r["event_type"] in ("BUY", "OPENING_LOT")]
        if not bought:
            raise LoanError("This property isn't here any more.")
        if sum((Decimal(r["quantity"]) for r in bought), ZERO) > 1:
            raise LoanError("Its purchases aren't shares of one property, so enter each value in Holdings.")
        if not bought[0]["trade_date"] <= day.isoformat() <= today_ist().isoformat():
            raise LoanError("The date must be between the first purchase and today.")
        delete_events_detailed(
            conn,
            [int(r["id"]) for r in rows if r["event_type"] == "VALUATION" and r["trade_date"] == day.isoformat()],
            reason="Replaced by another value of the same day",
        )
        insert_manual_event(
            conn, account_id=int(bought[0]["account_id"]), instrument_id=instrument_id, event_type="VALUATION",
            trade_date=day, quantity=Decimal(1), price=custom_valuation_price(value, Decimal(1)), amount=value,
            fees=ZERO, now=datetime.now(UTC).isoformat(),
        )


def _save(conn: sqlite3.Connection, instrument_id: int, entry: Entry) -> Entry | None:
    """Make the ledger say what a checked entry does. Returns what was saved before."""
    with write_tx(conn):
        old = _from_file(conn, instrument_id)
        saved = conn.execute(
            "SELECT entry FROM property_entries WHERE instrument_id = ?", (instrument_id,)
        ).fetchone()
        before = json.loads(saved[0]) if saved and old else None
        if before == entry:
            return before
        if _by_hand(conn, instrument_id):
            raise LoanError(
                "this property has purchases or sales that were added in another way. Delete those first, "
                "or change them there and leave it out of the file."
            )
        try:
            delete_events_detailed(
                conn, old, reason="Replaced by a changed property file", confirm_shortfall=True
            )
            _add(conn, instrument_id, entry)
        except LoanError:
            raise
        except ValueError as exc:
            raise LoanError(str(exc)) from exc
        conn.execute(
            "INSERT INTO property_entries (instrument_id, entry) VALUES (?, ?) "
            "ON CONFLICT (instrument_id) DO UPDATE SET entry = excluded.entry",
            (instrument_id, json.dumps(entry, ensure_ascii=False)),
        )
        return before


def parts_come_to_less(entry: Entry) -> bool:
    """Whether the parts paid don't reach the price yet."""
    return sum((Decimal(p["amount"]) for p in entry["parts"]), ZERO) < Decimal(entry["price"])


def _checked(e: Entry, find_person: FindPerson) -> Entry:
    """The entry in one form, so that the same facts always compare equal."""
    today = today_ist()

    def money(of: Entry, name: str, what: str) -> Decimal:
        value = number_of(of, name)
        check_amount(value, what)
        return value

    def day(of: Entry) -> date:
        found = day_of(of, "date")
        if found > today:
            raise LoanError(f"{found} is in the future.")
        return found

    def payer(of: Entry) -> object:
        who = of.get("paid_by")
        if who is None:
            return None
        if (found := find_person(who)) is not None:
            return {"id": found}
        if isinstance(who, str) and who.strip():
            return who.strip()
        raise LoanError("a person it names isn't here, or more than one has that name.")

    owners = []
    for o in entries_of(e, "owners"):
        found = find_person(o.get("person"))
        if found is None:
            raise LoanError("an owner it names isn't here, or more than one has that name.")
        share = number_of(o, "share")
        if not share.is_finite() or share <= 0:
            raise LoanError("Each owner's share must be more than 0.")
        owners.append((found, share))
    if len({o for o, _ in owners}) != len(owners) or sum((s for _, s in owners), ZERO) != HUNDRED:
        raise LoanError("The owners' shares must add up to 100%, each person once.")

    price = money(e, "price", "The price")
    parts = sorted(
        ((day(p), money(p, "amount", "A part of the price"), payer(p)) for p in entries_of(e, "parts")),
        key=lambda p: (p[0], p[1]),
    )
    if not parts:
        raise LoanError("“parts” is missing: say what was paid on which day.")
    if sum((p[1] for p in parts), ZERO) > price:
        raise LoanError("The parts add up to more than the price. Put buying costs in “costs”.")
    values = {day(v): money(v, "value", "The value") for v in entries_of(e, "values")}
    if values and min(values) < parts[0][0]:
        raise LoanError("A value is from before the first part was paid.")
    return {
        "name": text_of(e, "name"),
        "price": f"{price:.2f}",
        "owners": [{"person": {"id": o}, "share": f"{s.normalize():f}"} for o, s in sorted(owners)],
        "parts": [{"date": d.isoformat(), "amount": f"{a:.2f}", "paid_by": who} for d, a, who in parts],
        "costs": [
            {
                "kind": text_of(c, "kind"), "amount": f"{money(c, 'amount', 'A cost'):.2f}",
                "date": day(c).isoformat() if c.get("date") else None, "paid_by": payer(c),
            }
            for c in entries_of(e, "costs")
        ],
        "values": [{"date": d.isoformat(), "value": f"{v:.2f}"} for d, v in sorted(values.items())],
    }


def _instrument(conn: sqlite3.Connection, name: str) -> int:
    found = conn.execute(
        "SELECT id FROM instruments WHERE kind = 'custom' AND name = ? COLLATE NOCASE", (name,)
    ).fetchall()
    if len(found) > 1:
        raise LoanError("more than one asset has this name.")
    instrument_id = (
        int(found[0][0])
        if found
        else conn.execute(
            "INSERT INTO instruments (kind, name, currency, metadata) VALUES ('custom', ?, 'INR', '{}')", (name,)
        ).lastrowid
    )
    assert instrument_id is not None
    try:
        save_asset_type(conn, instrument_id, PROPERTY)
    except ValueError as exc:
        raise LoanError(str(exc)) from exc
    return instrument_id


def _active(conn: sqlite3.Connection, instrument_id: int) -> list[tuple[int, str, dict[str, Any]]]:
    return [
        (int(r[0]), str(r[1]), json.loads(r[2] or "{}"))
        for r in conn.execute(
            f"SELECT id, event_type, detail FROM ledger_events le WHERE instrument_id = ? AND {_STANDS}",
            (instrument_id,),
        )
    ]


def _from_file(conn: sqlite3.Connection, instrument_id: int) -> list[int]:
    return [i for i, _kind, detail in _active(conn, instrument_id) if detail.get(FROM_FILE)]


def _by_hand(conn: sqlite3.Connection, instrument_id: int) -> bool:
    return any(
        kind not in ("VALUATION", "DIVIDEND") and not detail.get(FROM_FILE)
        for _i, kind, detail in _active(conn, instrument_id)
    )


def _split(amount: Decimal, shares: list[Decimal], step: Decimal = _PAISA) -> list[Decimal]:
    """An amount or units by share. The last owner's part makes it add up."""
    parts = [(amount * s / HUNDRED).quantize(step, ROUND_HALF_UP) for s in shares[:-1]]
    return [*parts, amount - sum(parts, ZERO)]


def _costs_by_part(entry: Entry) -> list[Decimal]:
    """Each cost with the first part paid on or after its day, or else with the last."""
    days = [p["date"] for p in entry["parts"]]
    totals = [ZERO] * len(days)
    for cost in entry["costs"]:
        at = next((n for n, d in enumerate(days) if cost["date"] and d >= cost["date"]), len(days) - 1)
        totals[at] += Decimal(cost["amount"])
    return totals


def _add(conn: sqlite3.Connection, instrument_id: int, entry: Entry) -> None:
    now = datetime.now(UTC).isoformat()
    price = Decimal(entry["price"])
    shares = [Decimal(o["share"]) for o in entry["owners"]]
    accounts = [_account(conn, o["person"]["id"], now) for o in entry["owners"]]

    def add(kind: str, n: int, on: str, units: Decimal, each: Decimal, amount: Decimal, fees: Decimal) -> None:
        validate_event_values(kind, units, each, amount)
        insert_manual_event(
            conn, account_id=accounts[n], instrument_id=instrument_id, event_type=kind,
            trade_date=date.fromisoformat(on), quantity=units, price=each, amount=amount, fees=fees, now=now,
            detail={FROM_FILE: True}, dedup_extra=f"{len(done)}",
        )
        done.append(kind)

    done: list[str] = []
    paid = ZERO
    held = [ZERO] * len(shares)
    for part, costs in zip(entry["parts"], _costs_by_part(entry), strict=True):
        amount = Decimal(part["amount"])
        paid += amount
        amounts, fees = _split(amount, shares), _split(costs, shares)
        # Rounded on the running total, so a property paid in full is exactly the owner's share.
        until = _split((paid / price).quantize(_UNITS, ROUND_HALF_UP), shares, _UNITS)
        for n in range(len(shares)):
            add("BUY", n, part["date"], until[n] - held[n], price, amounts[n], fees[n])
        held = until
    for v in entry["values"]:
        # The whole property's value, once: it counts for every owner.
        value = Decimal(v["value"])
        add("VALUATION", 0, v["date"], Decimal(1), custom_valuation_price(value, Decimal(1)), value, ZERO)


def _account(conn: sqlite3.Connection, pan_id: str, now: str) -> int:
    pan = pan_for_id(conn, pan_id)
    if pan is None:
        raise LoanError("an owner it names has no PAN here.")
    _parsed, row = resolve_manual_account(conn, pan=pan, inst_kind="custom", now=now)
    assert row is not None
    return int(row["id"])  # type: ignore[index]
