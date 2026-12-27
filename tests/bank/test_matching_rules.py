"""Which bank payments may be matched with which records. All people and amounts are made up."""

from __future__ import annotations

import pytest

from chavanni.core.bank.providers import DEPOSIT_NAME, provider_in
from chavanni.core.bank.reconcile import BY_AMOUNT
from chavanni.core.bank.store import save_links
from chavanni.core.broker_deposits import save_broker_deposits
from tests.bank.test_reconcile import paid, received, us_deposit
from tests.bank.world import World

NAMELESS = "DEP TFR RTGS UTR NO: SAMPR00000000000000001"
STAR_MF = "WDL TFR UPI/DR/500000000001/IndianCl/ICIC/bsestarmfx/note"


@pytest.mark.parametrize(
    ("text", "name"),
    [
        (STAR_MF, "Mutual funds"),
        ("DEP TFR NEFT*SAMP0000001*REF1*NIPPON INDIA LA 0000000000001 AT 00001 TOWN", "Mutual funds"),
        ("DEP TFR NEFT*SAMP0000001*REF1*BANK OF INDIA M 0000000000001 AT 00001 TOWN", "Mutual funds"),
        ("DEP TFR NEFT*SAMP0000001*REF1*SAMPLE HOUSE MUTU 0000000000001 AT 00001 TOWN", "Mutual funds"),
        ("DEP TFR NEFT*SAMP0000001*REF1*SAMPLEMF Redemption", "Mutual funds"),
        ("WDL TFR INB Ind Wealth 0000000000001 AT 00001 TOWN", "INDmoney"),
        ("CEMTEX DEP ACHCr SAMP00000000000001 SAMPLE LIMITED", "Dividends"),
        ("FD BOOKED - 50300000000001 : ASHA SHARMA", DEPOSIT_NAME),
        ("DR FOR SCSS SCHEME - SCSS00000000001", DEPOSIT_NAME),
        ("TRANSFER TO PPF 00000000001", DEPOSIT_NAME),
        # A bank branch, a refund, and words typed on a transfer to a person.
        ("NEFT CR-SAMP0000001-BANK OF INDIA MUMBAI-ASHA SHARMA-REF1", None),
        ("CEMTEX DEP ITDTAX REFUND 2025-26", None),
        ("50100000000009-TPT-PPF MONEY-RAVI SHARMA", None),
        ("UPI-RAVI SHARMA-RAVI@SAMPLE-SAMP0000001-500000000001-SCSS", None),
        ("WDL TFR INB PPF 0000000000001 OF Mr. RAVI SHARMA", None),
    ],
)
def test_who_a_payment_names(text: str, name: str | None) -> None:
    found = provider_in(text)
    assert (found.name if found else None) == name


def test_a_payment_to_indwealth_can_be_for_funds_or_the_us_account(world: World) -> None:
    save_broker_deposits(
        world.conn, [us_deposit(owner_label="Ravi", amount_inr="70000", gst_inr=None, bank="SBI")]
    )
    world.event("2025-05-06", "30000", who="Ravi")
    text = "WDL TFR INB Ind Wealth 0000000000001 AT 00001 TOWN"
    world.bank([paid("2025-05-06", "70000", text), paid("2025-05-06", "30000", text)], who="Ravi")
    assert world.statuses("us") == world.statuses() == ["matched"]


@pytest.mark.parametrize(("count", "matched"), [(8, True), (7, False), (9, False)])
def test_one_deposit_split_by_the_upi_limit(world: World, count: int, matched: bool) -> None:
    save_broker_deposits(world.conn, [us_deposit(amount_inr="24000", gst_inr=None)])
    world.bank([
        paid("2025-05-06", "3000", f"UPI-INDMONEY-X@SAMPLE-SAMP0000001-50000000000{n}-PAY")
        for n in range(count)
    ])
    found = world.items("us")
    if matched:
        assert [(i.status, len(i.payments), i.difference) for i in found] == [("matched", 8, 0)]
    else:
        assert "matched" not in {i.status for i in found}


