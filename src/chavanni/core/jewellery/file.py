"""Jewellery as a file, for `chavanni jewellery load` and `export`. People are in it by name."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from chavanni.core.bank.book import BankBook
from chavanni.core.bank.narration import payee_key
from chavanni.core.bank.schema import now_text
from chavanni.core.jewellery.scheme import rows_named, shop_rows
from chavanni.core.jewellery.store import (
    Invoice,
    JewelleryError,
    Shop,
    load_shops,
    save_shops,
    shop_json,
    shop_of,
)
from chavanni.core.ledger.models import Ledger
from chavanni.core.pans import find_person

FORMAT = "chavanni-jewellery"
VERSION = 1


@dataclass(slots=True)
class Loaded:
    """What loading a file does, by invoice, or the problems that stop all of it."""

    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    same: int = 0
    # Whether something about a jeweller itself is new, such as how the bank names it.
    shops_changed: bool = False
    problems: list[str] = field(default_factory=list)
    # Printed figures that don't follow from each other. They are saved as they are.
    doubts: list[str] = field(default_factory=list)


def read_file(raw: bytes) -> list[dict[str, Any]]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise JewelleryError("This isn't a file of jewellery: it can't be read as JSON.") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != VERSION:
        raise JewelleryError(f'This isn\'t a file of jewellery: it needs "format": "{FORMAT}" and "version": {VERSION}.')
    shops = data.get("jewellers")
    if not isinstance(shops, list) or not all(isinstance(s, dict) for s in shops):
        raise JewelleryError("The list “jewellers” is missing from the file or damaged.")
    return shops


def export_shops(conn: sqlite3.Connection, ledger: Ledger) -> dict[str, Any]:
    labels = {p.pan_id: p.label for p in ledger.pans.values()}
    return {
        "format": FORMAT, "version": VERSION, "saved_at": now_text(),
        "jewellers": [shop_json(s, labels.get(s.person, s.person)) for s in load_shops(conn)],
    }


def _checked(conn: sqlite3.Connection, entries: list[dict[str, Any]], book: BankBook | None) -> tuple[list[Shop], list[str]]:
    shops, problems = [], []
    for e in entries:
        try:
            shops.append(shop_of(e, find_person(conn, str(e.get("person")))[1]))
        except ValueError as exc:
            problems.append(f"{e.get('name') or 'A jeweller without a name'}: {exc}")
    for shop in shops:
        rows = shop_rows(shop, book)
        for row in shop.not_instalments:
            if (found := len(rows_named(row, rows))) != 1:
                why = "more than one payment fits, so add its “last4”" if found else "the bank has no such payment to it"
                problems.append(f"{shop.name}: “not_instalments” of {row.day}: {why}.")
    for what, names in (
        ("name", [s.name for s in shops]), ("word of “payees”", [payee_key(p) for s in shops for p in s.payees])
    ):
        # Otherwise one payment would count for both.
        problems += [f"the {what} “{one}” is used {n} times." for one, n in Counter(names).items() if n > 1]
    return shops, problems


def _by_number(shops: list[Shop]) -> dict[tuple[str, str], Invoice]:
    return {(s.name, i.number): i for s in shops for i in s.invoices}


def restore_shops(
    conn: sqlite3.Connection, book: BankBook | None, entries: list[dict[str, Any]], *, apply: bool
) -> Loaded:
    """Save the file's jewellers, which are all there will be. With one problem none is saved."""
    shops, problems = _checked(conn, entries, book)
    if problems:
        return Loaded(problems=problems)
    saved = load_shops(conn)
    before, now = _by_number(saved), _by_number(shops)
    done = Loaded(
        added=[f"{number}, {i.day}" for (name, number), i in now.items() if (name, number) not in before],
        changed=[f"{key[1]}, {i.day}" for key, i in now.items() if key in before and before[key] != i],
        removed=[f"{key[1]}, {i.day}" for key, i in before.items() if key not in now],
        same=sum(before.get(key) == i for key, i in now.items()),
        doubts=[f"{number}: {doubt}" for (_name, number), i in now.items() for doubt in i.doubts],
    )
    done.shops_changed = saved != shops and not (done.added or done.changed or done.removed)
    if apply and saved != shops:
        save_shops(conn, shops)
    return done
