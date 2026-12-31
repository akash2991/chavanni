"""A person's notes on bank payments. All people, amounts and notes are made up."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.bank.notes import (
    MOST_LETTERS,
    Note,
    NoteError,
    checked_note,
    load_notes,
    set_note,
)
from chavanni.core.bank.review import note_suggestion, review_groups
from chavanni.core.clock import today_ist
from tests.bank.test_book import upi
from tests.bank.world import World
from tests.support.app import client_for

DAY = date(2025, 6, 1)
ROWS = [
    ("2025-04-03", upi("KIRAN RAO", "500000000001"), "", "7000", ""),
    ("2025-04-05", upi("KIRAN RAO", "500000000002"), "", "8000", ""),
    ("2025-04-07", "50100000000000-TPT-HELP", "", "90000", ""),
    ("2025-04-09", upi("MEERA IYER", "500000000003"), "", "", "6000"),
]


@pytest.fixture(autouse=True)
def _folders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))
    world.bank(ROWS)


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers.update({"Origin": "https://localhost"})
        yield c


def ids(world: World) -> dict[int, int]:
    return {int(t.amount): t.id for t in world.book().txns}


def save(client: TestClient, txn_id: int, note: str, status: int = 200, **more: object) -> dict[str, Any]:
    res = client.post("/api/bank/notes", json={"txn_id": txn_id, "note": note, **more})
    assert res.status_code == status, res.text
    return res.json()


def shown(client: TestClient, txn_id: int) -> dict[str, Any]:
    return client.get(f"/api/bank/transactions/{txn_id}").json()["transaction"]


def test_what_is_saved_of_a_note() -> None:
    assert checked_note("  Paid   for\n the  trip \n", DAY) == Note("Paid for\nthe trip", DAY)
    assert checked_note(" \n ", DAY) is None
    assert "ABCDE1234F" not in str(checked_note("PAN ABCDE1234F", DAY))
    with pytest.raises(NoteError, match="longer than"):
        checked_note("a" * (MOST_LETTERS + 1), DAY)
    saved = Note("From account 50100000000000", DAY)
    later = date(2025, 7, 1)
    # Screens mask the number, and an edit there must not lose it. The same words keep their day.
    assert checked_note("From account ••0000", later, saved) == saved
    assert checked_note("From account ••0000, for Kiran", later, saved) == Note(
        "From account 50100000000000, for Kiran", later
    )


@pytest.mark.parametrize(
    ("amount", "text", "category"),
    [
        (90000, "Goa trip", "travel"),
        (90000, "Lent for a hospital bill", "lent"),
        (90000, "Uber to the airport", "transport"),
        (90000, "House rent for May", "rent"),
        (90000, "Shopping for Diwali", "shopping"),
        (90000, "Asked him about it", None),
        (6000, "Loan returned", "loan_returned"),
        (6000, "Refund of the deposit", "refund"),
        # Food is only ever paid out.
        (6000, "Food", None),
    ],
)
def test_what_a_note_leads_to(world: World, amount: int, text: str, category: str | None) -> None:
    txn_id = ids(world)[amount]
    before = {t.id: t.category for t in world.snapshot().book.txns}
    set_note(world.conn, txn_id, checked_note(text, DAY))
    book = world.snapshot().book
    offer = note_suggestion(book, book.by_id()[txn_id])
    assert (offer and offer.category) == category
    assert {t.id: t.category for t in book.txns} == before


def test_a_note_is_kept_beside_the_banks_text_and_files_nothing(world: World, client: TestClient) -> None:
    rows = ids(world)
    before = shown(client, rows[90000])
    done = save(client, rows[90000], "Goa trip, booked by Kiran")
    after = shown(client, rows[90000])
    assert after["about"] == {
        "note": "Goa trip, booked by Kiran", "written_on": today_ist().isoformat(), "friend": None,
        "friend_said": False, "asks_friend": False,
        "suggestion": {"category": "travel", "label": "Travel", "why": "Your note says “trip”."},
    }
    assert {**after, "about": None} == {**before, "about": None}
    listed = client.get("/api/bank/transactions").json()["rows"]
    assert [r["about"]["note"] for r in listed if r["id"] == rows[90000]] == ["Goa trip, booked by Kiran"]

    # Choosing a category answers the offer, whatever the note says later.
    client.post("/api/bank/decisions", json={"txn_ids": [rows[90000]], "category": "gifts"})
    save(client, rows[90000], "Hospital")
    assert (shown(client, rows[90000])["category"], shown(client, rows[90000])["about"]["suggestion"]) == ("gifts", None)

    client.post("/api/bank/undo", json={"token": done["undo"]})
    assert shown(client, rows[90000])["about"]["note"] is None
    save(client, rows[90000], "Again")
    save(client, rows[90000], "")
    assert load_notes(world.conn) == {}
    save(client, rows[90000], "a" * (MOST_LETTERS + 1), 422)
    save(client, 9999, "Nobody", 404)


def test_a_note_masks_a_pan_and_hides_long_numbers(world: World, client: TestClient) -> None:
    txn_id = ids(world)[90000]
    save(client, txn_id, "PAN ABCDE1234F, account 50100000000000")
    assert "ABCDE1234F" not in str([tuple(r) for r in world.conn.execute("SELECT * FROM bank_notes")])
    note = shown(client, txn_id)["about"]["note"]
    assert "ABCDE1234F" not in note and "50100000000000" not in note
    assert "ABCDE1234F" not in json.dumps(export_choices(world.conn))


def test_search_finds_a_note_and_shows_it(world: World, client: TestClient) -> None:
    txn_id = ids(world)[90000]
    save(client, txn_id, "Advance for the wedding hall")
    found = client.post("/api/bank/find", json={"text": "wedding hall"}).json()
    assert [r["transaction"]["id"] for r in found["results"]] == [txn_id]
    assert "wedding hall" in [p["text"] for p in found["results"][0]["matched_text"] if p["hit"]]
    assert [r["transaction"]["id"] for r in client.post("/api/bank/find", json={"text": "wedding 90,000"}).json()["results"]] == [txn_id]


def test_needs_a_category_offers_what_every_note_says(world: World, client: TestClient) -> None:
    rows = ids(world)
    save(client, rows[7000], "School fees")
    groups = {g.payee: g for g in review_groups(world.snapshot().book)}
    # One of two payments has a note, so it speaks for itself only.
    assert groups["KIRAN RAO"].suggestion is None
    kiran = next(g for g in client.get("/api/bank/review").json()["groups"] if g["payee"] == "KIRAN RAO")
    assert [(p["about"]["suggestion"] or {}).get("category") for p in kiran["payments"]] == [None, "education"]
    save(client, rows[8000], "Tuition")
    kiran = next(g for g in client.get("/api/bank/review").json()["groups"] if g["payee"] == "KIRAN RAO")
    assert kiran["suggestion"]["category"] == "education"


def test_a_note_and_whose_loan_it_was_are_one_answer(world: World, client: TestClient) -> None:
    txn_id = ids(world)[90000]
    save(client, txn_id, "Lent for his shop")
    about = shown(client, txn_id)["about"]
    assert (about["asks_friend"], about["friend"]) == (True, None)
    save(client, txn_id, "Lent for his shop", friend="Kiran Rao")
    row = shown(client, txn_id)
    assert (row["category"], row["source"]) == ("lent", "user")
    assert (row["about"]["friend"], row["about"]["friend_said"], row["about"]["note"]) == (
        "Kiran Rao", True, "Lent for his shop",
    )
    assert client.get("/api/bank/overview").json()["friends"] == ["Kiran Rao"]
    # The name taken away: still lent, but nobody knows to whom.
    save(client, txn_id, "Lent for his shop", friend="")
    (unnamed,) = client.get("/api/loans").json()["unnamed"]
    assert (unnamed["txn_id"], unnamed["about"]["note"]) == (txn_id, "Lent for his shop")


def write(world: World, notes: list[dict[str, Any]], *more: str) -> int:
    file = world.cfg.data_dir.parent / "notes.json"
    file.write_text(json.dumps({"notes": notes}))
    try:
        return int(main(["bank-choices", "notes", str(file), *more]) or 0)
    except SystemExit as exc:
        return int(exc.code or 0)


def test_notes_from_a_file(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    notes = [
        {"date": "2025-04-07", "amount": "90000", "note": "Goa trip"},
        {"date": "2025-04-09", "amount": "6,000", "note": "Asked him about it"},
    ]
    assert write(world, notes) == 0
    said = capsys.readouterr().out
    assert "would save 2" in said and "entry 1: it reads as “Travel”" in said and "Goa" not in said
    assert load_notes(world.conn) == {}
    assert write(world, notes, "--apply") == 0
    rows = ids(world)
    assert load_notes(world.conn) == {
        rows[90000]: Note("Goa trip", today_ist()), rows[6000]: Note("Asked him about it", today_ist()),
    }
    capsys.readouterr()
    assert write(world, [*notes, {"date": "2025-04-07", "amount": "90000", "note": "Twice"}], "--apply") == 1
    said = capsys.readouterr().out
    assert "2 already here" in said and "entry 3: entry 1 is about the same payment" in said
    assert write(world, [{**notes[1], "note": ""}], "--apply") == 0
    assert set(load_notes(world.conn)) == {rows[90000]}


@pytest.mark.parametrize(
    "bad",
    [
        {"date": "2025-04-07", "amount": "90000"},
        {"date": "2025-04-07", "amount": "90001", "note": "Not here"},
        {"date": "2025-04-07", "amount": "90000", "direction": "in", "note": "The other way"},
        {"date": "2025-04-07", "amount": "90000", "note": "a" * (MOST_LETTERS + 1)},
    ],
)
def test_a_note_that_fits_nothing_is_said(world: World, bad: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    assert write(world, [bad], "--apply") == 1
    assert "NOT RESTORED: Notes on payments, entry 1" in capsys.readouterr().out
    assert load_notes(world.conn) == {}


def test_a_note_survives_the_same_statement_and_a_rebuild(world: World, tmp_path: Path) -> None:
    txn_id = ids(world)[90000]
    set_note(world.conn, txn_id, checked_note("Goa trip", DAY))
    world.bank(ROWS)
    assert load_notes(world.conn) == {txn_id: Note("Goa trip", DAY)}
    kept = read_choices(json.dumps(export_choices(world.conn)).encode())
    (tmp_path / "again").mkdir()
    again = World(tmp_path / "again")
    again.bank(ROWS)
    assert restore_choices(again.conn, kept, apply=True).saved["notes"] == 1
    assert list(load_notes(again.conn).values()) == [Note("Goa trip", DAY)]
    kept["notes"][0]["written_on"] = "yesterday"
    assert restore_choices(again.conn, kept, apply=True).unmatched[0].why == "the entry is damaged"
    again.conn.close()


def test_amounts_and_balances_never_read_a_note(world: World) -> None:
    before = [(t.amount, t.balance) for t in world.book().txns]
    set_note(world.conn, ids(world)[90000], checked_note("Really 1,00,000", DAY))
    assert [(t.amount, t.balance) for t in world.book().txns] == before
    assert sum((a for a, _ in before), Decimal(0)) == Decimal(111000)
