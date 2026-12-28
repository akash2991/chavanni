"""Recurring in the API, in the choices file and in the export."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator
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
from chavanni.core.bank.store import NOT_RECURRING, RecurringAnswer, load_recurring, set_recurring
from tests.bank.test_recurring import bank, rent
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


def test_an_export_leaves_an_older_database_as_it_was(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))
    bank(world, rent())
    world.conn.execute("DROP TABLE bank_recurring")
    world.conn.execute("UPDATE bank_meta SET value = '3' WHERE key = 'schema_version'")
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
