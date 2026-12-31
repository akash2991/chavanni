"""Cash entries as a file: written by `cash export`, or by hand for `cash load`.

No database id is in it, as those are new after a rebuild. A record in the app is named by what it
says of itself, as `records.py` has it, and a person by their name.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Any

from chavanni.core.bank.schema import now_text
from chavanni.core.cash_jar.jar import fill_jar, mark
from chavanni.core.cash_jar.records import GoneError, Sources, is_payment, kind_of
from chavanni.core.cash_jar.store import (
    ASIDE,
    IN,
    OUT,
    REST,
    UNSURE,
    CashJarError,
    Entry,
    load_entries,
    save_entries,
)
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.cash_in_hand import set_cash_in_hand
from chavanni.core.ledger.models import ZERO
from chavanni.core.loans.entries import day_of, entries_of, number_of, text_of
from chavanni.core.loans.store import LoanError, check_amount

FORMAT = "chavanni-cash"
VERSION = 1
IN_HAND = "in_hand"
_LISTS = (IN, OUT, ASIDE)
_FIELDS = {
    "id", "what", "group", "record", "part", "less", "amount", "date", "person", "only_said", "unsure", "note",
}


@dataclass(frozen=True, slots=True)
class Counted:
    """The cash someone has in hand on a day. It is kept in the ledger, as when it is entered in the app."""

    pan_id: str
    day: date
    amount: Decimal
    # The asset their cash is already saved under.
    instrument_id: int | None = None


@dataclass(slots=True)
class Loaded:
    """What loading a file does, by entry, or the problems that stop all of it."""

    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    # Counts of cash in hand that would be entered in the ledger.
    counted: list[Counted] = field(default_factory=list)
    same: int = 0
    problems: list[str] = field(default_factory=list)


def read_file(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CashJarError("This isn't a file of cash entries: it can't be read as JSON.") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != VERSION:
        raise CashJarError(f'This isn\'t a file of cash entries: it needs "format": "{FORMAT}" and "version": {VERSION}.')
    data.setdefault(ASIDE, [])
    for name in _LISTS:
        if not isinstance(data.get(name), list) or not all(isinstance(e, dict) for e in data[name]):
            raise CashJarError(f"The list “{name}” is missing from the file or damaged.")
    if not isinstance(data.setdefault(IN_HAND, []), list) or not all(isinstance(e, dict) for e in data[IN_HAND]):
        raise CashJarError(f"The list “{IN_HAND}” is damaged.")
    return data


def export_entries(of: Sources) -> dict[str, Any]:
    entries = load_entries(of.conn)
    return {
        "format": FORMAT, "version": VERSION, "saved_at": now_text(),
        IN_HAND: [
            {"person": of.ledger.pans[pan].label, "date": day.isoformat(), "amount": f"{amount:.2f}"}
            for pan, day, amount in _in_hand(of)
        ],
        **{way: [_named(of, e) for e in entries if e.direction == way] for way in _LISTS},
    }


def _in_hand(of: Sources) -> list[tuple[str, date, Decimal]]:
    """The last count of each person's cash, all of theirs together."""
    pans = dict.fromkeys(c.owner_pan for c in of.ledger.cash_in_hand if c.owner_pan)
    own = {pan: [c for c in of.ledger.cash_in_hand if c.owner_pan == pan] for pan in pans}
    return [
        (pan, max(c.as_of for c in cash), sum((c.balance or ZERO for c in cash), ZERO))
        for pan, cash in own.items() if all(c.balance is not None for c in cash)
    ]


