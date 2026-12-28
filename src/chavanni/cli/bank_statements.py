"""`chavanni bank-statements import`."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from chavanni.core.bank.broker_funds import BrokerFunds
from chavanni.core.bank.display import masked
from chavanni.core.bank.schema import ensure_bank_schema
from chavanni.core.bank.statement_folder import (
    NOT_KEPT,
    FileResult,
    import_files,
    statement_files,
    try_out_copy,
)
from chavanni.core.bank.store import set_family_name
from chavanni.core.config import Config
from chavanni.core.pans import find_person


def add_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("bank-statements", help="Import bank and Zerodha funds statements")
    commands = parser.add_subparsers(dest="bank_statements_cmd", required=True)
    p_import = commands.add_parser(
        "import", help="Read statement files, or every one in a folder and its subfolders"
    )
    p_import.add_argument("paths", type=Path, nargs="+", metavar="file_or_folder")
    p_import.add_argument(
        "--owner",
        metavar="PERSON",
        help="Whose Zerodha account a funds statement is: a name or id from `chavanni pans`. "
        "A bank statement names its own holder.",
    )
    p_import.add_argument(
        "--names",
        type=Path,
        help='A JSON file of spellings a bank prints, such as {"ASHA SHRMA": "Asha"}. Saved too',
    )
    p_import.add_argument(
        "--apply", action="store_true", help="Save them; without it, only say what would be saved"
    )
    p_import.add_argument(
        "--json", action="store_true", help="Print one JSON object, which has totals and balances"
    )


def run(args: argparse.Namespace, cfg: Config, conn: sqlite3.Connection) -> int:
    paths = [p.expanduser() for p in args.paths]
    for path in paths:
        if not path.exists():
            print(f"Error: {path} doesn't exist.", file=sys.stderr)
            return 1
    try:
        owner_id = find_person(conn, args.owner)[1] if args.owner else None
        names = _read_names(conn, args.names) if args.names else {}
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    target = conn if args.apply else try_out_copy(conn)
    try:
        ensure_bank_schema(target)
        for name, person in names.items():
            set_family_name(target, name, person)
        results = []
        for result in import_files(
            target, cfg if args.apply else None, statement_files(paths), owner_id=owner_id
        ):
            results.append(result)
            if not args.json:
                _show(result, saved=args.apply)
    finally:
        if target is not conn:
            target.close()
    new = sum(r.found.new_count for r in results if r.found)
    already = sum(r.found.already_saved for r in results if r.found)
    failed = sum(bool(r.problems) for r in results)
    if args.json:
        print(json.dumps({
            "saved": args.apply, "new": new, "already_saved": already, "failed": failed,
            "files": [_as_json(r) for r in results],
        }, indent=2))
        return 1 if failed else 0
    if not results:
        print("No statement found.")
    print(f"{'Saved' if args.apply else 'Would save'}: {new}, already saved: {already}, files with a problem: {failed}")
    if not args.apply:
        print("Nothing was saved. Add --apply to save.")
    return 1 if failed else 0


def _read_names(conn: sqlite3.Connection, path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.expanduser().read_bytes())
    except (OSError, ValueError):
        raise ValueError(f"{path} couldn't be read as JSON.") from None
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError(f'{path} must look like {{"NAME THE BANK PRINTS": "Person"}}.')
    return {name: find_person(conn, person)[1] for name, person in data.items()}


def _account(result: FileResult) -> str:
    if isinstance(result.statement, BrokerFunds):
        return result.statement.broker
    return f"{result.statement.bank} ••{result.statement.account_number[-4:]}" if result.statement else ""


def _show(result: FileResult, *, saved: bool) -> None:
    kept = result.problems == [NOT_KEPT]
    state = "NOT KEPT" if kept else "NOT READ" if not result.statement else "REFUSED" if result.problems else (
        "Saved" if saved else "Would save"
    )
    print(f"{state:<11} {result.name}")
    if result.statement:
        whose = f" · {masked(result.found.owner_label)}" if result.found and result.found.owner_label else ""
        counts = (
            f" · {result.found.new_count} new, {result.found.already_saved} already saved" if result.found else ""
        )
        # No amounts: a terminal keeps what it prints.
        print(
            f"    {_account(result)}{whose} · {result.statement.period_from} to "
            f"{result.statement.period_to}{counts}"
        )
    for note in result.found.notes if result.found else []:
        print(f"    {masked(note)}")
    for problem in result.problems:
        print(f"    ! {problem}")


def _as_json(result: FileResult) -> dict[str, Any]:
    out: dict[str, Any] = {"file": result.name, "problems": result.problems}
    if s := result.statement:
        broker = isinstance(s, BrokerFunds)
        out |= {
            "kind": "broker" if broker else "bank",
            "account": _account(result),
            "period_from": s.period_from.isoformat(),
            "period_to": s.period_to.isoformat(),
            "opening": f"{s.opening:.2f}",
            "money_in": f"{(s.paid_in if isinstance(s, BrokerFunds) else s.total_credit):.2f}",
            "money_out": f"{(s.paid_out if isinstance(s, BrokerFunds) else s.total_debit):.2f}",
            "closing": f"{s.closing:.2f}",
            "rows": len(s.transfers if isinstance(s, BrokerFunds) else s.rows),
        }
    if result.found:
        out |= {
            "owner": masked(result.found.owner_label or "") or None,
            "new": result.found.new_count,
            "already_saved": result.found.already_saved,
            "notes": [masked(n) for n in result.found.notes],
        }
    return out
