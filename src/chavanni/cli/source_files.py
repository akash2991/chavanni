"""`chavanni source-files verify` and `chavanni source-files repair`."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.config import Config
from chavanni.core.source_files.model import (
    DIFFERS,
    NOT_RECHECKED,
    ORIGINAL_CHANGED,
    ORIGINAL_MISSING,
    UNREADABLE,
    VERIFIED,
    Finding,
)
from chavanni.core.source_files.repair import repair
from chavanni.core.source_files.verify import save_report, verify

_LABELS = {
    VERIFIED: "Verified", DIFFERS: "DIFFERS", ORIGINAL_MISSING: "Original missing",
    ORIGINAL_CHANGED: "ORIGINAL CHANGED", UNREADABLE: "Can't be re-read",
    NOT_RECHECKED: "Not re-checked",
}


def add_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("source-files", help="Check your data against the files it came from")
    commands = parser.add_subparsers(dest="source_cmd", required=True)
    commands.add_parser("verify", help="Read every saved original again and compare it with the database")
    p_repair = commands.add_parser(
        "repair", help="Save originals and row numbers that older imports didn't keep"
    )
    p_repair.add_argument("--from", dest="folder", type=Path, help="Folder that holds the original files")
    p_repair.add_argument("--apply", action="store_true", help="Save them; without it, only say what would be saved")


def run(args: argparse.Namespace, cfg: Config, conn: sqlite3.Connection) -> int:
    return _verify(cfg, conn) if args.source_cmd == "verify" else _repair(args, cfg, conn)


def _show(finding: Finding, mark: str) -> None:
    row = f"row {finding.row}: " if finding.row else ""
    print(f"    {mark} {row}{finding.text}")
    for v in finding.values:
        # Not the figures: a terminal keeps what it prints. The page shows them.
        print(f"        {v.field} differs" if v.file and v.database else f"        {v.field}")


def _verify(cfg: Config, conn: sqlite3.Connection) -> int:
    ensure_bank_schema(conn)
    report = verify(conn, cfg)
    save_report(conn, report)
    for f in report.files:
        rows = "—" if f.rows_in_file is None else f.rows_in_file
        about = " · ".join(x for x in (f.owner, f.source) if x)
        print(f"{_LABELS[f.status]:<17} {f.file_name} ({about}): {rows} rows in the file, {f.rows_saved} saved")
        if f.why:
            print(f"    {f.why}")
        for finding in f.differences:
            _show(finding, "!")
        for finding in f.explained:
            _show(finding, "-")
    if report.typed_by_hand:
        print(f"{len(report.typed_by_hand)} entries were typed by hand and have no file.")
    bad = sum(f.status in (DIFFERS, ORIGINAL_CHANGED) for f in report.files)
    print(f"{sum(f.status == VERIFIED for f in report.files)} of {len(report.files)} files verified, {bad} differ.")
    return 1 if bad else 0


def _repair(args: argparse.Namespace, cfg: Config, conn: sqlite3.Connection) -> int:
    if args.folder is not None and not args.folder.expanduser().is_dir():
        print(f"Error: {args.folder} is not a folder.", file=sys.stderr)
        return 1
    folder = args.folder.expanduser() if args.folder else None
    done = repair(conn, cfg, folder, save=args.apply)
    verb = "Saved" if args.apply else "Would save"
    print(f"{done.already_kept} originals are already kept.")
    print(f"{verb} {len(done.saved)} originals:")
    for name in done.saved:
        print(f"    {name}")
    for name in done.not_found:
        print(f"Original not found: {name}")
    print(f"{verb} the row number of {done.rows_numbered} bank rows; {done.rows_left} still have none.")
    for problem in done.problems:
        print(f"Problem: {problem}")
    if not args.apply:
        print("Nothing was saved. Add --apply to save.")
    return 1 if done.problems else 0
