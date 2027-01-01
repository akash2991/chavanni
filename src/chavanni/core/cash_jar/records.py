"""The records in the app that a cash entry can point to, and what each says now.

To add a kind of record, write a class like those here and list it in `KINDS`. An entry keeps only what finds the record; its amount, day and person are read each time.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cached_property
from typing import Any, Protocol

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import BankBook, Txn, loan_friend
from chavanni.core.bank.choices_file import payment_entries
from chavanni.core.bank.friend_store import FriendCash, cash_of, load_friend_cash
from chavanni.core.bank.narration import payee_key
from chavanni.core.cash_jar.store import IN, OUT, CashJarError, Reference
from chavanni.core.clock import today_ist
from chavanni.core.ledger.cash import DEPOSIT_TDS_KEY
from chavanni.core.ledger.models import Ledger, LedgerEvent
from chavanni.core.loans.entries import day_of, number_of, text_of
from chavanni.core.loans.file import find_payment
from chavanni.core.loans.owed import Loan, load_loans
from chavanni.core.loans.properties import FROM_FILE, saved_properties
from chavanni.core.loans.store import KINDS as LOAN_KINDS

BANK = "bank"
APP = "app"

_BROUGHT = frozenset({"SELL", "REDEMPTION", "INTEREST", "DIVIDEND", "WITHDRAWAL"})
_TOOK = frozenset({"BUY", "CONTRIBUTION"})


class GoneError(LookupError):
    """The record can't be read any more, in words for the person."""


@dataclass(frozen=True, slots=True)
class Found:
    """What a record says now."""

    amount: Decimal
    day: date | None
    name: str
    # BANK, or APP.
    proof: str
    owner_id: str | None = None
    owner_label: str = ""
    # Where to open it.
    instrument_id: int | None = None
    txn_id: int | None = None
    # Something about it that no longer fits cash.
    warning: str = ""


@dataclass
class Sources:
    """Everything records are read from."""

    conn: sqlite3.Connection
    ledger: Ledger
    # With its categories filled in; None without bank statements.
    book: BankBook | None

    @cached_property
    def events(self) -> dict[int, LedgerEvent]:
        """Reversed ones aren't in it."""
        return {ev.id: ev for ev in self.ledger.events}

    @cached_property
    def txns(self) -> dict[int, Txn]:
        return self.book.by_id() if self.book else {}

    @cached_property
    def payments(self) -> list[tuple[int, dict[str, Any]]]:
        return payment_entries(self.conn) if self.book else []

    @cached_property
    def properties(self) -> dict[int, dict[str, Any]]:
        return saved_properties(self.conn)

    @cached_property
    def loans(self) -> dict[int, Loan]:
        return {loan.id: loan for loan in load_loans(self.conn, today_ist())}

    @cached_property
    def friend_cash(self) -> list[FriendCash]:
        return load_friend_cash(self.conn)

    def label(self, owner_id: str | None) -> str:
        return next((p.label for p in self.ledger.pans.values() if p.pan_id == owner_id), "")

    def person(self, who: object) -> str | None:
        """A `pan_id` from a name in a file, or None."""
        fits = [
            p.pan_id for p in self.ledger.pans.values()
            if isinstance(who, str) and who.strip().casefold() in (p.pan_id.casefold(), p.label.strip().casefold())
        ]
        return fits[0] if len(fits) == 1 else None


def _one[T](fits: Iterable[T], what: str) -> T:
    found = list(fits)
    if len(found) != 1:
        raise CashJarError(
            f"more than one {what} fits, so say more about it." if found else f"there is no {what} here."
        )
    return found[0]


class RecordKind(Protocol):
    # Its key in an entry's reference.
    key: str

    def find(self, of: Sources, direction: str, named: Reference) -> Reference:
        """What to keep of a record a file names. Raises CashJarError unless exactly one fits."""

    def name(self, of: Sources, kept: Reference) -> Reference:
        """The record as a file names it, without a database id."""

    def read(self, of: Sources, direction: str, kept: Reference) -> Found:
        """What it says now. Raises GoneError."""


class _Payment:
    """A row of a bank statement: cash withdrawn, or paid in."""

    key = "payment"

    def find(self, of: Sources, direction: str, named: Reference) -> Reference:
        # Cash in hand comes from money out of the bank, and the other way round.
        way = {IN: cat.OUT, OUT: cat.IN}.get(direction) or named[self.key].get("direction", cat.OUT)
        return {self.key: find_payment(of.payments, named[self.key], way)}

    def name(self, of: Sources, kept: Reference) -> Reference:
        return {self.key: dict(of.payments)[kept[self.key]]}

    def read(self, of: Sources, direction: str, kept: Reference) -> Found:
        t = of.txns.get(kept[self.key])
        if t is None:
            raise GoneError("The bank payment it points to isn't in the app any more.")
        if direction == IN:
            # Of a split withdrawal only the cash came into the jar.
            t = t.part(cat.CASH) or t
        category = cat.BY_KEY[t.category].label
        return Found(
            amount=t.moved, day=t.posted, proof=BANK, owner_id=t.account.owner_id, owner_label=t.account.owner_label,
            name=f"Withdrawn, {t.account.label}" if t.debit else f"Paid into {t.account.label}", txn_id=t.id,
            warning=(
                f"Bank files this payment as “{category}”, not as cash."
                if direction == IN and t.category != cat.CASH else ""
            ),
        )


