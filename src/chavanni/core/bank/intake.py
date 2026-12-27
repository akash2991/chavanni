"""The one way in for a statement file, whoever hands it over.

The Bank page, the import script and anything that fetches files later (such as a mailbox) use
the same three steps: `read_file`, `check` and `save`. So a file is always read by the same limited
reader, proved by the same balances, and compared with the rows already saved.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field

from chavanni.core.bank.broker_funds import (
    BrokerFunds,
    is_broker_funds,
    parse_broker_funds,
    save_broker_funds,
)
from chavanni.core.bank.grid import Grid, read_grid
from chavanni.core.bank.statement import BankStatement, BankStatementError, parse_grid
from chavanni.core.bank.store import plan_import, save_statement

Statement = BankStatement | BrokerFunds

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
    owner_id: str | None = None,
) -> Check:
    """Save what is new, in one transaction. Raises when it contradicts what is saved."""
    if isinstance(statement, BrokerFunds):
        if not owner_id:
            raise BankStatementError(["Choose whose broker account this is."])
        new = save_broker_funds(conn, owner_id, statement, raw=raw, filename=filename)
        return Check(new, len(statement.transfers) - new)
    plan = save_statement(conn, statement, raw=raw, filename=filename)
    return Check(len(plan.new_rows), plan.already_saved, plan.owner_label, notes=plan.notes)
