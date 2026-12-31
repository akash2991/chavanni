"""Saving statements, and what each transaction is taken for."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.bank.book import friend_balances
from chavanni.core.bank.schema import BankSchemaError, ensure_bank_schema, set_meta
from chavanni.core.bank.statement import BankStatementError
from chavanni.core.bank.store import (
    dismiss_loan,
    load_coverage,
    set_choice,
    set_family_name,
    set_payee_rules,
    set_small_amount,
)
from chavanni.core.bank.summary import account_loops, summarize
from chavanni.core.db.connect import write_tx
from tests.bank.world import World
from tests.support.bank_files import axis_cells, hdfc_cells


def upi(name: str, reference: str, note: str = "UPI", address: str = "someone@okaxis") -> str:
    return f"UPI-{name}-{address.upper()}-UTIB0000001-{reference}-{note}"


SHOP = ("2025-04-03", upi("CORNER SHOP", "500000000001"), "", "50", "")


def test_importing_again_adds_nothing_and_equal_payments_both_stay(world: World) -> None:
    # Two equal payments and their refund leave the same balance twice.
    rows = [SHOP, ("2025-04-03", upi("CORNER SHOP", "500000000002"), "", "", "50"), SHOP]
    assert len(world.bank(rows).new_rows) == 3
    again = world.bank(rows)
    assert (len(again.new_rows), again.already_saved) == (0, 3)
    assert len(world.book().txns) == 3


def test_an_overlapping_file_adds_only_the_new_rows(world: World) -> None:
    later = ("2025-07-01", upi("CORNER SHOP", "500000000003"), "", "70", "")
    world.bank([SHOP], end="2025-06-30")
    plan = world.bank([SHOP, later], end="2025-07-31")
    assert (len(plan.new_rows), plan.already_saved) == (1, 1)
    (covered,) = load_coverage(world.conn)
    assert (covered.start, covered.end) == (date(2025, 4, 1), date(2025, 7, 31))


def test_a_file_that_contradicts_a_saved_one_is_refused(world: World) -> None:
    world.bank([SHOP], end="2025-06-30")
    with pytest.raises(BankStatementError, match="changed"):
        world.bank([(*SHOP[:3], "60", "")], end="2025-06-30")
    with pytest.raises(BankStatementError, match="carry over"):
        world.bank([], opening="1", start="2025-07-01", end="2025-07-31")
    assert len(world.book().txns) == 1


def test_owner_is_the_person_and_a_huf_is_its_own(world: World) -> None:
    assert world.bank([SHOP]).owner_id == world.ids["Asha"]
    plan = world.save(axis_cells([]) + [["1", "01-04-2025", "-", "x", " ", "5", "10005.00", "1"]])
    assert (plan.owner_kind, plan.owner_label) == ("huf", "Ravi Sharma HUF")


def test_a_holder_the_bank_misspells_is_the_person_that_name_was_given_to(world: World) -> None:
    cells = hdfc_cells([("2025-04-03", "SHOP", "", "10", "")], holder="MR ASHAL SHARMAA")
    set_family_name(world.conn, "Ashal Sharmaa", world.ids["Asha"])
    assert world.save(cells).owner_label == "Asha"


def test_account_numbers_are_not_saved(world: World) -> None:
    world.bank([SHOP])
    saved = [tuple(r) for r in world.conn.execute("SELECT * FROM bank_accounts")]
    assert "50100000001111" not in str(saved)
    assert "1111" in str(saved)


@pytest.mark.parametrize(
    ("text", "out", "into", "category"),
    [
        (upi("UBER INDIA", "500000000001"), "150", "", "transport"),
        (upi("MG MOTOR INDIA", "500000000001"), "5000", "", "car"),
        (upi("CARGO MOTORS KUTCH P", "500000000001"), "3937", "", "car"),
        (upi("CITY HOSPITAL", "500000000001"), "5000", "", "medical"),
        (upi("NETFLIX", "500000000001"), "649", "", "entertainment"),
        (upi("SOMEBODY", "500000000001"), "999.99", "", "miscellaneous"),
        (upi("SOMEBODY", "500000000001"), "1000", "", "needs_review"),
        (upi("SOMEBODY", "500000000001"), "", "1000", "needs_review"),
        (upi("SOMEBODY", "500000000001", "RENT MAY"), "20000", "", "rent"),
        ("INTEREST PAID TILL 30-JUN-2025", "", "35", "interest"),
        ("ACH D- INDIAN CLEARING CORP-O12345678901", "5000", "", "investments"),
        ("NEFT CR-CITI0000001-SAMPLE SOFTWARE PVT LTD-ASHA SHARMA-SALARY MAY", "", "90000", "salary"),
        ("IMPS-500000000001-BANKCHECK-UTIB-XXXXXX9021-VERIFY", "", "1", "reversed"),
    ],
)
def test_built_in_rules(world: World, text: str, out: str, into: str, category: str) -> None:
    world.bank([("2025-04-03", text, "", out, into)])
    (t,) = world.book().txns
    assert (t.category, t.source) == (category, "auto")
    assert t.reason


def test_the_persons_choice_beats_their_rule_and_a_rule_beats_the_built_in_ones(world: World) -> None:
    text = upi("UBER INDIA", "500000000001")
    world.bank([("2025-04-03", text, "", "150", ""), ("2025-04-04", text, "", "160", "")])
    first, second = world.book().txns
    set_payee_rules(world.conn, first.party.payee, {"out": "travel"})
    set_choice(world.conn, first.id, "medical")
    assert [(t.category, t.source) for t in world.book().txns] == [("medical", "user"), ("travel", "rule")]
    set_choice(world.conn, first.id, None)
    set_payee_rules(world.conn, first.party.payee, {"out": None})
    assert {t.category for t in world.book().txns} == {"transport"}
    assert second.id != first.id


def test_the_small_amount_limit_is_a_setting(world: World) -> None:
    world.bank([("2025-04-03", upi("SOMEBODY", "500000000001"), "", "800", "")])
    assert world.book().txns[0].category == "miscellaneous"
    set_small_amount(world.conn, Decimal("500"))
    assert world.book().txns[0].category == "needs_review"


def test_a_family_transfer_pairs_up_and_nets_to_zero(world: World) -> None:
    world.bank([("2025-04-03", "NEFT DR-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN000000000001-HOME", "", "5000", "")])
    world.bank(
        [("2025-04-04", "DEP TFR NEFT*HDFC0000001*HDFCN000000000001*ASHA SHARMA", "", "", "5000")],
        who="Ravi",
    )
    txns = world.book().txns
    total = summarize(txns).total
    assert {t.category for t in txns} == {"family_transfer"}
    assert (total.family_net, total.money_in) == (0, 0)
    asha = summarize(t for t in txns if t.account.owner_label == "Asha").total
    assert (asha.family_out, asha.money_out) == (Decimal(5000), 0)


def test_a_family_transfer_without_its_other_side_says_so(world: World) -> None:
    world.bank([("2025-04-03", "NEFT DR-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN000000000001-HOME", "", "5000", "")])
    (t,) = world.book().txns
    assert (t.category, t.pair_id) == ("family_transfer", None)
    assert "other side not seen" in t.reason


def test_a_transfer_either_side_calls_rent_stays_a_family_transfer_and_is_marked(world: World) -> None:
    words = "NEFT DR-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN00000000000{}-{}"
    world.bank([
        ("2025-04-03", words.format(1, "RENT 1A"), "", "5000", ""),
        ("2025-05-03", words.format(2, "HOME"), "", "6000", ""),
        ("2025-06-03", words.format(3, "RENT"), "", "1", ""),
        ("2025-07-03", "NEFT DR-SBIN0000001-ASHA SHARMA-NETBANK, MUM-HDFCN000000000004-RENT", "", "7000", ""),
    ])
    world.bank(
        [("2025-04-04", "DEP TFR NEFT*HDFC0000001*HDFCN000000000001*ASHA SHARMA", "", "", "5000")],
        who="Ravi",
    )
    txns = world.book().txns
    assert {t.category for t in txns} == {"family_transfer"}
    # Not a test payment, nor money moved to one's own account.
    assert [(t.account.owner_label, t.amount) for t in txns if t.family_rent] == [
        ("Asha", Decimal(5000)), ("Ravi", Decimal(5000))
    ]
    assert "Asha, as rent: both sides found" in next(t.reason for t in txns if t.credit)


def test_a_small_payment_to_a_landlord_is_not_guessed_to_be_rent(world: World) -> None:
    world.bank([
        ("2025-04-03", upi("SOMEBODY", "500000000001", "RENT"), "", "20000", ""),
        ("2025-05-03", upi("SOMEBODY", "500000000002", "RENT"), "", "20000", ""),
        ("2025-06-03", upi("SOMEBODY", "500000000003"), "", "20000", ""),
        ("2025-06-04", upi("SOMEBODY", "500000000004"), "", "250", ""),
    ])
    assert [t.category for t in world.book().txns] == ["rent", "rent", "rent", "miscellaneous"]


def test_a_name_spelled_differently_can_be_taught(world: World) -> None:
    world.bank([("2025-04-03", upi("RAVINDRA KUMAR", "500000000001"), "", "5000", "")])
    assert world.book().txns[0].category == "needs_review"
    set_family_name(world.conn, "Ravindra Kumar", world.ids["Ravi"])
    assert world.book().txns[0].other_owner == world.ids["Ravi"]


def test_a_payment_that_came_back_cancels_out(world: World) -> None:
    text = upi("SOMEBODY", "500000000009")
    world.bank([("2025-04-03", text, "", "4000", ""), ("2025-04-05", f"REV-{text}", "", "", "4000")])
    txns = world.book().txns
    assert [t.category for t in txns] == ["reversed", "reversed"]
    assert summarize(txns).total.net == 0


@pytest.mark.parametrize(
    "back",
    [
        "UPI/100000000001/payURefund/sampleshop.payu@axis/Axis Bank Ltd.",
        "UPI/100000000001/express/paytm-sampleshop/Paytm Payments",
        "UPI-SAMPLE HOME SERVICE-SAMPLESHOP.PAYU@HDFCBANK-HDFC0000001-100000000001-RRRHDF000000000",
        "UPI/100000000001/Refund for 1/sampleshop@axis/Axis Bank Ltd.",
        "UPI/Google Ind/gpayrefund-onl/UPI/AXIS BANK/100000000001",
        "UPI-URBAN COMPANY-SAMPLESHOP@SAMPLE-SAMP0000001-100000000001-EXPRESS",
    ],
)
def test_money_back_from_a_service_is_a_refund_and_no_loan(world: World, back: str) -> None:
    world.bank([
        ("2025-04-03", back.replace("Refund", "").replace("refund", ""), "", "5000", ""),
        ("2025-04-09", back.replace("100000000001", "100000000002"), "", "", "3000"),
        ("2025-04-10", back.replace("100000000001", "100000000003"), "", "", "2000"),
    ])
    book = world.book()
    assert [t.category for t in book.txns if t.credit] == ["refund", "refund"]
    assert friend_balances(book) == []


def test_small_money_that_nothing_explains_is_miscellaneous_both_ways(world: World) -> None:
    world.bank([
        ("2025-04-03", upi("SOMEBODY", "500000000001"), "", "400", ""),
        ("2025-04-04", upi("SOMEONE ELSE", "500000000002"), "", "", "999.99"),
        ("2025-04-05", upi("SOMEONE ELSE", "500000000003"), "", "", "1000"),
    ])
    txns = world.book().txns
    assert [t.category for t in txns] == ["miscellaneous", "miscellaneous", "needs_review"]
    assert (summarize(txns[:2]).total.spending, summarize(txns[:2]).total.income) == (400, Decimal("999.99"))


def test_a_person_who_pays_back_is_not_a_shop(world: World) -> None:
    world.bank([("2025-04-09", "UPI-KIRAN RAO-9000000001@PAYTM-SAMP0000001-100000000002-NA", "", "", "3000")])
    assert world.book().txns[0].category == "needs_review"


def test_a_loan_is_only_suggested_until_confirmed(world: World) -> None:
    world.bank([
        ("2025-04-03", upi("KIRAN RAO", "500000000001"), "", "5000", ""),
        ("2025-06-03", upi("KIRAN RAO", "500000000002"), "", "", "3000"),
    ])
    (friend,) = friend_balances(world.book())
    assert (friend.confirmed, friend.open_balance) == (False, Decimal(2000))
    set_payee_rules(world.conn, friend.payee, {"out": "lent", "in": "loan_returned"})
    assert friend_balances(world.book())[0].confirmed
    set_payee_rules(world.conn, friend.payee, {"out": None, "in": None})
    dismiss_loan(world.conn, friend.payee)
    assert friend_balances(world.book()) == []


def test_opening_and_movements_give_the_closing_balance(world: World) -> None:
    world.bank([SHOP], end="2025-06-30")
    world.bank([("2025-07-02", upi("A B", "500000000005"), "", "", "20")], opening="9950", start="2025-07-01")
    book = world.book()
    (loop,) = account_loops(world.conn, book)
    assert loop.closes
    assert loop.closing - loop.opening == summarize(book.txns).total.balance_change == Decimal(-30)
    with write_tx(world.conn):
        world.conn.execute("DELETE FROM bank_transactions WHERE credit <> '0.00'")
    assert not account_loops(world.conn, world.book())[0].closes


def test_the_tables_leave_upstreams_schema_alone(world: World) -> None:
    before = world.conn.execute("PRAGMA user_version").fetchone()[0]
    ensure_bank_schema(world.conn)
    ensure_bank_schema(world.conn)
    assert world.conn.execute("PRAGMA user_version").fetchone()[0] == before
    with write_tx(world.conn):
        set_meta(world.conn, "schema_version", "999")
    with pytest.raises(BankSchemaError, match="newer"):
        ensure_bank_schema(world.conn)
