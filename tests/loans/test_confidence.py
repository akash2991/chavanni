"""How sure a house and its loan are in net worth. All people and amounts are made up."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from chavanni.core.clock import today_ist
from chavanni.core.confidence.levels import NET_WORTH, Level, Rated
from chavanni.core.confidence.payload import tally_payload
from chavanni.core.confidence.report import held_now, rate_now
from chavanni.core.loans.owed import LoanTerms
from chavanni.core.loans.store import save_loan, set_balance
from tests.bank.world import World
from tests.loans.test_worth import buy, client  # noqa: F401

BOUGHT = today_ist() - timedelta(days=60)


def held(world: World, name: str) -> list[Rated]:
    return [r for r in rate_now(world.conn, {})[0] if r.area == NET_WORTH and name in r.name]


def owe(world: World, amount: Decimal | None) -> int:
    shares = ((world.ids["Asha"], Decimal(60)), (world.ids["Ravi"], Decimal(40)))
    return save_loan(world.conn, LoanTerms("Sample Bank", None, "home", amount, BOUGHT, shares))


def test_a_house_typed_in_is_a_guess_for_each_owner(world: World, client: TestClient) -> None:  # noqa: F811
    flats = held(world, "Sample Flat")
    assert sorted(r.amount for r in flats) == [400000, 600000]
    assert {r.level for r in flats} == {Level.ESTIMATED}
    assert {r.lowest.step.text for r in flats} == {"The sale deed"}
    # One deed settles both.
    assert len({r.fix for r in flats}) == 1


def test_a_balance_typed_in_is_still_not_the_lenders_paper(world: World) -> None:
    loan = owe(world, Decimal(500000))
    before = held(world, "Sample Bank")
    assert sorted(abs(r.amount) for r in before) == [200000, 300000]
    assert {r.level for r in before} == {Level.ESTIMATED}
    set_balance(world.conn, loan, today_ist(), Decimal(480000))
    after = held(world, "Sample Bank")
    assert sum(abs(r.amount) for r in after) == 480000
    assert {r.level for r in after} == {Level.ESTIMATED}
    assert {r.lowest.step.text for r in after} == {"The loan statement or agreement from Sample Bank"}


def test_a_loan_of_an_unknown_amount_is_counted_but_in_no_sum(world: World) -> None:
    owe(world, None)
    found = held(world, "Sample Bank")
    assert {r.level for r in found} == {Level.UNKNOWN}
    total = held_now(found)
    assert (total.total, total.without_amount, total.sure) == (0, len(found), None)
    assert tally_payload(total)["amount"] is None  # Never ₹0 for what nobody knows.
