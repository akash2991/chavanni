"""Payments that repeat, on made-up statements. Today is 20 December 2026 unless a test says otherwise."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.bank.recurring import EVERY, Found, Item, find_recurring, work_out_floor
from chavanni.core.bank.store import (
    ENDED,
    NOT_RECURRING,
    PAYING,
    RecurringAnswer,
    load_recurring,
    set_choice,
    set_payee_rules,
    set_recurring,
)
from tests.bank.world import World
from tests.support.bank_files import Row

TODAY = date(2026, 12, 20)
SPAN = {"start": "2025-01-01", "end": "2026-12-19", "opening": "9000000"}


def upi(name: str, n: int, note: str = "UPI", address: str = "") -> str:
    address = address or name.replace(" ", "").lower() + "@okaxis"
    return f"UPI-{name}-{address.upper()}-UTIB0000001-{500000000000 + n}-{note}"


def out(day: str, words: str, amount: str) -> Row:
    return (day, words, "", amount, "")


def months(first: int, last: int, year: int = 2026) -> list[str]:
    return [f"{year}-{m:02d}" for m in range(first, last + 1)]


def found(world: World, today: date = TODAY) -> Found:
    return find_recurring(world.book(), load_recurring(world.conn), today)


def only(items: list[Item]) -> Item:
    assert len(items) == 1, [(i.name, i.every.key, i.latest) for i in items]
    return items[0]


def bank(world: World, rows: list[Row], **more: str) -> None:
    world.bank(sorted(rows, key=lambda r: r[0]), **{**SPAN, **more})


def rent(first: int = 1, last: int = 12, amount: str = "30000") -> list[Row]:
    days = [3, 1, 5, 2, 4, 1, 7, 3, 2, 5, 1, 4]
    return [
        out(f"{m}-{days[i % 12]:02d}", upi("SAMPLE LANDLORD", i, "RENT"), amount)
        for i, m in enumerate(months(first, last))
    ]


def test_rent_that_drifts_and_rises_is_one_item_at_its_latest_amount(world: World) -> None:
    bank(world, rent(1, 8) + rent(9, 12, "33000"))
    item = only(found(world).items)
    assert (item.group, item.every.key, item.latest, item.average) == ("rent", "monthly", Decimal(33000), None)
    assert (item.yearly, item.committed, len(item.payments)) == (Decimal(396000), True, 12)
    assert item.next is not None and (item.next.year, item.next.month) == (2027, 1)
    assert item.standing == "on_time"


def test_a_month_paid_by_a_relative_is_still_the_same_rent(world: World) -> None:
    bank(world, [r for r in rent() if not r[0].startswith("2026-12")])
    world.bank(
        [out("2026-12-04", "WDL TFR UPI/DR/500000000777/SAMPLE LANDLORD/UTIB/samplelandlord@okaxis/RENT", "30000")],
        who="Ravi", **SPAN,
    )
    item = only(found(world).items)
    assert len(item.payments) == 12
    assert item.owner_id == world.ids["Asha"]
    assert item.last_owner_id == world.ids["Ravi"]


@pytest.mark.parametrize(
    ("every", "days"),
    [
        ("quarterly", ["2025-12-05", "2026-03-09", "2026-06-04", "2026-09-07", "2026-12-06"]),
        ("yearly", ["2025-02-10", "2026-02-14"]),
        ("two_monthly", ["2026-02-04", "2026-04-07", "2026-06-02", "2026-08-10", "2026-10-06", "2026-12-08"]),
        ("half_yearly", ["2025-06-10", "2025-12-12", "2026-06-15", "2026-12-10"]),
    ],
)
def test_longer_periods_are_spread_over_the_year(world: World, every: str, days: list[str]) -> None:
    words = "ACH D- SAMPLE LIFE INSURANCE-000000000001"
    bank(world, [out(d, words, "12000") for d in days])
    item = only(found(world).items)
    assert (item.group, item.every.key) == ("insurance", every)
    assert item.yearly == Decimal(12000) * 12 / EVERY[every].months
    floor = work_out_floor(world.book(), [item], None, TODAY)
    assert floor.total.monthly * 12 == item.yearly
    assert sum((m.total for m in floor.months), Decimal(0)) >= Decimal(12000)


def test_two_policies_with_one_insurer_stay_apart_and_tax_removed_keeps_one_whole(world: World) -> None:
    words = "ACH D- SAMPLE LIFE INSURANCE-000000000001"
    bank(world, [
        out("2025-02-10", words, "11800"), out("2026-02-11", words, "10000"),
        out("2025-08-20", words, "29500"), out("2026-08-21", words, "25000"),
    ])
    assert {(i.every.key, i.latest) for i in found(world).items} == {
        ("yearly", Decimal(10000)), ("yearly", Decimal(25000)),
    }


def test_a_bill_that_changes_costs_its_average(world: World) -> None:
    amounts = ["900", "1500", "1100", "2100", "1300", "800", "1700", "1000", "1900", "1200", "1600", "1400"]
    bank(world, [out(f"{m}-12", upi("BESCOM", i), a) for i, (m, a) in enumerate(zip(months(1, 12), amounts, strict=True))])
    item = only(found(world).items)
    assert (item.group, item.latest) == ("bills", Decimal(1400))
    assert item.average is not None and Decimal(1300) < item.average < Decimal(1500)
    assert item.amount == item.average


def test_a_changing_bill_is_one_item_even_when_some_months_cost_the_same(world: World) -> None:
    amounts = ["1200", "1570", "1940"] * 4
    bank(world, [out(f"{m}-12", upi("BESCOM", i), a) for i, (m, a) in enumerate(zip(months(1, 12), amounts, strict=True))])
    item = only(found(world).items)
    assert (item.every.key, item.average, len(item.payments)) == ("monthly", Decimal(1570), 12)


def test_what_is_not_an_expense_is_never_recurring(world: World) -> None:
    rows = []
    for i, m in enumerate(months(1, 12)):
        rows += [
            out(f"{m}-02", "NEFT DR-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN00000000001-HOME", "12000"),
            out(f"{m}-06", "ACH D- INDIAN CLEARING CORP-O12345678901", "5000"),
            out(f"{m}-08", "ATW-123456XXXXXX7890-S1ANMU01-MUMBAI", "10000"),
            out(f"{m}-10", "IB BILLPAY DR-HDFCCS-123456XXXXXX7890", "20000"),
            out(f"{m}-14", upi("CORNER SHOP", i), "700"),
            (f"{m}-14", upi("CORNER SHOP", i), "", "", "700"),
        ]
    bank(world, rows)
    result = found(world)
    assert [i.name for i in (*result.items, *result.stopped)] == []


def test_a_missed_payment_is_said_only_when_the_statement_covers_it(world: World) -> None:
    bank(world, rent(1, 11))
    assert only(found(world).items).standing == "missed"


def test_without_a_statement_for_the_day_it_says_so_instead(world: World) -> None:
    bank(world, rent(1, 11), end="2026-11-30")
    item = only(found(world).items)
    assert (item.standing, item.statements_end) == ("no_statement", date(2026, 11, 30))


def test_one_that_ended_is_listed_as_stopped_and_not_counted(world: World) -> None:
    bank(world, rent(1, 6))
    result = found(world)
    assert result.items == []
    item = only(result.stopped)
    assert (item.last, item.next) == (date(2026, 6, 1), None)


def test_too_few_payments_are_offered_and_an_answer_counts_them_until_taken_back(world: World) -> None:
    bank(world, rent(11, 12))
    offered = only(found(world).maybe)
    assert offered.why == "too_few"
    assert found(world).items == []
    set_recurring(world.conn, offered.id, RecurringAnswer("other", "quarterly"))
    item = only(found(world).items)
    assert (item.group, item.every.key, item.confirmed) == ("other", "quarterly", True)
    set_recurring(world.conn, offered.id, RecurringAnswer(NOT_RECURRING))
    assert only(found(world).dismissed).id == offered.id
    assert found(world).items == found(world).maybe == []
    set_recurring(world.conn, offered.id, None)
    assert only(found(world).maybe).id == offered.id


def test_an_emi_to_an_own_account_is_offered_and_counts_once_marked(world: World) -> None:
    words = "NEFT DR-UTIB0000001-ASHA SHARMA-NETBANK, MUM-HDFCN00000000001-CAR"
    bank(world, [out(f"{m}-05", words, "21000") for m in months(6, 12)])
    result = found(world)
    assert result.items == []
    offered = only(result.maybe)
    assert (offered.why, offered.every.key) == ("own_account", "monthly")
    set_recurring(world.conn, offered.id, RecurringAnswer("loan", "monthly"))
    item = only(found(world).items)
    assert (item.group, item.yearly, len(item.payments)) == ("loan", Decimal(252000), 7)


def test_the_floor_splits_committed_from_regular_and_by_person(world: World) -> None:
    help_ = [out(f"{m}-06", upi("SAMPLE COOK", 50 + i, "COOK SALARY"), "6000") for i, m in enumerate(months(1, 12))]
    bank(world, rent() + help_)
    book, items = world.book(), found(world).items
    floor = work_out_floor(book, items, None, TODAY)
    assert (floor.total.monthly, floor.committed.monthly, floor.regular.monthly) == (36000, 30000, 6000)
    assert floor.by_owner[world.ids["Asha"]].count == 2
    assert [m.total for m in floor.months] == [Decimal(36000)] * 12
    assert floor.card is None


def test_card_bills_are_averaged_beside_the_floor(world: World) -> None:
    bills = [out(f"{m}-10", "IB BILLPAY DR-HDFCCS-123456XXXXXX7890", "20000") for m in months(1, 11)]
    bank(world, rent() + bills)
    card = work_out_floor(world.book(), found(world).items, None, TODAY).card
    assert card is not None
    assert (card.months, card.monthly) == (12, Decimal(220000) / 12)


def test_a_payment_filed_as_property_is_left_out(world: World) -> None:
    bank(world, [out(f"{m}-05", upi("SAMPLE BUILDER", i), "50000") for i, m in enumerate(months(1, 12))])
    assert len(found(world).items) == 1
    for t in world.book().txns:
        set_choice(world.conn, t.id, "property")
    assert found(world) == Found()


def test_what_nothing_explains_is_offered_not_counted(world: World) -> None:
    bank(world, [out(f"{m}-05", upi("SAMPLE TRADERS PVT LTD", i), "4000") for i, m in enumerate(months(1, 12))])
    result = found(world)
    assert result.items == []
    assert (only(result.maybe).group, only(result.maybe).why) == ("other", "unclear")


def test_small_changes_and_a_one_off_to_the_lender_leave_the_emi_as_it_is(world: World) -> None:
    emi = "ACH D- SAMPLE HOUSING FINANCE LTD-000000000009"
    bank(world, [
        out("2026-10-20", upi("SAMPLE HOUSING FINANCE LTD", 1, "FEES"), "38000"),
        out("2026-11-05", emi, "70100"), out("2026-12-05", emi, "70200"),
    ])
    item = only(found(world).items)
    assert (item.group, item.every.key, item.latest, len(item.payments)) == ("loan", "monthly", Decimal(70200), 2)


def bill(day: str, name: str, n: int, amount: str, note: str = "UPI") -> Row:
    return out(day, upi(name, n, note), amount)


def test_a_bill_every_two_months_is_neither_monthly_nor_quarterly(world: World) -> None:
    days = ["2026-02-11", "2026-04-14", "2026-06-10", "2026-08-13", "2026-10-09", "2026-12-12"]
    amounts = ["2100", "2900", "3300", "2500", "2200", "2600"]
    bank(world, [bill(d, "BSES", i, a) for i, (d, a) in enumerate(zip(days, amounts, strict=True))])
    item = only(found(world).items)
    assert (item.name, item.every.key, item.average, item.yearly) == ("BSES", "two_monthly", Decimal(2600), Decimal(15600))


def test_bills_at_odd_times_count_what_was_paid_in_the_year(world: World) -> None:
    # One phone, paid through three apps at odd gaps, a year with a payment too old to count.
    rows = [("2025-11-02", "GPAY", "900"), ("2026-01-09", "GPAY", "400"), ("2026-02-20", "PAYTM", "700"),
            ("2026-05-28", "PHONEPE", "300"), ("2026-06-30", "GPAY", "650"), ("2026-11-19", "PAYTM", "500")]
    bank(world, [bill(d, app, i, a, "AIRTEL BILL") for i, (d, app, a) in enumerate(rows)])
    for t in world.book().txns:
        set_choice(world.conn, t.id, "bills")
    item = only(found(world).items)
    assert (item.name, item.every.key, item.yearly, item.counted) == ("Airtel", "irregular", Decimal(2550), 5)
    assert (item.estimated, item.standing) == ("", "on_time")


def test_a_collecting_app_says_only_other_bills_and_a_one_off_is_left_out(world: World) -> None:
    rows = [("2026-01-09", "400"), ("2026-02-20", "700"), ("2026-05-28", "300"), ("2026-06-30", "44000"), ("2026-11-19", "500")]
    bank(world, [bill(d, "GPAY UTILITY", i, a) for i, (d, a) in enumerate(rows)])
    for t in world.book().txns:
        set_choice(world.conn, t.id, "bills")
    item = only(found(world).items)
    assert (item.name, item.yearly, item.counted) == ("Other bills", Decimal(1900), 4)


@pytest.mark.parametrize(("start", "estimated", "yearly"), [("2026-04-20", "part_year", 1800), ("2026-08-20", "", 1200)])
def test_a_short_time_with_statements_is_scaled_only_from_half_a_year(
    world: World, start: str, estimated: str, yearly: int
) -> None:
    rows = [("2026-08-28", "300"), ("2026-09-04", "400"), ("2026-11-19", "500")]
    bank(world, [bill(d, "AIRTEL", i, a) for i, (d, a) in enumerate(rows)], start=start)
    item = only(found(world).items)
    assert item.estimated == estimated
    assert item.covered_months < 12
    assert round(item.yearly, -2) == yearly


def test_a_plan_whose_last_payment_is_missing_still_costs_what_was_paid(world: World) -> None:
    bank(world, [bill(d, "EXCITEL BROADBAND", i, "3500") for i, d in enumerate(["2025-01-14", "2025-07-14", "2026-01-14"])])
    item = only(found(world).items)
    assert (item.every.key, item.yearly, item.standing, item.next) == ("irregular", Decimal(3500), "missed", date(2026, 7, 14))


def test_a_top_up_beside_a_regular_recharge_is_counted_once(world: World) -> None:
    days = ["2026-01-02", "2026-03-27", "2026-06-19", "2026-09-11", "2026-12-04"]
    bank(world, [bill(d, "JIO PREPAID", i, "860") for i, d in enumerate(days)] + [bill("2026-07-20", "JIO PREPAID", 9, "149")])
    items = found(world).items
    assert {(i.every.key, i.yearly) for i in items} == {("quarterly", Decimal(3440)), ("irregular", Decimal(149))}
    paid = [t.id for i in items for t in i.payments]
    assert len(paid) == len(set(paid)) == 6


CARD = [out(f"{m}-10", "IB BILLPAY DR-HDFCCS-123456XXXXXX7890", "20000") for m in months(1, 12)]


def test_a_premium_no_longer_seen_is_asked_about_when_cards_are_paid(world: World) -> None:
    bank(world, [out("2025-02-10", "ACH D- SAMPLE LIFE INSURANCE-000000000001", "11800"), *CARD])
    result = found(world)
    assert result.items == result.maybe == result.stopped == []
    asked = only(result.by_card)
    # Tax was taken off such premiums after it was paid.
    assert (asked.yearly, asked.estimated) == (Decimal(10000), "tax_removed")

    set_recurring(world.conn, asked.id, RecurringAnswer("insurance", "yearly", PAYING))
    item = only(found(world).items)
    assert (item.standing, item.yearly, item.estimated) == ("unseen", Decimal(10000), "tax_removed")
    set_recurring(world.conn, asked.id, RecurringAnswer("insurance", "yearly", PAYING, Decimal("10500"), "2026-01"))
    item = only(found(world).items)
    assert (item.yearly, item.estimated, item.said_month, item.next) == (Decimal(10500), "", "2026-01", date(2027, 1, 1))
    set_recurring(world.conn, asked.id, RecurringAnswer("insurance", "yearly", ENDED))
    result = found(world)
    assert result.items == result.by_card == []
    assert only(result.stopped).id == asked.id


def test_an_answer_about_an_unseen_premium_ends_when_the_bank_shows_it_again(world: World) -> None:
    words = "ACH D- SAMPLE LIFE INSURANCE-000000000001"
    bank(world, [out("2025-02-10", words, "10000"), out("2026-02-12", words, "10000"), *CARD])
    first = next(t for t in world.book().txns if t.category == "insurance")
    set_recurring(world.conn, first.id, RecurringAnswer("insurance", "yearly", PAYING, Decimal(9000)))
    item = only(found(world).items)
    assert (item.standing, item.yearly) == ("on_time", Decimal(10000))


def test_an_old_premium_of_someone_without_a_card_is_listed_as_stopped(world: World) -> None:
    bank(world, [out("2025-02-10", "ACH D- SAMPLE LIFE INSURANCE-000000000001", "11800")])
    result = found(world)
    assert (result.by_card, only(result.stopped).last) == ([], date(2025, 2, 10))


def test_late_premiums_and_a_relatives_payment_stay_one_yearly_policy(world: World) -> None:
    # Late once, so two payments are half a year apart; the newest came from a relative.
    words = "ACH D- LIC OF INDIA-000000000001"
    bank(world, [
        out("2025-01-20", words, "17500"), out("2025-08-10", words, "16800"),
        out("2025-03-05", words, "9900"), out("2026-03-09", words, "9900"),
    ])
    world.bank([out("2026-07-13", "WDL TFR UPI/DR/500000000777/LIC BILL/HDFC/lic.billde/UPI", "16800")], who="Ravi", **SPAN)
    items = found(world).items
    assert {(i.every.key, i.latest, len(i.payments)) for i in items} == {
        ("yearly", Decimal(16800), 3), ("yearly", Decimal(9900), 2),
    }


def test_house_help_with_advances_is_one_item(world: World) -> None:
    rows = []
    for i, m in enumerate(months(1, 12)):
        rows += [out(f"{m}-05", upi("SAMPLE COOK", i), "5000"), out(f"{m}-{11 + i % 4}", upi("SAMPLE COOK", 40 + i), str(200 + 150 * (i % 5)))]
    bank(world, rows)
    set_payee_rules(world.conn, "SAMPLE COOK", {"out": "house_help"})
    item = only(found(world).items)
    spent = sum((t.debit for t in item.payments if 6 <= t.posted.month <= 11), Decimal(0))
    assert (item.group, item.every.key, item.yearly, len(item.payments)) == ("house_help", "monthly", spent * 2, 24)
    assert item.committed


def test_a_loan_repayment_is_committed_and_a_single_one_doesnt_repeat(world: World) -> None:
    emis = [out(f"{m}-05", upi("SAMPLE LENDER", i), "7000") for i, m in enumerate(months(8, 12))]
    bank(world, [*emis, out("2026-06-02", upi("SAMPLE FRIEND", 30), "100000")])
    for payee in "SAMPLE LENDER", "SAMPLE FRIEND":
        set_payee_rules(world.conn, payee, {"out": "loan_repayment"})
    result = found(world)
    item = only(result.items)
    assert (item.group, item.committed, item.yearly) == ("loan", True, 84000)
    assert result.maybe == []


def test_an_emi_that_bounced_and_was_paid_by_hand_keeps_its_place(world: World) -> None:
    emi = "ACH D- SAMPLE HOUSING FINANCE LTD-000000000009"
    bank(world, [
        out("2026-11-05", emi, "70100"), ("2026-11-05", emi, "", "", "70100"),
        out("2026-11-09", "000000000008/CCASAMPLELENDER", "70500"), out("2026-12-05", emi, "70200"),
    ])
    for t in world.book().txns:
        if t.debit and t.category != "reversed":
            set_choice(world.conn, t.id, "loan_repayment")
    item = only(found(world).items)
    assert (item.group, item.every.key, item.yearly, len(item.payments)) == ("loan", "monthly", 842400, 2)
