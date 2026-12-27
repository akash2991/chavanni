"""Which days a view is for, what it is compared with, and what is missing."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.bank.family import family_flows
from chavanni.core.bank.periods import (
    Gap,
    Period,
    PeriodError,
    compare,
    gaps,
    latest_full_month,
    months_covered,
    read_period,
)
from chavanni.core.bank.store import BankAccount, Coverage
from chavanni.core.bank.summary import account_loops, summarize
from tests.bank.test_book import upi
from tests.bank.world import World

TODAY = date(2026, 1, 20)
ONE = BankAccount(1, "HDFC Bank", "1111", "ASHA", "person", "a", "Asha")
TWO = BankAccount(2, "SBI", "2222", "RAVI", "person", "r", "Ravi")


def cover(account: BankAccount, start: str, end: str) -> Coverage:
    return Coverage(account.id, date.fromisoformat(start), date.fromisoformat(end))


COVERAGE = [cover(ONE, "2024-04-01", "2026-01-15"), cover(TWO, "2025-04-01", "2025-11-20")]


def month(text: str) -> Period:
    return read_period(f"month:{text}", [], [], TODAY)


def test_the_latest_full_month_is_the_newest_that_every_account_covers() -> None:
    assert latest_full_month([ONE, TWO], COVERAGE) == month("2025-10")
    assert latest_full_month([ONE], COVERAGE) == month("2025-12")
    assert latest_full_month([ONE], []) is None
    # None covers both, so the one that most accounts cover.
    apart = [cover(ONE, "2024-04-01", "2024-06-30"), cover(TWO, "2025-04-01", "2025-05-31")]
    assert latest_full_month([ONE, TWO], apart) == month("2025-05")


@pytest.mark.parametrize(
    ("key", "start", "end"),
    [
        ("this-month", "2026-01-01", "2026-01-31"),
        ("last-month", "2025-12-01", "2025-12-31"),
        ("fy:2025-26", "2025-04-01", "2026-03-31"),
        ("2025-05-03..2025-05-04", "2025-05-03", "2025-05-04"),
    ],
)
def test_periods(key: str, start: str, end: str) -> None:
    assert read_period(key, [], [], TODAY) == Period(date.fromisoformat(start), date.fromisoformat(end))


def test_days_that_dont_exist_or_run_backwards_are_refused() -> None:
    for key in ("2025-02-30..2025-03-01", "2025-05-04..2025-05-03"):
        with pytest.raises(PeriodError):
            read_period(key, [], [], TODAY)


def test_a_month_is_compared_with_the_one_before_for_accounts_that_have_both() -> None:
    found = compare(month("2025-04"), [ONE, TWO], COVERAGE, yearly=False)
    assert found is not None
    assert (found.before, found.account_ids, found.left_out) == (month("2025-03"), {1}, (TWO,))
    # January isn't over, and nothing is before the first month.
    assert compare(month("2026-01"), [ONE], COVERAGE, yearly=False) is None
    assert compare(month("2024-04"), [ONE], COVERAGE, yearly=False) is None
    assert compare(Period(), [ONE], COVERAGE, yearly=False) is None


def test_a_year_in_progress_is_compared_up_to_its_last_whole_month() -> None:
    found = compare(read_period("fy:2025-26", [], [], TODAY), [ONE], COVERAGE, yearly=True)
    assert found is not None
    assert found.now == Period(date(2025, 4, 1), date(2025, 12, 31))
    assert found.before == Period(date(2024, 4, 1), date(2024, 12, 31))


def test_custom_days_are_compared_with_as_many_just_before() -> None:
    found = compare(Period(date(2025, 5, 11), date(2025, 5, 20)), [ONE], COVERAGE, yearly=False)
    assert found is not None
    assert found.before == Period(date(2025, 5, 1), date(2025, 5, 10))


def test_gaps_say_what_to_download() -> None:
    spans = [cover(ONE, "2025-04-01", "2025-06-30"), cover(ONE, "2025-08-01", "2025-11-20")]
    assert gaps(spans, TODAY) == [
        Gap(date(2025, 7, 1), date(2025, 7, 31)),
        Gap(date(2025, 11, 21), date(2025, 12, 31), latest=True),
    ]
    assert gaps([cover(ONE, "2025-04-01", "2025-12-31")], TODAY) == []


def test_months_name_accounts_that_had_begun_and_have_no_statement() -> None:
    months = {f"{m.month:%Y-%m}": m for m in months_covered([ONE, TWO], COVERAGE)}
    assert len(months) == 22
    assert months["2025-03"].missing == []
    assert months["2025-11"].missing == [TWO]
    assert months["2026-01"].missing == [ONE, TWO]
    hole = months_covered([ONE], [cover(ONE, "2025-04-01", "2025-04-30"), cover(ONE, "2025-06-01", "2025-06-30")])
    assert [m.known for m in hole] == [True, False, True]


def test_the_months_add_up_to_what_the_balance_changed_by(world: World) -> None:
    world.bank([
        ("2025-04-03", upi("UBER INDIA", "500000000001"), "", "150", ""),
        ("2025-06-03", "ACH D- INDIAN CLEARING CORP-O12345678901", "", "3000", ""),
        ("2025-07-03", upi("SOMEBODY", "500000000003"), "", "", "4000"),
    ])
    book = world.book()
    total = summarize(book.txns)
    (loop,) = account_loops(world.conn, book)
    assert sum(f.balance_change for f in total.months.values()) == loop.closing - loop.opening
    assert (total.total.income, total.total.spending, total.total.invested) == (4000, 150, 3000)


def test_family_transfers_name_the_missing_statement(world: World) -> None:
    to_ravi = "NEFT DR-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN00000000000{}-HOME"
    world.bank([
        ("2025-04-03", to_ravi.format(1), "", "5000", ""),
        ("2025-05-05", to_ravi.format(2), "", "700", ""),
        ("2026-02-02", to_ravi.format(3), "", "60", ""),
    ])
    everything = Period()
    (flow,) = family_flows(world.book(), everything)
    assert (flow.count, flow.unseen_count, flow.unseen_amount) == (3, 3, Decimal(5760))
    assert [(m.start, m.end, m.banks, m.other_account) for m in flow.missing] == [
        ("2025-04", "2025-05", ("SBI",), False), ("2026-02", "2026-02", ("SBI",), False),
    ]
    world.bank(
        [("2025-04-04", "DEP TFR NEFT*HDFC0099999*HDFCN000000000001*ASHA SHARMA", "", "", "5000")],
        who="Ravi", end="2025-12-31",
    )
    (flow,) = family_flows(world.book(), everything)
    assert (flow.count, flow.amount, flow.unseen_count) == (3, Decimal(5760), 2)
    # Ravi's statement for May is here and doesn't have it.
    assert [(m.start, m.other_account) for m in flow.missing] == [("2026-02", False), ("2025-05", True)]
    assert family_flows(world.book(), everything, world.ids["Ravi"]) == [flow]
