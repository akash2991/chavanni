"""What is owed on a loan on any day, from what is known about it.

It starts from the newest balance on the lender's statement, or from the amount borrowed. With a rate,
each linked payment pays the interest first (`schedule.py`), at the rate of its own days. That needs
every payment, so it goes only as far as the bank statements do, and stays there. A rate of 0 takes
payments straight off. Without a rate nothing is worked out: how much of an EMI was interest isn't
known, and a rate is never guessed.
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.narration import payee_key, read_party
from chavanni.core.bank.schema import bank_schema_version
from chavanni.core.bank.splits import Split, load_splits
from chavanni.core.bank.store import load_coverage
from chavanni.core.clock import add_months
from chavanni.core.ledger.models import HUNDRED, ZERO, Ledger
from chavanni.core.loans.schedule import Account, by_day, by_month, first_of, paid_through
from chavanni.core.loans.schema import loan_schema_version

# HDFC Bank prints an EMI of its own loan as "EMI 000000001 CHQ ...", without a name.
_OWN_EMI_RE = re.compile(r"\bEMI\s+(\d{6,})", re.IGNORECASE)

# A loan without interest is repaid in full when less than this is left, as between friends: people round.
SETTLED_WITHIN = Decimal(10)

# How the amount owed is known.
STATEMENT = "statement"
WORKED_OUT = "worked_out"
REPAID = "repaid"
BORROWED = "borrowed"
CLOSED = "closed"
UNKNOWN = "unknown"

# How what was paid on a finished loan is known.
FROM_BANK = "bank"
FROM_EMI = "emi"


@dataclass(frozen=True, slots=True)
class LoanTerms:
    """What a person says about a loan. None is something they didn't say."""

    # Empty when it isn't known.
    lender: str
    # The lender's `pan_id`, when a member of the family lent it.
    lender_id: str | None
    kind: str
    amount: Decimal | None
    # Only a finished loan can be without one.
    start: date | None
    # Each borrower's `pan_id` and share, in percent.
    borrowers: tuple[tuple[str, Decimal], ...]
    rate: Decimal | None = None
    term_months: int | None = None
    emi: Decimal | None = None
    property_id: int | None = None
    note: str = ""
    closed_on: date | None = None
    # Finished, even when the day isn't known.
    closed: bool = False
    # What the money was for, such as "TV".
    purpose: str = ""
    # A month or day, such as "2025-04", when only that much is known, instead of `start`.
    start_about: str = ""
    # For something bought: where, its price, and what was paid up front.
    store: str = ""
    price: Decimal | None = None
    down_payment: Decimal | None = None
    down_payment_certain: bool = True
    # The linked bank payments are all that was ever paid.
    all_payments: bool = False
    # A floating rate: each from its day, oldest first. `rate` is then None.
    rates: tuple[tuple[date, Decimal], ...] = ()
    # Interest is by the month, on its opening principal.
    monthly_rest: bool = False
    # The `pan_id` of others the papers name as borrowers, without saying their share. They count nothing.
    co_borrowers: tuple[str, ...] = ()

    def rate_on(self, day: date) -> Decimal | None:
        """None when it isn't known: a rate isn't taken to be older than the day it was given for."""
        return next((rate for since, rate in reversed(self.rates) if since <= day), None) if self.rates else self.rate

    def rate_changes(self, after: date, before: date) -> list[date]:
        return [since for since, _ in self.rates if after < since < before]

    @property
    def named(self) -> set[str]:
        """Everyone who borrowed it, with a share or without."""
        return {*self.co_borrowers, *(owner for owner, _ in self.borrowers)}


@dataclass(frozen=True, slots=True)
class LoanPayment:
    txn_id: int
    day: date
    amount: Decimal


@dataclass(frozen=True, slots=True)
class SaidPayment:
    """Paid back in a way no bank row shows, such as by card or in cash. Only the person's word proves it."""

    amount: Decimal
    # None when the day isn't known.
    paid_on: date | None
    note: str
    said_on: date
    id: int = field(default=0, compare=False)

    @property
    def day(self) -> date:
        """It was paid by then: without its own day, the day it was said."""
        return self.paid_on or self.said_on


@dataclass(frozen=True, slots=True)
class PaidInAll:
    """What was paid on a finished loan."""

    amount: Decimal
    how: str
    # False when some payments can be missing from it.
    complete: bool


