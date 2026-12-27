"""`chavanni bank-choices export` and `chavanni bank-choices restore`."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from chavanni.core.bank.choices_file import (
    LABELS,
    ChoicesFileError,
    count_entries,
    export_choices,
    read_choices,
    restore_choices,
)
from chavanni.core.permissions import PRIVATE_FILE_MODE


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


def run(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    path = args.file.expanduser()
    if args.choices_cmd == "export":
        return _export(path, conn, overwrite=args.overwrite)
    return _restore(path, conn, apply=args.apply)


def _export(path: Path, conn: sqlite3.Connection, *, overwrite: bool) -> int:
    if path.exists() and not overwrite:
        print(f"Error: {path} is already there. Add --overwrite to replace it.", file=sys.stderr)
        return 1
    data = export_choices(conn)
    # Written beside it first, so a full disk can't leave half a file in place of a good one.
    part = path.with_name(f".{path.name}.part")
    part.unlink(missing_ok=True)
    try:
        opened = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE_MODE)
        with os.fdopen(opened, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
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
    done = restore_choices(conn, data, apply=apply)
    verb = "saved" if apply else "would save"
    for kind, label in LABELS.items():
        replaced = f" (replacing {done.replaced[kind]} different)" if done.replaced[kind] else ""
        print(f"{label}: {verb} {done.saved[kind]}{replaced}, {done.already[kind]} already here")
    for u in done.unmatched:
        about = f" ({u.about})" if u.about else ""
        print(f"NOT RESTORED: {LABELS[u.kind]}, entry {u.number}{about}: {u.why}.")
    if done.unmatched:
        print(f"{len(done.unmatched)} not restored. They are still in the file.")
    if not apply:
        print("Nothing was changed. Add --apply to save.")
    return 1 if done.unmatched else 0
