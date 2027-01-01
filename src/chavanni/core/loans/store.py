"""Save loans, their balances and which bank payments repaid them."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Collection
from dataclasses import replace
from datetime import date
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.notes import NoteError, checked_note
from chavanni.core.bank.splits import load_splits
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.asset_types import PROPERTY, save_asset_type
from chavanni.core.ledger.models import HUNDRED, ZERO
from chavanni.core.loans.owed import LoanTerms, SaidPayment
from chavanni.core.loans.schema import LOAN_TABLES, ensure_loan_schema

KINDS = {"home": "Home loan", "car": "Car loan", "personal": "Personal loan", "family": "Family loan", "other": "Loan"}
_MAX_AMOUNT = Decimal("1e13")
_MAX_TERM_MONTHS = 600


class LoanError(ValueError):
    """Why a loan can't be saved, in words for the person."""


def check_amount(value: Decimal, what: str, *, zero: bool = False) -> None:
    if not value.is_finite() or value < 0 or (value == 0 and not zero) or value > _MAX_AMOUNT:
        raise LoanError(f"{what} isn't a possible amount.")
    if value != value.quantize(Decimal("0.01")):
        raise LoanError(f"{what} can't have more than two decimals.")


def _check(conn: sqlite3.Connection, t: LoanTerms) -> None:
    today = today_ist()
    if not t.lender.strip() and not t.purpose.strip():
        raise LoanError("Say who lent the money, or what it was for.")
    if t.start is None and not t.closed:
        raise LoanError("Add the start date. Only a finished loan can be without one.")
    if t.start_about:
        _check_about(t, today)
    if t.kind not in KINDS:
        raise LoanError(f"The kind of loan is one of: {', '.join(KINDS)}.")
    if t.amount is not None:
        check_amount(t.amount, "The amount borrowed")
    if t.start is not None and t.start > today:
        raise LoanError("The start date is in the future.")
    if t.closed_on is not None and not (t.start or t.closed_on) <= t.closed_on <= today:
        raise LoanError("The closing date must be between the start date and today.")
    if any(not (rate.is_finite() and ZERO <= rate <= HUNDRED) for rate in (t.rate or ZERO, *(r for _, r in t.rates))):
        raise LoanError("The interest rate must be from 0 to 100 percent a year.")
    if t.rates and t.rate is not None:
        raise LoanError("Give one interest rate, or each rate with the day it began, not both.")
    days = [since for since, _ in t.rates]
    if len(set(days)) != len(days):
        raise LoanError("Two interest rates begin on the same day.")
    if any(not (t.start or since) <= since <= today for since in days):
        raise LoanError("The day a rate began must be between the loan's start and today.")
    if t.term_months is not None and not 1 <= t.term_months <= _MAX_TERM_MONTHS:
        raise LoanError(f"The term must be from 1 to {_MAX_TERM_MONTHS} months.")
    if t.emi is not None:
        check_amount(t.emi, "The EMI")
    if t.price is not None:
        check_amount(t.price, "The price")
    if t.down_payment is not None:
        check_amount(t.down_payment, "The down payment")
    owners = [owner for owner, _ in t.borrowers]
    known = {str(r[0]) for r in conn.execute("SELECT pan_id FROM pans")}
    if not owners or len(set(owners)) != len(owners) or not set(owners) <= known:
        raise LoanError("Choose who borrowed the money, each person once.")
    if any(not share.is_finite() or share <= 0 for _, share in t.borrowers):
        raise LoanError("Each borrower's share must be more than 0.")
    if sum((share for _, share in t.borrowers), ZERO) != HUNDRED:
        raise LoanError("The borrowers' shares must add up to 100%.")
    others = t.co_borrowers
    if len(set(others)) != len(others) or not set(others) <= known - set(owners) - {t.lender_id}:
        raise LoanError("Name each other borrower once. They can't have a share too, or be the lender.")
    if t.lender_id is not None and (t.lender_id not in known or t.lender_id in owners):
        raise LoanError("The lender must be a family member who isn't a borrower.")


def _check_about(t: LoanTerms, today: date) -> None:
    if t.start is not None:
        raise LoanError("Give the start date or an approximate one, not both.")
    if not re.fullmatch(r"\d{4}-\d\d(-\d\d)?", t.start_about):
        raise LoanError("An approximate start is a month such as 2025-04, or a day such as 2025-04-30.")
    try:
        first = date.fromisoformat(t.start_about if len(t.start_about) > len("2025-04") else f"{t.start_about}-01")
    except ValueError as exc:
        raise LoanError("The approximate start isn't a real date.") from exc
    if first > today:
        raise LoanError("The approximate start is in the future.")


