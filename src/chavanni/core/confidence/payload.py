"""The levels as the web app and `chavanni confidence --json` both give them."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Mapping
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import TypedDict

from chavanni.core.bank.display import masked
from chavanni.core.confidence.levels import (
    AREAS,
    LABELS,
    MEANINGS,
    MONEY_MOVED,
    NET_WORTH,
    Level,
    Rated,
)
from chavanni.core.confidence.report import Tally, Work, by_area, held_now, in_scope, money_moved
from chavanni.core.confidence.store import load_days
from chavanni.core.rounding import to_paisa

# One line of the worklist names a few of its things; the rest are on the page it links to.
_EXAMPLES = 5


class LevelPayload(TypedDict):
    level: int
    name: str
    meaning: str
    count: int
    amount: str


class TallyPayload(TypedDict):
    count: int
    # None when nothing in it has a known amount.
    amount: str | None
    # Shares of the money, in percent; None without any money.
    sure_pct: str | None
    unsure_pct: str | None
    # Things whose amount nobody knows: in `count`, in no amount.
    without_amount: int
    levels: list[LevelPayload]


class AreaPayload(TypedDict):
    area: str
    name: str
    tally: TallyPayload


class PersonPayload(TypedDict):
    owner_id: str
    name: str
    held: TallyPayload
    moved: TallyPayload


class YearPayload(TypedDict):
    fy: str
    moved: TallyPayload


class ConfidencePayload(TypedDict):
    held: TallyPayload
    moved: TallyPayload
    areas: list[AreaPayload]
    people: list[PersonPayload]
    years: list[YearPayload]


class DayPayload(TypedDict):
    day: str
    held_sure_pct: str | None
    moved_sure_pct: str | None


class ExamplePayload(TypedDict):
    name: str
    person: str
    day: str | None
    amount: str | None


class WorkPayload(TypedDict):
    key: str
    area: str
    name: str
    level: int
    level_name: str
    count: int
    amount: str | None
    # How far the sources are apart, when only that much is in doubt.
    difference: str | None
    without_amount: int
    # The part that holds most of the money back.
    part: str
    reason: str
    sources: list[str]
    # Who can raise it: "claude", "document" or "answer".
    who: str | None
    step: str | None
    link: str
    examples: list[ExamplePayload]
    # Set when a yes says that all these payments are of the category they have now.
    confirm_txn_ids: list[int]
    confirm_category: str | None


def _money(value: Decimal) -> str:
    return f"{to_paisa(value):.2f}"


def _percent(value: Decimal | None, rounding: str) -> str | None:
    return None if value is None else str(value.quantize(Decimal("0.1"), rounding=rounding))


def tally_payload(t: Tally) -> TallyPayload:
    count = sum(t.counts.values())
    return {
        "count": count,
        "amount": None if count and count == t.without_amount else _money(t.total),
        # So that 100 % and 0 % are only said when nothing is left.
        "sure_pct": _percent(t.sure, ROUND_FLOOR),
        "unsure_pct": _percent(t.unsure, ROUND_CEILING),
        "without_amount": t.without_amount,
        "levels": [
            {
                "level": int(x), "name": LABELS[x], "meaning": MEANINGS[x], "count": t.counts[x],
                "amount": _money(t.amounts[x]),
            }
            for x in sorted(Level, reverse=True)
        ],
    }


def confidence_payload(
    rated: list[Rated], people: Mapping[str, str], owner_id: str | None = None
) -> ConfidencePayload:
    """`rated` for the family, already of the days asked for; `people` are ids and names, in order."""
    mine = in_scope(rated, owner_id)
    years = sorted({r.fy for r in mine if r.fy}, reverse=True)
    moved = [(fy, money_moved(r for r in mine if r.fy == fy)) for fy in years]
    return {
        "held": tally_payload(held_now(mine)),
        "moved": tally_payload(money_moved(mine)),
        "areas": [
            {"area": area, "name": AREAS[area], "tally": tally_payload(t)} for area, t in by_area(mine).items()
        ],
        "people": [
            {
                "owner_id": i, "name": masked(name), "held": tally_payload(held_now(own)),
                "moved": tally_payload(money_moved(own)),
            }
            for i, name in people.items() if (own := in_scope(rated, i))
        ],
        "years": [{"fy": fy, "moved": tally_payload(t)} for fy, t in moved if t.total],
    }


def days_payload(conn: sqlite3.Connection, owner_id: str | None = None) -> list[DayPayload]:
    """The share of the money at the two best levels, on each day it was saved."""
    held = load_days(conn, (NET_WORTH,), owner_id)
    moved = load_days(conn, MONEY_MOVED, owner_id)

    def sure(day: str, saved: dict[str, dict[Level, Decimal]]) -> str | None:
        t = Tally()
        t.amounts.update(saved.get(day, {}))
        return _percent(t.sure, ROUND_FLOOR)

    return [
        {"day": day, "held_sure_pct": sure(day, held), "moved_sure_pct": sure(day, moved)}
        for day in sorted(held.keys() | moved.keys())
    ]


def work_payload(work: Work, people: Mapping[str, str]) -> WorkPayload:
    lowest = work.lowest
    largest = sorted(work.items, key=lambda r: -abs(r.stake or 0))
    # A yes is about one category: with several, each payment needs its own look.
    payees = {r.payee for r in work.items}
    payee = next(iter(payees)) if len(payees) == 1 else None
    can_confirm = payee is not None and work.level > Level.UNKNOWN and lowest.step is not None and not any(
        p.level is Level.UNKNOWN for r in work.items for p in r.parts
    )
    return {
        # The key itself can have a payee's full name or UPI id.
        "key": hashlib.blake2b(f"{work.area}:{work.key}:{work.level}".encode(), digest_size=8).hexdigest(),
        "area": work.area,
        "name": masked(work.name),
        "level": int(work.level),
        "level_name": LABELS[work.level],
        "count": len(work.items),
        "amount": None if work.amount is None else _money(work.amount),
        "difference": None if work.stake in (None, work.amount) else _money(work.stake),
        "without_amount": work.without_amount,
        "part": lowest.name,
        "reason": masked(lowest.reason),
        "sources": [masked(s) for s in lowest.sources],
        "who": lowest.step and lowest.step.who,
        "step": lowest.step and masked(lowest.step.text),
        "link": largest[0].link,
        "examples": [
            {
                "name": masked(r.name), "person": masked(people.get(r.owner_id, "")), "day": r.day or None,
                "amount": None if r.amount is None else _money(abs(r.amount)),
            }
            for r in largest[:_EXAMPLES]
        ],
        "confirm_txn_ids": [r.txn_ids[0] for r in work.items] if can_confirm else [],
        "confirm_category": payee[2] if can_confirm and payee else None,
    }

