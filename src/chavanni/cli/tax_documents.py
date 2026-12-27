"""`chavanni tax-documents import`."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

from chavanni.core.config import Config
from chavanni.core.log_redaction import redact_text
from chavanni.core.tax_docs.importer import NOT_READ, SAME_FILE, FileResult, import_folder
from chavanni.core.tax_docs.model import KIND_LABELS, financial_year
from chavanni.core.tax_docs.store import ALREADY_SAVED, NEW, READ_AGAIN


def add_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser(
        "tax-documents", help="Import Form 26AS, AIS, TIS, ITR acknowledgments and tax computations"
    )
    commands = parser.add_subparsers(dest="tax_documents_cmd", required=True)
    p_import = commands.add_parser("import", help="Read every PDF in a folder and its subfolders")
    p_import.add_argument("folder", type=Path)
    p_import.add_argument(
        "--apply", action="store_true", help="Save them; without it, only say what would be saved"
    )


def run(args: argparse.Namespace, cfg: Config, conn: sqlite3.Connection) -> int:
    folder = args.folder.expanduser()
    if not folder.is_dir():
        print(f"Error: {args.folder} is not a folder.", file=sys.stderr)
        return 1
    said = {
        NEW: "Saved" if args.apply else "Would save",
        READ_AGAIN: "Read again" if args.apply else "Would read again",
        ALREADY_SAVED: "Already saved",
        SAME_FILE: "Same file twice",
        NOT_READ: "NOT READ",
    }
    counts = dict.fromkeys(said, 0)
    unknown: set[str] = set()
    wrong = 0
    for result in import_folder(conn, cfg, folder, save=args.apply):
        counts[result.state] += 1
        print(f"{said[result.state]:<16} {result.name}")
        _show(result)
        if result.owner and not result.owner.known:
            unknown.add(result.owner.label)
        wrong += bool(result.doc and result.doc.problems)
    print(", ".join(f"{said[state]}: {n}" for state, n in counts.items() if n) or "No PDF found.")
    if wrong:
        print(f"Documents with a line that doesn't add up: {wrong}")
    for label in sorted(unknown):
        print(
            f"{redact_text(label)} has no PAN in Chavanni, so their documents are under the name alone."
        )
    if not args.apply:
        print("Nothing was saved. Add --apply to save.")
    return 1 if counts[NOT_READ] else 0


def _show(result: FileResult) -> None:
    if result.problem:
        print(f"    {result.problem}")
    if result.doc is None or result.owner is None:
        return
    doc = result.doc
    print(
        f"    {KIND_LABELS[doc.kind]} · {redact_text(result.owner.label)} · "
        f"FY {financial_year(doc.assessment_year)} (AY {doc.assessment_year}) · {len(doc.figures)} figures"
    )
    for problem in doc.problems:
        # Not the figures: a terminal keeps what it prints. The page shows them.
        print(f"    ! Page {problem.page}: {redact_text(problem.line)} doesn't add up")