def same_loans(conn: sqlite3.Connection, t: LoanTerms, loan_id: int | None = None) -> list[sqlite3.Row]:
    """Saved loans, other than `loan_id`, that these terms are about too: the same lender and kind, and the
    same start date and purpose as far as both are known."""
    return conn.execute(
        "SELECT * FROM loans WHERE lender = :lender AND kind = :kind AND id IS NOT :id AND ("
        "(purpose = :purpose COLLATE NOCASE AND (start_date IS NULL OR :start IS NULL OR start_date = :start)) "
        "OR (start_date = :start AND (purpose = '' OR :purpose = '')))",
        {
            "lender": t.lender.strip(), "kind": t.kind, "purpose": t.purpose.strip(), "id": loan_id,
            "start": t.start.isoformat() if t.start else None,
        },
    ).fetchall()


def save_loan(conn: sqlite3.Connection, terms: LoanTerms, loan_id: int | None = None) -> int:
    """Add a loan, or replace what is said about a saved one. Its balances and payments stay."""
    ensure_loan_schema(conn)
    terms = replace(terms, closed=terms.closed or terms.closed_on is not None)
    with write_tx(conn):
        _check(conn, terms)
        if same_loans(conn, terms, loan_id):
            raise LoanError(
                "This loan is already here: the same lender, kind and start date, or the same thing it was for."
            )
        if terms.property_id is not None:
            _mark_property(conn, terms.property_id)
        values = {
            "lender": terms.lender.strip(), "lender_id": terms.lender_id, "kind": terms.kind,
            "amount": None if terms.amount is None else f"{terms.amount:.2f}", "start_date": terms.start.isoformat() if terms.start else None,
            "rate": None if terms.rate is None else f"{terms.rate:f}", "term_months": terms.term_months,
            "emi": None if terms.emi is None else f"{terms.emi:.2f}", "property_id": terms.property_id,
            "note": terms.note.strip(),
            "closed_on": None if terms.closed_on is None else terms.closed_on.isoformat(),
            "closed": int(terms.closed), "purpose": terms.purpose.strip(),
            "start_about": terms.start_about, "store": terms.store.strip(),
            "price": None if terms.price is None else f"{terms.price:.2f}",
            "down_payment": None if terms.down_payment is None else f"{terms.down_payment:.2f}",
            "down_payment_certain": int(terms.down_payment_certain), "all_payments": int(terms.all_payments),
            "monthly_rest": int(terms.monthly_rest),
        }
        if loan_id is None:
            loan_id = conn.execute(
                f"INSERT INTO loans ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})",
                tuple(values.values()),
            ).lastrowid
            assert loan_id is not None
        else:
            _need(conn, loan_id)
            early = conn.execute(
                "SELECT 1 FROM loan_balances WHERE loan_id = ? AND as_of < ?",
                (loan_id, values["start_date"]),
            ).fetchone()
            if early:
                raise LoanError("A saved balance is from before this start date. Remove it first.")
            conn.execute(
                f"UPDATE loans SET {', '.join(f'{name} = ?' for name in values)} WHERE id = ?",
                (*values.values(), loan_id),
            )
        conn.execute("DELETE FROM loan_borrowers WHERE loan_id = ?", (loan_id,))
        conn.executemany(
            "INSERT INTO loan_borrowers (loan_id, owner_id, share) VALUES (?, ?, ?)",
            [(loan_id, owner, f"{share:f}") for owner, share in terms.borrowers],
        )
        conn.execute("DELETE FROM loan_rates WHERE loan_id = ?", (loan_id,))
        conn.executemany(
            "INSERT INTO loan_rates (loan_id, since, rate) VALUES (?, ?, ?)",
            [(loan_id, since.isoformat(), f"{rate:f}") for since, rate in terms.rates],
        )
        conn.execute("DELETE FROM loan_co_borrowers WHERE loan_id = ?", (loan_id,))
        conn.executemany(
            "INSERT INTO loan_co_borrowers (loan_id, owner_id) VALUES (?, ?)",
            [(loan_id, owner) for owner in terms.co_borrowers],
        )
    return loan_id


def _mark_property(conn: sqlite3.Connection, instrument_id: int) -> None:
    found = conn.execute("SELECT kind FROM instruments WHERE id = ?", (instrument_id,)).fetchone()
    if found is None or found[0] != "custom":
        raise LoanError("The linked property isn't one of your custom assets.")
    try:
        save_asset_type(conn, instrument_id, PROPERTY)
    except ValueError as exc:
        raise LoanError(str(exc)) from exc


def _need(conn: sqlite3.Connection, loan_id: int) -> sqlite3.Row:
    ensure_loan_schema(conn)
    found = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
    if found is None:
        raise LoanError("This loan isn't here any more.")
    return found


def delete_loan(conn: sqlite3.Connection, loan_id: int) -> None:
    with write_tx(conn):
        _need(conn, loan_id)
        for table in LOAN_TABLES[1:]:
            conn.execute(f"DELETE FROM {table} WHERE loan_id = ?", (loan_id,))
        conn.execute("DELETE FROM loans WHERE id = ?", (loan_id,))


