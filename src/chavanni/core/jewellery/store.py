"""A jeweller's invoices, in this fork's own table, in the words of the file they come from.

Kept apart from the numbered migrations like `core/cash_jar/store.py`: its own version, made the first
time something is saved. The gold is an ordinary holding and the instalments are bank rows, so neither
is held here a second time: a shop only names them.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from chavanni.core.bank.narration import payee_key
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.metals import in_22_carat
from chavanni.core.ledger.models import ZERO

_VERSION = 1

SCHEME = "scheme"
OLD_GOLD = "old_gold"
VOUCHER = "voucher"
CASH = "cash"
CARD = "card"
_ROUND_OFF = "round_off"
PAID_BY = (SCHEME, CARD, CASH, OLD_GOLD, VOUCHER, _ROUND_OFF)
DIAMOND = "diamond"
STONES = (DIAMOND, "other")

# Jewellers round each line, so an invoice can miss its own total by a little.
_ROUNDING = Decimal(1)
# The sum that was paid is often rounded off too, and not every invoice prints by how much.
_PAID_ROUNDING = Decimal(10)
# Grams of 22 carat are kept to this on each invoice, as in the holding.
GRAMS = Decimal("0.0001")
# Tax on jewellery: GST on gold, stones and making charges together.
TAX = Decimal("0.03")
# What a printed figure may miss the rule by.
_PAISE = Decimal("0.05")

Json = dict[str, Any]


class JewelleryError(ValueError):
    """What was given can't be saved, in words for the person."""


@dataclass(frozen=True, slots=True)
class Stones:
    kind: str
    value: Decimal
    carats: Decimal | None = None


@dataclass(frozen=True, slots=True)
class Item:
    what: str
    pieces: int
    # Net, without the stones. None for a thing that isn't gold.
    grams: Decimal | None
    # None when the paper doesn't print the purity.
    carat: Decimal | None
    # The price of a gram of this purity that day, as printed.
    rate: Decimal | None
    gold: Decimal
    printed_making: Decimal
    discount: Decimal
    stones: tuple[Stones, ...]
    # The price of a thing that isn't gold.
    other: Decimal

    @property
    def grams_22(self) -> Decimal | None:
        """None when it isn't gold, or its purity isn't known."""
        return None if self.grams is None or self.carat is None else in_22_carat(self.grams, self.carat)

    @property
    def making(self) -> Decimal:
        """After the discount."""
        return self.printed_making - self.discount

    def stones_of(self, kind: str) -> Decimal:
        return sum((s.value for s in self.stones if s.kind == kind), ZERO)

    @property
    def price(self) -> Decimal:
        """Before tax."""
        return self.gold + self.making + sum((s.value for s in self.stones), ZERO) + self.other


@dataclass(frozen=True, slots=True)
class SaidPaid:
    """How the person says a part was really paid, in place of what the invoice prints."""

    by: str
    amount: Decimal
    instead_of: str


