"""Rent one family member pays another: out of spending and income, and rent for both people's tax."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.core.bank import recurring
from chavanni.core.bank.choices_file import (
    FAMILY_RENT,
    RENT_RULES,
    export_choices,
    read_choices,
    restore_choices,
)
from chavanni.core.bank.family_rent import (
    RentRuleError,
    add_rent_rule,
    rent_by_person,
    rent_payments,
    rent_years,
)
from chavanni.core.bank.huf_links import link_huf, unlink_huf
from chavanni.core.bank.store import load_rent_choices, load_rent_rules, set_choice, set_rent_choice
from chavanni.core.bank.summary import summarize
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.tax_docs.compare import OwnFigures, own_figures
from tests.bank.test_huf_links import HUF_PAN, RAVI_HUF, add_pan
from tests.bank.world import World
from tests.support.app import client_for
from tests.support.bank_files import Row, axis_cells

TODAY = date(2026, 5, 20)
RENT = Decimal(15000)


def sent(day: str, amount: str, n: int, note: str = "HOME", to: str = "RAVI SHARMA") -> Row:
    return (day, f"NEFT DR-SBIN0000001-{to}-NETBANK, MUM-HDFCN0000000000{n:02}-{note}", "", amount, "")


def got(day: str, amount: str, n: int) -> Row:
    return (day, f"DEP TFR NEFT*HDFC0000001*HDFCN0000000000{n:02}*ASHA SHARMA", "", "", amount)


def pay(world: World) -> None:
    """Asha pays Ravi in April, May and July, for two months in September, and a gift in June."""
    world.bank([
        sent("2025-04-03", "15000", 1), sent("2025-05-03", "15000", 2), sent("2025-06-03", "2000", 3),
        sent("2025-07-03", "15000", 4), sent("2025-09-03", "30000", 5),
    ], opening="200000")
    world.bank([got("2025-04-04", "15000", 1)], who="Ravi", start="2025-04-01", end="2025-04-30")


def rule(world: World, *, end: date | None = None, amount: Decimal | None = RENT) -> None:
    add_rent_rule(world.conn, payer="Asha", receiver="ravi", start=date(2025, 4, 1), end=end, amount=amount)


def rent_days(world: World) -> list[str]:
    return [p.day.isoformat() for p in rent_payments(world.book())]


def own_of(world: World, who: str) -> OwnFigures:
    return own_figures(
        load_ledger(world.conn), None, world.snapshot(), owner_id=world.ids[who], pan=None,
        assessment_year="2026-27",
    )


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        yield c


def test_a_rule_marks_both_sides_and_leaves_gifts_and_money_totals_alone(world: World) -> None:
    pay(world)
    before = summarize(world.book().txns).total
    assert rent_days(world) == []
    rule(world, end=date(2025, 6, 30))
    book = world.book()
    marked = [(t.account.owner_label, t.posted.month, t.rent_source) for t in book.txns if t.family_rent]
    assert sorted(marked) == [("Asha", 4, "rule"), ("Asha", 5, "rule"), ("Ravi", 4, "rule")]
    assert summarize(book.txns).total == before
    assert {t.category for t in book.txns} == {"family_transfer"}
    assert recurring.find_recurring(book, {}, TODAY).items == []


def test_a_choice_about_one_payment_beats_the_rule(world: World) -> None:
    pay(world)
    rule(world)
    book = world.book()
    # Said on the receiver's side; the payer's follows.
    set_rent_choice(world.conn, next(t.id for t in book.txns if t.credit), False)
    set_rent_choice(world.conn, next(t.id for t in book.txns if t.debit == 30000), True)
    assert rent_days(world) == ["2025-05-03", "2025-07-03", "2025-09-03"]


def test_months_without_a_payment_are_apart_from_those_without_a_statement(world: World) -> None:
    pay(world)
    rule(world)
    set_rent_choice(world.conn, next(t.id for t in world.book().txns if t.debit == 30000), True)
    now, before = rent_years(world.book(), TODAY)
    assert (now.fy, now.amount, now.count, now.unpaid) == ("2026-27", None, 0, ())
    # May isn't over.
    assert now.unknown == (date(2026, 4, 1),)
    assert (before.fy, before.amount, before.count, before.unknown) == ("2025-26", Decimal(75000), 4, ())
    assert [m.month for m in before.paid] == [4, 5, 7, 9]
    assert [m.month for m in before.unpaid] == [6, 8, 10, 11, 12, 1, 2, 3]
    people = {(p.fy, p.owner): (p.paid, p.received) for p in rent_by_person([now, before])}
    assert people[("2025-26", world.ids["Asha"])] == (Decimal(75000), 0)
    assert people[("2025-26", world.ids["Ravi"])] == (0, Decimal(75000))
    assert people[("2026-27", world.ids["Ravi"])] == (0, None)
    assert rent_years(world.book(), TODAY, "nobody") == []


def test_the_receivers_return_gets_rent_seen_only_on_the_payers_statement(world: World) -> None:
    world.bank([sent("2025-04-03", "15000", 1), sent("2026-03-31", "30000", 2)], opening="200000")
    rule(world, amount=None)
    # The last payment is for April too, and still counts in the year it was paid.
    assert own_of(world, "Ravi").bank == {"rent": Decimal(45000)}
    assert "only rent here" in own_of(world, "Ravi").notes[0]
    assert own_of(world, "Asha").bank == {}


def test_a_receipt_with_its_own_category_is_not_counted_twice(world: World) -> None:
    pay(world)
    rule(world)
    set_choice(world.conn, next(t.id for t in world.book().txns if t.credit), "rent_received")
    assert own_of(world, "Ravi").bank == {"rent": Decimal(45000)}


@pytest.mark.parametrize(
    "bad",
    [
        {"receiver": "Asha"}, {"receiver": "Nobody"}, {"end": date(2025, 3, 1)}, {"amount": Decimal(0)},
        {"amount": Decimal("0.001")}, {"amount": Decimal("NaN")},
    ],
)
def test_a_rule_that_cannot_be_is_refused(world: World, bad: dict[str, object]) -> None:
    with pytest.raises(RentRuleError):
        add_rent_rule(world.conn, **{"payer": "Asha", "receiver": "Ravi", "start": date(2025, 4, 1), **bad})
    assert load_rent_rules(world.conn) == []


def test_a_hufs_rule_follows_its_pan_and_back(world: World) -> None:
    world.bank([sent("2025-05-01", "700", 1, to="RAVI SHARMA HUF")])
    world.save(axis_cells([("2025-05-01", "NEFT/HDFCN000000000001/ASHA SHARMA", "", "", "700")]))
    add_rent_rule(world.conn, payer="Asha", receiver=RAVI_HUF, start=date(2025, 4, 1))
    assert rent_days(world) == ["2025-05-01"]
    pan_id = add_pan(world, HUF_PAN)
    link_huf(world.conn, RAVI_HUF, pan_id)
    assert (rent_days(world), load_rent_rules(world.conn)[0].receiver) == (["2025-05-01"], pan_id)
    unlink_huf(world.conn, pan_id)
    assert (rent_days(world), load_rent_rules(world.conn)[0].receiver) == (["2025-05-01"], RAVI_HUF)


def test_answers_survive_a_rebuild_and_an_older_file_still_reads(tmp_path: Path) -> None:
    worlds = []
    for name in ("old", "new"):
        (tmp_path / name).mkdir()
        worlds.append(World(tmp_path / name))
        pay(worlds[-1])
    old, new = worlds
    rule(old, end=date(2026, 3, 31))
    set_rent_choice(old.conn, old.book().txns[0].id, False)
    saved = json.loads(json.dumps(export_choices(old.conn)))
    saved[RENT_RULES] += [{"payer": {}}, {**saved[RENT_RULES][0], "start": "x"}]
    done = restore_choices(new.conn, read_choices(json.dumps(saved).encode()), apply=True)
    assert [(u.kind, u.number) for u in done.unmatched] == [(RENT_RULES, 2), (RENT_RULES, 3)]
    assert rent_days(new) == rent_days(old) == ["2025-05-03", "2025-07-03"]
    again = restore_choices(new.conn, saved, apply=True)
    assert (again.already[RENT_RULES], again.already[FAMILY_RENT], sum(again.saved.values())) == (1, 1, 0)
    del saved[FAMILY_RENT], saved[RENT_RULES]
    older = read_choices(json.dumps(saved).encode())
    assert older[FAMILY_RENT] == older[RENT_RULES] == []


def test_tables_from_before_this_are_read_as_having_no_answer(world: World) -> None:
    for table in ("bank_family_rent", "bank_family_rent_rules"):
        world.conn.execute(f"DROP TABLE IF EXISTS {table}")
    assert (load_rent_choices(world.conn), load_rent_rules(world.conn)) == ({}, [])


def test_the_api_marks_adds_up_and_undoes(client: TestClient, world: World) -> None:
    assert client.get("/api/bank/family-rent").json() == {"years": [], "people": [], "rules": []}
    pay(world)
    rows = client.get("/api/bank/transactions").json()["rows"]
    gift = next(r for r in rows if r["amount"] == "2000.00")
    rent = gift["family_rent"]
    assert (rent["is_rent"], rent["source"], rent["payer_label"], rent["receiver_label"]) == (
        False, None, "Asha", "Ravi"
    )
    done = client.post("/api/bank/family-rent", json={"txn_id": gift["id"], "is_rent": True}).json()
    shown = client.get(f"/api/bank/transactions/{gift['id']}").json()["transaction"]
    assert (shown["category"], shown["family_rent"]["is_rent"], shown["family_rent"]["source"]) == (
        "family_transfer", True, "user"
    )
    assert client.post("/api/bank/undo", json={"token": done["undo"]}).status_code == 200
    ends = {"payer_id": rent["payer_id"], "receiver_id": rent["receiver_id"], "start": "2025-04-01"}
    saved = client.post("/api/bank/family-rent/rules", json={**ends, "amount": "15000"}).json()
    assert saved["changed"] == 3
    body = client.get("/api/bank/family-rent", params={"owner": rent["receiver_id"]}).json()
    assert body["years"][-1]["amount"] == "45000.00"
    assert [(p["owner_label"], p["received"]) for p in body["people"]][-1] == ("Ravi", "45000.00")
    assert body["rules"][0]["amount"] == "15000.00"
    gone = client.post("/api/bank/family-rent/rules/remove", json=ends).json()
    assert client.get("/api/bank/family-rent").json()["rules"] == []
    client.post("/api/bank/undo", json={"token": gone["undo"]})
    assert len(client.get("/api/bank/family-rent").json()["rules"]) == 1


def test_the_api_refuses_what_is_not_between_two_members(client: TestClient, world: World) -> None:
    world.bank([("2025-04-03", "UPI-BLUE CAB-9000000001@YBL-UTIB0000001-500000000042-RIDE", "", "90", "")])
    txn = world.book().txns[0].id
    url = "/api/bank/family-rent"
    assert client.post(url, json={"txn_id": txn, "is_rent": True}).status_code == 400
    asha = world.ids["Asha"]
    for receiver, status in ((asha, 400), ("nobody", 404)):
        ends = {"payer_id": asha, "receiver_id": receiver, "start": "2025-04-01"}
        assert client.post(f"{url}/rules", json=ends).status_code == status
        assert client.post(f"{url}/rules/remove", json=ends).status_code == 404
