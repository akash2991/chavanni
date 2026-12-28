"""`chavanni insurance import`."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

from chavanni.core.bank.insurance_import import import_policy, read_policy_file
from chavanni.core.config import Config


def add_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("insurance", help="Save what insurance policies say, with their papers")
    commands = parser.add_subparsers(dest="insurance_cmd", required=True)
    p_import = commands.add_parser("import", help="Read one JSON file per policy, as in docs/cli-and-mcp.md")
    p_import.add_argument("paths", type=Path, nargs="+", metavar="file or folder")
    p_import.add_argument("--apply", action="store_true", help="Save them; without it, only say what would be saved")


def run(args: argparse.Namespace, cfg: Config, conn: sqlite3.Connection) -> int:
    paths = [p.expanduser() for p in args.paths]
    files = [f for p in paths for f in (sorted(p.glob("*.json")) if p.is_dir() else [p])]
    if not files:
        print("No JSON file found.", file=sys.stderr)
        return 1
    said = {
        "new": "Saved" if args.apply else "Would save", "changed": "Changed" if args.apply else "Would change",
        "same": "Already saved",
    }
    wrong = 0
    for file in files:
        try:
            entry, documents = read_policy_file(file)
            done = import_policy(conn, cfg, entry, documents, apply=args.apply)
        except (OSError, ValueError) as exc:
            wrong += 1
            print(f"NOT READ       {file.name}: {exc}" if isinstance(exc, ValueError) else f"NOT READ       {file.name}")
            continue
        print(f"{said[done.state]:<14} {file.name}: {done.name}")
        print(f"    {done.facts} facts, {done.documents} documents, {done.payments} bank payments")
        for why in done.missed:
            wrong += 1
            print(f"    ! {why}")
        if done.documents and not done.kept:
            print("    Its documents aren't kept: keeping files is off in Settings.")
    if not args.apply:
        print("Nothing was saved. Add --apply to save.")
    return 1 if wrong else 0