@dataclass(frozen=True, slots=True)
class Invoice:
    number: str
    day: date
    total: Decimal
    # GST as printed, both halves.
    gst: Decimal
    items: tuple[Item, ...]
    # How it was paid, of PAID_BY, as printed.
    paid: tuple[tuple[str, Decimal], ...]
    note: str = ""
    # What may explain the scheme money the bank doesn't show. Nobody has proved it.
    scheme_note: str = ""
    said_paid: tuple[SaidPaid, ...] = ()

    def printed_by(self, how: str) -> Decimal:
        return sum((amount for way, amount in self.paid if way == how), ZERO)

    def said_instead_of(self, how: str) -> Decimal:
        return sum((s.amount for s in self.said_paid if s.instead_of == how), ZERO)

    def paid_by(self, how: str) -> Decimal:
        """As printed, unless the person said otherwise."""
        return self.printed_by(how) - self.said_instead_of(how) + sum((s.amount for s in self.said_paid if s.by == how), ZERO)

    @property
    def gold(self) -> Decimal:
        return sum((i.gold for i in self.items), ZERO)

    @property
    def grams_22(self) -> Decimal:
        return sum((i.grams_22 or ZERO for i in self.items), ZERO).quantize(GRAMS)

    @property
    def price(self) -> Decimal:
        """Before tax."""
        return sum((i.price for i in self.items), ZERO)

    @property
    def tax(self) -> Decimal:
        """GST with the paisa or two the jeweller rounded off, so that the parts come to the total."""
        return self.total - self.price

    @property
    def doubts(self) -> list[str]:
        """Where the printed figures don't follow the rule: gold is its rate times its weight, and tax is 3% of all else."""
        found = [
            f"{i.what}: {i.grams:f} g at {i.rate:f} is {i.grams * i.rate:.2f}, not {i.gold:.2f}"
            for i in self.items if i.rate is not None and i.grams is not None and abs(i.grams * i.rate - i.gold) > _PAISE
        ]
        if abs(self.price * TAX - self.gst) > _PAISE:
            found.append(f"3% of {self.price:.2f} is {self.price * TAX:.2f}, but the tax is {self.gst:.2f}")
        if abs(self.tax - self.gst) > _PAISE:
            found.append(f"{self.price:.2f} and tax of {self.gst:.2f} don't come to {self.total:.2f}")
        return found


@dataclass(frozen=True, slots=True)
class ShopRow:
    """A payment to the jeweller that wasn't an instalment, by what the bank says of it."""

    day: date
    amount: Decimal
    last4: str = ""


@dataclass(frozen=True, slots=True)
class Shop:
    name: str
    # A `pan_id`: whose jewellery and scheme it is, whoever paid.
    person: str
    # The name of the holding that has this gold.
    holding: str
    # Words by which the bank's text names the jeweller. Empty without a scheme.
    payees: tuple[str, ...]
    not_instalments: tuple[ShopRow, ...]
    invoices: tuple[Invoice, ...]


def _fields(e: object, what: str, needed: set[str], optional: set[str]) -> Json:
    if not isinstance(e, dict):
        raise JewelleryError(f"{what} is damaged.")
    if missing := needed - set(e):
        raise JewelleryError(f"{what} needs {', '.join(f'“{n}”' for n in sorted(missing))}.")
    if strange := set(e) - needed - optional:
        raise JewelleryError(f"{what} has fields this version doesn't know: {', '.join(sorted(strange))}.")
    return e


def _list(e: Json, name: str, what: str) -> list[Any]:
    value = e.get(name, [])
    if not isinstance(value, list):
        raise JewelleryError(f"{what}: “{name}” must be a list.")
    return value


def _text(e: Json, name: str, what: str, *, empty: bool = False) -> str:
    value = e.get(name, "")
    if not isinstance(value, str) or not (value.strip() or empty):
        raise JewelleryError(f"{what}: “{name}” is missing.")
    return value.strip()


def _number(e: Json, name: str, what: str, *, below_zero: bool = False) -> Decimal:
    value = e.get(name, "0")
    # A JSON number with decimals is read as a binary float, which can't hold every amount.
    try:
        found = Decimal(value) if isinstance(value, str) else None
    except InvalidOperation:
        found = None
    if found is None or not found.is_finite() or (found < 0 and not below_zero):
        raise JewelleryError(f'{what}: “{name}” must be a number in quotes, such as "1500.50".')
    return found


def _day(e: Json, name: str, what: str) -> date:
    try:
        found = date.fromisoformat(str(e[name]))
    except ValueError as exc:
        raise JewelleryError(f"{what}: “{name}” isn't a date such as 2026-04-30.") from exc
    if found > today_ist():
        raise JewelleryError(f"{what}: “{name}” is in the future.")
    return found


