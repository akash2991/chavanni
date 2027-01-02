"""Bank tables from an earlier version: read as they are, and upgraded with every answer kept."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.bank.choices_file import export_choices
from chavanni.core.bank.family_rent import add_rent_rule, rent_payments
from chavanni.core.bank.schema import (
    BANK_SCHEMA_VERSION,
    bank_schema_version,
    bank_tables_readable,
    ensure_bank_schema,
)
from chavanni.core.bank.store import (
    PAYING,
    RecurringAnswer,
    load_recurring,
    set_choice,
    set_recurring,
)
from tests.bank.test_family_rent import pay
from tests.bank.world import World


def make_older(world: World, version: int) -> None:
    """Take back the later steps, as in a database last opened by that version."""
    tables = ["bank_fund_next_incomes"]
    if version < 16:
        tables += ["bank_fund_choices", "bank_fund_incomes"]
    if version < 15:
        tables += ["bank_todo"]
    if version < 14:
        tables += ["bank_splits"]
    if version < 13:
        tables += ["bank_notes"]
    if version < 12:
        tables += ["bank_friend_rows", "bank_friend_cash"]
    if version < 11:
        tables += ["bank_confirmed", "bank_confidence_days"]
    if version < 10:
        tables += ["bank_policy_files", "bank_policy_payments", "bank_policies"]
    if version < 9:
        tables += ["bank_claim_payments", "bank_claims"]
    if version < 8:
        tables += ["bank_policy_parts"]
    if version < 7:
        tables += ["bank_insurance", "bank_insurers", "bank_premiums"]
    for table in tables:
        world.conn.execute(f"DROP TABLE {table}")
    if version < 6:
        for column in ("unseen", "amount", "paid_month"):
            world.conn.execute(f"ALTER TABLE bank_recurring DROP COLUMN {column}")
    if version < 5:
        world.conn.execute("DROP TABLE bank_family_rent")
        world.conn.execute("DROP TABLE bank_family_rent_rules")
    if version < 4:
        world.conn.execute("DROP TABLE bank_recurring")
    world.conn.execute("UPDATE bank_meta SET value = ? WHERE key = 'schema_version'", (str(version),))
    world.conn.commit()


def shape(world: World) -> dict[str, list[tuple[object, ...]]]:
    names = [r[0] for r in world.conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'bank_%' ORDER BY name"
    )]
    return {n: [tuple(r)[1:] for r in world.conn.execute(f"PRAGMA table_info({n})")] for n in names}


@pytest.mark.parametrize("version", [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16])
def test_an_older_database_keeps_its_answers_and_takes_the_new_ones(world: World, version: int) -> None:
    pay(world)
    rows = [t for t in world.book().txns if t.debit]
    gift = next(t.id for t in rows if t.debit == Decimal(2000))
    set_choice(world.conn, gift, "gifts")
    set_recurring(world.conn, rows[0].id, RecurringAnswer("rent", "monthly"))
    fresh = shape(world)
    make_older(world, version)

    # Reading works before the upgrade, and doesn't start one.
    assert bank_tables_readable(world.conn)
    kept = {} if version < 4 else {rows[0].id: RecurringAnswer("rent", "monthly")}
    assert load_recurring(world.conn) == kept
    assert next(t for t in world.book().txns if t.id == gift).category == "gifts"
    exported = export_choices(world.conn)
    assert (len(exported["categories"]), len(exported["recurring"])) == (1, len(kept))
    assert bank_schema_version(world.conn) == version

    ensure_bank_schema(world.conn)
    assert (bank_schema_version(world.conn), shape(world)) == (BANK_SCHEMA_VERSION, fresh)
    assert load_recurring(world.conn) == kept
    answer = RecurringAnswer("insurance", "yearly", PAYING, Decimal("10500.50"), "2026-01")
    set_recurring(world.conn, rows[1].id, answer)
    assert load_recurring(world.conn)[rows[1].id] == answer
    add_rent_rule(world.conn, payer="Asha", receiver="Ravi", start=date(2025, 4, 1), amount=Decimal(15000))
    assert len(rent_payments(world.book())) == 3