def test_one_credit_for_two_redemptions_from_a_name_cut_short(world: World) -> None:
    for amount in ("1200.25", "3400.50"):
        world.event("2025-08-01", amount, event_type="SELL", words="Redemption")
    text = "DEP TFR NEFT*SAMP0000001*REF1*PARAG PARIKH FL 0000000000001 AT 00001 TOWN"
    world.bank([received("2025-08-04", "4600.75", text)])
    (item,) = world.items()
    assert (item.status, len(item.movements), item.difference) == ("matched", 2, 0)


def test_an_unexplained_credit_with_paise_matches_by_amount(world: World) -> None:
    world.event("2025-08-01", "7000.45", event_type="SELL", words="Redemption")
    world.bank([received("2025-08-04", "7000.45", NAMELESS)])
    (item,) = world.items()
    assert (item.status, item.why) == ("matched", BY_AMOUNT)
    (txn,) = world.book().txns
    assert txn.category == "investment_sold"
    save_links(world.conn, [(txn.id, item.movements[0].key)], group="g", linked=False)
    assert world.statuses() == ["no_payment"]


@pytest.mark.parametrize(
    ("record", "rows"),
    [
        ("7000", [received("2025-08-04", "7000", NAMELESS)]),  # Common amount.
        ("7000.45", [received("2025-08-04", "7000.46", NAMELESS)]),
        ("7000.45", [received("2025-08-20", "7000.45", NAMELESS)]),  # Too late.
        ("7000.45", [received("2025-08-04", "7000.45", NAMELESS)] * 2),
        ("150000", [received("2025-08-04", "150000", "RTGS CR-SAMP0000001-SAMPLE TRADERS-ASHA-REF1")]),
        ("150000", [received(d, "150000", NAMELESS) for d in ("2025-08-04", "2025-08-08")]),
        ("7000.45", [received("2025-08-04", "7000.45", "NEFT CR-SAMP0000001-SAMPLE HEALTH INSURANCE COMPANY-A-R")]),
    ],
)
def test_amount_alone_is_not_enough(world: World, record: str, rows: list[tuple[str, ...]]) -> None:
    world.event("2025-08-01", record, event_type="SELL", words="Redemption")
    world.bank(rows)
    assert world.statuses() == ["no_payment"]


def test_a_large_amount_matches_alone_only_when_nobody_else_has_it(world: World) -> None:
    world.event("2025-08-01", "150000", event_type="SELL", words="Redemption")
    world.bank([received("2025-08-04", "150000", NAMELESS)])
    assert world.statuses() == ["matched"]
    world.event("2025-08-02", "150000", who="Ravi", event_type="SELL", words="Redemption")
    assert world.statuses() == ["no_payment", "not_checkable"]


def test_a_dividend_weeks_later_needs_the_companys_name(world: World) -> None:
    with world.conn:
        world.conn.execute("UPDATE instruments SET kind = 'equity', name = 'SAMPLE WORKS LTD'")
    world.event("2025-05-06", "18.50", event_type="DIVIDEND")
    world.event("2025-07-06", "21.50", event_type="DIVIDEND")
    world.bank([
        received("2025-06-10", "18.50", "CEMTEX DEP C00000000001 SAMPLEWORKS PAYMENT"),
        received("2025-07-20", "21.50", "CEMTEX DEP C00000000002 OTHER COMPANY"),
    ])
    assert world.statuses("dividends") == ["matched", "no_payment"]
    assert [t.category for t in world.book().txns] == ["dividend", "other_in"]


def test_a_number_only_the_record_has_does_not_split_equal_purchases(world: World) -> None:
    world.event("2025-05-06", "4300", words="Purchase INA000000001")
    world.event("2025-05-06", "4300")
    world.event("2025-05-13", "4300")
    world.event("2025-05-13", "4300", words="Purchase INA000000001")
    # One debit of 8,600 also equals either day's two purchases.
    world.bank([paid("2025-05-05", "4300"), paid("2025-05-05", "4300"), paid("2025-05-09", "8600")])
    found = sorted(world.items(), key=lambda i: i.day)
    assert [(i.status, len(i.movements), len(i.payments)) for i in found] == [
        ("matched", 2, 2), ("matched", 2, 1),
    ]