class _Transaction:
    """A purchase, sale or payout of an investment."""

    key = "transaction"

    def _fits(self, of: Sources, ev: LedgerEvent, direction: str) -> bool:
        return (
            ev.event_type in (_BROUGHT if direction == IN else _TOOK) and ev.currency == "INR"
            and not ev.native_currency and ev.instrument_id in of.ledger.instruments
        )

    def find(self, of: Sources, direction: str, named: Reference) -> Reference:
        e = named[self.key]
        name, kind, day = text_of(e, "asset").casefold(), text_of(e, "type").upper(), day_of(e, "date")
        amount = number_of(e, "amount") if e.get("amount") else None
        ev = _one(
            (
                ev for ev in of.ledger.events
                if self._fits(of, ev, direction) and (ev.event_type, ev.trade_date) == (kind, day)
                and of.ledger.instruments[ev.instrument_id].name.casefold() == name and amount in (None, ev.amount)
            ),
            "such transaction",
        )
        if ev.detail.get(FROM_FILE):
            raise CashJarError("name this property's part or cost instead of its transaction.")
        return {self.key: ev.id}

    def name(self, of: Sources, kept: Reference) -> Reference:
        ev = of.events[kept[self.key]]
        return {
            self.key: {
                "asset": of.ledger.instruments[ev.instrument_id].name, "type": ev.event_type,
                "date": ev.trade_date.isoformat(), "amount": f"{ev.amount:f}",
            }
        }

    def read(self, of: Sources, direction: str, kept: Reference) -> Found:
        ev = of.events.get(kept[self.key])
        if ev is None or not self._fits(of, ev, direction):
            raise GoneError("The transaction it points to was changed or deleted.")
        pan = of.ledger.accounts[ev.account_id].owner_pan
        owner = of.ledger.pans.get(pan) if pan else None
        tds = Decimal(str(ev.detail.get(DEPOSIT_TDS_KEY) or 0))
        return Found(
            amount=ev.amount + ev.fees if direction == OUT else ev.amount - ev.fees - tds, day=ev.trade_date,
            name=of.ledger.instruments[ev.instrument_id].name, proof=APP, instrument_id=ev.instrument_id,
            owner_id=owner.pan_id if owner else None, owner_label=owner.label if owner else "",
        )


class _Property:
    """A part of a property's price, or a cost of buying it, as its file says."""

    key = "property"

    def _entry(self, of: Sources, kept: Reference) -> dict[str, Any]:
        entry = of.properties.get(kept[self.key])
        if entry is None:
            raise GoneError("The property it points to was changed or deleted.")
        return entry

    def _paid(self, entry: dict[str, Any], kept: Reference) -> list[dict[str, Any]]:
        if "cost" in kept:
            return [c for c in entry["costs"] if c["kind"] == kept["cost"]]
        wanted = kept["part"]
        return [p for p in entry["parts"] if all(p[k] == v for k, v in wanted.items())]

    def find(self, of: Sources, direction: str, named: Reference) -> Reference:
        if direction != OUT:
            raise CashJarError("a property can only be cash out.")
        wanted = text_of(named, self.key).casefold()
        instrument_id = _one((i for i, e in of.properties.items() if e["name"].casefold() == wanted), "such property")
        if "cost" in named:
            kept: Reference = {self.key: instrument_id, "cost": text_of(named, "cost")}
        else:
            part = named.get("part")
            if not isinstance(part, dict):
                raise CashJarError("say which “part” or “cost” of the property it is.")
            kept = {self.key: instrument_id, "part": {"date": day_of(part, "date").isoformat()}}
            if "paid_by" in part:
                payer = part["paid_by"]
                person = of.person(payer)
                kept["part"]["paid_by"] = {"id": person} if person else payer
            if "amount" in part:
                kept["part"]["amount"] = f"{number_of(part, 'amount'):.2f}"
        _one(self._paid(of.properties[instrument_id], kept), "such part or cost")
        return kept

    def name(self, of: Sources, kept: Reference) -> Reference:
        entry = self._entry(of, kept)
        if "cost" in kept:
            return {self.key: entry["name"], "cost": kept["cost"]}
        part = dict(kept["part"])
        if isinstance(part.get("paid_by"), dict):
            part["paid_by"] = of.label(part["paid_by"]["id"])
        return {self.key: entry["name"], "part": part}

    def read(self, of: Sources, _direction: str, kept: Reference) -> Found:
        entry = self._entry(of, kept)
        paid = self._paid(entry, kept)
        if len(paid) != 1:
            raise GoneError("The part of the property it points to was changed or deleted.")
        owners = [o["person"]["id"] for o in entry["owners"]]
        # Whose cash it was isn't known when several own it.
        owner = owners[0] if len(owners) == 1 else None
        return Found(
            amount=Decimal(paid[0]["amount"]), day=date.fromisoformat(paid[0]["date"]) if paid[0]["date"] else None,
            name=f"{entry['name']}, {kept['cost']}" if "cost" in kept else entry["name"], proof=APP,
            instrument_id=kept[self.key], owner_id=owner, owner_label=of.label(owner),
        )


