"""`chavanni jewellery list`, `chavanni jewellery load` and `chavanni jewellery export`."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from chavanni.core.bank.schema import bank_tables_readable
from chavanni.core.bank.summary import load_snapshot
from chavanni.core.clock import today_ist
from chavanni.core.jewellery.file import export_shops, read_file, restore_shops
from chavanni.core.jewellery.scheme import check_holding, scheme_of
from chavanni.core.jewellery.store import load_shops
from chavanni.core.ledger.engine import compute_holdings, load_ledger
from chavanni.core.permissions import write_private_file


def add_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("jewellery", help="Jewellery invoices, and the monthly scheme that paid for them")
    commands = parser.add_subparsers(dest="jewellery_cmd", required=True)
    commands.add_parser("list", help="Each purchase with its gold in 22 carat, and scheme money beside the bank")
    p_load = commands.add_parser("load", help="Read all invoices from a JSON file and say what it would save")
    p_load.add_argument("file", type=Path, help="As in docs/cli-and-mcp.md. It replaces the invoices saved before")
    p_load.add_argument("--apply", action="store_true", help="Save it; without this, nothing is changed")
    p_export = commands.add_parser("export", help="Write all invoices to a JSON file")
    p_export.add_argument("file", type=Path)
    p_export.add_argument("--overwrite", action="store_true", help="Replace the file if it exists")


def run(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    try:
        if args.jewellery_cmd == "load":
            return _load(args.file.expanduser(), conn, apply=args.apply)
        if args.jewellery_cmd == "export":
            return _export(args.file.expanduser(), conn, overwrite=args.overwrite)
        return _list(conn)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _load(path: Path, conn: sqlite3.Connection, *, apply: bool) -> int:
    ledger = load_ledger(conn, as_of=today_ist())
    book = load_snapshot(conn, ledger).book if bank_tables_readable(conn) else None
    done = restore_shops(conn, book, read_file(path.read_bytes()), apply=apply)
    if done.problems:
        for problem in done.problems:
            print(f"NOT SAVED: {problem}", file=sys.stderr)
        print("Nothing was changed.", file=sys.stderr)
        return 1
    verb = "" if apply else "would be "
    for what, invoices in (("added", done.added), ("changed", done.changed), ("removed", done.removed)):
        for one in invoices:
            print(f"{verb}{what}: {one}")
    if done.shops_changed:
        print(f"{verb}changed: what is said about a jeweller")
    print(f"Already here: {done.same}")
    for doubt in done.doubts:
        print(f"CHECK: {doubt}")
    if not apply:
        print("Nothing was changed. Add --apply to save.")
    return 0


def _export(path: Path, conn: sqlite3.Connection, *, overwrite: bool) -> int:
    if path.exists() and not overwrite:
        raise ValueError(f"{path} is already there. Add --overwrite to replace it.")
    data = export_shops(conn, load_ledger(conn, as_of=today_ist()))
    write_private_file(path, json.dumps(data, ensure_ascii=False, indent=1).encode())
    print(f"Saved {len(data['jewellers'])} jewellers to {path}. It has names and amounts in plain text.")
    return 0


def _list(conn: sqlite3.Connection) -> int:
    ledger = load_ledger(conn, as_of=today_ist())
    book = load_snapshot(conn, ledger).book if bank_tables_readable(conn) else None
    for shop in load_shops(conn):
        print(shop.name)
        for i in shop.invoices:
            print(f"  {i.day}  paid {i.total:.2f}  gold {i.gold:.2f}  {i.grams_22:.3f} g in 22 carat  ({i.number})")
            for said in i.said_paid:
                print(f"    {said.amount:.2f} paid by {said.by}, you said; the invoice says {said.instead_of}")
            for doubt in i.doubts:
                print(f"    CHECK: {doubt}")
        print(f"  In all: paid {sum(i.total for i in shop.invoices):.2f}")
        for use in (scheme := scheme_of(shop, book)).uses:
            paid, short = ("—" if v is None else f"{v:.2f}" for v in (use.paid, use.difference))
            rest = "".join(f", plus {amount:.2f} by {way}" for way, amount in use.rest)
            print(f"  Scheme, {use.invoices[-1].day}: used {use.used:.2f}, from the bank {paid}, difference {short}{rest}")
        if scheme.waiting:
            print(f"  Paid in since, not used yet: {sum(t.moved for t in scheme.waiting):.2f}")
        pan = next((p.pan for p in ledger.pans.values() if p.pan_id == shop.person), None)
        check = check_holding(shop, compute_holdings(ledger, pan=pan) if pan else [])
        print(f"  Gold: {check.grams:.4f} g in 22 carat, for {check.cost:.2f} with all that was paid")
        if not check.same:
            held, cost = ("—" if v is None else f"{v:f}" for v in (check.held_grams, check.held_cost))
            print(f"  WARNING: “{shop.holding}” in your holdings has {held} g for {cost}")
    return 0
