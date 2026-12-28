"""What is owed on a loan on any day."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.loans.owed import Loan, LoanPayment, LoanTerms, explain, load_loans, loan_payee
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
    # One day on 98,000, 2,000 off, then 29 days on 96,019.60.
    assert owed.amount == D("96576.51")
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
        lambda: set_payments(world.conn, other, [ids[4]], True),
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


def test_loans_saved_before_an_amount_could_be_unknown_are_kept(world: World) -> None:
    ensure_loan_schema(world.conn)
    with write_tx(world.conn):
        world.conn.execute("ALTER TABLE loans DROP COLUMN amount")
        world.conn.execute("ALTER TABLE loans ADD COLUMN amount TEXT NOT NULL DEFAULT ''")
        world.conn.execute("UPDATE loan_meta SET version = 2")
        world.conn.execute(
            "INSERT INTO loans (lender, kind, amount, start_date, note) VALUES ('Sample Bank', 'home', '100000.00', '2025-04-01', '')"
        )
        world.conn.execute("INSERT INTO loan_borrowers VALUES (1, ?, '100')", (world.ids["Asha"],))
    assert load_loans(world.conn, today_ist())[0].terms.amount == D(100000)
    ensure_loan_schema(world.conn)
    [kept] = load_loans(world.conn, today_ist())
    assert (kept.terms.amount, kept.terms.borrowers) == (D(100000), ((world.ids["Asha"], D(100)),))
    save_loan(world.conn, replace(kept.terms, amount=None), kept.id)
    assert load_loans(world.conn, today_ist())[0].owed(today_ist()) is None
