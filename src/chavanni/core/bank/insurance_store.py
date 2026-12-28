"""What a person said about insurance: what a payment insures, and premiums no statement shows.

A premium typed in by hand is kept here and never becomes a bank row. No policy number is kept:
four characters at most, to tell two policies apart.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from chavanni.core.bank.schema import bump_revision, ensure_bank_schema, has_table, now_text
from chavanni.core.db.connect import write_tx

HEALTH = "health"
CAR = "car"
TERM = "term"
LIC = "lic"
OTHER = "other"
# In the order of the page.
TYPES = (HEALTH, CAR, TERM, LIC, OTHER)

PREMIUM = "premium"
CLAIM = "claim"
# Paid at the end of a policy, or on the way there.
MATURITY = "maturity"
PREMIUM_REFUND = "premium_refund"
# What money from an insurer can be.
RECEIVED = (CLAIM, MATURITY, PREMIUM_REFUND)

# One premium, perhaps for several years: no yearly cost follows from it.
ONCE = "once"
PREMIUM_EVERY = ("monthly", "quarterly", "half_yearly", "yearly", ONCE)
# More digits than this in a row may be a policy number.
_LONG_NUMBER_RE = re.compile(r"\d(?:[ -]?\d){4,}")


class InsuranceError(ValueError):
    """What was given can't be saved, in words for the person."""


@dataclass(frozen=True, slots=True)
class InsuranceAnswer:
    """"" where nothing was said."""

    # One of TYPES.
    type: str = ""
    # One of RECEIVED; only for money in.
    kind: str = ""
    # Not part of the answer: two that say the same are equal.
    chosen_at: str = field(default="", compare=False)


@dataclass(frozen=True, slots=True)
class HandPremium:
    """A premium paid by card, or from an account without statements here."""

    owner_id: str
    type: str
    insurer: str
    amount: Decimal
    paid_on: date
    every: str
    last4: str = ""
    id: int = field(default=0, compare=False)
    created_at: str = field(default="", compare=False)


def checked_premium(premium: HandPremium, today: date) -> HandPremium:
    """The premium as it is saved, or InsuranceError."""
    insurer = " ".join(premium.insurer.split())
    if premium.type not in TYPES:
        raise InsuranceError("Say what it insures.")
    if not insurer or len(insurer) > 80:
        raise InsuranceError("Give the insurer's name.")
    if _LONG_NUMBER_RE.search(insurer):
        raise InsuranceError("Leave the policy number out of the name. Its last 4 characters can go in their own field.")
    if not re.fullmatch(r"[A-Za-z0-9]{0,4}", premium.last4):
        raise InsuranceError("Give at most the last 4 characters of the policy number.")
    if not premium.amount.is_finite() or premium.amount <= 0:
        raise InsuranceError("The amount has to be more than zero.")
    if premium.paid_on > today:
        raise InsuranceError("The day it was paid can't be in the future.")
    if premium.every not in PREMIUM_EVERY:
        raise InsuranceError("Say how often it is paid.")
    return HandPremium(
        premium.owner_id, premium.type, insurer, premium.amount.quantize(Decimal("0.01")), premium.paid_on,
        premium.every, premium.last4.upper(),
    )


def load_insurance(conn: sqlite3.Connection) -> dict[int, InsuranceAnswer]:
    """A read-only command can meet tables from before these, here and below."""
    if not has_table(conn, "bank_insurance"):
        return {}
    return {
        int(r[0]): InsuranceAnswer(str(r[1]), str(r[2]), str(r[3]))
        for r in conn.execute("SELECT txn_id, type, kind, chosen_at FROM bank_insurance ORDER BY txn_id")
    }


def set_insurance(conn: sqlite3.Connection, txn_id: int, answer: InsuranceAnswer | None) -> None:
    ensure_bank_schema(conn)
    with write_tx(conn):
        conn.execute("DELETE FROM bank_insurance WHERE txn_id = ?", (txn_id,))
        if answer is not None and (answer.type or answer.kind):
            conn.execute(
                "INSERT INTO bank_insurance (txn_id, type, kind, chosen_at) VALUES (?, ?, ?, ?)",
                (txn_id, answer.type, answer.kind, now_text()),
            )
        bump_revision(conn)


def load_insurers(conn: sqlite3.Connection) -> dict[str, str]:
    """A payee's name to what everything with it insures."""
    if not has_table(conn, "bank_insurers"):
        return {}
    return {str(r[0]): str(r[1]) for r in conn.execute("SELECT payee, type FROM bank_insurers ORDER BY payee")}


def set_insurer(conn: sqlite3.Connection, payee: str, kind: str | None) -> None:
    ensure_bank_schema(conn)
    with write_tx(conn):
        conn.execute("DELETE FROM bank_insurers WHERE payee = ?", (payee,))
        if kind is not None:
            conn.execute(
                "INSERT INTO bank_insurers (payee, type, created_at) VALUES (?, ?, ?)", (payee, kind, now_text())
            )
        bump_revision(conn)


def load_premiums(conn: sqlite3.Connection) -> list[HandPremium]:
    if not has_table(conn, "bank_premiums"):
        return []
    return [
        HandPremium(
            str(r[1]), str(r[2]), str(r[3]), Decimal(r[4]), date.fromisoformat(r[5]), str(r[6]), str(r[7]),
            int(r[0]), str(r[8]),
        )
        for r in conn.execute(
            "SELECT id, owner_id, type, insurer, amount, paid_on, every, last4, created_at "
            "FROM bank_premiums ORDER BY paid_on, id"
        )
    ]


def add_premium(conn: sqlite3.Connection, premium: HandPremium) -> int:
    """`premium` as `checked_premium` returned it."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        row = conn.execute(
            "INSERT INTO bank_premiums (owner_id, type, insurer, amount, paid_on, every, last4, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                premium.owner_id, premium.type, premium.insurer, f"{premium.amount:.2f}",
                premium.paid_on.isoformat(), premium.every, premium.last4, now_text(),
            ),
        ).lastrowid
        bump_revision(conn)
    assert row is not None
    return row


def remove_premium(conn: sqlite3.Connection, premium_id: int) -> bool:
    ensure_bank_schema(conn)
    with write_tx(conn):
        gone = conn.execute("DELETE FROM bank_premiums WHERE id = ?", (premium_id,)).rowcount > 0
        bump_revision(conn)
    return gone


def load_policy_parts(conn: sqlite3.Connection) -> dict[int, str]:
    """Premiums that a person told apart, each with the part it is in."""
    if not has_table(conn, "bank_policy_parts"):
        return {}
    return {int(r[0]): str(r[1]) for r in conn.execute("SELECT txn_id, part FROM bank_policy_parts ORDER BY txn_id")}


def set_policy_part(conn: sqlite3.Connection, txn_id: int, part: str | None) -> None:
    ensure_bank_schema(conn)
    with write_tx(conn):
        conn.execute("DELETE FROM bank_policy_parts WHERE txn_id = ?", (txn_id,))
        if part is not None:
            conn.execute("INSERT INTO bank_policy_parts (txn_id, part) VALUES (?, ?)", (txn_id, part))
        bump_revision(conn)
