"""Loans as entries of a file: written by `bank-choices export`, or by hand for `loans load`.

Nothing is named by a database id, as those are new after a rebuild. A loan is known by its lender, kind,
start date and what it was for (`store.same_loans`), a person by their label (and the PAN's last four characters), a property by its name, and
a payment by what the bank printed: its date and amount, and as much of the rest as is given.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from decimal import Decimal

from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.loans.entries import (
    Entry,
    day_of,
    entries_of,
    flag_of,
    list_of,
    number_of,
    text_of,
)
from chavanni.core.loans.owed import LoanTerms, load_loans
from chavanni.core.loans.schema import ensure_loan_schema, loan_schema_version
from chavanni.core.loans.store import (
    LoanError,
    add_said_payment,
    checked_said,
    remove_said_payment,
    same_loans,
    save_loan,
    set_balance,
    set_payee,
    set_payments,
)

# Every payment with what names it, as `choices_file` writes them.
Payments = Sequence[tuple[int, Entry]]
# Finds a person's `pan_id` from a label or an exported person.
FindPerson = Callable[[object], str | None]
_NAMES = ("bank", "last4", "date", "direction")


def export_loans(
    conn: sqlite3.Connection, payments: Mapping[int, Entry], people: Mapping[str, Entry]
) -> list[Entry]:
    if loan_schema_version(conn) == 0:
        return []
    names = {
        int(r[0]): str(r[1]) for r in conn.execute("SELECT id, name FROM instruments WHERE kind = 'custom'")
    }
    out = []
    for loan in load_loans(conn, today_ist()):
        t = loan.terms
        said = _said(conn, loan.id)
        out.append(
            {
                "for": t.purpose or None, "lender": t.lender or None,
                "family_lender": people.get(t.lender_id, {"id": t.lender_id}) if t.lender_id else None,
                "kind": t.kind, "amount": None if t.amount is None else f"{t.amount:.2f}",
                "start_date": t.start.isoformat() if t.start else None,
                "start_about": t.start_about or None, "closed": t.closed,
                "store": t.store or None, "price": None if t.price is None else f"{t.price:.2f}",
                "down_payment": None if t.down_payment is None else f"{t.down_payment:.2f}",
                "down_payment_certain": t.down_payment_certain, "all_payments": t.all_payments,
                "borrowers": [
                    {"person": people.get(owner, {"id": owner}), "share": f"{share:f}"}
                    for owner, share in t.borrowers
                ],
                "co_borrowers": [people.get(owner, {"id": owner}) for owner in t.co_borrowers],
                "rate": None if t.rate is None else f"{t.rate:f}", "term_months": t.term_months,
                "rates": [{"since": d.isoformat(), "rate": f"{r:f}"} for d, r in t.rates],
                "monthly_rest": t.monthly_rest,
                "emi": None if t.emi is None else f"{t.emi:.2f}",
                "property": names.get(t.property_id) if t.property_id else None,
                "note": t.note, "closed_on": t.closed_on.isoformat() if t.closed_on else None,
                "balances": [{"as_of": d.isoformat(), "balance": f"{b:.2f}"} for d, b in loan.balances],
                "payees": _payees(conn, loan.id),
                "received": _printed(payments, said, "in", True), "payments": _printed(payments, said, "out", True),
                "not_payments": _printed(payments, said, "out", False),
                "said_payments": [
                    {
                        "amount": f"{s.amount:.2f}", "date": s.paid_on and s.paid_on.isoformat(), "note": s.note,
                        "said_on": s.said_on.isoformat(),
                    }
                    for s in loan.said
                ],
            }
        )
    return out


def _printed(
    payments: Mapping[int, Entry], said: Sequence[tuple[int, bool]], direction: str, linked: bool
) -> list[Entry]:
    return [payments[i] for i, is_linked in said if i in payments and is_linked is linked
            and payments[i]["direction"] == direction]


def _payees(conn: sqlite3.Connection, loan_id: int) -> list[str]:
    return [
        str(r[0])
        for r in conn.execute("SELECT payee FROM loan_payees WHERE loan_id = ? ORDER BY payee", (loan_id,))
    ]


def _said(conn: sqlite3.Connection, loan_id: int) -> list[tuple[int, bool]]:
    return [
        (int(r[0]), bool(r[1]))
        for r in conn.execute(
            "SELECT txn_id, linked FROM loan_payments WHERE loan_id = ? ORDER BY txn_id", (loan_id,)
        )
    ]


def _terms(conn: sqlite3.Connection, e: Entry, find_person: FindPerson) -> LoanTerms:
    def person(value: object) -> str:
        found = find_person(value)
        if found is None:
            raise LoanError("a person it names isn't here, or more than one has that name.")
        return found

    months = e.get("term_months")
    if months is not None and (not isinstance(months, int) or isinstance(months, bool)):
        raise LoanError("“term_months” must be a whole number.")
    def number(name: str) -> Decimal | None:
        return None if e.get(name) is None else number_of(e, name)

    def text(name: str) -> str:
        return "" if e.get(name) is None else text_of(e, name)

    return LoanTerms(
        lender=text("lender"), purpose=text("for"), start_about=text("start_about"), store=text("store"),
        closed=flag_of(e, "closed", False), all_payments=flag_of(e, "all_payments", False),
        price=number("price"), down_payment=number("down_payment"),
        down_payment_certain=flag_of(e, "down_payment_certain", True),
        lender_id=None if e.get("family_lender") is None else person(e["family_lender"]),
        kind=text_of(e, "kind"),
        amount=number("amount"),
        start=None if e.get("start_date") is None else day_of(e, "start_date"),
        borrowers=tuple((person(b.get("person")), number_of(b, "share")) for b in entries_of(e, "borrowers")),
        co_borrowers=tuple(person(named) for named in list_of(e, "co_borrowers")),
        rate=number("rate"), term_months=months,
        rates=tuple(sorted((day_of(r, "since"), number_of(r, "rate")) for r in entries_of(e, "rates"))),
        monthly_rest=flag_of(e, "monthly_rest", False),
        emi=number("emi"),
        property_id=None if e.get("property") is None else _property(conn, text_of(e, "property")),
        note=str(e.get("note") or ""), closed_on=None if e.get("closed_on") is None else day_of(e, "closed_on"),
    )


def _property(conn: sqlite3.Connection, name: str) -> int:
    found = conn.execute(
        "SELECT id FROM instruments WHERE kind = 'custom' AND name = ? COLLATE NOCASE", (name,)
    ).fetchall()
    if len(found) != 1:
        raise LoanError("its property isn't here, or more than one asset has that name. Add the property first.")
    return int(found[0][0])


def find_payment(payments: Payments, entry: Entry, direction: str | None = "out") -> int:
    """The one payment an entry means. Without a `direction`, either way unless the entry says which."""
    day, amount = day_of(entry, "date"), number_of(entry, "amount")
    balance = number_of(entry, "balance") if entry.get("balance") else None
    wanted = {n: entry[n] for n in _NAMES if entry.get(n)} | {"date": day.isoformat()}
    if direction is not None:
        wanted["direction"] = direction
    fits = [
        (txn_id, p)
        for txn_id, p in payments
        if all(p[n] == v for n, v in wanted.items())
        and Decimal(p["amount"]) == amount
        and balance in (None, Decimal(p["balance"]))
    ]
    # Banks print a reference differently in another download, so it only decides between several.
    for name in ("reference", "nth"):
        if len(fits) > 1 and name in entry:
            fits = [f for f in fits if f[1][name] == entry[name]] or fits
    if len(fits) != 1:
        why = "more than one here fits, so add its “bank”, “last4” or “balance”" if fits else "it isn't here"
        raise LoanError(f"the payment of {day} wasn't linked: {why}.")
    return fits[0][0]


def load_loan(
    conn: sqlite3.Connection, e: Entry, payments: Payments, find_person: FindPerson
) -> tuple[object, object, list[str]]:
    """Save one entry. Returns what was saved about the loan before and after, and what didn't fit.

    Its fields replace a saved loan's. Balances, payees and payments are added to those saved.
    """
    missed: list[str] = []
    with write_tx(conn):
        ensure_loan_schema(conn)
        terms = _terms(conn, e, find_person)
        found = _saved(conn, terms)
        before = _state(conn, found[0]) if found else None
        loan_id = save_loan(conn, terms, found[0] if found else None)
        for b in entries_of(e, "balances"):
            set_balance(conn, loan_id, day_of(b, "as_of"), number_of(b, "balance"))
        for payee in list_of(e, "payees"):
            set_payee(conn, loan_id, str(payee), True)
        for name, direction, linked in (
            ("received", "in", True), ("payments", "out", True), ("not_payments", "out", False),
        ):
            for p in entries_of(e, name):
                try:
                    set_payments(conn, loan_id, [find_payment(payments, p, direction)], linked)
                except LoanError as exc:
                    # The rest of the loan is still right without it.
                    missed.append(str(exc))
        if "said_payments" in e:
            _set_said(conn, loan_id, entries_of(e, "said_payments"))
        return before, _state(conn, loan_id), missed


def _set_said(conn: sqlite3.Connection, loan_id: int, entries: list[Entry]) -> None:
    """All of them, so that a corrected amount never counts beside the old one. One already here, with the
    same amount, day and note, keeps the day it was said."""
    here = list(next(one.said for one in load_loans(conn, today_ist()) if one.id == loan_id))
    for s in here:
        remove_said_payment(conn, loan_id, s.id)
    for e in entries:
        new = checked_said(
            number_of(e, "amount"), None if e.get("date") is None else day_of(e, "date"), str(e.get("note") or ""),
            today_ist() if e.get("said_on") is None else day_of(e, "said_on"),
        )
        same = next((s for s in here if (s.amount, s.paid_on, s.note) == (new.amount, new.paid_on, new.note)), None)
        if same is not None:
            here.remove(same)
            new = same if e.get("said_on") is None else new
        add_said_payment(conn, loan_id, new)


def _saved(conn: sqlite3.Connection, terms: LoanTerms) -> sqlite3.Row | None:
    """The saved loan an entry is about. One saved without its amount is replaced also when its
    statement says another start date."""
    if same := same_loans(conn, terms):
        return same[0]
    unknown = conn.execute(
        "SELECT * FROM loans WHERE lender = ? AND kind = ? AND purpose = ? AND amount IS NULL AND NOT closed",
        (terms.lender, terms.kind, terms.purpose),
    ).fetchall()
    return unknown[0] if len(unknown) == 1 else None


def _state(conn: sqlite3.Connection, loan_id: int) -> object:
    """Everything said about a loan, to tell whether an entry changes it."""
    loan = next(one for one in load_loans(conn, today_ist()) if one.id == loan_id)
    return replace(loan, payments=(), received=(), known=()), _payees(conn, loan_id), _said(conn, loan_id)
