"""A floating rate, interest by the month, and the plan to the end of a loan."""

from __future__ import annotations

import json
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
from chavanni.core.clock import today_ist
from chavanni.core.loans.owed import Loan, LoanPayment, LoanTerms, for_people, load_loans
from chavanni.core.loans.repayment import repayment_of
from chavanni.core.loans.store import LoanError, save_loan
from tests.bank.world import World

D = Decimal
START = date(2025, 4, 11)
RATES = ((START, D("7.2")), (date(2025, 6, 1), D("7.8")), (date(2025, 8, 1), D("8.4")))
TERMS = LoanTerms(
    "Sample Bank", None, "home", D(1200000), START, (("a", D(100)),), term_months=120, emi=D(14058),
    rates=RATES, monthly_rest=True,
)
# The days left in April, 20 of them, then the EMIs of May and June.
PAYMENTS = (
    LoanPayment(1, date(2025, 4, 25), D("4734.25")), LoanPayment(2, date(2025, 6, 9), D(14058)),
    LoanPayment(3, date(2025, 7, 5), D(14058)),
)
LOAN = Loan(1, TERMS, payments=PAYMENTS, known=((START, date(2025, 7, 31)),))


def test_an_emi_pays_the_interest_of_the_month_before_at_its_rate() -> None:
    days = [date(2025, 4, 30), date(2025, 6, 8), date(2025, 6, 9), date(2025, 7, 5), date(2025, 7, 31)]
    # 12,00,000 x 7.2% / 12 = 7,200 for May; then 11,93,142 x 7.8% / 12 = 7,755.42 for June.
    assert [LOAN.owed(d).amount for d in days] == [
        D(1200000), D(1200000), D(1193142), D("1186839.42"), D("1186839.42"),
    ]
    assert LOAN.owed(days[-1]).estimated


def test_a_month_without_a_payment_leaves_its_interest_owed_and_it_earns_none() -> None:
    missed = replace(LOAN, payments=PAYMENTS[:1])
    assert missed.owed(date(2025, 6, 30)).amount == D(1200000)
    assert missed.owed(date(2025, 7, 1)).amount == D(1207200)
    both = replace(LOAN, payments=(PAYMENTS[0], LoanPayment(3, date(2025, 7, 5), D(28116))))
    # May's 7,200 and June's 7,800 on the same principal.
    assert both.owed(date(2025, 7, 5)).amount == D(1200000) + 7200 + 7800 - 28116


def test_a_balance_from_before_this_months_emi_still_owes_last_months_interest() -> None:
    later = LoanPayment(4, date(2025, 8, 5), D(14058))
    known = replace(
        LOAN, balances=((date(2025, 8, 1), D(1186800)),), payments=(*PAYMENTS, later), known=((START, date(2025, 8, 31)),)
    )
    assert (known.owed(date(2025, 8, 1)).amount, known.owed(date(2025, 8, 1)).how) == (D(1186800), "statement")
    # July at 7.8%: the new rate only counts from August.
    assert known.owed(date(2025, 8, 5)).amount == D(1186800) + D("7714.20") - 14058
    # Taken after that month's EMI, the next one is for the month of the balance.
    after = replace(known, balances=((date(2025, 8, 6), D(1180000)),), payments=(*PAYMENTS, later, LoanPayment(5, date(2025, 9, 5), D(14058))), known=((START, date(2025, 9, 30)),))
    assert after.owed(date(2025, 9, 5)).amount == D(1180000) + 8260 - 14058


def test_by_the_day_each_rate_counts_for_its_own_days() -> None:
    terms = replace(TERMS, monthly_rest=False, amount=D(365000), rates=((START, D(10)), (date(2025, 4, 21), D(20))))
    one = Loan(1, terms, payments=(LoanPayment(1, date(2025, 5, 1), D(5000)),), known=((START, date(2025, 5, 1)),))
    # 10 days at 100, 10 at 200.
    assert one.owed(date(2025, 5, 1)).amount == D(365000) + 3000 - 5000


def test_a_rate_is_never_taken_to_be_older_than_its_day() -> None:
    known = replace(LOAN, terms=replace(TERMS, rates=RATES[1:]))
    assert (known.owed(date(2025, 7, 31)).how, known.owed(date(2025, 7, 31)).amount) == ("borrowed", D(1200000))
    plan = repayment_of(known, date(2025, 7, 31))
    assert plan is not None
    assert (plan.principal_repaid, plan.interest_paid, plan.ends) == (None, None, None)


def test_principal_interest_and_how_the_end_moved() -> None:
    day = date(2025, 7, 31)
    plan = repayment_of(LOAN, day)
    assert plan is not None
    assert (plan.principal_repaid, plan.interest_paid) == (D("13160.58"), pytest.approx(D("19689.67"), abs=D("0.01")))
    assert (plan.first_ends, plan.ends, plan.months_later) == (date(2035, 4, 30), date(2036, 3, 31), 11)
    first, *rest = plan.years
    assert (first.year, round(first.principal, 2)) == (2025, D("13160.58"))
    # August to December are still to come, and nothing of a later year is paid.
    assert first.planned_principal + first.planned_interest == 5 * D(14058)
    assert all(y.principal == y.interest == 0 for y in rest)
    assert sum(y.principal + y.planned_principal for y in plan.years) == pytest.approx(D(1200000), abs=D("0.01"))
    # A term nobody gave is worked out from the first rate.
    assert repayment_of(replace(LOAN, terms=replace(TERMS, term_months=None)), day).first_ends == date(2035, 4, 30)


