"""Insurance, on made-up statements. Today is 20 December 2026 in the tests of the rules."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from chavanni.core.bank import insurance as work
from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.bank.insurance_store import (
    HandPremium,
    InsuranceAnswer,
    InsuranceError,
    add_premium,
    checked_premium,
    load_insurance,
    load_insurers,
    load_policy_parts,
    load_premiums,
    set_insurance,
    set_insurer,
    set_policy_part,
)
from chavanni.core.bank.recurring import cost_of
from chavanni.core.bank.store import PAYING, RecurringAnswer, set_recurring
from chavanni.core.bank.summary import summarize
from tests.bank.test_recurring import SPAN, TODAY, bank, out, upi
from tests.bank.world import World
from tests.support.app import client_for
from tests.support.bank_files import Row

AIG = "NEFT CR-DEUT0000001-TATA AIG GENERAL INSURANCE COMPANY LIMITED-ASHA SAMPLE-DEUTN00000000001"


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        yield c


def into(day: str, words: str, amount: str) -> Row:
    return (day, words, "", "", amount)


def page(world: World, today: date = TODAY) -> work.Insurance:
    book = world.book()
    return work.work_out(book, work.find_payments(world.conn, book, today), work.load_said(world.conn), today)


def hand(world: World, amount: str = "12000", day: date = date(2026, 6, 10), **more: str) -> int:
    fields = {"type": "car", "insurer": "Sample Motor", "every": "yearly", **more}
    return add_premium(world.conn, checked_premium(
        HandPremium(world.ids["Asha"], fields["type"], fields["insurer"], Decimal(amount), day, fields["every"],
                    fields.get("last4", "")), TODAY
    ))


PREMIUMS = [
    out("2025-03-05", upi("LIC BILLDESK", 1), "9000"), out("2026-03-07", upi("LICPGINEW", 2), "8950"),
    out("2025-06-01", upi("STAR HEALTH", 3), "21000"), out("2026-06-02", upi("STAR HEALTH", 4), "22000"),
    out("2025-01-10", upi("TATA AIA LIFE", 5), "30000"), out("2026-01-10", upi("TATA AIA LIFE", 6), "30000"),
    out("2026-01-12", upi("TATA AIG GENERAL INS", 7), "15000"),
    out("2026-05-30", "JNS-PMSBY-26-27-000000000001-SAMPLE", "20"),
]


def test_only_a_payee_that_proves_it_gives_a_type(world: World) -> None:
    bank(world, PREMIUMS)
    by_name = {p.name: p for p in page(world).policies}
    assert {n: (p.type, p.state) for n, p in by_name.items()} == {
        "LIC": ("lic", "current"), "Star Health": ("health", "current"), "Tata AIA Life": ("", "current"),
        "Tata AIG": ("", "maybe"), "PMSBY": ("other", "ended"),
    }
    # Two spellings of LIC, one policy.
    assert len(by_name["LIC"].payments) == 2


def test_an_answer_holds_for_the_policy_and_one_for_the_insurer_for_all(world: World) -> None:
    bank(world, [*PREMIUMS, into("2026-02-01", AIG, "4000")])
    older = next(t for t in world.book().txns if t.debit == 30000)
    set_insurance(world.conn, older.id, InsuranceAnswer("term"))
    set_insurer(world.conn, "Tata AIG", "health")
    got = page(world)
    assert {p.name: p.type for p in got.policies if p.chosen} == {"Tata AIA Life": "term", "Tata AIG": "health"}
    assert [(r.what, r.sure, r.type) for r in got.rows if r.txn.credit] == [("claim", False, "health")]


def test_the_yearly_total_is_recurrings_own(world: World) -> None:
    bank(world, PREMIUMS)
    hand(world)
    book = world.book()
    found = work.find_payments(world.conn, book, TODAY)
    total = cost_of(i for i in found.items if i.group == "insurance")
    yearly = page(world).yearly()
    assert total.yearly == sum(c.yearly for c in yearly.values()) == Decimal(8950 + 22000 + 30000 + 12000)
    assert yearly["car"].yearly == 12000


def test_a_premium_by_hand_isnt_counted_again_when_the_bank_shows_it(world: World) -> None:
    premium = hand(world, insurer="Tata AIG", type="health", amount="15000", day=date(2026, 1, 10))
    # Another insurer, and too long after: neither is it.
    bank(world, [
        out("2025-01-11", upi("STAR HEALTH", 1), "15000"), out("2025-02-12", upi("TATA AIG GENERAL INS", 2), "15000"),
        out("2026-01-11", upi("STAR HEALTH", 3), "15000"),
    ], end="2026-01-11")
    assert page(world).seen_in_bank == {}
    bank(world, [out("2026-01-12", upi("TATA AIG GENERAL INS", 7), "15000")], start="2026-01-12", opening="8955000")
    got = page(world)
    assert list(got.seen_in_bank) == [premium]
    assert all(r.txn.id > 0 for r in got.rows)
    assert len(world.book().txns) == 4


def test_a_premium_by_hand_joins_the_policy_the_bank_shows(world: World) -> None:
    bank(world, [out("2024-06-08", upi("STAR HEALTH", 1), "20000"), out("2025-06-08", upi("STAR HEALTH", 2), "20000")],
         start="2024-01-01")
    hand(world, insurer="Star Health", type="health", amount="20100", day=date(2026, 6, 9))
    policy, = page(world).policies
    assert (len(policy.payments), policy.state, policy.item.latest) == (3, "current", Decimal(20100))
    # An answer about it still goes to a bank payment.
    assert policy.id > 0


def test_a_premium_for_several_years_is_shown_but_no_yearly_cost(world: World) -> None:
    hand(world, day=date(2025, 11, 3), every="once")
    bank(world, [])
    got = page(world)
    policy, = got.policies
    assert (policy.state, policy.item, policy.type) == ("once", None, "car")
    assert (got.yearly(), len(got.rows)) == ({}, 1)
    # It isn't offered as something that may repeat.
    assert work.find_payments(world.conn, world.book(), TODAY).maybe == []


def test_a_day_that_passed_without_a_payment_is_told_unless_someone_said_it_was_paid(world: World) -> None:
    bank(world, [
        out("2024-12-01", upi("STAR HEALTH", 1), "30000"), out("2025-12-01", upi("STAR HEALTH", 2), "30000"),
    ], start="2024-01-01")
    policy, = page(world).policies
    assert (policy.state, policy.due_unseen(TODAY)) == ("current", date(2026, 12, 1))
    assert policy.due_unseen(date(2026, 12, 1)) is None
    paid = max(world.book().txns, key=lambda t: t.posted)
    set_recurring(world.conn, paid.id, RecurringAnswer("insurance", "yearly", PAYING, None, "2026-12"))
    policy, = page(world).policies
    assert (policy.due_unseen(TODAY), policy.item and policy.item.said_month) == (None, "2026-12")


def test_a_yearly_premium_entered_by_hand_stays_counted_when_it_is_overdue(world: World) -> None:
    bank(world, [])
    hand(world, day=date(2024, 6, 10))
    policy, = page(world).policies
    assert (policy.state, policy.due_unseen(TODAY)) == ("current", date(2025, 6, 10))
    assert policy.item and (policy.item.standing, policy.item.yearly) == ("missed", 12000)


def test_two_relatives_with_one_insurer_have_their_own_policies(world: World) -> None:
    # A rise like this joins one person's premiums, never two people's.
    bank(world, [out("2024-01-17", upi("TATA AIG GENERAL INS", 1), "30000")], start="2024-01-01")
    world.bank([out("2025-01-16", upi("TATA AIG GENERAL INS", 2), "42000")], who="Ravi", **SPAN)
    assert sorted(len(p.payments) for p in page(world).policies) == [1, 1]


def test_premiums_told_apart_stay_apart_and_later_ones_join_theirs(client: TestClient, world: World) -> None:
    rows = [
        out("2025-03-01", upi("STAR HEALTH", 1), "20000"), out("2026-03-02", upi("STAR HEALTH", 2), "20500"),
    ]
    bank(world, rows, end="2026-06-30")
    policy, = page(world).policies
    newest, oldest = (t.id for t in policy.payments)
    url = "/api/bank/insurance"
    client.post(url, json={"txn_id": newest, "type": "other"})
    assert client.post(f"{url}/separate", json={"txn_ids": [newest, oldest]}).status_code == 400
    done = client.post(f"{url}/separate", json={"txn_ids": [oldest]}).json()
    # What was said about the one policy holds for both.
    assert [(len(p.payments), p.type) for p in page(world).policies] == [(1, "other"), (1, "other")]
    assert all(p["separated"] for p in client.get(url).json()["policies"])

    more = dict(start="2026-07-01", opening=str(9000000 - 40500))
    bank(world, [out("2026-09-01", upi("STAR HEALTH", 3), "20500")], **more)
    assert sorted(len(p.payments) for p in page(world).policies) == [1, 2]
    assert client.post(f"{url}/separate", json={"txn_ids": [oldest], "clear": True}).status_code == 200
    client.post("/api/bank/undo", json={"token": done["undo"]})
    assert load_policy_parts(world.conn) == {}
    assert len(page(world).policies) == 1


def test_a_premium_by_hand_that_is_due_again_is_missed_and_never_guessed_as_stopped(world: World) -> None:
    hand(world, day=date(2025, 6, 10))
    bank(world, [])
    policy, = page(world).policies
    assert policy.item.standing == "missed"
    assert policy.item.next == date(2026, 6, 10)


def test_what_insurers_pay_is_its_own_category_and_not_income(world: World) -> None:
    bank(world, [
        into("2026-01-05", AIG, "4000"),
        into("2026-01-06", "NEFT CR-HDFC0000001-ABHICL CLAIMS PAYMENTS A C-ASHA SAMPLE-000000000002", "1500"),
        into("2026-01-07", "NEFT CR-SCBL0000001-LIFE INSURANCE-ASHA SAMPLE-000000000003", "90000"),
        into("2026-01-08", "NEFT CR-SCBL0000001-SAMPLE LIFE INSURANCE CO-MATURITY-000000000004", "50000"),
        into("2026-01-09", "IMPS-000000000005-TATAAIGGENERALINS-UTIB-XXXXXXXXXXX1111-X", "1"),
        into("2026-01-10", upi("AMAZON", 6), "700"),
        out("2026-01-11", upi("SAMPLE HOSPITAL", 7), "4000"),
    ])
    rows = [r for r in page(world).rows]
    assert [(int(r.txn.credit), r.what, r.sure, r.type) for r in reversed(rows)] == [
        (4000, "claim", False, ""), (1500, "claim", True, "health"),
        # The bank cut the name, so it isn't called LIC.
        (90000, "maturity", False, ""), (50000, "maturity", True, ""),
    ]
    flow = summarize(world.book().txns).total
    assert (flow.insurance_in, flow.income, flow.spending) == (145500, 700, 4000)
    assert flow.balance_change == 145500 + 700 + 1 - 4000


@pytest.mark.parametrize(("change", "words"), [
    ({"insurer": "Sample 123456789"}, "policy number"), ({"last4": "12-4"}, "last 4"),
    ({"amount": Decimal(0)}, "more than zero"), ({"paid_on": date(2027, 1, 1)}, "future"), ({"every": "weekly"}, "how often"),
])
def test_what_cant_be_saved_by_hand(change: dict, words: str) -> None:
    fields = {
        "owner_id": "x", "type": "car", "insurer": "Sample", "amount": Decimal(1), "paid_on": TODAY, "every": "yearly",
    } | change
    with pytest.raises(InsuranceError, match=words):
        checked_premium(HandPremium(**fields), TODAY)


def test_the_choices_file_keeps_every_answer(world: World, tmp_path_factory: pytest.TempPathFactory) -> None:
    rows = [*PREMIUMS, into("2026-02-01", AIG, "4000")]
    bank(world, rows)
    paid = next(t for t in world.book().txns if t.credit)
    set_insurance(world.conn, paid.id, InsuranceAnswer("health", "premium_refund"))
    set_insurer(world.conn, "Tata AIA Life", "term")
    hand(world)
    hand(world)
    premium = next(t for t in world.book().txns if t.debit)
    set_policy_part(world.conn, premium.id, "one")
    data = read_choices(json.dumps(export_choices(world.conn)).encode())

    again = World(tmp_path_factory.mktemp("again"))
    bank(again, rows)
    done = restore_choices(again.conn, data, apply=True)
    assert done.unmatched == []
    assert list(load_insurance(again.conn).values()) == [InsuranceAnswer("health", "premium_refund")]
    assert load_insurers(again.conn) == {"Tata AIA Life": "term"}
    assert list(load_policy_parts(again.conn).values()) == ["one"]
    assert [p.amount for p in load_premiums(again.conn)] == [12000, 12000]
    # A second time changes nothing.
    assert not restore_choices(again.conn, data, apply=True).saved

    data["insurance"][0]["payment"]["direction"] = "out"
    data["insurance_premiums"][0]["amount"] = "NaN"
    assert len(restore_choices(again.conn, data, apply=False).unmatched) == 2


def test_the_page_answers_and_undoes(client: TestClient, world: World) -> None:
    empty = client.get("/api/bank/insurance").json()
    assert (empty["has_statements"], empty["total"], empty["policies"]) == (False, None, [])
    bank(world, [*PREMIUMS, into("2026-02-01", AIG, "4000")])
    body = client.get("/api/bank/insurance?period=ALL").json()
    assert {(r["insurer"], r["direction"]) for r in body["needs_type"]} == {
        ("Tata AIA Life", "out"), ("Tata AIG", "out"), ("Tata AIG", "in"),
    }
    everything = body["sums"][0]
    assert (everything["type"], everything["premium"], everything["received"]) == ("all", "135970.00", "4000.00")
    paid = next(r for r in body["needs_type"] if r["direction"] == "in")
    done = client.post("/api/bank/insurance", json={"txn_id": paid["txn_id"], "type": "health", "all_of_payee": True}).json()
    assert load_insurers(world.conn) == {"Tata AIG": "health"}
    left = client.get("/api/bank/insurance").json()
    assert [r["insurer"] for r in left["needs_type"]] == ["Tata AIA Life"]
    assert client.post("/api/bank/insurance", json={"txn_id": paid["txn_id"], "kind": "claim"}).status_code == 200
    assert load_insurance(world.conn) == {paid["txn_id"]: InsuranceAnswer("", "claim")}
    client.post("/api/bank/undo", json={"token": done["undo"]})
    assert load_insurers(world.conn) == {}
    # A premium isn't a claim.
    premium = body["policies"][0]["id"]
    assert client.post("/api/bank/insurance", json={"txn_id": premium, "kind": "claim"}).status_code == 400
    assert client.post("/api/bank/insurance", json={"txn_id": premium}).status_code == 400


def test_a_premium_is_added_and_removed_for_a_person(client: TestClient, world: World) -> None:
    bank(world, [], **SPAN)
    new = {"pan_id": world.ids["Ravi"], "type": "car", "insurer": "Sample Motor", "amount": "12000.50",
           "day": "2026-06-10", "every": "yearly", "last4": "ab12"}
    assert client.post("/api/bank/insurance/premiums", json={**new, "last4": "12345"}).status_code == 422
    assert client.post("/api/bank/insurance/premiums", json={**new, "pan_id": "nobody"}).status_code == 404
    assert client.post("/api/bank/insurance/premiums", json=new).status_code == 200
    body = client.get(f"/api/bank/insurance?owner={world.ids['Ravi']}&period=ALL").json()
    policy, = body["policies"]
    assert (policy["type"], policy["yearly"], policy["last4"], policy["owner_label"]) == ("car", "12000.50", "AB12", "Ravi")
    assert body["rows"][0]["txn_id"] is None
    # Recurring has it too, for a person without a bank account.
    item, = client.get(f"/api/bank/recurring?owner={world.ids['Ravi']}").json()["items"] or [None]
    assert (item["kind"], item["yearly_cost"], item["owner_label"]) == ("Car", "12000.50", "Ravi")
    assert client.get(f"/api/bank/insurance?owner={world.ids['Asha']}").json()["policies"] == []
    gone = {"id": body["by_hand"][0]["id"]}
    assert client.post("/api/bank/insurance/premiums/remove", json=gone).status_code == 200
    assert client.post("/api/bank/insurance/premiums/remove", json=gone).status_code == 404
    assert client.get("/api/bank/insurance").json()["policies"] == []
