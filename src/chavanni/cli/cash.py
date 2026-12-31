"""`chavanni cash list`, `chavanni cash load` and `chavanni cash export`."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from chavanni.core.bank.schema import bank_tables_readable
from chavanni.core.bank.summary import load_snapshot
from chavanni.core.cash_jar.file import export_entries, read_file, restore_entries
from chavanni.core.cash_jar.jar import DAILY_LIMIT, daily_spending, fill_jar, pooled, total
from chavanni.core.cash_jar.records import Sources
from chavanni.core.cash_jar.store import load_entries
from chavanni.core.clock import today_ist
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.permissions import write_private_file


def add_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("cash", help="Cash in hand: where it came from and what it paid for")
    commands = parser.add_subparsers(dest="cash_cmd", required=True)
    commands.add_parser("list", help="Each entry by date, with the cash in hand after it, and what still has no source")
    p_load = commands.add_parser("load", help="Read all cash entries from a JSON file and say what it would save")
    p_load.add_argument("file", type=Path, help="As in docs/cli-and-mcp.md. It replaces the entries saved before")
    p_load.add_argument("--apply", action="store_true", help="Save it; without this, nothing is changed")
    p_export = commands.add_parser("export", help="Write all cash entries to a JSON file")
    p_export.add_argument("file", type=Path)
    p_export.add_argument("--overwrite", action="store_true", help="Replace the file if it exists")


def run(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    ledger = load_ledger(conn, as_of=today_ist())
    of = Sources(conn, ledger, load_snapshot(conn, ledger).book if bank_tables_readable(conn) else None)
    try:
        if args.cash_cmd == "load":
            return _load(args.file.expanduser(), of, apply=args.apply)
        return _export(args.file.expanduser(), of, overwrite=args.overwrite) if args.cash_cmd == "export" else _list(of)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _load(path: Path, of: Sources, *, apply: bool) -> int:
    done = restore_entries(of, read_file(path.read_bytes()), apply=apply)
    if done.problems:
        for problem in done.problems:
            print(f"NOT SAVED: {problem}", file=sys.stderr)
        print("Nothing was changed: one missing entry would show a false balance.", file=sys.stderr)
        return 1
    verb = "" if apply else "would be "
    for what, ids in ((f"{verb}added", done.added), (f"{verb}changed", done.changed), (f"{verb}removed", done.removed)):
        for one in ids:
            print(f"{what}: {one}")
    for count in done.counted:
        print(f"{verb}entered: cash in hand of {of.label(count.pan_id)}, {count.amount:.2f} on {count.day}")
    print(f"Already here: {done.same}")
    if not apply:
        print("Nothing was changed. Add --apply to save.")
    return 0


def _export(path: Path, of: Sources, *, overwrite: bool) -> int:
    if path.exists() and not overwrite:
        raise ValueError(f"{path} is already there. Add --overwrite to replace it.")
    data = export_entries(of)
    write_private_file(path, json.dumps(data, ensure_ascii=False, indent=1).encode())
    print(f"Saved {len(data['in'])} in and {len(data['out'])} out to {path}. It has names and amounts in plain text.")
    return 0


def _list(of: Sources) -> int:
    jar = fill_jar(of, load_entries(of.conn))
    for line in jar.lines:
        amount, balance = ("—" if value is None else f"{value:.2f}" for value in (line.amount, line.balance))
        print(f"{line.day or 'no day    '}  {line.entry.direction:3}  {amount}  {line.what} ({line.known})  in hand {balance}")
        for other, part in line.direct:
            print(f"    {part:.2f} {'went directly to' if line.is_in else 'came directly from'} {other.what}")
        for problem in (*line.problems, *(why for _id, why in line.not_direct)):
            print(f"    NOTE: {problem}")
    came, went = pooled(jar.lines, is_in=True), pooled(jar.lines, is_in=False)
    print(f"In {came:.2f}, out {went:.2f}")
    if direct := total(jar.lines, is_in=True) - came:
        print(f"Directly from a source to a use, in neither: {direct:.2f}")
    if jar.count:
        print(f"Counted in hand: {jar.count.amount:.2f} on {jar.count.day}")
        print(f"Cash in hand: {jar.balance:.2f}")
        if jar.missing:
            print(f"Unknown {'source' if jar.missing > 0 else 'use'}: {abs(jar.missing):.2f}")
    else:
        print(f"Without a source: {jar.missing:.2f}" if jar.missing > 0 else f"Cash in hand: {jar.balance:.2f}")
    if jar.unconfirmed:
        without = jar.missing - jar.unconfirmed
        print(
            f"Not confirmed as cash: {jar.unconfirmed:.2f} of what went out. Without it "
            f"{abs(without):.2f} {'has no source' if without > 0 else 'more came in than went out'}"
        )
    if jar.aside:
        print(f"Not tracked in cash: {len(jar.aside)} bank payments, {sum(x.amount or 0 for x in jar.aside):.2f} in all")
    if of.book and (daily := daily_spending(of.book, jar)):
        print(
            f"Not in these sums: {len(daily)} withdrawals of up to {DAILY_LIMIT:f} each, "
            f"{sum(t.moved for t in daily):.2f} in all, assumed to be daily spending"
        )
    if jar.unknown:
        print(f"{jar.unknown} without an amount, which these sums leave out")
    return 0