def _item(e: object, where: str) -> Item:
    e = _fields(e, where, {"what"}, {"pieces", "grams", "carat", "rate", "gold", "making", "discount", "stones", "other"})
    what = _text(e, "what", where)
    where = f"{where} ({what})"
    pieces = e.get("pieces", 1)
    if not isinstance(pieces, int) or isinstance(pieces, bool) or pieces < 1:
        raise JewelleryError(f"{where}: “pieces” must be a whole number.")
    carat = _number(e, "carat", where) if e.get("carat") is not None else None
    if carat is not None and not 0 < carat <= 24:
        raise JewelleryError(f"{where}: “carat” must be 24 or less.")
    stones = []
    for raw in _list(e, "stones", where):
        s = _fields(raw, f"{where}: a stone", {"kind", "value"}, {"carats"})
        if s["kind"] not in STONES:
            raise JewelleryError(f"{where}: the “kind” of a stone is one of {', '.join(STONES)}.")
        stones.append(Stones(s["kind"], _number(s, "value", where), _number(s, "carats", where) if "carats" in s else None))
    item = Item(
        what, pieces, _number(e, "grams", where) if "grams" in e else None, carat,
        _number(e, "rate", where) if "rate" in e else None, _number(e, "gold", where), _number(e, "making", where),
        _number(e, "discount", where), tuple(stones), _number(e, "other", where),
    )
    if item.grams is None and (item.gold or item.carat):
        raise JewelleryError(f"{where}: gold needs its “grams”.")
    if item.gold and item.carat is None:
        raise JewelleryError(f"{where}: gold that was paid for needs its “carat”.")
    return item


def _said_paid(e: object, where: str) -> SaidPaid:
    what = f"{where}: a payment in “said_paid”"
    e = _fields(e, what, {"by", "amount", "instead_of"}, set())
    ways = [way for way in PAID_BY if way != _ROUND_OFF]
    if e["by"] not in ways or e["instead_of"] not in ways or e["by"] == e["instead_of"]:
        raise JewelleryError(f"{what}: “by” and “instead_of” are two different ones of {', '.join(ways)}.")
    said = SaidPaid(e["by"], _number(e, "amount", what), e["instead_of"])
    if not said.amount:
        raise JewelleryError(f"{what}: “amount” must be above 0.")
    return said


def _invoice(e: object, where: str) -> Invoice:
    e = _fields(e, where, {"number", "date", "total", "gst", "items", "paid"}, {"note", "scheme_note", "said_paid"})
    number = _text(e, "number", where)
    where = f"invoice {number}"
    paid = []
    for raw in _list(e, "paid", where):
        p = _fields(raw, f"{where}: a payment", {"by", "amount"}, set())
        if p["by"] not in PAID_BY:
            raise JewelleryError(f"{where}: “by” is one of {', '.join(PAID_BY)}.")
        paid.append((p["by"], _number(p, "amount", where, below_zero=p["by"] == "round_off")))
    invoice = Invoice(
        number, _day(e, "date", where), _number(e, "total", where), _number(e, "gst", where),
        tuple(_item(i, f"{where}, item {n}") for n, i in enumerate(_list(e, "items", where), 1)), tuple(paid),
        _text(e, "note", where, empty=True), _text(e, "scheme_note", where, empty=True),
        tuple(_said_paid(s, where) for s in _list(e, "said_paid", where)),
    )
    for way in {s.instead_of for s in invoice.said_paid}:
        if (said := invoice.said_instead_of(way)) > (printed := invoice.printed_by(way)):
            raise JewelleryError(f"{where}: “said_paid” has {said:.2f} instead of “{way}”, which the invoice prints as {printed:.2f}.")
    if abs(invoice.tax - invoice.gst) > _ROUNDING:
        raise JewelleryError(f"{where}: its items and GST don't come to its total.")
    if abs(sum((amount for _by, amount in paid), ZERO) - invoice.total) > _PAID_ROUNDING:
        raise JewelleryError(f"{where}: what was paid doesn't come to its total.")
    return invoice


