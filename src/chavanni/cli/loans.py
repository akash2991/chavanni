"""`chavanni loans list` and `chavanni loans load`."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from chavanni.cli.bank_choices import report
from chavanni.core.analytics.loan_worth import LoansPayload, loans_payload
from chavanni.core.analytics.returns import portfolio_totals
from chavanni.core.bank.choices_file import FRIENDS, LOANS, PROPERTIES, restore_loans
from chavanni.core.clock import today_ist
from chavanni.core.ledger.engine import compute_holdings, load_ledger, replay_lots
from chavanni.core.loans.owed import loans_in_scope
from chavanni.core.pans import find_person
from chavanni.core.rounding import to_paisa


def add_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("loans", help="List the loans you owe, or add loans from a file")
    commands = parser.add_subparsers(dest="loans_cmd", required=True)
    p_list = commands.add_parser("list", help="What is owed on each loan, and net worth before and after")
    p_list.add_argument("--person", help="A name or id from `chavanni pans`; otherwise the family")
    p_list.add_argument("--json", action="store_true")
    p_load = commands.add_parser(
        "load", help="Read properties, loans and money lent to friends from a JSON file and say what it would save"
    )
    p_load.add_argument("file", type=Path, help='{"properties": [...], "loans": [...], "friends": [...]}, as in docs/cli-and-mcp.md')
    p_load.add_argument("--apply", action="store_true", help="Save it; without this, nothing is changed")


def run(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    try:
        if args.loans_cmd == "load":
            return _load(args.file.expanduser(), conn, apply=args.apply)
        return _list(conn, find_person(conn, args.person)[0] if args.person else None, as_json=args.json)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _load(path: Path, conn: sqlite3.Connection, *, apply: bool) -> int:
    try:
        data = json.loads(path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"{path} can't be read as JSON.") from exc
    found = {k: data.get(k) for k in (PROPERTIES, LOANS, FRIENDS)} if isinstance(data, dict) else {}
    given = {k: v for k, v in found.items() if v is not None}
    if not given or not all(isinstance(v, list) and all(isinstance(e, dict) for e in v) for v in given.values()):
        raise ValueError(f'{path} needs a list called "loans", "properties" or "friends".')
    lists = (given.get(k, []) for k in (PROPERTIES, LOANS, FRIENDS))
    done = restore_loans(conn, *lists, apply=apply)
    return report(done, tuple(given), apply=apply)


def _list(conn: sqlite3.Connection, pan: str | None, *, as_json: bool) -> int:
    ledger = load_ledger(conn, as_of=today_ist())
    replay = replay_lots(ledger)
    totals = portfolio_totals(ledger, compute_holdings(ledger, replay, pan=pan), pan=pan, replay=replay)
    found: LoansPayload = loans_payload(totals, loans_in_scope(ledger, pan=pan), ledger.as_of)
    net_worth = None if totals.net_worth is None else f"{to_paisa(totals.net_worth):.2f}"
    if as_json:
        print(json.dumps({**found, "net_worth": net_worth}, indent=2))
        return 0
    for loan in found["loans"]:
        mark = " (estimated)" if loan["estimated"] else ""
        if loan["owed"] is None:
            print(f"{loan['loan']}: not known, so not counted")
            continue
        what = f"lent {loan['lent']}" if loan["lender_here"] else f"owed {loan['owed']}"
        when = f"on {loan['as_of']}" if loan["as_of"] else "and closed"
        print(f"{loan['loan']}: {what} {when}{mark}")
    if not found["loans"]:
        print("No loans.")
    left_out = sum(1 for loan in found["loans"] if loan["owed"] is None)
    total = f"Net worth, without {left_out} not known" if left_out else "Net worth"
    for label, value in (
        ("Assets", found["total_assets"]), ("Loans", found["loans_owed"]),
        ("Lent to family", found["lent_to_family"]), (total, net_worth),
    ):
        if value is not None and (label, value) != ("Lent to family", "0.00"):
            print(f"{label}: {value}")
    return 0
