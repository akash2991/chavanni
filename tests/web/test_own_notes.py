"""The pages that show the family's own notes from the data folder."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name
from tests.bank.world import World
from tests.support.app import client_for

PLAN = (
    "# Financial planning\nUpdated: 2027-01-01\n\n## Insurance\n### Is the term cover enough?\n"
    "Status: Needs Asha\n**Not yet: ₹50,00,000 for ABCDE1234F.**\n\nNext: ask pqrst6789k\n"
)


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


def test_planning_says_when_there_is_no_file_and_gives_the_day_in_india(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Half past midnight in India is still the day before in UTC.
    monkeypatch.setattr("chavanni.core.clock.now_utc", lambda: datetime(2027, 1, 14, 19, 0, tzinfo=UTC))
    (world.cfg.data_dir / "MISSING.md").write_text("# Another file\n", encoding="utf-8")
    with client_for(world.cfg, world.conn) as client:
        assert client.get("/api/planning").json() == {"text": None, "today": "2027-01-15"}


def test_planning_is_shown_as_written_with_pans_masked(world: World) -> None:
    (world.cfg.data_dir / "PLANNING.md").write_text(PLAN, encoding="utf-8")
    with client_for(world.cfg, world.conn) as client:
        text = client.get("/api/planning").json()["text"]
    assert text == PLAN.replace("ABCDE1234F", "••••••234F").replace("pqrst6789k", "••••••789K")
    assert (world.cfg.data_dir / "PLANNING.md").read_text(encoding="utf-8") == PLAN


@pytest.mark.parametrize("path", ["/api/planning", "/api/missing-files"])
def test_the_notes_need_a_full_session(world: World, path: str) -> None:
    (world.cfg.data_dir / "PLANNING.md").write_text(PLAN, encoding="utf-8")
    (world.cfg.data_dir / "MISSING.md").write_text(PLAN, encoding="utf-8")
    app = create_app(world.cfg)
    signed_out = TestClient(app, base_url="https://localhost").get(path)
    assert signed_out.status_code == 401
    assert "term cover" not in signed_out.text
    limited = TestClient(app, base_url="https://localhost")
    limited.cookies.set(
        session_cookie_name(world.cfg), create_session(world.conn, scope="passkey_recovery_only").session_id
    )
    answer = limited.get(path)
    assert answer.status_code == 403
    assert "term cover" not in answer.text
