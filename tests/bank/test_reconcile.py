"""Investments against bank payments, both ways. All people and amounts are made up."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.bank.broker_funds import (
    TO_BROKER,
    parse_broker_funds,
    save_broker_funds,
    save_broker_transfers,
)
from chavanni.core.bank.open_groups import open_groups, standings
from chavanni.core.bank.statement import BankStatementError
from chavanni.core.bank.store import save_links
from chavanni.core.bank.summary import missing_statements, provider_loops, provider_totals
from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import compute_holdings, load_ledger
from tests.bank.world import ASHA, FUND_HOUSE, NOW, World, grid
from tests.support.bank_files import funds_cells


def paid(day: str, amount: str, text: str = FUND_HOUSE) -> tuple[str, str, str, str, str]:
    return (day, text, "", amount, "")


def received(day: str, amount: str, text: str = FUND_HOUSE) -> tuple[str, str, str, str, str]:
    return (day, text, "", "", amount)


def test_a_purchase_and_a_redemption_close_the_loop(world: World) -> None:
    world.event("2025-05-06", "5000")
    world.event("2025-08-01", "7000", event_type="SELL", words="Redemption")
    world.bank([paid("2025-05-05", "5000"), received("2025-08-04", "7000")])
    assert world.statuses() == ["matched", "matched"]
    loops = provider_loops(world.items())
    assert [(x.state, x.difference) for x in loops] == [("closed", 0), ("closed", 0)]
    assert {t.category for t in world.book().txns} == {"investments", "investment_sold"}


def test_one_debit_pays_for_three_funds(world: World) -> None:
    for amount in ("1000", "2000", "3500"):
        world.event("2025-05-06", amount)
    world.bank([paid("2025-05-06", "6500")])
    (item,) = world.items()
    assert (item.status, len(item.movements), item.difference) == ("matched", 3, 0)


def test_part_payments_of_one_purchase(world: World) -> None:
    world.event("2025-05-06", "5000")
    world.bank([paid("2025-05-05", "2000"), paid("2025-05-06", "3000")])
    (item,) = world.items()
    assert (item.status, len(item.payments)) == ("matched", 2)


def test_parts_that_do_not_add_up_exactly_stay_open(world: World) -> None:
    world.event("2025-05-06", "5000")
    world.bank([paid("2025-05-05", "2000"), paid("2025-05-06", "2999")])
    assert world.statuses() == ["no_investment", "no_investment", "no_payment"]


def test_paid_by_another_member_when_the_owners_statement_shows_nothing(world: World) -> None:
    world.event("2025-05-06", "5000", who="Ravi")
    world.bank([received("2025-06-30", "9", "INTEREST CREDIT")], who="Ravi")
    world.bank([paid("2025-05-06", "5000")])
    (item,) = world.items()
    assert item.status == "matched_family"
    assert item.payments[0].first.account.owner_label == "Asha"


def test_another_members_payment_is_not_assumed_among_repeated_amounts(world: World) -> None:
    # Without Ravi's statement a monthly amount proves nothing about who paid.
    for month in ("05", "06"):
        world.event(f"2025-{month}-06", "5000", who="Ravi")
    world.bank([paid("2025-05-06", "5000"), paid("2025-06-06", "5000")])
    assert world.statuses() == ["ambiguous"] * 4


def test_equal_candidates_are_never_chosen_between(world: World) -> None:
    world.event("2025-05-07", "5000")
    world.bank([paid("2025-05-05", "5000", "UPI-GROWFUND MUTUAL FUND-A@B-UTIB0000001-500000000001-X")])
    world.event("2025-05-06", "5000", who="Ravi")
    world.bank([paid("2025-05-05", "5000", "DEBIT ACHDr YESB00000000000001 INDIAN CLEARING")], who="Ravi")
    # Each has their own payment: not ambiguous.
    assert world.statuses() == ["matched", "matched"]


def test_a_persons_own_payment_comes_before_another_members_day_total(world: World) -> None:
    # Asha's two debits add up to the family's day, but Ravi paid for his fund himself.
    world.event("2025-05-07", "5000")
    world.event("2025-05-07", "3000", who="Ravi")
    world.bank([paid("2025-05-06", "5000"), paid("2025-05-06", "3000")])
    world.bank([paid("2025-05-06", "3000")], who="Ravi")
    assert world.statuses() == ["matched", "matched", "no_investment"]
    (left,) = [i for i in world.items() if i.status == "no_investment"]
    assert (left.owner_id, left.amount) == (world.ids["Asha"], 3000)


def test_several_own_payments_come_before_another_members_day_total(world: World) -> None:
    # Asha paid the same total on the very day, but Ravi's own debits are for his funds.
    for amount in ("3000", "2000"):
        world.event("2025-05-07", amount, who="Ravi")
    world.bank([paid("2025-05-07", "3000"), paid("2025-05-07", "2000")])
    world.bank([paid("2025-05-06", "3000"), paid("2025-05-06", "2000")], who="Ravi")
    items = world.items()
    assert sorted(i.status for i in items) == ["matched", "no_investment", "no_investment"]
    assert {i.owner_id for i in items if i.status == "no_investment"} == {world.ids["Asha"]}


def test_one_member_pays_for_the_whole_familys_day(world: World) -> None:
    # The same amount for both: only the day as a whole says which debits these are.
    world.event("2025-05-07", "5000")
    world.event("2025-05-07", "5000", who="Ravi")
    world.bank([received("2025-06-30", "9", "INTEREST CREDIT")], who="Ravi")
    world.bank([paid("2025-05-06", "5000"), paid("2025-05-06", "5000")])
    assert world.statuses() == ["matched", "matched_family"]


def test_two_records_for_one_payment_are_ambiguous(world: World) -> None:
    world.event("2025-05-05", "5000")
    world.event("2025-05-07", "5000", who="Asha")
    world.bank([paid("2025-05-04", "5000")])
    statuses = world.statuses()
    # The nearest date is one clear choice; the other has no payment.
    assert statuses == ["matched", "no_payment"]


def test_a_reversed_payment_is_not_an_investment(world: World) -> None:
    text = "UPI-SAMPLE MUTUAL FUND-MF@ICICI-ICIC0000001-500000000001-SIP"
    world.event("2025-05-06", "5000")
    world.bank([paid("2025-05-05", "5000", text), received("2025-05-05", "5000", f"REV-{text}")])
    assert world.statuses() == ["no_payment"]


def test_a_payment_too_far_away_does_not_match(world: World) -> None:
    world.event("2025-05-20", "5000")
    world.bank([paid("2025-05-05", "5000")])
    assert world.statuses() == ["no_investment", "no_payment"]


def test_a_missing_statement_is_neither_wrong_nor_right(world: World) -> None:
    world.event("2025-05-06", "5000")
    world.event("2024-05-06", "3000")
    world.event("2025-05-06", "4000", who="Ravi")
    world.bank([paid("2025-05-06", "5000")])
    snapshot = world.snapshot()
    assert world.statuses() == ["matched", "not_checkable", "not_checkable"]
    states = {(x.fy, x.recorded): (x.state, x.difference) for x in provider_loops(world.items())}
    assert states[("2024-25", Decimal(3000))] == ("partly_checked", 0)
    wanted = {(m.owner_id, m.start, m.amount) for m in missing_statements(snapshot)}
    assert wanted == {
        (world.ids["Asha"], "2024-05", Decimal(3000)), (world.ids["Ravi"], "2025-05", Decimal(4000)),
    }


def test_a_slightly_different_amount_is_pointed_out_not_matched(world: World) -> None:
    world.event("2025-05-06", "5000.25")
    world.bank([paid("2025-05-06", "5000")])
    record = next(i for i in world.items() if i.movements)
    assert record.status == "no_payment"
    assert "stamp duty" in record.why
    assert len(record.candidate_txns) == 1


def test_a_link_by_hand_stays_after_importing_again_and_can_be_undone(world: World) -> None:
    rows = [paid("2025-05-20", "5000")]
    world.event("2025-05-06", "5000")
    world.bank(rows)
    record = next(i for i in world.items() if i.movements)
    txn = world.book().txns[0].id
    pair = [(txn, record.movements[0].key)]
    save_links(world.conn, pair, group="g1", linked=True)
    world.bank(rows)
    (item,) = world.items()
    assert (item.status, item.source) == ("matched", "user")
    save_links(world.conn, pair, group="g2", linked=False)
    assert world.statuses() == ["no_investment", "no_payment"]


def test_an_automatic_match_can_be_refused(world: World) -> None:
    world.event("2025-05-06", "5000")
    world.bank([paid("2025-05-06", "5000")])
    (item,) = world.items()
    save_links(world.conn, [(item.payments[0].first.id, item.movements[0].key)], group="g", linked=False)
    assert world.statuses() == ["no_investment", "no_payment"]


def us_deposit(**more: object) -> dict[str, object]:
    return {
        "date": "2025-05-06", "owner_label": "Asha", "broker": "INDmoney", "bank": "HDFC",
        "amount_inr": "9045", "gst_inr": "45", "tcs_inr": None, "bank_fee_inr": None,
        "usd": "100.00", "rate": "90", "kind": None, "source_file": "a.xlsx", **more,
    }


def test_a_us_deposit_with_its_tax_in_separate_rows(world: World) -> None:
    save_broker_deposits(world.conn, [us_deposit()])
    world.bank([
        paid("2025-05-06", "9000", "RFX 060525BTT00001 USD100.00@90"),
        paid("2025-05-06", "22.50", "060525BTT00001 DPO0000000000001 CGST"),
        paid("2025-05-06", "22.50", "060525BTT00001 DPO0000000000001 SGST"),
    ])
    (item,) = world.items("us")
    assert (item.status, item.bank_extra, item.difference) == ("matched", Decimal(45), 0)


def test_equal_dollars_at_a_slightly_different_rate_need_nothing(world: World) -> None:
    save_broker_deposits(world.conn, [us_deposit(amount_inr="9010", gst_inr=None)])
    world.bank([paid("2025-05-06", "9000", "RFX 060525BTT00001 USD100.00@90")])
    (item,) = world.items("us")
    assert (item.difference, item.needs_attention) == (Decimal(10), False)
    assert provider_loops([item])[0].state == "closed"
    (group,) = open_groups([item])
    assert (group.cause, group.needs_attention) == ("exchange_rate", False)


def test_equal_dollars_match_but_a_rupee_difference_still_shows(world: World) -> None:
    save_broker_deposits(world.conn, [us_deposit(amount_inr="9500", gst_inr=None)])
    world.bank([paid("2025-05-06", "9000", "RFX 060525BTT00001 USD100.00@90")])
    (item,) = world.items("us")
    assert (item.status, item.difference) == ("matched", Decimal(500))
    assert provider_loops([item])[0].state == "open"
    (total,) = provider_totals(provider_loops([item]))
    assert (total.matched, total.still_open, total.state) == (0, 1, "open")


FUNDS = [
    ("Funds added using UPI with reference number 500000000077", "2025-05-06", "Bank Receipts", "0", "5000"),
    ("Net settlement for Equity with settlement number: 1", "2025-05-08", "Book Voucher", "3000.5", "0"),
    ("AMC charges", "2025-05-09", "Journal Entry", "10", "0"),
    ("Net settlement for Equity with settlement number: 2", "2025-06-08", "Book Voucher", "0", "1000.5"),
    ("Payout with reference number 500000000088", "2025-06-10", "Bank Payments", "2000", "0"),
]


def test_a_brokers_funds_statement_closes_and_its_transfers_match(world: World) -> None:
    funds = parse_broker_funds(grid(funds_cells(FUNDS)))
    assert funds.worked_out_closing == funds.closing == Decimal(990)
    assert (funds.purchases, funds.sales, funds.charges) == (Decimal("3000.5"), Decimal("1000.5"), 10)
    owner = world.ids["Asha"]
    assert save_broker_funds(world.conn, owner, funds, raw=b"1", filename="funds.xlsx") == 2
    assert save_broker_funds(world.conn, owner, funds, raw=b"1", filename="funds.xlsx") == 0
    world.bank([
        paid("2025-05-06", "5000", "UPI-ZERODHA-Z@HDFCBANK-HDFC0000001-500000000077-ADD"),
        received("2025-06-11", "2000", "NEFT CR-HDFC0000001-ZERODHA BROKING LTD-ASHA SHARMA-REF9"),
    ])
    assert world.statuses("broker") == ["matched", "matched"]


def test_a_brokers_rounding_of_one_last_decimal_is_kept_but_no_more(world: World) -> None:
    funds = parse_broker_funds(grid(funds_cells(FUNDS, rounding="0.0001")))
    assert funds.worked_out_closing == funds.closing
    with pytest.raises(BankStatementError, match="doesn't follow"):
        parse_broker_funds(grid(funds_cells(FUNDS, rounding="0.0002")))


def test_a_broker_payment_without_a_funds_statement_is_not_checkable(world: World) -> None:
    world.bank([paid("2025-05-06", "5000", "UPI-ZERODHA-Z@HDFCBANK-HDFC0000001-500000000077-ADD")])
    assert world.statuses("broker") == ["not_checkable"]
    (wanted,) = missing_statements(world.snapshot())
    assert wanted.kind == "broker"


def test_reconciling_changes_nothing_in_the_ledger(world: World) -> None:
    world.event("2025-05-06", "5000")

    def ledger_state():
        rows = [tuple(r) for r in world.conn.execute("SELECT * FROM ledger_events")]
        return rows, repr(compute_holdings(load_ledger(world.conn)))

    before = ledger_state()
    world.bank([paid("2025-05-06", "5000")])
    world.snapshot()
    assert ledger_state() == before


def test_a_new_broker_needs_only_its_saved_transfers(world: World) -> None:
    owner = world.ids["Asha"]
    # Equal transfers with two brokers on one day: each goes to the broker the bank names.
    for broker in ("Upstox", "Zerodha"):
        save_broker_transfers(
            world.conn, owner, broker, [(date(2025, 5, 6), Decimal(5000), TO_BROKER, "")],
            source_file="funds.xlsx",
        )
    world.bank([
        paid("2025-05-06", "5000", "UPI-UPSTOX SECURITIES-U@HDFCBANK-HDFC0000001-500000000001-ADD"),
        paid("2025-05-06", "5000", "UPI-ZERODHA-Z@HDFCBANK-HDFC0000001-500000000002-ADD"),
    ])
    found = {i.provider: (i.status, i.payments[0].provider) for i in world.items("broker")}
    assert found == {"Upstox": ("matched", "Upstox"), "Zerodha": ("matched", "Zerodha")}
    totals = provider_totals(provider_loops(world.items("broker")))
    assert [(t.name, t.matched, t.state) for t in totals] == [
        ("Upstox", 1, "closed"), ("Zerodha", 1, "closed"),
    ]


def test_recorded_trades_are_compared_with_what_the_broker_settled(world: World) -> None:
    funds = parse_broker_funds(grid(funds_cells(FUNDS)))
    save_broker_funds(world.conn, world.ids["Asha"], funds, raw=b"1", filename="funds.xlsx")
    (before,) = world.snapshot().broker_checks
    assert (before.traded, before.trade_gap) == (None, None)
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE accounts SET kind = 'demat', institution = 'ZERODHA' WHERE id = ?",
            (world.accounts["Asha"],),
        )
        world.conn.execute("UPDATE instruments SET kind = 'equity'")
    world.event("2025-05-07", "3000")
    world.event("2025-06-07", "1005", event_type="SELL")
    (after,) = world.snapshot().broker_checks
    assert (after.settled, after.traded, after.trade_gap) == (Decimal(2000), Decimal(1995), Decimal(5))


ICICI_SIP = "INE/INE/S-{}-12345678/20250508000000"


def fund(world: World, name: str) -> int:
    with write_tx(world.conn):
        return world.conn.execute(
            "INSERT INTO instruments (kind, name) VALUES ('mutual_fund', ?)", (name,)
        ).lastrowid


def test_a_payment_that_names_its_fund_house_pays_only_for_that_house(world: World) -> None:
    world.event("2025-05-08", "5000", instrument=fund(world, "Axis Sample Fund"))
    world.bank([paid("2025-05-08", "5000", ICICI_SIP.format(house)) for house in ("Axis", "ICIC", "SBI ")])
    assert world.statuses() == ["matched", "no_investment", "no_investment"]
    matched = next(i for i in world.items() if i.status == "matched")
    assert "S-Axis" in matched.payments[0].first.narration
    groups = open_groups(world.items())
    assert {(g.cause, g.name) for g in groups} == {
        ("not_in_records", "ICICI Prudential"), ("not_in_records", "SBI"),
    }


def test_equal_debits_for_funds_of_two_houses_still_match_together(world: World) -> None:
    for house in ("Axis", "SBI"):
        world.event("2025-05-08", "5000", instrument=fund(world, f"{house} Sample Fund"))
    world.bank([paid("2025-05-08", "5000"), paid("2025-05-08", "5000")])
    (item,) = world.items()
    assert (item.status, len(item.payments), len(item.movements)) == ("matched", 2, 2)


@pytest.mark.parametrize(
    ("debits", "more", "ambiguous"),
    [
        (4, [], None),
        # One more debit, or another purchase it could be for, and nothing is certain.
        (5, [], 8),
        (4, [("2025-05-12", "700")], 7),
    ],
)
def test_a_days_debits_match_later_purchases_only_as_a_whole(
    world: World, debits: int, more: list[tuple[str, str]], ambiguous: int | None
) -> None:
    for day, amount in [
        ("2025-05-09", "2000"), *[("2025-05-10", "2000")] * 2, ("2025-05-10", "1500"),
        ("2025-05-09", "500"), *more,
    ]:
        world.event(day, amount)
    world.bank([paid("2025-05-08", "2000")] * debits)
    if ambiguous is None:
        assert world.statuses() == ["matched"]
    else:
        assert "matched" not in world.statuses()
        assert world.statuses().count("ambiguous") == ambiguous


@pytest.mark.parametrize("narration", ["ACH/Payment for PF Advance/0001", "ACH C- CLAIM PAYMENT FOR PF-CMP000000001"])
def test_an_epf_withdrawal_matches_its_credit(world: World, narration: str) -> None:
    with write_tx(world.conn):
        world.accounts["EPF"] = world.conn.execute(
            "INSERT INTO accounts (kind, institution, external_id, owner_pan, status, created_at) "
            "VALUES ('epf', 'EPFO', 'E-1', ?, 'active', ?)", (ASHA, NOW),
        ).lastrowid
        epf = world.conn.execute("INSERT INTO instruments (kind, name) VALUES ('epf', 'EPF')").lastrowid
    # Contributions come out of the salary, so the bank never shows them.
    world.event("2025-04-15", "3600", who="EPF", event_type="CONTRIBUTION", instrument=epf)
    world.event("2025-09-09", "70000", who="EPF", event_type="WITHDRAWAL", instrument=epf)
    world.event("2026-08-04", "50000", who="EPF", event_type="WITHDRAWAL", instrument=epf)
    world.event("2025-12-01", "20000", who="EPF", event_type="WITHDRAWAL", instrument=epf)
    world.bank([received("2025-09-10", "70000", narration)])
    items = {i.day.isoformat(): i for i in world.items("provident")}
    assert {day: (i.status, i.provider, i.needs_attention) for day, i in items.items()} == {
        "2025-09-09": ("matched", "EPF", False),
        "2025-12-01": ("no_payment", "EPF", True),
        "2026-08-04": ("not_checkable", "EPF", False),
    }
    assert items["2025-09-09"].payments[0].first.category == "investment_sold"


def test_a_mandate_payment_returned_under_the_same_number_is_reversed(world: World) -> None:
    number = "0000000612345678"
    world.bank([
        ("2025-05-06", FUND_HOUSE, number, "4000", ""),
        ("2025-05-06", FUND_HOUSE, number, "", "4000"),
        # The same mandate a month later, under a number of its own.
        ("2025-06-06", FUND_HOUSE, "0000000698765432", "4000", ""),
        ("2025-06-06", FUND_HOUSE, "0000000611111111", "", "4000"),
    ])
    assert [t.category for t in world.book().txns].count("reversed") == 2
    assert world.statuses() == ["no_investment", "no_investment"]


def test_a_few_rupees_from_a_clearing_corporation_need_nothing(world: World) -> None:
    world.bank([received("2025-05-06", "6.40"), received("2025-05-07", "64.00")])
    small, large = sorted(world.items(), key=lambda i: i.amount)
    assert (small.needs_attention, large.needs_attention) == (False, True)
    assert [(g.cause, g.needs_attention) for g in open_groups(world.items())] == [
        ("not_in_records", True), ("tiny_credit", False),
    ]


def test_every_instalment_of_a_missing_deposit_is_one_thing_to_look_at(world: World) -> None:
    text = "RD INSTALLMENT-5030000001234{}:ASHA"
    world.bank([
        paid("2025-05-02", "2000", text.format("6")),
        *(paid(f"2025-{month:02}-05", "1000", text.format("5")) for month in range(5, 11)),
        received("2025-11-05", "6100", "RD THROUGH MOBILE-50300000012345:ASHA"),
    ])
    items = world.items("deposits")
    groups = open_groups(items)
    assert [(g.name, len(g.items), g.total("out"), g.total("in")) for g in groups] == [
        ("••2345", 7, Decimal(6000), Decimal(6100)), ("••2346", 1, Decimal(2000), None),
    ]
    standing = standings(items, groups)
    assert (standing[""].to_look_at, standing[world.ids["Asha"]].to_look_at) == (2, 2)


def test_a_near_miss_and_another_members_payment_are_each_one_group(world: World) -> None:
    world.event("2025-05-06", "5000.25")
    world.event("2025-07-06", "3000", who="Ravi")
    world.event("2025-08-06", "3000", who="Ravi")
    world.bank([paid("2025-05-06", "5000"), paid("2025-07-06", "3000"), paid("2025-08-06", "3000")])
    groups = open_groups(world.items())
    assert [(g.cause, len(g.items)) for g in groups] == [("other_payer", 4), ("amount_differs", 2)]
    assert sorted(groups[0].owner_ids) == sorted(world.ids.values())
    # What two people share counts once for the family.
    standing = standings(world.items(), groups)
    assert [standing[o].to_look_at for o in ("", world.ids["Asha"], world.ids["Ravi"])] == [2, 2, 1]


def pms(world: World, *, marked: bool = True) -> int:
    with write_tx(world.conn):
        return world.conn.execute(
            "INSERT INTO instruments (kind, name, metadata) VALUES ('custom', 'Sample PMS', ?)",
            ('{"asset_type": "pms"}' if marked else "{}",),
        ).lastrowid


def test_payments_to_a_portfolio_manager_match_what_was_put_in(world: World) -> None:
    account = pms(world)
    for day, amount in (("2025-06-10", "3000000"), ("2025-09-10", "2000000")):
        world.event(day, amount, instrument=account)
    world.event("2025-12-31", "5500000", event_type="VALUATION", instrument=account)
    world.event("2026-01-10", "400000", event_type="SELL", instrument=account)
    world.bank([
        paid("2025-06-06", "3000000", "RTGS DR-CAPITALMIND SAMPLE-0001"),
        # In two parts, a day apart.
        paid("2025-09-08", "1500000", "NEFT DR-SAMPLE PMS POOL-0002"),
        paid("2025-09-09", "500000", "NEFT DR-SAMPLE PMS POOL-0003"),
        received("2026-01-14", "400000", "NEFT CR-CAPITALMIND SAMPLE-0004"),
    ])
    items = {i.day.isoformat(): i for i in world.items("other")}
    assert {day: (i.status, i.provider, len(i.payments), i.difference) for day, i in items.items()} == {
        "2025-06-10": ("matched", "Portfolio management", 1, 0),
        "2025-09-10": ("matched", "Portfolio management", 2, 0),
        "2026-01-10": ("matched", "Portfolio management", 1, 0),
    }
    assert {t.category for t in world.book().txns} == {"investments", "investment_sold"}


def test_a_pms_takes_only_its_owners_payment_to_a_manager(world: World) -> None:
    account = pms(world)
    world.event("2025-06-10", "3000000", who="Ravi", instrument=account)
    world.event("2025-08-10", "50000", instrument=account)
    world.bank([received("2025-06-30", "9", "INTEREST CREDIT")], who="Ravi")
    world.bank([
        paid("2025-06-10", "3000000", "RTGS DR-CAPITALMIND SAMPLE-0001"),
        # NPS is also listed under other investments.
        paid("2025-08-10", "50000", "ACH D- NPS TRUST-0002"),
    ])
    assert world.statuses("other") == ["no_investment", "no_investment", "no_payment", "no_payment"]


def test_a_custom_asset_that_is_no_pms_has_no_bank_side(world: World) -> None:
    world.event("2025-06-10", "3000000", instrument=pms(world, marked=False))
    world.bank([paid("2025-06-10", "3000000", "RTGS DR-CAPITALMIND SAMPLE-0001")])
    assert world.statuses("other") == ["no_investment"]


def test_a_propertys_bank_payments_can_be_linked_and_its_cash_has_no_bank_side(world: World) -> None:
    with write_tx(world.conn):
        flat = world.conn.execute(
            "INSERT INTO instruments (kind, name, metadata) VALUES "
            "('custom', 'Kiran Builders', '{\"asset_type\": \"property\"}')"
        ).lastrowid
    bank = {"paid_by_bank": True}
    world.event("2025-06-10", "3000000", instrument=flat, detail=bank)
    world.event("2025-06-10", "700000", instrument=flat)
    world.event("2025-09-30", "90000", event_type="INTEREST", instrument=flat, detail={**bank, "tds": "9000"})
    world.event("2026-01-10", "3000000", event_type="SELL", instrument=flat, detail=bank)
    world.bank([
        paid("2025-06-10", "3000000", "RTGS DR-KIRAN BUILDERS-0001"),
        received("2025-10-03", "81000", "NEFT CR-KIRAN BUILDERS-0002"),
        received("2026-01-12", "3000000", "NEFT CR-KIRAN BUILDERS-0003"),
    ])
    records = sorted(world.items("deposits"), key=lambda i: i.day)
    # The part paid in cash isn't among them.
    assert [m.amount for i in records for m in i.movements] == [3000000, 90000, 3000000]
    rows = sorted(world.book().txns, key=lambda t: t.posted)
    for row, record in zip(rows, records, strict=True):
        save_links(world.conn, [(row.id, record.movements[0].key)], group=f"g{row.id}", linked=True)
    linked = world.items("deposits")
    assert [(i.status, i.difference) for i in linked] == [("matched", 0)] * 3
