"""`chavanni source-files`: check originals, keep missing ones, and see how old the data is."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import date
from pathlib import Path

from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.clock import today_ist
from chavanni.core.config import Config
from chavanni.core.data_age import (
    CHECKED,
    FILE_NAME,
    GIVEN,
    TYPED,
    build_data_age,
    imported_files,
    read_stated_dates,
    save_dates,
)
from chavanni.core.ledger.engine import compute_holdings, load_ledger, replay_lots
from chavanni.core.settings import effective_staleness_days
from chavanni.core.source_files.model import (
    DIFFERS,
    NOT_RECHECKED,
    ORIGINAL_CHANGED,
    ORIGINAL_MISSING,
    UNREADABLE,
    VERIFIED,
    Finding,
)
from chavanni.core.source_files.originals import sha256_of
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
    p_dates = commands.add_parser("dates", help="How old your data is: the day each source runs up to, oldest first")
    p_dates.add_argument(
        "--apply", action="store_true",
        help="First keep the days stated in saved originals that older imports left out",
    )
    p_set = commands.add_parser("set-date", help="Say up to which day an imported file goes, when it states none")
    p_set.add_argument("file", type=Path, help="The file as you imported it")
    p_set.add_argument("day", type=_day, help="YYYY-MM-DD")


def _day(text: str) -> date:
    day = date.fromisoformat(text)
    if day > today_ist():
        raise argparse.ArgumentTypeError("the day is in the future")
    return day


def run(args: argparse.Namespace, cfg: Config, conn: sqlite3.Connection) -> int:
    match args.source_cmd:
        case "verify":
            return _verify(cfg, conn)
        case "dates":
            return _dates(args, cfg, conn)
        case "set-date":
            return _set_date(args, conn)
        case _:
            return _repair(args, cfg, conn)


_BASES = {
    FILE_NAME: "from the file's name", CHECKED: "checked with the broker's funds statement",
    GIVEN: "the day you gave", TYPED: "typed by hand",
}


def _dates(args: argparse.Namespace, cfg: Config, conn: sqlite3.Connection) -> int:
    if args.apply:
        found = read_stated_dates(conn, cfg)
        if found:
            save_dates(conn, found)
        print(f"Kept the day stated in {len(found)} saved originals.")
    ledger = load_ledger(conn)
    replay = replay_lots(ledger)
    today = today_ist()
    age = build_data_age(
        conn, ledger, replay, compute_holdings(ledger, replay), effective_staleness_days(conn, cfg),
        everyone=True,
    )
    for source in age.sources:
        shown = source.payload(today)
        if source.up_to is None:
            day = f"{'—':<10}  no day known "
        else:
            ago = f"{shown['days']} {'day' if shown['days'] == 1 else 'days'} ago"
            day = f"{shown['up_to']}  {ago:<13}"
        why = _BASES.get(source.basis or "", "")
        about = " · ".join(x for x in (source.owner, source.name, source.file_name, why) if x)
        print(f"{day}{'  OLD' if shown['old'] else '':<5}  {about}")
    if any(s.up_to is None for s in age.sources):
        print("For a file without a day: chavanni source-files set-date <file> YYYY-MM-DD")
    return 0


def _set_date(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    try:
        sha = sha256_of(args.file.expanduser().read_bytes())
    except OSError:
        print(f"Error: can't read {args.file}.", file=sys.stderr)
        return 1
    if sha not in imported_files(conn):
        print("Error: this isn't a file you imported, or it states its own period.", file=sys.stderr)
        return 1
    save_dates(conn, {sha: (args.day, GIVEN)})
    print(f"Saved: the data in this file goes up to {args.day.isoformat()}.")
    return 0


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
