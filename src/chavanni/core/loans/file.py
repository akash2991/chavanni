"""Loans as entries of a file: written by `bank-choices export`, or by hand for `loans load`.

Nothing is named by a database id, as those are new after a rebuild. A loan is known by its lender, kind
and start date, a person by their label (and the PAN's last four characters), a property by its name, and
a payment by what the bank printed: its date and amount, and as much of the rest as is given.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.loans.owed import LoanTerms, load_loans
from chavanni.core.loans.schema import ensure_loan_schema, loan_schema_version
from chavanni.core.loans.store import LoanError, save_loan, set_balance, set_payee, set_payments

Entry = dict[str, Any]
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
                "lender": t.lender,
                "family_lender": people.get(t.lender_id, {"id": t.lender_id}) if t.lender_id else None,
                "kind": t.kind, "amount": f"{t.amount:.2f}", "start_date": t.start.isoformat(),
                "borrowers": [
                    {"person": people.get(owner, {"id": owner}), "share": f"{share:f}"}
                    for owner, share in t.borrowers
                ],
                "rate": None if t.rate is None else f"{t.rate:f}", "term_months": t.term_months,
                "emi": None if t.emi is None else f"{t.emi:.2f}",
                "property": names.get(t.property_id) if t.property_id else None,
                "note": t.note, "closed_on": t.closed_on.isoformat() if t.closed_on else None,
                "balances": [{"as_of": d.isoformat(), "balance": f"{b:.2f}"} for d, b in loan.balances],
                "payees": _payees(conn, loan.id),
                "payments": [payments[i] for i, linked in said if linked and i in payments],
                "not_payments": [payments[i] for i, linked in said if not linked and i in payments],
            }
        )
    return out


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


def _text(entry: Entry, name: str) -> str:
    value = entry.get(name)
    if not isinstance(value, str) or not value.strip():
        raise LoanError(f"“{name}” is missing.")
    return value.strip()


def _day(entry: Entry, name: str) -> date:
    try:
        return date.fromisoformat(str(entry.get(name)))
    except ValueError as exc:
        raise LoanError(f"“{name}” isn't a date such as 2026-04-30.") from exc


def _number(entry: Entry, name: str) -> Decimal:
    value = entry.get(name)
    # A JSON number with decimals is read as a binary float, which can't hold every amount.
    if not isinstance(value, str | int) or isinstance(value, bool):
        raise LoanError(f'“{name}” must be a number in quotes, such as "1500000.50".')
    try:
        return Decimal(str(value).replace(",", ""))
    except InvalidOperation as exc:
        raise LoanError(f"“{name}” isn't a number.") from exc


def _list(entry: Entry, name: str) -> list[Any]:
    value = entry.get(name) or []
    if not isinstance(value, list):
        raise LoanError(f"“{name}” must be a list.")
    return value


def _entries(entry: Entry, name: str) -> list[Entry]:
    value = _list(entry, name)
    if not all(isinstance(e, dict) for e in value):
        raise LoanError(f"“{name}” is damaged.")
    return value


def _terms(conn: sqlite3.Connection, e: Entry, find_person: FindPerson) -> LoanTerms:
    def person(value: object) -> str:
        found = find_person(value)
        if found is None:
            raise LoanError("a person it names isn't here, or more than one has that name.")
        return found

    months = e.get("term_months")
    if months is not None and (not isinstance(months, int) or isinstance(months, bool)):
        raise LoanError("“term_months” must be a whole number.")
    return LoanTerms(
        lender=_text(e, "lender"),
        lender_id=None if e.get("family_lender") is None else person(e["family_lender"]),
        kind=_text(e, "kind"), amount=_number(e, "amount"), start=_day(e, "start_date"),
        borrowers=tuple((person(b.get("person")), _number(b, "share")) for b in _entries(e, "borrowers")),
        rate=None if e.get("rate") is None else _number(e, "rate"), term_months=months,
        emi=None if e.get("emi") is None else _number(e, "emi"),
        property_id=None if e.get("property") is None else _property(conn, _text(e, "property")),
        note=str(e.get("note") or ""), closed_on=None if e.get("closed_on") is None else _day(e, "closed_on"),
    )


def _property(conn: sqlite3.Connection, name: str) -> int:
    found = conn.execute(
        "SELECT id FROM instruments WHERE kind = 'custom' AND name = ? COLLATE NOCASE", (name,)
    ).fetchall()
    if len(found) != 1:
        raise LoanError("its property isn't here, or more than one asset has that name. Add the property first.")
    return int(found[0][0])


def _find_payment(payments: Payments, entry: Entry) -> int:
    day, amount = _day(entry, "date"), _number(entry, "amount")
    balance = _number(entry, "balance") if entry.get("balance") else None
    wanted = {n: entry[n] for n in _NAMES if entry.get(n)} | {"date": day.isoformat(), "direction": "out"}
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
        found = conn.execute(
            "SELECT id FROM loans WHERE lender = ? AND kind = ? AND start_date = ?",
            (terms.lender, terms.kind, terms.start.isoformat()),
        ).fetchone()
        before = _state(conn, found[0]) if found else None
        loan_id = save_loan(conn, terms, found[0] if found else None)
        for b in _entries(e, "balances"):
            set_balance(conn, loan_id, _day(b, "as_of"), _number(b, "balance"))
        for payee in _list(e, "payees"):
            set_payee(conn, loan_id, str(payee), True)
        for name, linked in (("payments", True), ("not_payments", False)):
            for p in _entries(e, name):
                try:
                    set_payments(conn, loan_id, [_find_payment(payments, p)], linked)
                except LoanError as exc:
                    # The rest of the loan is still right without it.
                    missed.append(str(exc))
        return before, _state(conn, loan_id), missed


def _state(conn: sqlite3.Connection, loan_id: int) -> object:
    """Everything said about a loan, to tell whether an entry changes it."""
    loan = next(one for one in load_loans(conn, today_ist()) if one.id == loan_id)
    return replace(loan, payments=(), known=()), _payees(conn, loan_id), _said(conn, loan_id)