def _counted(of: Sources, e: dict[str, Any]) -> Counted | None:
    """A count to enter, or None when the ledger has it already."""
    person = of.person(e.get("person"))
    if person is None:
        raise CashJarError("the person it names isn't here, or more than one has that name.")
    amount, day = number_of(e, "amount"), day_of(e, "date")
    check_amount(amount, "The amount", zero=True)
    if day > today_ist():
        raise CashJarError("its “date” is in the future.")
    pan = next(p.pan for p in of.ledger.pans.values() if p.pan_id == person)
    cash = [c for c in of.ledger.cash_in_hand if c.owner_pan == pan]
    if cash and max(c.as_of for c in cash) > day:
        raise CashJarError("this person's cash was counted on a later day. Put that count in the file.")
    if cash and max(c.as_of for c in cash) == day and sum((c.balance or ZERO for c in cash), ZERO) == amount:
        return None
    if len(cash) > 1:
        raise CashJarError("this person has several kinds of cash in hand. Enter the new amount in the app.")
    return Counted(person, day, amount, cash[0].instrument_id if cash else None)


def _named(of: Sources, e: Entry) -> dict[str, Any]:
    try:
        record = e.record and kind_of(e.record).name(of, e.record)
    except (GoneError, KeyError) as exc:
        raise CashJarError(f"“{e.id}” points to a record that isn't here any more. Correct or remove it first.") from exc
    out = {
        "id": e.id, "what": e.what, "group": e.group, "record": record,
        "part": f"{e.part:.2f}" if isinstance(e.part, Decimal) else e.part,
        "less": [{"what": what, "amount": f"{amount:.2f}"} for what, amount in e.less],
        "amount": None if e.amount is None else f"{e.amount:.2f}", "date": e.day and e.day.isoformat(),
        "person": of.label(e.person) or e.person, "only_said": e.only_said, "unsure": dict(e.unsure), "note": e.note,
    }
    return {k: v for k, v in out.items() if v not in (None, "", [], {}, False)}


def load_file(of: Sources, data: dict[str, Any]) -> tuple[list[Entry], Loaded]:
    """The file's entries, which are all there will be, and what saving them would change.

    With a problem in any of them none should be saved: without it, the rest would show a false balance.
    """
    done = Loaded()
    entries: list[Entry] = []
    for way in _LISTS:
        for n, e in enumerate(data[way], 1):
            try:
                entries.append(_checked(of, way, e))
            except (CashJarError, LoanError, GoneError) as exc:
                done.problems.append(f"{way} {n} ({e.get('id') or 'no id'}): {exc}")
    for n, e in enumerate(data[IN_HAND], 1):
        try:
            if (count := _counted(of, e)) is not None:
                done.counted.append(count)
        except (CashJarError, LoanError) as exc:
            done.problems.append(f"{IN_HAND} {n}: {exc}")
    if not done.problems:
        done.problems = _together(entries)
    if not done.problems:
        done.problems = [
            f"{line.entry.direction} ({line.entry.id}): {' '.join(line.problems)}"
            for line in fill_jar(of, entries).lines if line.amount is None
        ]
    before = {e.id: e for e in load_entries(of.conn)}
    for entry in entries:
        old = before.pop(entry.id, None)
        if old == entry:
            done.same += 1
        else:
            (done.changed if old else done.added).append(entry.id)
    done.removed = list(before)
    return entries, done


def _checked(of: Sources, way: str, e: dict[str, Any]) -> Entry:
    if strange := set(e) - _FIELDS:
        raise CashJarError(f"it has fields this version doesn't know: {', '.join(sorted(strange))}.")

    def money(value: dict[str, Any], name: str) -> Decimal:
        found = number_of(value, name)
        check_amount(found, "The amount")
        return found

    day = day_of(e, "date") if e.get("date") is not None else None
    if day and day > today_ist():
        raise CashJarError("its “date” is in the future.")
    person = of.person(e["person"]) if e.get("person") else None
    if e.get("person") and person is None:
        raise CashJarError("the person it names isn't here, or more than one has that name.")
    unsure = e.get("unsure") or {}
    if not isinstance(unsure, dict) or set(unsure) - set(UNSURE) or not all(isinstance(v, str) for v in unsure.values()):
        raise CashJarError(f"“unsure” says why one of these isn't confirmed: {', '.join(UNSURE)}.")
    entry = Entry(
        id=text_of(e, "id"), direction=way, what=str(e.get("what") or "").strip(), group=str(e.get("group") or "").strip(),
        part=REST if e.get("part") == REST else money(e, "part") if e.get("part") is not None else None,
        less=tuple((text_of(x, "what"), money(x, "amount")) for x in entries_of(e, "less")),
        amount=money(e, "amount") if e.get("amount") is not None else None, day=day, person=person,
        only_said=e.get("only_said") is True, unsure=unsure, note=str(e.get("note") or "").strip(),
    )
    if way == ASIDE and (not is_payment(e.get("record")) or entry.part is not None or entry.less):
        raise CashJarError("only a whole bank payment can be left aside.")
    return _own(entry) if e.get("record") is None else _linked(of, entry, e["record"])


