"""`chavanni bank-choices export`, `restore` and `notes`."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from chavanni.core.bank.choices_file import (
    LABELS,
    NOTES,
    ChoicesFileError,
    Restored,
    count_entries,
    export_choices,
    read_choices,
    restore_choices,
    restore_notes,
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
    p_notes = commands.add_parser(
        "notes", help="Read notes on bank payments from a JSON file and say what it would save"
    )
    p_notes.add_argument("file", type=Path, help='{"notes": [...]}, as in docs/cli-and-mcp.md')
    p_notes.add_argument("--apply", action="store_true", help="Save them; without this, nothing is changed")


def run(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    path = args.file.expanduser()
    if args.choices_cmd == "export":
        return _export(path, conn, overwrite=args.overwrite)
    if args.choices_cmd == "notes":
        return _notes(path, conn, apply=args.apply)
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


def _notes(path: Path, conn: sqlite3.Connection, *, apply: bool) -> int:
    try:
        data = json.loads(path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        data = None
    entries = data.get(NOTES) if isinstance(data, dict) else None
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        print(f'Error: {path} needs a list called "notes".', file=sys.stderr)
        return 1
    return report(restore_notes(conn, entries, apply=apply), (NOTES,), apply=apply)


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
