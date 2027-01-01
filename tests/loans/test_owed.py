"""What is owed on a loan on any day."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.bank.choices_file import (
    export_choices,
    read_choices,
    restore_choices,
    restore_loans,
)
from chavanni.core.bank.schema import has_table
from chavanni.core.bank.splits import SplitPart, checked_split, set_split
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.loans import schema
from chavanni.core.loans.owed import (
    Loan,
    LoanPayment,
    LoanTerms,
    PaidInAll,
    SaidPayment,
    explain,
    load_loans,
    loan_payee,
)
from chavanni.core.loans.schema import ensure_loan_schema
from chavanni.core.loans.store import (
    LoanError,
    delete_loan,
    save_loan,
    set_balance,
    set_payee,
    set_payments,
)
from tests.bank.world import World

D = Decimal
START = date(2025, 4, 1)
TERMS = LoanTerms("Sample Bank", None, "home", D(100000), START, (("a", D(100)),))
EMIS = (LoanPayment(1, date(2025, 5, 1), D(2000)), LoanPayment(2, date(2025, 6, 1), D(2000)))
KNOWN = ((START, date(2025, 6, 30)),)


def loan(rate: str | None, **more: object) -> Loan:
    return replace(Loan(1, replace(TERMS, rate=None if rate is None else D(rate))), **more)


def test_nothing_is_owed_before_it_begins_or_after_it_closes() -> None:
    closed = replace(loan("0"), terms=replace(TERMS, closed_on=date(2025, 4, 9)))
    assert closed.owed(date(2025, 3, 31)) is None
    assert closed.owed(date(2025, 4, 8)).amount == D(100000)
    assert (closed.owed(date(2025, 4, 9)).amount, closed.owed(date(2025, 4, 9)).how) == (D(0), "closed")


def test_without_a_rate_payments_are_never_taken_off_and_it_says_why() -> None:
    known = loan(None, payments=EMIS, known=KNOWN)
    owed = known.owed(date(2025, 6, 30))
    assert (owed.amount, owed.how, owed.estimated, owed.not_taken_off) == (D(100000), "borrowed", True, 2)
    assert "interest isn't known" in (explain(known, owed) or "")


def test_a_statement_balance_counts_from_its_day() -> None:
    known = loan(None, payments=EMIS, balances=((date(2025, 5, 1), D(98500)),))
    assert known.owed(date(2025, 4, 30)).amount == D(100000)
    on_the_day = known.owed(date(2025, 5, 1))
    assert (on_the_day.amount, on_the_day.estimated, explain(known, on_the_day)) == (D(98500), False, None)
    later = known.owed(date(2025, 6, 1))
    assert (later.amount, later.estimated, later.not_taken_off, later.as_of) == (
        D(98500), True, 1, date(2025, 5, 1),
    )


def test_a_loan_without_interest_goes_down_by_each_payment() -> None:
    known = loan("0", payments=EMIS)
    assert [known.owed(d).amount for d in (START, date(2025, 5, 1), date(2025, 6, 1))] == [
        D(100000), D(98000), D(96000),
    ]
    assert not known.owed(date(2025, 6, 1)).estimated
    # Never below nothing, and an untouched one is exact.
    assert loan("0", payments=(LoanPayment(1, START, D(200000)),)).owed(START).amount == 0
    assert not loan("0").owed(date(2025, 6, 1)).estimated


def test_with_a_rate_each_payment_pays_the_interest_first() -> None:
    known = loan("7.3", payments=EMIS, known=KNOWN)
    # 7.3% of 1,00,000 is 20 a day: 30 days are 600, so 1,400 of the first EMI is principal.
    first = known.owed(date(2025, 5, 1))
    assert (first.amount, first.how, first.estimated) == (D("98600.00"), "worked_out", True)
    # Then 98,600 x 7.3% x 31/365 = 611.32.
    assert known.owed(date(2025, 6, 1)).amount == D("97211.32")


def test_a_balance_is_carried_on_by_the_rate_only_as_far_as_statements_go() -> None:
    known = loan("7.3", payments=EMIS, known=KNOWN, balances=((date(2025, 5, 31), D(98000)),))
    owed = known.owed(date(2025, 12, 1))
    assert owed.as_of == date(2025, 6, 30)
    # One day on 98,000, then 2,000 off. Interest since then isn't due yet, so it isn't owed.
    assert owed.amount == D("96019.60")
    # After a month without a payment it is: 57 days on 96,019.60.
    late = replace(known, known=((START, date(2025, 7, 28)),)).owed(date(2025, 7, 28))
    assert late.amount == D("96019.60") + D("1094.62")
    # A gap in the statements could hide a payment, so nothing is worked out from before it.
    gap = replace(known, balances=(), known=((date(2025, 5, 20), date(2025, 6, 30)),))
    assert gap.owed(date(2025, 6, 30)).how == "borrowed"


def test_the_loan_number_names_an_emi_without_a_payee() -> None:
    assert loan_payee("EMI 000000123 CHQ S0000001 0000") == "EMI 000000123"
    assert loan_payee("CASH WITHDRAWAL") == ""


def add(world: World, **more: object) -> int:
    return save_loan(world.conn, replace(TERMS, borrowers=((world.ids["Asha"], D(100)),), **more))


def test_payments_are_found_by_payee_or_one_by_one(world: World) -> None:
    world.bank(
        [
            ("2025-05-01", "EMI 000000123 CHQ S1", "", "2000", ""),
            ("2025-06-01", "EMI 000000123 CHQ S2", "", "2000", ""),
            ("2025-06-05", "CASH WITHDRAWAL", "", "50", ""),
            ("2025-06-06", "SALARY", "", "", "70"),
        ]
    )
    # The payee is anybody's: another person's payment to it isn't this loan's.
    world.bank([("2025-06-01", "EMI 000000123 CHQ S9", "", "9", "")], who="Ravi")
    ids = [r[0] for r in world.conn.execute("SELECT id FROM bank_transactions ORDER BY txn_date, id")]
    one = add(world, rate=D(0))
    set_payee(world.conn, one, "EMI 000000123", True)
    set_payments(world.conn, one, [ids[3]], True)
    (found,) = load_loans(world.conn, today_ist())
    assert found.owed(today_ist()).amount == D(95950)
    set_payments(world.conn, one, [ids[0]], False)
    (found,) = load_loans(world.conn, today_ist())
    assert found.paid(today_ist()) == D(2050)
    other = add(world, lender="Other Bank")
    for wrong in (
        lambda: set_payee(world.conn, other, "EMI 000000123", True),
        lambda: set_payments(world.conn, other, [ids[3]], True),
        lambda: set_payments(world.conn, other, [9999], True),
    ):
        with pytest.raises(LoanError):
            wrong()
    delete_loan(world.conn, one)
    assert [loan.id for loan in load_loans(world.conn, today_ist())] == [other]
    assert world.conn.execute("SELECT COUNT(*) FROM loan_payees").fetchone()[0] == 0


@pytest.mark.parametrize(
    "wrong",
    [
        {"lender": " "}, {"kind": "gold"}, {"amount": D(0)}, {"amount": D("1.234")}, {"amount": D("NaN")},
        {"start": date(2999, 1, 1)}, {"closed_on": date(2025, 3, 1)}, {"rate": D(101)}, {"rate": D(-1)},
        {"term_months": 0}, {"emi": D(0)}, {"property_id": 999},
    ],
)
def test_what_cannot_be_true_is_refused(world: World, wrong: dict[str, object]) -> None:
    with pytest.raises(LoanError):
        add(world, **wrong)


def test_borrowers_shares_and_balances_are_checked(world: World) -> None:
    asha, ravi = world.ids["Asha"], world.ids["Ravi"]
    for borrowers in ((), ((asha, D(60)), (ravi, D(30))), ((asha, D(50)), (asha, D(50))), (("nobody", D(100)),)):
        with pytest.raises(LoanError):
            save_loan(world.conn, replace(TERMS, borrowers=borrowers))
    with pytest.raises(LoanError, match="lender"):
        add(world, lender_id=asha)
    one = add(world)
    with pytest.raises(LoanError, match="already here"):
        add(world)
    for day in (date(2025, 3, 1), date(2999, 1, 1)):
        with pytest.raises(LoanError, match="between"):
            set_balance(world.conn, one, day, D(1))
    set_balance(world.conn, one, START, D(5))
    set_balance(world.conn, one, START, None)
    assert load_loans(world.conn, today_ist())[0].balances == ()


@pytest.mark.parametrize("version", [2, 3, 4, 5])
def test_loans_saved_by_an_older_version_are_kept(
    world: World, monkeypatch: pytest.MonkeyPatch, version: int
) -> None:
    with monkeypatch.context() as old:
        old.setattr(schema, "_STEPS", schema._STEPS[:version])
        old.setattr(schema, "LOAN_SCHEMA_VERSION", version)
        ensure_loan_schema(world.conn)
    owner = world.ids["Asha"]
    with write_tx(world.conn):
        for closed_on in None, "2025-09-01":
            loan_id = world.conn.execute(
                "INSERT INTO loans (lender, kind, amount, start_date, note, closed_on) "
                "VALUES ('Sample Bank', 'home', '100000.00', ?, 'Kept', ?)",
                ("2025-05-01" if closed_on else "2025-04-01", closed_on),
            ).lastrowid
            world.conn.execute("INSERT INTO loan_borrowers VALUES (?, ?, '100')", (loan_id, owner))
            world.conn.execute("INSERT INTO loan_balances VALUES (?, '2025-06-01', '90000.00')", (loan_id,))
            world.conn.execute("INSERT INTO loan_payees VALUES (?, ?)", (f"PAYEE {loan_id}", loan_id))
            world.conn.execute("INSERT INTO loan_payments VALUES (?, ?, 1)", (loan_id, loan_id))
        if version >= 4:
            world.conn.execute("UPDATE loans SET closed = closed_on IS NOT NULL")
    # Looking at them doesn't upgrade the tables, and shows the same as afterwards.
    before = load_loans(world.conn, today_ist())
    tables = [t for t in schema.LOAN_TABLES[1:] if has_table(world.conn, t)]
    links = [world.conn.execute(f"SELECT * FROM {t}").fetchall() for t in tables]
    assert schema.loan_schema_version(world.conn) == version
    ensure_loan_schema(world.conn)
    assert load_loans(world.conn, today_ist()) == before
    assert [world.conn.execute(f"SELECT * FROM {t}").fetchall() for t in tables] == links
    assert [(one.terms.amount, one.terms.closed, one.owed(today_ist()).amount) for one in before] == [
        (D(100000), False, D(90000)), (D(100000), True, D(0)),
    ]
    assert not world.conn.execute("PRAGMA foreign_key_check").fetchall()
    with pytest.raises(sqlite3.IntegrityError):
        world.conn.execute("INSERT INTO loan_borrowers VALUES (99, 'x', '100')")
    save_loan(world.conn, replace(before[0].terms, amount=None), before[0].id)


FINISHED = replace(TERMS, lender="", kind="other", amount=None, start=None, closed=True, purpose="TV")


@pytest.mark.parametrize(
    "terms",
    [
        FINISHED, replace(FINISHED, start=START), replace(FINISHED, closed_on=date(2025, 9, 1)),
        replace(FINISHED, amount=D(60000), rate=D(0)),
    ],
)
def test_a_finished_loan_without_its_days_is_owed_on_none(terms: LoanTerms) -> None:
    known = Loan(1, terms, balances=((date(2025, 6, 1), D(500)),))
    for day in date(2020, 1, 1), START, date(2025, 6, 2), today_ist():
        owed = known.owed(day)
        assert (owed.amount, owed.how, owed.as_of, explain(known, owed)) == (D(0), "closed", terms.closed_on, None)


def test_what_was_paid_on_a_finished_loan() -> None:
    known = Loan(1, replace(FINISHED, emi=D("2500.50"), term_months=6))
    assert known.paid_in_all == PaidInAll(D("15003.00"), "emi", True)
    assert replace(known, payments=EMIS).paid_in_all == PaidInAll(D(4000), "bank", False)
    assert Loan(1, replace(FINISHED, emi=D(2500))).paid_in_all is None
    # Closed long before its term, so an EMI for every month would be too much.
    early = replace(known.terms, start=START, closed_on=date(2025, 6, 1))
    assert Loan(1, early).paid_in_all is None
    assert Loan(1, replace(early, closed_on=date(2025, 9, 1))).paid_in_all == known.paid_in_all


def test_interest_is_only_said_when_every_payment_is_known() -> None:
    terms = replace(FINISHED, amount=D(3500), emi=D(2000))
    some = Loan(1, terms, payments=EMIS)
    assert some.interest_paid is None
    assert replace(some, terms=replace(terms, all_payments=True)).interest_paid == D(500)
    # One payment can cover several EMIs, so the amounts decide and not how many there were.
    assert replace(some, terms=replace(terms, term_months=2)).interest_paid == D(500)
    at_once = (LoanPayment(1, date(2025, 5, 1), D(4000)),)
    assert Loan(1, replace(terms, term_months=2), payments=at_once).interest_paid == D(500)
    assert Loan(1, replace(terms, term_months=2)).interest_paid == D(500)
    for unknown in (
        replace(terms, term_months=3), replace(terms, all_payments=True, amount=None),
        replace(terms, all_payments=True, amount=D(9000)),
    ):
        assert Loan(1, unknown, payments=EMIS).interest_paid is None


@pytest.mark.parametrize(
    ("about", "start", "why"),
    [
        ("2025-4", None, "a month such as"), ("2025-13", None, "real date"), ("2999-01", None, "future"),
        ("2025-04", START, "not both"),
    ],
)
def test_an_approximate_start(world: World, about: str, start: date | None, why: str) -> None:
    with pytest.raises(LoanError, match=why):
        add(world, start=start, closed=True, start_about=about)


def test_a_loan_without_a_start_date_is_finished_and_says_what_it_was_for(world: World) -> None:
    with pytest.raises(LoanError, match="Only a finished loan"):
        add(world, start=None, purpose="TV")
    with pytest.raises(LoanError, match="who lent the money"):
        add(world, lender="")
    tv = add(world, start=None, closed=True, purpose="TV", emi=D(2000), term_months=6)
    for same in "TV", "tv":
        for start in None, START:
            with pytest.raises(LoanError, match="already here"):
                add(world, start=start, closed=True, purpose=same)
    # Another thing on the same day from the same lender is another loan.
    for purpose in "Laptop", "Fridge":
        add(world, purpose=purpose)
    with pytest.raises(LoanError, match="already here"):
        add(world)
    with pytest.raises(LoanError, match="start date first"):
        set_balance(world.conn, tv, START, D(5))
    # Its payments count whatever their day.
    world.bank([("2025-05-01", "EMI 000000123 CHQ S1", "", "2000", "")])
    set_payee(world.conn, tv, "EMI 000000123", True)
    loans = {one.terms.purpose: one for one in load_loans(world.conn, today_ist())}
    assert list(loans) == ["Laptop", "Fridge", "TV"]
    assert loans["TV"].paid_in_all == PaidInAll(D(2000), "bank", False)


SAID = (
    SaidPayment(D(30000), date(2025, 5, 20), "By card, for a hotel", date(2025, 8, 1)),
    SaidPayment(D(66000), None, "In cash", date(2025, 8, 1)),
)


def test_payments_no_bank_row_shows_count_by_the_persons_word() -> None:
    known = loan("0", payments=EMIS, said=SAID)
    # One without its day was paid by the day it was said.
    assert [known.owed(d).amount for d in (date(2025, 5, 20), date(2025, 6, 1), date(2025, 7, 31))] == [
        D(68000), D(66000), D(66000),
    ]
    over = known.owed(date(2025, 9, 1))
    assert (over.amount, over.how, over.as_of) == (D(0), "closed", date(2025, 8, 1))
    # A few rupees less is rounding; more than that is still owed.
    nearly = replace(known, terms=replace(known.terms, amount=D("100000.40")))
    assert nearly.owed(date(2025, 9, 1)).how == "closed"
    short = replace(known, terms=replace(known.terms, amount=D(100010)))
    assert (short.owed(date(2025, 9, 1)).amount, short.owed(date(2025, 9, 1)).how) == (D(10), "repaid")
    finished = replace(nearly, terms=replace(nearly.terms, closed=True, all_payments=True))
    assert finished.paid_in_all == PaidInAll(D(100000), "bank", True)
    assert finished.interest_paid == D(0)


PART_IN = ("2025-04-30", "NEFT CR-SAMP0000001-SAMPLE SOFTWARE PVT LTD-ASHA SHARMA-SAMPN00000000001-SALARY", "", "", "90000")
PART_OUT = ("2025-06-05", "50100000000000-TPT-HOME", "", "12000", "")


def split(world: World, txn_id: int, amount: int, direction: str, **parts: int) -> None:
    given = [SplitPart(category, D(part)) for category, part in parts.items()]
    set_split(world.conn, txn_id, checked_split(given, D(amount), direction))


def test_a_loan_has_only_its_part_of_a_split_payment(world: World) -> None:
    world.bank([PART_IN, PART_OUT])
    came, back = (t.id for t in world.book().txns)
    split(world, came, 90000, "in", salary=65000, borrowed=25000)
    split(world, back, 12000, "out", rent=7000, gifts=5000)
    entry = {
        "lender": "Kiran Rao", "kind": "personal", "amount": "25000", "start_date": "2025-04-30", "rate": "0",
        "borrowers": [{"person": "Asha", "share": "100"}], "received": [{"date": "2025-04-30", "amount": "90000"}],
        "payments": [{"date": "2025-06-05", "amount": "12000"}],
        "said_payments": [{"amount": "19999.50", "date": "2025-05-10", "note": "By card"}],
    }
    done = restore_loans(world.conn, [], [entry], [], apply=True)
    assert "none of its parts is filed as a loan" in done.unmatched[0].why
    split(world, back, 12000, "out", rent=7000, loan_repayment=5000)
    assert restore_loans(world.conn, [], [entry], [], apply=True).unmatched == []
    (one,) = load_loans(world.conn, today_ist())
    assert [p.amount for p in (*one.received, *one.repaid)] == [D(25000), D("19999.50"), D(5000)]
    assert (one.owed(today_ist()).how, one.owed(today_ist()).as_of) == ("closed", date(2025, 6, 5))
    again = restore_loans(world.conn, [], [entry], [], apply=True)
    assert (again.saved.total(), again.already["loans"]) == (0, 1)

    # The whole file brings it back, and changes nothing where it already is.
    saved = export_choices(world.conn)
    assert saved["loans"][0]["said_payments"] == [
        {"amount": "19999.50", "date": "2025-05-10", "note": "By card", "said_on": today_ist().isoformat()}
    ]
    assert restore_choices(world.conn, read_choices(json.dumps(saved).encode()), apply=True).saved.total() == 0
    delete_loan(world.conn, one.id)
    assert not world.conn.execute("SELECT * FROM loan_said_payments").fetchall()