class _BorrowedLoan:
    """The amount of a loan that was taken in cash."""

    key = "loan"

    def find(self, of: Sources, direction: str, named: Reference) -> Reference:
        if direction != IN:
            raise CashJarError("a loan you took can only be cash in.")
        e = named[self.key]
        wanted = text_of(e, "lender").casefold(), text_of(e, "kind"), day_of(e, "start_date")
        loan = _one(
            (n for n in of.loans.values() if (n.terms.lender.casefold(), n.terms.kind, n.terms.start) == wanted),
            "such loan",
        )
        return {self.key: loan.id}

    def name(self, of: Sources, kept: Reference) -> Reference:
        t = of.loans[kept[self.key]].terms
        return {self.key: {"lender": t.lender, "kind": t.kind, "start_date": t.start.isoformat()}}

    def read(self, of: Sources, _direction: str, kept: Reference) -> Found:
        loan = of.loans.get(kept[self.key])
        if loan is None:
            raise GoneError("The loan it points to was deleted.")
        if loan.terms.amount is None:
            raise GoneError("The amount of the loan it points to isn't known.")
        borrowers = [owner for owner, _share in loan.terms.borrowers]
        owner = borrowers[0] if len(borrowers) == 1 else None
        return Found(
            amount=loan.terms.amount, day=loan.terms.start, proof=APP, owner_id=owner, owner_label=of.label(owner),
            name=f"{LOAN_KINDS[loan.terms.kind]}, {loan.terms.lender}",
        )


class _FriendCash:
    """What a friend gave back in cash, as said with the loan. It has no id that lasts, so its amount finds it."""

    key = "friend_cash"

    def _said(self, of: Sources, friend: str, amount: str, day: str | None) -> list[FriendCash]:
        # A day that is filled in later is still the same cash.
        return [
            c for c in cash_of(of.friend_cash, friend)
            if f"{c.amount:.2f}" == amount and (day is None or (c.paid_on and c.paid_on.isoformat()) == day)
        ]

    def find(self, of: Sources, direction: str, named: Reference) -> Reference:
        if direction != IN:
            raise CashJarError("what a friend gave back can only be cash in.")
        e = named[self.key]
        friend, amount = text_of(e, "friend"), f"{number_of(e, 'amount'):.2f}"
        day = None if e.get("date") is None else day_of(e, "date").isoformat()
        _one(self._said(of, friend, amount, day), "such cash from this friend")
        return {self.key: {"friend": friend, "amount": amount, "date": day}}

    def name(self, of: Sources, kept: Reference) -> Reference:
        self.read(of, IN, kept)
        return kept

    def read(self, of: Sources, _direction: str, kept: Reference) -> Found:
        e = kept[self.key]
        said = self._said(of, e["friend"], e["amount"], e["date"])
        if len(said) != 1:
            raise GoneError("The cash this friend gave back was changed or deleted in Loans.")
        lent_by = {
            t.account.owner_id for t in of.txns.values()
            if of.book and any(p.category == cat.LENT for p in t.counted) and loan_friend(of.book, t) == payee_key(e["friend"])
        }
        owner = lent_by.pop() if len(lent_by) == 1 else None
        return Found(
            amount=said[0].amount, day=said[0].paid_on, name=f"{said[0].friend}, loan returned", proof=APP,
            owner_id=owner, owner_label=of.label(owner),
        )


KINDS: Mapping[str, RecordKind] = {
    k.key: k for k in (_Payment(), _Transaction(), _Property(), _BorrowedLoan(), _FriendCash())
}


def is_payment(reference: Reference | None) -> bool:
    return _Payment.key in (reference or {})


def kind_of(reference: Reference) -> RecordKind:
    found = [KINDS[k] for k in reference if k in KINDS]
    if len(found) != 1:
        raise CashJarError(f"its “record” must have one of: {', '.join(KINDS)}.")
    return found[0]
