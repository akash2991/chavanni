"""What was said about the rows of the To do page, and how a rebuild gets it back."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from chavanni.core.bank.choices_file import TODO, export_choices, read_choices, restore_choices
from chavanni.core.bank.todo import TodoError, TodoState, checked_state, load_todo, set_todo
from tests.bank.world import World

TODAY = date(2027, 1, 15)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    w = World(tmp_path)
    yield w
    w.conn.close()


def test_nothing_is_saved_before_the_tables_are_there(world: World) -> None:
    assert load_todo(world.conn) == {}


def test_a_row_put_off_is_open_again_from_its_day() -> None:
    later = TodoState("later", date(2027, 1, 22), pinned=True)
    assert later.on(date(2027, 1, 21)) == later
    assert later.on(date(2027, 1, 22)) == TodoState(pinned=True)
    assert TodoState("done").on(date(2030, 1, 1)) == TodoState("done")


def test_the_last_thing_said_counts_and_open_forgets_the_row(world: World) -> None:
    set_todo(world.conn, "step:gst", checked_state("step:gst", "later", date(2027, 2, 1), False, TODAY))
    set_todo(world.conn, "step:gst", checked_state("step:gst", "done", None, True, TODAY))
    assert load_todo(world.conn) == {"step:gst": TodoState("done", None, True)}
    set_todo(world.conn, "step:gst", checked_state("step:gst", "open", None, False, TODAY))
    assert load_todo(world.conn) == {}


@pytest.mark.parametrize(
    ("key", "state", "until"),
    [
        ("", "done", None),
        ("Step", "done", None),
        ("step:for-fghij5678k-huf", "done", None),
        ("step:gst", "gone", None),
        ("step:gst", "later", None),
        ("step:gst", "later", TODAY),
        ("step:gst", "open", date(2027, 2, 1)),
    ],
)
def test_what_cannot_be_meant_is_refused(key: str, state: str, until: date | None) -> None:
    with pytest.raises(TodoError):
        checked_state(key, state, until, False, TODAY)


def test_a_rebuild_gets_the_list_back(world: World, tmp_path: Path) -> None:
    set_todo(world.conn, "step:will", TodoState("done"))
    set_todo(world.conn, "step:gst", TodoState("later", date(2027, 2, 1), True))
    set_todo(world.conn, "q:old-or-new-regime", TodoState("not_needed"))
    data = read_choices(json.dumps(export_choices(world.conn)).encode())
    assert data[TODO][0] == {"key": "q:old-or-new-regime", "state": "not_needed", "until": None, "pinned": False}
    (tmp_path / "again").mkdir()
    again = World(tmp_path / "again")
    set_todo(again.conn, "step:will", TodoState(pinned=True))
    data[TODO] += [{"key": "step:ABCDE1234F", "state": "done"}, {"key": "step:x", "state": "later", "until": "soon"}]
    trial = restore_choices(again.conn, data, apply=False)
    assert load_todo(again.conn) == {"step:will": TodoState(pinned=True)}
    done = restore_choices(again.conn, data, apply=True)
    assert load_todo(again.conn) == load_todo(world.conn)
    assert (trial.saved[TODO], done.saved[TODO], done.replaced[TODO]) == (3, 3, 1)
    assert [(u.kind, u.number) for u in done.unmatched] == [(TODO, 4), (TODO, 5)]
    assert restore_choices(again.conn, data, apply=True).already[TODO] == 3
    again.conn.close()


def test_a_file_from_before_the_list_still_loads(world: World) -> None:
    data = export_choices(world.conn)
    del data[TODO]
    assert read_choices(json.dumps(data).encode())[TODO] == []