@dataclass(frozen=True, slots=True)
class Owed:
    amount: Decimal
    how: str
    # The day `amount` is true for. It can be earlier than the day asked about; None for a loan that
    # closed on a day nobody knows.
    as_of: date | None
    # Linked payments up to the day asked about that `amount` doesn't take off.
    not_taken_off: int = 0

    @property
    def estimated(self) -> bool:
        return self.how in (BORROWED, WORKED_OUT) or self.not_taken_off > 0


@dataclass(frozen=True, slots=True)
class Loan:
    id: int
    terms: LoanTerms
    # Oldest first.
    balances: tuple[tuple[date, Decimal], ...] = ()
    payments: tuple[LoanPayment, ...] = ()
    said: tuple[SaidPayment, ...] = ()
    # The bank payments that the borrowed money came in by. They prove it, and change nothing that is owed.
    received: tuple[LoanPayment, ...] = ()
    # Days for which every payment is known: those the paying accounts' statements cover.
    known: tuple[tuple[date, date], ...] = ()

    @property
    def repaid(self) -> tuple[LoanPayment | SaidPayment, ...]:
        """Everything paid back, oldest first: what the bank shows, and what the person said."""
        return tuple(sorted((*self.payments, *self.said), key=lambda p: p.day)) if self.said else self.payments

    def paid(self, day: date) -> Decimal:
        return sum((p.amount for p in self.repaid if p.day <= day), ZERO)

    @property
    def paid_in_all(self) -> PaidInAll | None:
        """The payments back that are known, or without any an EMI for every month."""
        t = self.terms
        every_emi = None if t.emi is None or t.term_months is None else t.emi * t.term_months
        if self.repaid:
            paid = sum((p.amount for p in self.repaid), ZERO)
            return PaidInAll(paid, FROM_BANK, t.all_payments or (every_emi is not None and paid >= every_emi))
        if every_emi is None or t.term_months is None:
            return None
        if t.start and t.closed_on and t.closed_on < add_months(t.start, t.term_months - 1):
            # Closed early, so not every EMI was paid.
            return None
        return PaidInAll(every_emi, FROM_EMI, complete=True)

    @property
    def interest_paid(self) -> Decimal | None:
        """What a finished loan cost over the amount borrowed. None unless that and every payment are known."""
        paid, borrowed = self.paid_in_all, self.terms.amount
        if paid is None or borrowed is None or not paid.complete or paid.amount <= borrowed - SETTLED_WITHIN:
            return None
        return max(ZERO, paid.amount - borrowed)

    def owed(self, day: date) -> Owed | None:
        """None before the loan began, or when neither the amount borrowed nor a balance is known."""
        t = self.terms
        if t.start is None or (t.closed and t.closed_on is None):
            # It is over, and nobody knows on which days something was owed, so none of them counts it.
            return Owed(ZERO, CLOSED, t.closed_on)
        if day < t.start:
            return None
        if t.closed_on is not None and day >= t.closed_on:
            return Owed(ZERO, CLOSED, t.closed_on)
        start, base, how = self._base(day, t.start)
        if base is None:
            return None
        # The lender's figure has that day's payment in it already.
        since = start if how == BORROWED else start + timedelta(days=1)
        later = [p for p in self.repaid if since <= p.day <= day]
        if t.rate == 0:
            left = max(ZERO, base - sum((p.amount for p in later), ZERO))
            if later and left < SETTLED_WITHIN:
                return Owed(ZERO, CLOSED, later[-1].day)
            return Owed(left, REPAID if later or how == BORROWED else how, day if later else start)
        until = self._known_until(since)
        if not self.has_rate(start) or until is None or (how == BORROWED and not self.repaid):
            return Owed(base, how, start, len(later))
        until = min(until, day)
        account = self.account(start, base, until, began=how == BORROWED)
        if how == STATEMENT and not later and account.owed == base:
            return Owed(base, how, start)
        return Owed(account.owed, WORKED_OUT, until, len(later) - len(account.divided))

    def _base(self, day: date, start: date) -> tuple[date, Decimal | None, str]:
        """The newest balance by then and its day, or the amount borrowed."""
        return next(
            ((on, balance, STATEMENT) for on, balance in reversed(self.balances) if on <= day),
            (start, self.terms.amount, BORROWED),
        )

    def has_rate(self, on: date) -> bool:
        """The interest rate is known for every day from then."""
        start = self.terms.start or on
        return self.terms.rate_on(max(start, self.next_month(on)) if self.terms.monthly_rest else on) is not None

    def account(self, start: date, base: Decimal, until: date, *, began: bool) -> Account:
        """`base`, a balance at the end of `start`, with the payments since taken off. With `began` it is the
        amount borrowed, and that day's own payments count too."""
        later = [p for p in self.repaid if (start <= p.day if began else start < p.day) and p.day <= until]
        if self.terms.monthly_rest:
            return by_month(self.terms, base, self.next_month(start, began=began), until, later)
        return by_day(self.terms, base, start, until, later)

    def next_month(self, on: date, *, began: bool = False) -> date:
        """The first month whose interest isn't paid by the end of that day, when it is by the month."""
        month = first_of(self.terms.start or on)
        if began:
            return month
        for p in self.repaid:
            if p.day <= on:
                month = max(month, paid_through(self.terms, p.day))
        # Long behind, so its payments aren't all here: the lender's balance then has them.
        return month if month >= add_months(first_of(on), -1) else first_of(on)

    def _known_until(self, first: date) -> date | None:
        """The last day up to which no payment since `first` can be missing."""
        return next((end for start, end in self.known if start <= first <= end), None)

    def part(self, people: Collection[str] | None) -> tuple[Decimal, Decimal]:
        """How much of the loan these people owe, and are owed, as parts of 1. None is the family.

        What one of them lent another cancels out.
        """
        share = sum(
            (s for owner, s in self.terms.borrowers if people is None or owner in people), ZERO
        ) / HUNDRED
        lender = self.terms.lender_id
        if lender is not None and (people is None or lender in people):
            return ZERO, 1 - share
        return share, ZERO