def _own(entry: Entry) -> Entry:
    if entry.part is not None or entry.less:
        raise CashJarError("“part” and “less” are only for an entry with a “record”.")
    if not entry.what or entry.person is None or entry.amount is None:
        raise CashJarError("without a “record” it needs “what”, “person” and “amount”.")
    return entry


def _linked(of: Sources, entry: Entry, named: object) -> Entry:
    if not isinstance(named, dict):
        raise CashJarError("its “record” is damaged.")
    if entry.amount is not None or entry.day is not None:
        raise CashJarError("it takes its amount and date from its record, so it can't have its own.")
    kind = kind_of(named)
    record = kind.find(of, entry.direction, named)
    found = kind.read(of, entry.direction, record)
    if found.owner_id and entry.person not in (None, found.owner_id):
        raise CashJarError("its record is another person's.")
    return replace(entry, record=record, seen=mark(found.amount, found.day))


def _together(entries: list[Entry]) -> list[str]:
    """What is wrong between entries that are right by themselves."""
    problems = [f"the id “{name}” is used {n} times." for name, n in Counter(e.id for e in entries).items() if n > 1]
    records = Counter(str(e.record) for e in entries if e.record is not None)
    whole = {str(e.record) for e in entries if e.record is not None and e.part is None}
    rests = Counter(str(e.record) for e in entries if e.part == REST)
    for e in entries:
        key = str(e.record)
        if e.record is not None and ((records[key] > 1 and key in whole) or rests[key] > 1):
            problems.append(f"“{e.id}”: its record is counted by another entry too. Give each its own “part”.")
    return problems


def restore_entries(of: Sources, data: dict[str, Any], *, apply: bool) -> Loaded:
    entries, done = load_file(of, data)
    if apply and not done.problems:
        with write_tx(of.conn):
            save_entries(of.conn, entries)
            for c in done.counted:
                set_cash_in_hand(of.conn, c.pan_id, c.day, c.amount, c.instrument_id)
    return done


def movable(entry: Entry) -> bool:
    """Whether the screen can take it back: nothing was said that only a file can say again."""
    plain = Entry(
        id=entry.id, direction=entry.direction, record=entry.record, seen=entry.seen,
        note=entry.note if entry.direction == ASIDE else "",
    )
    return entry == plain and is_payment(entry.record)


def set_bank_row(conn: sqlite3.Connection, of: Sources, txn_id: int, direction: str | None, note: str = "") -> None:
    """Put a cash row of the bank in the jar, or leave it aside. None takes that back."""
    with write_tx(conn):
        entries = load_entries(conn)
        record = {"payment": txn_id}
        found = next((e for e in entries if e.record == record), None)
        if found is not None and not movable(found):
            raise CashJarError("More is said about this cash than its bank row. Change the file and load it again.")
        entries = [e for e in entries if e is not found]
        if direction is not None:
            read = kind_of(record).read(of, direction, record)
            entries.append(
                Entry(
                    id=f"bank-{read.day}-{txn_id}", direction=direction, record=record, note=note.strip(),
                    seen=mark(read.amount, read.day),
                )
            )
        save_entries(conn, entries)