def shop_of(e: object, person: str) -> Shop:
    """A shop as a file or the table has it. Raises JewelleryError for the first thing that is wrong."""
    e = _fields(e, "A jeweller", {"name", "person", "holding", "invoices"}, {"payees", "not_instalments"})
    name = _text(e, "name", "A jeweller")
    payees = _list(e, "payees", name)
    if any(not isinstance(p, str) or len(payee_key(p)) < 4 for p in payees):
        raise JewelleryError(f"{name}: each of “payees” must be a word of the bank's text, of 4 letters or more.")
    others = []
    for raw in _list(e, "not_instalments", name):
        row = _fields(raw, f"{name}: a payment in “not_instalments”", {"date", "amount"}, {"last4"})
        others.append(ShopRow(_day(row, "date", name), _number(row, "amount", name), _text(row, "last4", name, empty=True)))
    invoices = [_invoice(i, f"invoice {n}") for n, i in enumerate(_list(e, "invoices", name), 1)]
    if twice := [number for number, n in Counter(i.number for i in invoices).items() if n > 1]:
        raise JewelleryError(f"{name}: invoice {twice[0]} is in the file twice.")
    return Shop(
        name, person, _text(e, "holding", name), tuple(p.strip() for p in payees), tuple(others),
        tuple(sorted(invoices, key=lambda i: (i.day, i.number))),
    )


def shop_json(shop: Shop, person: str) -> Json:
    """What `shop_of` reads, with the person as the file or the table names them."""

    def said(e: Mapping[str, Any]) -> Json:
        return {k: f"{v:f}" if isinstance(v, Decimal) else v for k, v in e.items() if v not in (None, "", [], ZERO)}

    def item(i: Item) -> Json:
        stones = [said({"kind": s.kind, "carats": s.carats}) | {"value": f"{s.value:f}"} for s in i.stones]
        grams = {} if i.grams is None else {"grams": f"{i.grams:f}"}
        prices = {"rate": i.rate, "gold": i.gold, "making": i.printed_making, "discount": i.discount}
        return said({"what": i.what, "pieces": i.pieces, "carat": i.carat, **prices, "stones": stones, "other": i.other}) | grams

    return {
        "name": shop.name, "person": person, "holding": shop.holding, "payees": list(shop.payees),
        "not_instalments": [said({"date": r.day.isoformat(), "amount": r.amount, "last4": r.last4}) for r in shop.not_instalments],
        "invoices": [
            {
                "number": i.number, "date": i.day.isoformat(), "total": f"{i.total:f}", "gst": f"{i.gst:f}",
                "items": [item(x) for x in i.items], "paid": [{"by": by, "amount": f"{amount:f}"} for by, amount in i.paid],
                **said({
                    "note": i.note, "scheme_note": i.scheme_note,
                    "said_paid": [said({"by": s.by, "amount": s.amount, "instead_of": s.instead_of}) for s in i.said_paid],
                }),
            }
            for i in shop.invoices
        ],
    }


def _version(conn: sqlite3.Connection) -> int:
    found = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'jewellery_meta'").fetchone()
    version = int(conn.execute("SELECT version FROM jewellery_meta").fetchone()[0]) if found else 0
    if version > _VERSION:
        raise JewelleryError("The jewellery was saved by a newer version of Chavanni. Upgrade Chavanni to open it.")
    return version


def load_shops(conn: sqlite3.Connection) -> list[Shop]:
    if not _version(conn):
        return []
    rows = [json.loads(r[0]) for r in conn.execute("SELECT shop FROM jewellery_shops ORDER BY position")]
    return [shop_of(e, e["person"]) for e in rows]


def save_shops(conn: sqlite3.Connection, shops: Iterable[Shop]) -> None:
    """All of them, in place of those saved before."""
    with write_tx(conn):
        if not _version(conn):
            conn.execute("CREATE TABLE jewellery_meta (version INTEGER NOT NULL) STRICT")
            conn.execute("INSERT INTO jewellery_meta VALUES (?)", (_VERSION,))
            conn.execute(
                "CREATE TABLE jewellery_shops (position INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, "
                "shop TEXT NOT NULL, saved_at TEXT NOT NULL) STRICT"
            )
        now = datetime.now(UTC).isoformat()
        conn.execute("DELETE FROM jewellery_shops")
        conn.executemany(
            "INSERT INTO jewellery_shops VALUES (?, ?, ?, ?)",
            [(n, s.name, json.dumps(shop_json(s, s.person), ensure_ascii=False), now) for n, s in enumerate(shops)],
        )