def loan_payee(narration: str) -> str:
    """What "always for this payee" is saved under: as in the bank's own rules, or the loan's number."""
    party = read_party(narration)
    if found := party.payee or payee_key(party.upi_id):
        return found
    own = _OWN_EMI_RE.search(narration)
    return f"EMI {own[1]}" if own else ""


def load_loans(conn: sqlite3.Connection, as_of: date) -> tuple[Loan, ...]:
    """Every loan, with its balances and payments up to that day. Oldest first."""
    version = loan_schema_version(conn)
    if version == 0:
        return ()
    borrowers: dict[int, list[tuple[str, Decimal]]] = defaultdict(list)
    for loan_id, owner_id, share in conn.execute(
        "SELECT loan_id, owner_id, share FROM loan_borrowers ORDER BY rowid"
    ):
        borrowers[loan_id].append((str(owner_id), Decimal(share)))
    balances: dict[int, list[tuple[date, Decimal]]] = defaultdict(list)
    for loan_id, day, balance in conn.execute(
        "SELECT loan_id, as_of, balance FROM loan_balances WHERE as_of <= ? ORDER BY as_of",
        (as_of.isoformat(),),
    ):
        balances[loan_id].append((date.fromisoformat(day), Decimal(balance)))
    said: dict[int, list[SaidPayment]] = defaultdict(list)
    for r in conn.execute(
        "SELECT id, loan_id, amount, paid_on, note, said_on FROM loan_said_payments "
        "WHERE COALESCE(paid_on, said_on) <= ? ORDER BY paid_on IS NULL, paid_on, id", (as_of.isoformat(),),
    ) if version >= 5 else ():
        said[r[1]].append(SaidPayment(
            Decimal(r[2]), date.fromisoformat(r[3]) if r[3] else None, r[4], date.fromisoformat(r[5]), r[0],
        ))
    rates: dict[int, list[tuple[date, Decimal]]] = defaultdict(list)
    co_borrowers: dict[int, list[str]] = defaultdict(list)
    if version >= 6:
        for loan_id, since, rate in conn.execute("SELECT loan_id, since, rate FROM loan_rates ORDER BY since"):
            rates[loan_id].append((date.fromisoformat(since), Decimal(rate)))
        for loan_id, owner_id in conn.execute("SELECT loan_id, owner_id FROM loan_co_borrowers ORDER BY rowid"):
            co_borrowers[loan_id].append(str(owner_id))
    # Only saving a loan upgrades the tables, so they can still be without these.
    later = "" if version >= 4 else (
        ", '' AS purpose, closed_on IS NOT NULL AS closed, '' AS start_about, '' AS store, NULL AS price, "
        "NULL AS down_payment, 1 AS down_payment_certain, 0 AS all_payments"
    )
    later += "" if version >= 6 else ", 0 AS monthly_rest"
    loans = [
        Loan(
            r["id"],
            LoanTerms(
                lender=r["lender"], lender_id=r["lender_id"], kind=r["kind"],
                amount=None if r["amount"] is None else Decimal(r["amount"]),
                start=date.fromisoformat(r["start_date"]) if r["start_date"] else None, borrowers=tuple(borrowers[r["id"]]),
                rate=None if r["rate"] is None else Decimal(r["rate"]), term_months=r["term_months"],
                emi=None if r["emi"] is None else Decimal(r["emi"]), property_id=r["property_id"],
                note=r["note"], closed_on=date.fromisoformat(r["closed_on"]) if r["closed_on"] else None,
                closed=bool(r["closed"]), purpose=r["purpose"], start_about=r["start_about"], store=r["store"],
                price=None if r["price"] is None else Decimal(r["price"]),
                down_payment=None if r["down_payment"] is None else Decimal(r["down_payment"]),
                down_payment_certain=bool(r["down_payment_certain"]), all_payments=bool(r["all_payments"]),
                rates=tuple(rates[r["id"]]), monthly_rest=bool(r["monthly_rest"]),
                co_borrowers=tuple(co_borrowers[r["id"]]),
            ),
            tuple(balances[r["id"]]),
            said=tuple(said[r["id"]]),
        )
        for r in conn.execute(f"SELECT *{later} FROM loans ORDER BY start_date IS NULL, start_date, id")
    ]
    if not loans or bank_schema_version(conn) == 0:
        return tuple(loans)
    return _with_payments(conn, loans, as_of)


