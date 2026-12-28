"""`chavanni export`: the downloads of the Import & export page, as files."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from chavanni.core import export_files
from chavanni.core.clock import current_fy_label
from chavanni.core.config import Config
from chavanni.core.export_files import ExportFile
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import fy_bounds
from chavanni.core.pans import find_person
from chavanni.core.permissions import write_private_file

TRANSACTIONS = "transactions"
ARCHIVE = "archive"
INCOME = "income"
SCHEDULE_112A = "schedule-112a"
TAX_PACK = "tax-pack"
RECURRING = "recurring"
KINDS = (TRANSACTIONS, ARCHIVE, INCOME, SCHEDULE_112A, TAX_PACK, RECURRING)
_YEARLY = (INCOME, SCHEDULE_112A, TAX_PACK)
_ONE_PERSON = (SCHEDULE_112A, TAX_PACK)


def add_parser(sub: argparse._SubParsersAction) -> None:
    text = (
        "Save transactions, income, Schedule 112A, the tax pack, payments that repeat or the full archive to a file. The file "
        "holds personal data (names, amounts and, in some files, full PANs), so keep it as safe as your "
        "statements. Only you can read it."
    )
    parser = sub.add_parser("export", help=text.split(". ")[0], description=text)
    parser.add_argument("what", choices=KINDS)
    parser.add_argument("to", type=Path, help="The file to write, or a folder to write it in")
    parser.add_argument(
        "--person",
        help="A name or id from `chavanni pans`. Needed for schedule-112a and tax-pack; "
        "otherwise everyone. The archive always has everyone",
    )
    parser.add_argument("--fy", help="Financial year, such as 2025-26 (default: this one)")
    parser.add_argument("--overwrite", action="store_true", help="Replace the file if it exists")
    parser.add_argument("--json", action="store_true", help="Say what was written as JSON")


def run(args: argparse.Namespace, cfg: Config, conn: sqlite3.Connection) -> int:
    try:
        fy = _year(args)
        pan = find_person(conn, args.person)[0] if args.person else None
        if args.what in _ONE_PERSON and pan is None:
            raise ValueError(f"{args.what} is for one person: add --person. See `chavanni pans`.")
        if args.what == ARCHIVE and pan is not None:
            raise ValueError("The archive always has everyone: leave out --person.")
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    file = _build(args.what, cfg, conn, pan, fy)
    path = args.to.expanduser()
    if path.is_dir():
        path = path / file.name
    if path.exists() and not args.overwrite:
        print(f"Error: {path} is already there. Add --overwrite to replace it.", file=sys.stderr)
        return 1
    write_private_file(path, file.content)
    if args.json:
        print(json.dumps({
            "file": str(path), "what": args.what, "fy": fy if args.what in _YEARLY else None,
            "bytes": len(file.content), "sales_left_out": file.excluded_sales,
            "tax_pack_missing": file.missing,
        }, indent=2))
        return 0
    print(f"Saved to {path}" + (f" (FY {fy})." if args.what in _YEARLY else "."))
    if file.excluded_sales:
        print(f"Sales left out because a cost or purchase date is unknown: {file.excluded_sales}")
    if file.missing:
        print(f"Not complete. Things still missing, listed inside: {file.missing}")
    print("It has personal data in plain text, so keep it as safe as your statements.")
    return 0


def _year(args: argparse.Namespace) -> str:
    if args.fy and args.what not in _YEARLY:
        raise ValueError(f"{args.what} covers every year: leave out --fy.")
    fy = (args.fy or current_fy_label()).strip()
    fy_bounds(fy)
    return fy


def _build(what: str, cfg: Config, conn: sqlite3.Connection, pan: str | None, fy: str) -> ExportFile:
    sample = cfg.sample_mode
    if what == TRANSACTIONS:
        return export_files.transactions_file(conn, pan, sample=sample)
    if what == ARCHIVE:
        return export_files.archive_file(conn, sample=sample)
    if what == RECURRING:
        return export_files.recurring_file(conn, pan, sample=sample)
    cache = LedgerCache(cfg.db_path)
    try:
        if what == INCOME:
            return export_files.income_file(conn, cache, fy, pan, sample=sample)
        assert pan is not None
        if what == SCHEDULE_112A:
            return export_files.schedule_112a_file(conn, cache, fy, pan, sample=sample)
        return export_files.tax_pack_file(cache, fy, pan)
    finally:
        cache.close()
