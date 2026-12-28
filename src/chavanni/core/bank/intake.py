"""The one way in for a statement file, whoever hands it over.

The Bank page, `chavanni bank-statements import` and anything that fetches files later (such as a mailbox) use
the same three steps: `read_file`, `check` and `save`. So a file is always read by the same limited
reader, proved by the same balances, and compared with the rows already saved. `save` also keeps the
file itself in `imports/`, as a ledger import does, so the rows can be checked against it later.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from chavanni.core.bank.broker_funds import (
    BrokerFunds,
    is_broker_funds,
    parse_broker_funds,
    save_broker_funds,
)
from chavanni.core.bank.grid import Grid, read_grid
from chavanni.core.bank.statement import BankStatement, BankStatementError, parse_grid
from chavanni.core.bank.store import plan_import, save_statement
from chavanni.core.config import Config
from chavanni.core.statement_files import store_statement

Statement = BankStatement | BrokerFunds

MAX_FILE_BYTES = 20 * 1024 * 1024
TOO_LARGE = "This file is larger than 20 MB."

# (is it this kind of file, read it). The bank reader is last: it explains why nothing fits.
READERS: tuple[tuple[Callable[[Grid], bool], Callable[[Grid], Statement]], ...] = (
    (is_broker_funds, parse_broker_funds),
    (lambda _grid: True, parse_grid),
)


@dataclass(slots=True)
class Check:
    """What saving would do. A file with problems can't be saved."""

    new_count: int
    already_saved: int = 0
    owner_label: str | None = None
    # A broker's funds statement doesn't name its owner, so a person must.
    needs_owner: bool = False
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def read_file(raw: bytes) -> Statement:
    """Read and prove a file. Raises when it can't be read or its figures don't add up."""
    grid = read_grid(raw)
    return next(read for fits, read in READERS if fits(grid))(grid)


def check(conn: sqlite3.Connection, statement: Statement) -> Check:
    if isinstance(statement, BrokerFunds):
        return Check(len(statement.transfers), needs_owner=True)
    plan = plan_import(conn, statement)
    return Check(
        len(plan.new_rows), plan.already_saved, plan.owner_label, notes=plan.notes, problems=plan.problems
    )


def save(
    conn: sqlite3.Connection, statement: Statement, *, raw: bytes, filename: str,
    owner_id: str | None = None, config: Config | None = None,
) -> Check:
    """Save what is new, in one transaction, then the file itself.

    Raises when it contradicts what is saved. `config` says where files are kept; without it, that
    is the `imports/` folder beside the database. An OSError means only the file wasn't kept.
    """
    done = _save_rows(conn, statement, raw=raw, filename=filename, owner_id=owner_id)
    if config := config or _config_beside(conn):
        store_statement(conn, config, hashlib.sha256(raw).hexdigest(), raw)
    return done


def _config_beside(conn: sqlite3.Connection) -> Config | None:
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    # Only `imports/` is used, so no other folder is named here.
    folder = Path(path).parent
    return Config.load_paths(data_dir=folder, config_dir=folder) if path else None


def _save_rows(
    conn: sqlite3.Connection, statement: Statement, *, raw: bytes, filename: str, owner_id: str | None
) -> Check:
    if isinstance(statement, BrokerFunds):
        if not owner_id:
            raise BankStatementError(["Choose whose broker account this is."])
        new = save_broker_funds(conn, owner_id, statement, raw=raw, filename=filename)
        return Check(new, len(statement.transfers) - new)
    plan = save_statement(conn, statement, raw=raw, filename=filename)
    return Check(len(plan.new_rows), plan.already_saved, plan.owner_label, notes=plan.notes)
