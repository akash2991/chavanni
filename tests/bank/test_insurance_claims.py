"""Claims on insurance, and the bank payments that answered them. All made up."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.bank.insurance_claims import (
    Claim,
    Outcome,
    checked_claim,
    load_claims,
    save_claim,
)
from chavanni.core.bank.insurance_store import InsuranceError
from tests.bank.test_insurance import AIG, into, page
from tests.bank.test_recurring import TODAY, bank
from tests.bank.world import World
from tests.support.app import client_for

PAID = [
    into("2026-01-20", AIG + "1", "900"), into("2026-02-01", AIG + "2", "4000"), into("2026-02-20", AIG + "3", "1000"),
    into("2026-11-20", AIG + "4", "700"),
]


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        yield c


def made(world: World, **more: object) -> Claim:
    claim = Claim(world.ids["Asha"], "health", "Tata AIG", "Sample hospital stay", date(2026, 1, 25), Decimal(5000), "sent")
    return checked_claim(replace(claim, **more), TODAY)


def only(world: World) -> Outcome:
    found, = page(world).claims
    return found


def test_payments_are_only_suggested_until_a_person_links_them(world: World) -> None:
    bank(world, PAID)
    claim_id = save_claim(world.conn, made(world))
    ids = {str(t.credit): t.id for t in world.book().txns}
    found = only(world)
    # Not the one before the claim, nor the one long after.
    assert [str(t.credit) for t in found.suggested] == ["4000.00", "1000.00"]
    assert (found.received, found.waiting) == (None, 5000)

    save_claim(world.conn, made(world, id=claim_id, status="part_paid", payments=(ids["4000.00"],)))
    found = only(world)
    assert (found.received, found.waiting, [str(t.credit) for t in found.suggested]) == (4000, 1000, ["1000.00"])
    row = next(r for r in page(world).rows if r.txn.credit == 4000)
    assert (row.what, row.sure, row.type) == ("claim", True, "health")

    # Settled for less: nothing more is awaited, and the difference is told.
    save_claim(world.conn, made(world, id=claim_id, status="paid", payments=(ids["4000.00"],)))
    found = only(world)
    assert (found.waiting, found.less, found.suggested) == (0, 1000, [])
    # Both payments of one claim.
    save_claim(world.conn, made(world, id=claim_id, status="paid", payments=(ids["4000.00"], ids["1000.00"])))
    assert (only(world).received, only(world).less) == (5000, 0)
    with pytest.raises(InsuranceError, match="another claim"):
        save_claim(world.conn, made(world, payments=(ids["4000.00"],)))
    assert len(load_claims(world.conn)) == 1


def test_an_unknown_amount_is_never_taken_as_nothing(world: World) -> None:
    bank(world, PAID)
    save_claim(world.conn, made(world, amount=None))
    assert (only(world).waiting, only(world).less, only(world).received) == (None, None, None)
    save_claim(world.conn, made(world, id=only(world).claim.id, status="refused"))
    assert (only(world).waiting, only(world).suggested) == (0, [])


@pytest.mark.parametrize(("change", "words"), [
    ({"amount": Decimal(0)}, "more than zero"), ({"amount": Decimal("NaN")}, "more than zero"),
    ({"about": " "}, "what the claim was for"), ({"about": "Claim 12345678"}, "numbers out"),
    ({"about": "For ABCDE1234F"}, "numbers out"), ({"made_on": date(2027, 1, 1)}, "future"), ({"status": "lost"}, "stands"),
])
def test_what_cant_be_saved(world: World, change: dict, words: str) -> None:
    with pytest.raises(InsuranceError, match=words):
        made(world, **change)


def test_the_choices_file_keeps_claims_with_their_payments(
    world: World, tmp_path_factory: pytest.TempPathFactory
) -> None:
    bank(world, PAID)
    paid = next(t.id for t in world.book().txns if t.credit == 4000)
    save_claim(world.conn, made(world, payments=(paid,)))
    save_claim(world.conn, made(world, amount=None))
    data = read_choices(json.dumps(export_choices(world.conn)).encode())
    again = World(tmp_path_factory.mktemp("again"))
    # Before its statement is here, the claim waits.
    bank(again, [], start="2025-01-01", end="2025-01-31")
    assert [(m.kind, m.number) for m in restore_choices(again.conn, data, apply=False).unmatched] == [("insurance_claims", 1)]
    again = World(tmp_path_factory.mktemp("full"))
    bank(again, PAID)
    assert restore_choices(again.conn, data, apply=True).unmatched == []
    assert [(c.amount, len(c.payments)) for c in load_claims(again.conn)] == [(None, 0), (5000, 1)]
    assert not restore_choices(again.conn, data, apply=True).saved


def test_the_page_records_links_and_removes_a_claim(client: TestClient, world: World) -> None:
    bank(world, PAID)
    url = "/api/bank/insurance"
    new = {"pan_id": world.ids["Asha"], "type": "health", "insurer": "Tata AIG", "about": "Sample stay",
           "day": "2026-01-25", "amount": "5000", "status": "sent"}
    assert client.post(f"{url}/claims", json=new).status_code == 200
    claim, = client.get(url).json()["claims"]
    assert (claim["received"], claim["waiting"], len(claim["suggested"])) == (None, "5000.00", 2)
    paid = claim["suggested"][0]["txn_id"]
    linked = {**new, "id": claim["id"], "status": "part_paid", "payments": [paid]}
    assert client.post(f"{url}/claims", json=linked).status_code == 200
    body = client.get(url).json()
    assert (body["claims"][0]["received"], body["claims"][0]["waiting"]) == ("4000.00", "1000.00")
    assert next(r["claim_id"] for r in body["rows"] if r["txn_id"] == paid) == claim["id"]
    # It can't be something else while it answers a claim.
    assert client.post(url, json={"txn_id": paid, "kind": "maturity"}).status_code == 400
    assert client.post(f"{url}/claims", json={**new, "payments": [999999]}).status_code == 404
    assert client.get(f"{url}?owner={world.ids['Ravi']}").json()["claims"] == []
    assert client.post(f"{url}/claims/remove", json={"id": claim["id"]}).status_code == 200
    assert client.post(f"{url}/claims/remove", json={"id": claim["id"]}).status_code == 404
    assert client.get(url).json()["claims"] == []
