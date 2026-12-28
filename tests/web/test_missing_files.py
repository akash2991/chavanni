"""The page with the family's own list of files still to add."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.bank.world import World
from tests.support.app import client_for


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    w = World(tmp_path)
    yield w
    w.conn.close()


def test_the_list_is_shown_as_written_with_pans_masked(world: World) -> None:
    with client_for(world.cfg, world.conn) as client:
        assert client.get("/api/missing-files").json() == {"text": None}
        (world.cfg.data_dir / "MISSING.md").write_text(
            "# To add\n\n- [ ] Form 16 of ABCDE1234F, ₹5,000\n- [x] PAN pqrst6789k\n", encoding="utf-8"
        )
        assert client.get("/api/missing-files").json()["text"] == (
            "# To add\n\n- [ ] Form 16 of ••••••234F, ₹5,000\n- [x] PAN ••••••789K\n"
        )
