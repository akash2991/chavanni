"""Recurring in the API, in the choices file and in the export."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from chavanni.core.bank.choices_file import (
    LOANS,
    RECURRING,
    export_choices,
    read_choices,
    restore_choices,
)
from chavanni.core.bank.store import (
    NOT_RECURRING,
    PAYING,
    RecurringAnswer,
    load_recurring,
    set_recurring,
)
from tests.bank.test_recurring import CARD, bank, out, rent
from tests.bank.world import World
from tests.support.app import client_for


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        yield c


def test_without_statements_the_minimum_is_unknown_not_zero(client: TestClient) -> None:
    body = client.get("/api/bank/recurring").json()
    assert (body["has_statements"], body["total"], body["items"]) == (False, None, [])


def test_an_answer_moves_the_minimum_and_can_be_undone(client: TestClient, world: World) -> None:
    bank(world, rent(11, 12))
    before = client.get("/api/bank/recurring").json()
    assert before["total"] is None
    offered = before["maybe"][0]
    missing = client.post("/api/bank/recurring", json={"txn_id": offered["id"], "kind": "rent"})
    assert missing.status_code == 400
    answer = client.post(
        "/api/bank/recurring", json={"txn_id": offered["id"], "kind": "rent", "every": "monthly"}
    ).json()
    body = client.get("/api/bank/recurring").json()
    assert body["total"] == {"monthly": "30000.00", "yearly": "360000.00", "count": 1}
    assert body["groups"][0]["committed"] is True
    # An answer given on another payment of the series replaces the first.
    other = body["items"][0]["payments"][1]["txn_id"]
    client.post("/api/bank/recurring", json={"txn_id": other, "kind": "not_recurring"})
    assert set(load_recurring(world.conn)) == {other}
    assert client.get("/api/bank/recurring").json()["dismissed"][0]["id"] == offered["id"]
    client.post("/api/bank/recurring", json={"txn_id": other, "kind": None})
    assert client.post("/api/bank/undo", json={"token": answer["undo"]}).status_code == 200
    assert client.get("/api/bank/recurring").json()["maybe"][0]["id"] == offered["id"]


def test_one_person_sees_only_their_own(client: TestClient, world: World) -> None:
    bank(world, rent())
    mine = client.get("/api/bank/recurring", params={"owner": world.ids["Asha"]}).json()
    assert len(mine["items"]) == 1
    assert client.get("/api/bank/recurring", params={"owner": world.ids["Ravi"]}).json()["has_statements"] is False


def test_money_in_cannot_be_recurring(client: TestClient, world: World) -> None:
    world.bank([("2025-04-03", "NEFT CR-CITI0000001-SAMPLE SOFTWARE PVT LTD-ASHA-SALARY", "", "", "90000")])
    txn = world.book().txns[0].id
    answer = client.post("/api/bank/recurring", json={"txn_id": txn, "kind": "rent", "every": "monthly"})
    assert answer.status_code == 400


def test_answers_survive_a_rebuild_and_an_older_file_still_reads(tmp_path: Path) -> None:
    worlds = []
    for name in ("old", "new"):
        (tmp_path / name).mkdir()
        world = World(tmp_path / name)
        bank(world, rent())
        worlds.append(world)
    old, new = worlds
    first, last = old.book().txns[0].id, old.book().txns[-1].id
    set_recurring(old.conn, last, RecurringAnswer("rent", "quarterly"))
    set_recurring(old.conn, first, RecurringAnswer(NOT_RECURRING))
    middle = old.book().txns[5].id
    set_recurring(old.conn, middle, RecurringAnswer("rent", "yearly", PAYING, Decimal("31000.50"), "2026-01"))
    saved = export_choices(old.conn)
    done = restore_choices(new.conn, saved, apply=True)
    assert done.unmatched == []
    assert load_recurring(new.conn) == load_recurring(old.conn)
    # Files from before these lists, or with only one of them, still load.
    for gone in (RECURRING, LOANS):
        del saved[gone]
        older = read_choices(json.dumps(saved).encode())
        assert older[RECURRING] == older[LOANS] == []


def test_the_export_lists_each_item(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))
    bank(world, rent())
    world.conn.close()
    target = tmp_path / "recurring.csv"
    main(["export", "recurring", str(target)])
    with target.open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert [(r["Group"], r["Every"], r["Cost a year"]) for r in rows] == [("rent", "monthly", "360000.00")]


@pytest.mark.parametrize("version", ["3", "4"])
def test_an_export_leaves_an_older_database_as_it_was(
    version: str, world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))
    bank(world, rent())
    if version == "3":
        world.conn.execute("DROP TABLE bank_recurring")
    else:
        for column in ("unseen", "amount", "paid_month"):
            world.conn.execute(f"ALTER TABLE bank_recurring DROP COLUMN {column}")
    world.conn.execute(f"UPDATE bank_meta SET value = '{version}' WHERE key = 'schema_version'")
    world.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    world.conn.close()
    before = world.cfg.db_path.read_bytes()
    for what in ("recurring", "transactions", "income"):
        main(["export", what, str(tmp_path / f"{what}.out")])
    assert world.cfg.db_path.read_bytes() == before
    with (tmp_path / "recurring.out").open(newline="") as f:
        assert len(list(csv.DictReader(f))) == 1
    wal = Path(f"{world.cfg.db_path}-wal")
    assert not wal.exists() or wal.stat().st_size == 0


def test_still_paying_by_card_moves_a_premium_into_the_year(client: TestClient, world: World) -> None:
    bank(world, [out("2025-02-10", "ACH D- SAMPLE LIFE INSURANCE-000000000001", "11800"), *CARD])
    before = client.get("/api/bank/recurring").json()
    assert (before["total"], before["by_card_cost"]["yearly"]) == (None, "10000.00")
    said = {"txn_id": before["by_card"][0]["id"], "kind": "insurance", "every": "yearly", "unseen": "paying"}
    for wrong in ({"amount": "0"}, {"paid_month": "2099-01"}, {"paid_month": "January"}, {"unseen": "ended", "amount": "5"}):
        assert client.post("/api/bank/recurring", json=said | wrong).status_code in (400, 422)
    done = client.post("/api/bank/recurring", json=said | {"amount": "10250.50", "paid_month": "2026-01"})
    assert done.status_code == 200, done.text
    after = client.get("/api/bank/recurring").json()
    assert (after["total"]["yearly"], after["by_card_cost"]) == ("10250.50", None)
    assert (after["items"][0]["standing"], after["items"][0]["said_month"]) == ("unseen", "2026-01")
    client.post("/api/bank/undo", json={"token": done.json()["undo"]})
    assert client.get("/api/bank/recurring").json()["total"] is None


def test_ended_is_listed_as_stopped_until_the_bank_shows_a_newer_payment(client: TestClient, world: World) -> None:
    words = "ACH D- SAMPLE LIFE INSURANCE-000000000001"
    bank(world, [out("2025-02-10", words, "10000"), *CARD[:6]], end="2026-06-30")
    asked = client.get("/api/bank/recurring").json()["by_card"][0]
    said = {"txn_id": asked["id"], "kind": "insurance", "every": "yearly", "unseen": "ended"}
    assert client.post("/api/bank/recurring", json=said).status_code == 200
    body = client.get("/api/bank/recurring").json()
    assert (body["by_card"], body["items"], [s["id"] for s in body["stopped"]]) == ([], [], [asked["id"]])
    # A later statement has the premium after all: the answer was about one that wasn't seen.
    balance = str(world.book().txns[-1].balance)
    world.bank([out("2026-07-08", words, "10000")], opening=balance, start="2026-07-01", end="2026-12-19")
    after = client.get("/api/bank/recurring").json()
    assert (after["stopped"], after["by_card"]) == ([], [])
    assert (after["items"][0]["standing"], after["total"]["yearly"]) == ("on_time", "10000.00")