@pytest.mark.parametrize(("payments", "statuses"), [(2, ["matched"]), (3, ["ambiguous"] * 5)])
def test_equal_groups_match_only_when_both_sides_are_as_many(
    world: World, payments: int, statuses: list[str]
) -> None:
    world.event("2025-05-07", "5000")
    world.event("2025-05-08", "5000")
    world.bank([paid("2025-05-06", "5000")] * payments)
    assert world.statuses() == statuses


def test_equal_groups_do_not_match_when_a_pair_is_impossible(world: World) -> None:
    for day in ("2025-05-10", "2025-05-15"):
        world.event(day, "5000")
    world.bank([paid("2025-05-06", "5000")] * 2)
    assert world.statuses() == ["ambiguous", "ambiguous", "ambiguous", "no_payment"]


NUMBERS = [f"5030000000000{n}" for n in range(1, 7)]


def test_equal_deposits_pair_by_the_number_the_bank_prints(world: World) -> None:
    for number in NUMBERS:
        world.deposit("2025-05-07", "60000", number)
    world.bank([paid("2025-05-06", "60000", f"FD THROUGH NET-{n}:ASHA SHARMA") for n in reversed(NUMBERS)])
    found = world.items("deposits")
    assert [i.status for i in found] == ["matched"] * 6
    for item in found:
        assert item.movements[0].name[-4:] in item.payments[0].first.narration
        assert item.movements[0].name.split("••")[1] == item.payments[0].first.narration.split(":")[0][-4:]


def test_another_deposits_number_never_matches(world: World) -> None:
    world.deposit("2025-05-06", "60000", NUMBERS[0])
    world.bank([paid("2025-05-06", "60000", f"FD BOOKED - {NUMBERS[1]} : ASHA SHARMA")])
    assert world.statuses("deposits") == ["no_investment", "no_payment"]


@pytest.mark.parametrize(("withdrawn", "statuses"), [
    ("64200.50", ["matched"]), ("60000", ["no_investment", "no_payment"]),
])
def test_a_matured_deposit_needs_a_withdrawal_of_the_whole_credit(
    world: World, withdrawn: str, statuses: list[str]
) -> None:
    world.deposit("2024-05-06", "60000", NUMBERS[0])
    world.deposit("2025-05-06", "4200.50", NUMBERS[0], event_type="INTEREST")
    world.deposit("2025-05-06", withdrawn, NUMBERS[0], event_type="WITHDRAWAL")
    world.bank([received("2025-05-06", "64200.50", f"PRIN AND INT AUTO_REDEEM {NUMBERS[0]}")])
    # What went in was before the statement, and interest kept inside has no bank side.
    assert world.statuses("deposits") == sorted([*statuses, "not_checkable"])


def test_a_savings_scheme_and_a_ppf_account(world: World) -> None:
    world.deposit("2025-05-06", "40000", "SCSS00000000001")
    world.deposit("2025-05-06", "20000", "P1", kind="ppf")
    world.bank([
        paid("2025-05-06", "40000", "DR FOR SCSS SCHEME - SCSS00000000001"),
        paid("2025-05-06", "20000", "TRANSFER TO PPF 00000000001"),
    ])
    assert world.statuses("deposits") == ["matched", "matched"]


def test_public_names_and_bank_wording_are_filed(world: World) -> None:
    world.bank([
        received("2025-05-06", "3000", "DEP TFR SBIYA00000000000000001-Rent 0000000000001 OF Mr. SAMPLE TENANT"),
        received("2025-05-07", "3000", "DEP TFR SBIYA00000000000000002-Rent deposit back 0000000000001 OF Mr. SAMPLE TENANT"),
        paid("2025-05-08", "1500", "WDL TFR INB LIFE INSURANCE CORPORATIO 0000000000001 AT 00001 TOWN"),
        paid("2025-05-09", "1500", "CBDT/BANK REFERENCE NO:X1/ONLINE"),
    ], who="Ravi")
    assert [t.category for t in world.book().txns] == ["rent_received", "needs_review", "insurance", "tax"]
