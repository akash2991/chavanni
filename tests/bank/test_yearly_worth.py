"""Net worth at the end of each financial year and what each added. All money is made up."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from chavanni.core.analytics.yearly_worth import yearly_worth
from chavanni.core.ledger.engine import load_ledger
from tests.bank.test_money import client, overview
from tests.bank.world import World

D = Decimal
TODAY = date(2026, 6, 10)


def _years(world: World) -> dict[str, tuple[Decimal | None, Decimal, Decimal | None]]:
    return {y.fy: (y.net_worth, y.first_counted, y.added) for y in yearly_worth(load_ledger(world.conn, as_of=TODAY))}


def test_each_year_adds_what_net_worth_grew_by(world: World) -> None:
    world.bank(
        [("2024-05-01", "Salary", "", "", "500"), ("2025-05-01", "Rent", "", "2000", "")],
        start="2024-04-01", end="2026-05-31",
    )
    # The opening ₹10,000 was there before: the first year has nothing to compare with.
    assert _years(world) == {
        "2024-25": (D(10500), D(10000), None),
        "2025-26": (D(8500), D(0), D(-2000)),
        "2026-27": (D(8500), D(0), D(0)),
    }


def test_an_account_first_seen_later_adds_only_what_came_after(world: World) -> None:
    world.bank([("2024-05-01", "Salary", "", "", "500")], start="2024-04-01", end="2026-05-31")
    world.bank(
        [("2025-04-01", "Interest", "", "", "70")], who="Ravi", opening="3000", start="2025-04-01", end="2026-05-31"
    )
    # Its first payment is on the first day of the statement, and was added.
    assert _years(world)["2025-26"] == (D(13570), D(3000), D(70))


def test_money_moved_to_a_new_account_adds_nothing(world: World) -> None:
    world.bank([("2025-06-01", "To Ravi", "", "4000", "")], start="2024-04-01", end="2026-05-31")
    world.bank([("2025-06-01", "From Asha", "", "", "4000")], who="Ravi", opening="0", start="2025-06-01", end="2026-05-31")
    assert _years(world)["2025-26"] == (D(10000), D(0), D(0))


def test_the_last_bar_is_net_worth_and_an_empty_ledger_has_none(world: World) -> None:
    assert client(world).get("/api/net-worth-by-year").json()["years"] == []
    world.bank([("2025-05-01", "UPI-CAFE", "", "4000", "")], start="2025-04-01", end="2026-05-31")
    last = client(world).get("/api/net-worth-by-year").json()["years"][-1]
    assert last["net_worth"] == overview(world).net_worth == "6000.00"


def test_it_needs_a_session(world: World) -> None:
    found = client(world)
    found.cookies.clear()
    assert found.get("/api/net-worth-by-year").status_code == 401
