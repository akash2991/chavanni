"""`chavanni bank-choices export`, `restore` and `load`."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from chavanni.core.bank.choices_file import (
    BY_HAND,
    LABELS,
    NOTES,
    ChoicesFileError,
    Restored,
    count_entries,
    export_choices,
    load_by_hand,
    read_choices,
    restore_choices,
)
from chavanni.core.permissions import write_private_file


def add_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser(
        "bank-choices", help="Keep what you decided about bank payments when you rebuild from statements"
    )
    commands = parser.add_subparsers(dest="choices_cmd", required=True)
    p_export = commands.add_parser("export", help="Write your categories, rules, links and loan answers to a file")
    p_export.add_argument("file", type=Path)
    p_export.add_argument("--overwrite", action="store_true", help="Replace the file if it exists")
    p_restore = commands.add_parser("restore", help="Read that file and say what it would save")
    p_restore.add_argument("file", type=Path)
    p_restore.add_argument("--apply", action="store_true", help="Save it; without this, nothing is changed")
    for name, what, lists in (
        ("load", "categories, splits and notes on", '{"categories": [...], "splits": [...], "notes": [...]}'),
        ("notes", "notes on", '{"notes": [...]}'),
    ):
        p_load = commands.add_parser(name, help=f"Read {what} bank payments from a JSON file and say what it would save")
        p_load.add_argument("file", type=Path, help=f"{lists}, as in docs/cli-and-mcp.md")
        p_load.add_argument("--apply", action="store_true", help="Save them; without this, nothing is changed")


def run(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    path = args.file.expanduser()
    if args.choices_cmd == "export":
        return _export(path, conn, overwrite=args.overwrite)
    if args.choices_cmd in ("load", "notes"):
        return _load(path, conn, (NOTES,) if args.choices_cmd == "notes" else BY_HAND, apply=args.apply)
    return _restore(path, conn, apply=args.apply)


def _export(path: Path, conn: sqlite3.Connection, *, overwrite: bool) -> int:
    if path.exists() and not overwrite:
        print(f"Error: {path} is already there. Add --overwrite to replace it.", file=sys.stderr)
        return 1
    data = export_choices(conn)
    write_private_file(path, json.dumps(data, ensure_ascii=False, indent=1).encode())
    print(f"Saved to {path}:")
    for kind, count in count_entries(data).items():
        print(f"    {LABELS[kind]}: {count}")
    print("It has payees, amounts and references in plain text, so keep it as safe as your statements.")
    return 0


def _restore(path: Path, conn: sqlite3.Connection, *, apply: bool) -> int:
    try:
        data = read_choices(path.read_bytes())
    except ChoicesFileError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return report(restore_choices(conn, data, apply=apply), tuple(LABELS), apply=apply)


def _load(path: Path, conn: sqlite3.Connection, kinds: tuple[str, ...], *, apply: bool) -> int:
    try:
        data = json.loads(path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        data = None
    given = {k: data[k] for k in kinds if k in data} if isinstance(data, dict) else {}
    if not given or not all(isinstance(v, list) and all(isinstance(e, dict) for e in v) for v in given.values()):
        names = " or ".join(f'"{k}"' for k in kinds)
        print(f"Error: {path} needs a list called {names}.", file=sys.stderr)
        return 1
    return report(load_by_hand(conn, given, apply=apply), tuple(given), apply=apply)


def report(done: Restored, kinds: tuple[str, ...], *, apply: bool) -> int:
    """Say what was saved and what wasn't. Returns the command's exit code."""
    verb = "saved" if apply else "would save"
    for kind in kinds:
        replaced = f" (replacing {done.replaced[kind]} different)" if done.replaced[kind] else ""
        print(f"{LABELS[kind]}: {verb} {done.saved[kind]}{replaced}, {done.already[kind]} already here")
    for note in done.notes:
        print(f"NOTE: {note}")
    for u in done.unmatched:
        about = f" ({u.about})" if u.about else ""
        print(f"NOT RESTORED: {LABELS[u.kind]}, entry {u.number}{about}: {u.why}.")
    if done.unmatched:
        print(f"{len(done.unmatched)} not restored. They are still in the file.")
    if not apply:
        print("Nothing was changed. Add --apply to save.")
    return 1 if done.unmatched else 0