def _with_payments(conn: sqlite3.Connection, loans: list[Loan], as_of: date) -> tuple[Loan, ...]:
    payees = {str(r[0]): int(r[1]) for r in conn.execute("SELECT payee, loan_id FROM loan_payees")}
    said = {
        int(r[0]): (int(r[1]), bool(r[2]))
        for r in conn.execute("SELECT txn_id, loan_id, linked FROM loan_payments")
    }
    terms, splits = {loan.id: loan.terms for loan in loans}, load_splits(conn)
    paid: dict[int, list[LoanPayment]] = defaultdict(list)
    accounts: dict[int, set[int]] = defaultdict(set)
    first = min(t.start or date.min for t in terms.values()).isoformat()
    for txn_id, account_id, owner_id, day, debit, narration in conn.execute(
        "SELECT t.id, t.account_id, a.owner_id, t.txn_date, t.debit, t.narration "
        "FROM bank_transactions t JOIN bank_accounts a ON a.id = t.account_id "
        "WHERE t.txn_date BETWEEN ? AND ? AND t.debit != '0.00' "
        "ORDER BY t.txn_date, t.account_id, t.day_position",
        (first, as_of.isoformat()),
    ):
        loan_id, linked = said.get(txn_id, (None, True))
        if loan_id is None and payees:
            loan_id = payees.get(loan_payee(narration))
            # A payee can be anybody's; only a borrower's payments repay the loan by themselves.
            linked = loan_id is not None and owner_id in terms[loan_id].named
        if loan_id is None or not linked or _too_early(terms[loan_id], date.fromisoformat(day)):
            continue
        if txn_id in splits:
            debit = _part(splits[txn_id], cat.LOAN_REPAYMENT)
            if debit is None:
                continue
        paid[loan_id].append(LoanPayment(txn_id, date.fromisoformat(day), Decimal(debit)))
        accounts[loan_id].add(account_id)
    received: dict[int, list[LoanPayment]] = defaultdict(list)
    for loan_id, txn_id, day, credit in conn.execute(
        "SELECT p.loan_id, t.id, t.txn_date, t.credit FROM loan_payments p JOIN bank_transactions t ON t.id = p.txn_id "
        "WHERE p.linked = 1 AND t.credit != '0.00' AND t.txn_date <= ? ORDER BY t.txn_date, t.id",
        (as_of.isoformat(),),
    ):
        if txn_id in splits:
            credit = _part(splits[txn_id], cat.BORROWED)
            if credit is None:
                continue
        received[loan_id].append(LoanPayment(txn_id, date.fromisoformat(day), Decimal(credit)))
    coverage = load_coverage(conn)
    return tuple(
        replace(
            loan,
            payments=tuple(paid[loan.id]),
            received=tuple(received[loan.id]),
            known=_joined((c.start, c.end) for c in coverage if c.account_id in accounts[loan.id]),
        )
        for loan in loans
    )


def _part(split: Split, category: str) -> Decimal | None:
    """Only this part of a split payment is the loan's."""
    return next((p.amount for p in split if p.category == category), None)


def _too_early(terms: LoanTerms, day: date) -> bool:
    return terms.start is not None and day < terms.start


