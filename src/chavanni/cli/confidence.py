"""`chavanni confidence`: how sure the figures are, what to settle first, and what the person confirmed."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank import store as bank_store
from chavanni.core.bank.book import load_book
from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.clock import today_ist
from chavanni.core.confidence.levels import AREAS
from chavanni.core.confidence.payload import (
    TallyPayload,
    confidence_payload,
    days_payload,
    work_payload,
)
from chavanni.core.confidence.report import day_totals, in_scope, rate_now, worklist
from chavanni.core.confidence.store import save_day
from chavanni.core.config import Config
from chavanni.core.number_format import format_inr
from chavanni.core.pans import find_person
from chavanni.core.settings import effective_staleness_days

_WHO = {"claude": "Can be checked here", "document": "Needs a document", "answer": "Needs an answer"}


def add_parser(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("confidence", help="How sure each figure is, from 1 (unknown) to 5 (proven), and what to fix first")
    p.add_argument("--below", type=int, default=4, choices=range(2, 7), help="List levels under this one (default 4)")
    p.add_argument("--area", choices=list(AREAS), help="Only one area")
    p.add_argument("--person", help="A name or id from `chavanni pans`; otherwise the family")
    p.add_argument("--limit", type=int, default=25, help="Lines of the list (default 25)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--save", action="store_true", help="Also keep today's levels, to see progress later")
    p.add_argument(
        "--said", nargs=2, action="append", metavar=("PAYMENTS", "CATEGORY"),
        help="Record that the person themself said what payments were: ids with commas between. Never for a guess",
    )


def writes(args: argparse.Namespace) -> bool:
    return bool(args.save or args.said)


def _said(conn: sqlite3.Connection, answers: list[list[str]]) -> None:
    ensure_bank_schema(conn)
    book = load_book(conn)
    by_id = book.by_id()
    new = bank_store.Decisions()
    for ids, category in answers:
        for text in ids.split(","):
            t = by_id.get(int(text)) if text.strip().isdigit() else None
            if t is None:
                raise ValueError(f"No payment has the id {text}.")
            if not cat.fits(category, t.direction):
                raise ValueError(f"Payment {t.id} can't be “{category}”.")
            if t.id in book.splits:
                raise ValueError(f"Payment {t.id} is split, so its parts have the categories.")
            new.choices[t.id] = new.confirmed[bank_store.payment_said(t.id)] = category
    bank_store.decide(conn, new)


def _row(name: str, tally: TallyPayload) -> str:
    cells = "".join(f"{format_inr(Decimal(x['amount'])):>16}" for x in tally["levels"])
    sure = "—" if tally["sure_pct"] is None else f"{tally['sure_pct']} %"
    unknown = f"  (+{tally['without_amount']} without an amount)" if tally["without_amount"] else ""
    return f"{name:30}{cells}  {sure}{unknown}"


def run(args: argparse.Namespace, conn: sqlite3.Connection, cfg: Config) -> int:
    try:
        owner = find_person(conn, args.person)[1] if args.person else None
        if args.said:
            _said(conn, args.said)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    everything, names = rate_now(conn, effective_staleness_days(conn, cfg))
    if args.save:
        save_day(conn, today_ist(), day_totals(everything))
    found = confidence_payload(everything, names, owner)
    work = worklist([r for r in in_scope(everything, owner) if args.area in (None, r.area)], args.below)
    lines = [work_payload(w, names) for w in work[: max(args.limit, 0)]]
    if args.json:
        print(json.dumps({**found, "days": days_payload(conn, owner), "work_total": len(work), "work": lines}, indent=2))
        return 0
    print(f"{'':30}{'5 Proven':>16}{'4 Documented':>16}{'3 Inferred':>16}{'2 Estimated':>16}{'1 Unknown':>16}  Sure")
    rows = [("Held and owed now", found["held"]), ("Money moved", found["moved"])]
    rows += [(f"  {a['name']}", a["tally"]) for a in found["areas"] if args.area in (None, a["area"])]
    for name, tally in rows:
        print(_row(name, tally))
    print(f"\n{len(work)} to settle, the largest doubts first:")
    for w in lines:
        amount = "amount not known" if w["amount"] is None else format_inr(Decimal(w["amount"]))
        if w["difference"]:
            amount += f", of which {format_inr(Decimal(w['difference']))} in doubt"
        print(f"{w['level']} {w['level_name']} · {w['name']} · {amount} · {w['count']} in it")
        print(f"    {w['reason']}")
        if w["who"] and w["step"]:
            print(f"    {_WHO[w['who']]}: {w['step']}")
    return 0
