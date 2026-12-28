"""Claims made on insurance: what was asked for, and the bank payments that answered it.

A person says which payments belong to a claim. The page only suggests them, because an insurer's
payment names no claim.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.bank import recurring_payees as who
from chavanni.core.bank.book import Txn
from chavanni.core.bank.insurance_store import CLAIM, LONG_NUMBER_RE, TYPES, InsuranceError
from chavanni.core.bank.schema import bump_revision, ensure_bank_schema, has_table, now_text
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.models import ZERO
from chavanni.core.log_redaction import mask_pans_in_text

SENT = "sent"
PART_PAID = "part_paid"
PAID = "paid"
REFUSED = "refused"
STATUSES = (SENT, PART_PAID, PAID, REFUSED)
# The insurer still owes an answer, or the rest.
OPEN = (SENT, PART_PAID)

_MAX_AMOUNT = Decimal("1e12")
# How long after a claim a payment is still suggested for it.
_ANSWERED_WITHIN = timedelta(180)
_SUGGESTIONS = 3


@dataclass(frozen=True, slots=True)
class Claim:
    owner_id: str
    type: str
    insurer: str
    # What it was for, in the person's words.
    about: str
    made_on: date
    # None when it isn't known.
    amount: Decimal | None
    status: str
    # Bank payments a person linked, in order.
    payments: tuple[int, ...] = ()
    id: int = field(default=0, compare=False)


def checked_claim(claim: Claim, today: date) -> Claim:
    """The claim as it is saved, or InsuranceError."""
    insurer, about = " ".join(claim.insurer.split()), " ".join(claim.about.split())
    if claim.type not in TYPES:
        raise InsuranceError("Say which insurance it was made on.")
    if not insurer or len(insurer) > 80:
        raise InsuranceError("Give the insurer's name.")
    if not about or len(about) > 200:
        raise InsuranceError("Say in a few words what the claim was for.")
    if any(re.search(LONG_NUMBER_RE, text) or mask_pans_in_text(text) != text for text in (insurer, about)):
        raise InsuranceError("Leave policy, claim and PAN numbers out.")
    if claim.made_on > today:
        raise InsuranceError("The day it was made can't be in the future.")
    amount = claim.amount
    if amount is not None:
        if not amount.is_finite() or not 0 < amount <= _MAX_AMOUNT:
            raise InsuranceError("The amount has to be more than zero.")
        amount = amount.quantize(Decimal("0.01"))
    if claim.status not in STATUSES:
        raise InsuranceError("Say where the claim stands.")
    return replace(claim, insurer=insurer, about=about, amount=amount, payments=tuple(sorted(set(claim.payments))))


def load_claims(conn: sqlite3.Connection) -> list[Claim]:
    """Newest first. A read-only command can meet tables from before these."""
    if not has_table(conn, "bank_claims"):
        return []
    linked: dict[int, list[int]] = {}
    for claim_id, txn_id in conn.execute("SELECT claim_id, txn_id FROM bank_claim_payments ORDER BY txn_id"):
        linked.setdefault(claim_id, []).append(txn_id)
    return [
        Claim(
            r["owner_id"], r["type"], r["insurer"], r["about"], date.fromisoformat(r["made_on"]),
            None if r["amount"] is None else Decimal(r["amount"]), r["status"], tuple(linked.get(r["id"], ())), r["id"],
        )
        for r in conn.execute("SELECT * FROM bank_claims ORDER BY made_on DESC, id DESC")
    ]


def save_claim(conn: sqlite3.Connection, claim: Claim) -> int:
    """Add a claim as `checked_claim` returned it, or replace the one with its id, payments included."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        for txn_id in claim.payments:
            taken = conn.execute(
                "SELECT 1 FROM bank_claim_payments WHERE txn_id = ? AND claim_id <> ?", (txn_id, claim.id)
            ).fetchone()
            if taken:
                raise InsuranceError("This payment already belongs to another claim.")
        values = (
            claim.owner_id, claim.type, claim.insurer, claim.about, claim.made_on.isoformat(),
            None if claim.amount is None else f"{claim.amount:.2f}", claim.status,
        )
        claim_id: int | None = claim.id
        if claim.id:
            found = conn.execute(
                "UPDATE bank_claims SET owner_id = ?, type = ?, insurer = ?, about = ?, made_on = ?, amount = ?, "
                "status = ? WHERE id = ?", (*values, claim.id),
            )
            if not found.rowcount:
                raise InsuranceError("This claim isn't here any more.")
        else:
            claim_id = conn.execute(
                "INSERT INTO bank_claims (owner_id, type, insurer, about, made_on, amount, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*values, now_text()),
            ).lastrowid
        assert claim_id is not None
        conn.execute("DELETE FROM bank_claim_payments WHERE claim_id = ?", (claim_id,))
        conn.executemany(
            "INSERT INTO bank_claim_payments (txn_id, claim_id) VALUES (?, ?)", [(t, claim_id) for t in claim.payments]
        )
        bump_revision(conn)
    return claim_id


def remove_claim(conn: sqlite3.Connection, claim_id: int) -> bool:
    ensure_bank_schema(conn)
    with write_tx(conn):
        conn.execute("DELETE FROM bank_claim_payments WHERE claim_id = ?", (claim_id,))
        gone = conn.execute("DELETE FROM bank_claims WHERE id = ?", (claim_id,)).rowcount > 0
        bump_revision(conn)
    return gone


# --- What came of it -------------------------------------------------------------------------


@dataclass(slots=True)
class Outcome:
    claim: Claim
    # Linked payments that are still filed as money from an insurer.
    payments: list[Txn]
    # Payments that may belong to it, the likeliest first. Nothing is counted from them.
    suggested: list[Txn]

    @property
    def received(self) -> Decimal | None:
        """None while no payment is linked: that isn't nothing received."""
        return sum((t.credit for t in self.payments), ZERO) if self.payments else None

    @property
    def waiting(self) -> Decimal | None:
        """What may still come; None when the amount claimed isn't known."""
        if self.claim.status not in OPEN:
            return ZERO
        if self.claim.amount is None:
            return None
        return max(self.claim.amount - (self.received or ZERO), ZERO)

    @property
    def less(self) -> Decimal | None:
        """How much less than claimed a settled claim brought; None when that isn't known."""
        if self.claim.status != PAID or self.claim.amount is None or self.received is None:
            return None
        return max(self.claim.amount - self.received, ZERO)


def _fits(claim: Claim, t: Txn) -> bool:
    insurer = who.insurer_of(t)
    return (
        timedelta(0) <= t.posted - claim.made_on <= _ANSWERED_WITHIN
        and (claim.amount is None or t.credit <= claim.amount)
        and insurer.casefold() == claim.insurer.casefold()
    )


def outcomes(claims: Sequence[Claim], received: Iterable[tuple[Txn, str]]) -> list[Outcome]:
    """`received` is every payment from an insurer, with what it is."""
    paid = {t.id: (t, what) for t, what in received}
    taken = {i for c in claims for i in c.payments}
    out = []
    for c in claims:
        found = Outcome(c, [paid[i][0] for i in c.payments if i in paid], [])
        waiting = found.waiting
        if waiting is None or waiting > 0:
            fits = [t for i, (t, what) in paid.items() if i not in taken and what == CLAIM and _fits(c, t)]
            fits = [t for t in fits if waiting is None or t.credit <= waiting]
            fits.sort(key=lambda t: (t.credit != waiting, t.account.owner_id != c.owner_id, t.posted, t.id))
            found.suggested = fits[:_SUGGESTIONS]
        out.append(found)
    return out