def _joined(spans: Iterable[tuple[date, date]]) -> tuple[tuple[date, date], ...]:
    out: list[tuple[date, date]] = []
    for start, end in sorted(spans):
        if out and start <= out[-1][1] + timedelta(days=1):
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return tuple(out)


@dataclass(frozen=True, slots=True)
class LoanPart:
    """One loan as it counts for some people."""

    loan: Loan
    # Parts of 1. At most one of them isn't 0.
    owes: Decimal
    lent: Decimal


def loans_in_scope(
    ledger: Ledger, *, pan: str | None = None, bucket: str | None = None
) -> list[LoanPart]:
    """The loans that count for one person, or for the family. A loan is no asset type, so any asset
    filter leaves it out."""
    if bucket not in (None, "", "all"):
        return []
    info = ledger.pans.get(pan) if pan is not None else None
    people = None if pan is None else {info.pan_id} if info is not None else set()
    parts = (LoanPart(loan, *loan.part(people)) for loan in ledger.loans)
    return [p for p in parts if p.owes or p.lent]


def for_people(loans: Iterable[Loan], pan_ids: Collection[str], label: str) -> tuple[Loan, ...]:
    """Loans as these people may see them: others' names and shares are left out."""
    return tuple(
        replace(
            loan,
            terms=replace(
                loan.terms,
                borrowers=tuple(b for b in loan.terms.borrowers if b[0] in pan_ids),
                co_borrowers=tuple(b for b in loan.terms.co_borrowers if b in pan_ids),
                lender=label if hidden else loan.terms.lender,
                lender_id=None if hidden else loan.terms.lender_id,
            ),
        )
        for loan in loans
        if any(owner in pan_ids for owner, _ in loan.terms.borrowers) or loan.terms.lender_id in pan_ids
        for hidden in (loan.terms.lender_id is not None and loan.terms.lender_id not in pan_ids,)
    )


@dataclass(frozen=True, slots=True)
class LoanTotals:
    owed: Decimal
    # What someone outside this scope, but in the family, owes these people.
    lent: Decimal

    @property
    def net(self) -> Decimal:
        """What net worth takes off."""
        return self.owed - self.lent


def loan_totals(ledger: Ledger, parts: Iterable[LoanPart], day: date) -> LoanTotals | None:
    """None when none of them was open that day, which isn't the same as nothing owed."""
    owed = lent = ZERO
    is_open = False
    for part in parts:
        known = _owed_on(ledger, part.loan, day)
        if known is None or known.how == CLOSED:
            continue
        is_open = True
        owed += known.amount * part.owes
        lent += known.amount * part.lent
    return LoanTotals(owed, lent) if is_open else None


def _owed_on(ledger: Ledger, loan: Loan, day: date) -> Owed | None:
    """Remembered with the ledger: the chart asks for hundreds of days, once for each person."""
    key = ("loan-owed", loan.id, day)
    if key not in ledger.memo:
        ledger.memo[key] = loan.owed(day)
    return ledger.memo[key]


def explain(loan: Loan, owed: Owed | None) -> str | None:
    """Why the amount is an estimate, in words for the person. None when it isn't one."""
    if owed is None:
        return "Not known until you add the loan statement, so net worth doesn't count this loan yet."
    if owed.as_of is None:
        return None
    left, on = owed.not_taken_off, f"{owed.as_of:%-d %b %Y}"
    payments = "1 payment" if left == 1 else f"{left} payments"
    verb = "isn't" if left == 1 else "aren't"
    no_rate = loan.terms.rate_on(owed.as_of) is None
    if owed.how == BORROWED and no_rate:
        return (
            "This is the amount borrowed. EMIs paid aren't taken off, because how much of them was interest "
            "isn't known. Add the interest rate, or the balance on a loan statement."
        )
    if owed.how == BORROWED:
        return "This is the amount borrowed. " + (
            "The bank statements here don't cover every payment since the loan began, so add the balance on "
            "a loan statement."
            if loan.repaid
            else "Link the bank payments that repaid it, or add the balance on a loan statement."
        )
    if owed.how == WORKED_OUT:
        later = f" {payments} after a missing bank statement {verb} taken off." if left else ""
        return (
            f"Worked out from the interest rate and the payments up to {on}. The lender's own figure can "
            f"differ a little.{later}"
        )
    if left:
        why = (
            "how much of it was interest isn't known"
            if no_rate
            else "bank statements for some of the days are missing"
        )
        return f"The balance on the statement of {on}. {payments} since {verb} taken off, because {why}."
    return None