def test_the_lenders_balance_settles_what_was_interest() -> None:
    day = date(2025, 7, 31)
    known = replace(LOAN, balances=((day, D("1186800.42")),))
    plan = repayment_of(known, day)
    assert plan is not None
    assert round(plan.principal_repaid + plan.interest_paid, 2) == sum(p.amount for p in PAYMENTS)
    assert plan.principal_repaid == D("13199.58")
    # Too far off for rounding, so a payment is missing here.
    missing = repayment_of(replace(known, payments=PAYMENTS[:2]), day)
    assert (missing.principal_repaid, missing.interest_paid) == (D("13199.58"), None)


def test_no_plan_without_interest_or_with_an_emi_that_never_ends_it() -> None:
    day = date(2025, 7, 31)
    for terms in (
        replace(TERMS, rates=()), replace(TERMS, rates=(), rate=D(0)), replace(TERMS, closed=True, closed_on=date(2025, 7, 1)),
    ):
        assert repayment_of(replace(LOAN, terms=terms), day) is None
    small = repayment_of(replace(LOAN, terms=replace(TERMS, emi=D(5000))), day)
    assert small is not None and small.ends is None


def entry(**more: object) -> dict[str, object]:
    return {
        "lender": "Sample Bank", "kind": "home", "amount": "1200000", "start_date": "2025-04-11", "emi": "14058",
        "borrowers": [{"person": "Asha", "share": "100"}], "co_borrowers": ["Ravi"], "monthly_rest": True,
        "rates": [{"since": "2025-06-01", "rate": "7.80"}, {"since": "2025-04-11", "rate": "7.20"}], **more,
    }


def test_rates_and_co_borrowers_are_kept_in_files(world: World) -> None:
    assert restore_loans(world.conn, [], [entry()], [], apply=True).unmatched == []
    (one,) = load_loans(world.conn, today_ist())
    assert one.terms.rates == ((START, D("7.20")), (date(2025, 6, 1), D("7.80")))
    assert (one.terms.co_borrowers, one.terms.monthly_rest, one.terms.rate) == ((world.ids["Ravi"],), True, None)
    # Without a share they owe nothing, and nobody else's page names them.
    assert one.part([world.ids["Ravi"]]) == (0, 0)
    assert for_people([one], [world.ids["Asha"]], "Family")[0].terms.co_borrowers == ()
    assert restore_loans(world.conn, [], [entry()], [], apply=True).saved.total() == 0
    saved = json.dumps(export_choices(world.conn)).encode()
    assert restore_choices(world.conn, read_choices(saved), apply=True).saved.total() == 0
    # One rate takes the place of those saved.
    restore_loans(world.conn, [], [entry(rates=[], rate="7.5", co_borrowers=[])], [], apply=True)
    (one,) = load_loans(world.conn, today_ist())
    assert (one.terms.rate, one.terms.rates, one.terms.co_borrowers) == (D("7.5"), (), ())


@pytest.mark.parametrize(
    ("wrong", "why"),
    [
        ({"rate": D(7)}, "not both"), ({"rates": (RATES[0], (START, D(8)))}, "same day"),
        ({"rates": ((date(2025, 4, 1), D(7)),)}, "between"), ({"rates": ((date(2999, 1, 1), D(7)),)}, "between"),
        ({"rates": ((START, D(101)),)}, "from 0 to 100"), ({"co_borrowers": ("nobody",)}, "each other borrower once"),
        ({"co_borrowers": ("Asha",)}, "each other borrower once"),
    ],
)
def test_what_cannot_be_true_is_refused(world: World, wrong: dict[str, object], why: str) -> None:
    named = {k: tuple(world.ids.get(i, i) for i in v) if k == "co_borrowers" else v for k, v in wrong.items()}  # type: ignore[attr-defined]
    with pytest.raises(LoanError, match=why):
        save_loan(world.conn, replace(TERMS, borrowers=((world.ids["Asha"], D(100)),), **named))


def test_a_co_borrowers_payments_to_the_payee_repay_it_too(world: World) -> None:
    world.bank([("2025-06-09", "EMI 000000123 CHQ S1", "", "14058", "")])
    given = entry(borrowers=[{"person": "Ravi", "share": "100"}], payees=["EMI 000000123"])
    restore_loans(world.conn, [], [given | {"co_borrowers": []}], [], apply=True)
    assert load_loans(world.conn, today_ist())[0].payments == ()
    restore_loans(world.conn, [], [given | {"co_borrowers": ["Asha"]}], [], apply=True)
    assert [p.amount for p in load_loans(world.conn, today_ist())[0].payments] == [D(14058)]