def set_balance(conn: sqlite3.Connection, loan_id: int, day: date, balance: Decimal | None) -> None:
    """What the lender's statement says is owed at the end of a day; None removes it."""
    with write_tx(conn):
        loan = _need(conn, loan_id)
        if balance is None:
            conn.execute(
                "DELETE FROM loan_balances WHERE loan_id = ? AND as_of = ?", (loan_id, day.isoformat())
            )
            return
        check_amount(balance, "The balance", zero=True)
        if loan["start_date"] is None:
            raise LoanError("Add the loan's start date first.")
        if not loan["start_date"] <= day.isoformat() <= today_ist().isoformat():
            raise LoanError("The balance's date must be between the loan's start and today.")
        conn.execute(
            "INSERT INTO loan_balances (loan_id, as_of, balance) VALUES (?, ?, ?) "
            "ON CONFLICT(loan_id, as_of) DO UPDATE SET balance = excluded.balance",
            (loan_id, day.isoformat(), f"{balance:.2f}"),
        )


def set_payee(conn: sqlite3.Connection, loan_id: int, payee: str, linked: bool) -> None:
    """Every payment a borrower makes to this payee, past and future, repays the loan."""
    with write_tx(conn):
        _need(conn, loan_id)
        if not payee:
            raise LoanError("The bank names nobody on this payment, so link payments one by one.")
        other = conn.execute("SELECT loan_id FROM loan_payees WHERE payee = ?", (payee,)).fetchone()
        if linked and other and other[0] != loan_id:
            raise LoanError("This payee already repays another loan. Link its payments one by one.")
        conn.execute("DELETE FROM loan_payees WHERE payee = ? AND loan_id = ?", (payee, loan_id))
        if linked:
            conn.execute("INSERT INTO loan_payees (payee, loan_id) VALUES (?, ?)", (payee, loan_id))


def set_payments(
    conn: sqlite3.Connection, loan_id: int, txn_ids: Collection[int], linked: bool
) -> None:
    """Say that single bank payments are part of the loan, or that they aren't, whatever the payee.

    Money that left an account repaid it; money that came in is what was borrowed.
    """
    with write_tx(conn):
        start, splits = _need(conn, loan_id)["start_date"], load_splits(conn)
        for txn_id in txn_ids:
            row = conn.execute(
                "SELECT txn_date, debit FROM bank_transactions WHERE id = ?", (txn_id,)
            ).fetchone()
            if row is None:
                raise LoanError("This payment isn't here any more.")
            repaid = bool(Decimal(row["debit"]))
            if linked and repaid and start is not None and row["txn_date"] < start:
                raise LoanError("This payment is from before the loan began.")
            if linked and txn_id in splits and not any(
                p.category == (cat.LOAN_REPAYMENT if repaid else cat.BORROWED) for p in splits[txn_id]
            ):
                raise LoanError("This payment is split, and none of its parts is filed as a loan.")
            other = conn.execute(
                "SELECT 1 FROM loan_payments WHERE txn_id = ? AND linked = 1 AND loan_id != ?",
                (txn_id, loan_id),
            ).fetchone()
            if other:
                raise LoanError("This payment is already part of another loan.")
            if not (linked or repaid):
                # Nothing links money that came in by itself, so there is no answer to keep.
                conn.execute("DELETE FROM loan_payments WHERE txn_id = ? AND loan_id = ?", (txn_id, loan_id))
                continue
            conn.execute(
                "INSERT INTO loan_payments (txn_id, loan_id, linked) VALUES (?, ?, ?) "
                "ON CONFLICT(txn_id) DO UPDATE SET loan_id = excluded.loan_id, linked = excluded.linked",
                (txn_id, loan_id, int(linked)),
            )


def checked_said(amount: Decimal, paid_on: date | None, note: str, said_on: date) -> SaidPayment:
    """A payment back that only the person's word proves, as it is saved."""
    check_amount(amount, "The amount paid back")
    if max(paid_on or said_on, said_on) > today_ist():
        raise LoanError("The day it was paid back can't be in the future.")
    try:
        text = checked_note(note, said_on)
    except NoteError as exc:
        raise LoanError(str(exc)) from exc
    return SaidPayment(amount, paid_on, text.text if text else "", said_on)


def add_said_payment(conn: sqlite3.Connection, loan_id: int, said: SaidPayment) -> None:
    """`said` is from `checked_said`."""
    with write_tx(conn):
        start = _need(conn, loan_id)["start_date"]
        if start is not None and said.paid_on is not None and said.paid_on.isoformat() < start:
            raise LoanError("This payment is from before the loan began.")
        conn.execute(
            "INSERT INTO loan_said_payments (loan_id, amount, paid_on, note, said_on) VALUES (?, ?, ?, ?, ?)",
            (
                loan_id, f"{said.amount:.2f}", said.paid_on.isoformat() if said.paid_on else None, said.note,
                said.said_on.isoformat(),
            ),
        )


def remove_said_payment(conn: sqlite3.Connection, loan_id: int, payment_id: int) -> None:
    with write_tx(conn):
        _need(conn, loan_id)
        gone = conn.execute("DELETE FROM loan_said_payments WHERE id = ? AND loan_id = ?", (payment_id, loan_id))
        if not gone.rowcount:
            raise LoanError("This payment isn't here any more.")
