"""No test can reach the person's own ledger."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from chavanni.core.config import Config, _default_config_dir, _default_data_dir


def test_a_command_without_a_folder_gets_an_empty_one() -> None:
    cfg = Config.load()
    assert cfg.data_dir != _default_data_dir()
    assert cfg.config_dir != _default_config_dir()
    assert not cfg.db_path.exists()


# None of these names exists, so nothing real is touched even if the guard is broken.
def test_opening_the_default_folder_fails() -> None:
    missing = _default_data_dir() / "no-such-folder" / "guard-check.db"
    for attempt in (
        lambda: sqlite3.connect(str(missing)),
        lambda: sqlite3.connect(f"file:{missing}?mode=ro", uri=True),
        lambda: missing.open("rb"),
        lambda: (_default_config_dir() / "no-such-folder" / "guard-check").read_text(),
        lambda: missing.parent.joinpath("a").mkdir(),
    ):
        with pytest.raises(RuntimeError, match="real data"):
            attempt()


def test_other_folders_still_open(tmp_path: Path) -> None:
    sqlite3.connect(str(tmp_path / "a.db")).close()
