"""Cross-platform backup, restore, and DatabaseAccessLock tests (including Windows)."""

from __future__ import annotations

from pathlib import Path

import pytest

from chavanni.core.backup_folders import (
    ensure_second_folder_ready,
    ensure_second_subdir,
    write_marker,
)
from chavanni.core.config import Config
from chavanni.core.db.backup import write_checked_backup
from chavanni.core.db.connect import connect_rw, write_tx
from chavanni.core.db.migrate import migrate
from chavanni.core.db.restore import (
    DatabaseInUseError,
    database_access_lock,
    restore_database,
)
from chavanni.core.installation import installation_id


def _make_config(tmp_path: Path) -> Config:
    cfg = Config.load_paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    cfg.ensure_dirs()
    return cfg


def test_database_access_lock_shared_and_exclusive_contention(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    with database_access_lock(cfg, exclusive=False) as shared1:
        # Second shared reader is allowed.
        with database_access_lock(cfg, exclusive=False):
            # Upgrade must fail while another shared reader holds the lock.
            with pytest.raises(DatabaseInUseError):
                with shared1.exclusive():
                    pass

        # Once the other reader exits, upgrade to exclusive succeeds and downgrades cleanly.
        with shared1.exclusive():
            with pytest.raises(DatabaseInUseError):
                with database_access_lock(cfg, exclusive=False):
                    pass

        # After downgrade, another shared reader can enter again.
        with database_access_lock(cfg, exclusive=False):
            pass


def test_backup_and_restore_round_trip(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    migrate(cfg.db_path)

    conn = connect_rw(cfg.db_path)
    try:
        with write_tx(conn):
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
                ("_win_test_marker", "before", "2026-01-01T00:00:00+00:00"),
            )
        backup_file = cfg.backups_dir / "snapshot.db"
        write_checked_backup(conn, backup_file)

        with write_tx(conn):
            conn.execute(
                "UPDATE app_settings SET value = ? WHERE key = ?",
                ("after", "_win_test_marker"),
            )
    finally:
        conn.close()

    restore_database(cfg, backup_file)

    restored = connect_rw(cfg.db_path)
    try:
        row = restored.execute(
            "SELECT value FROM app_settings WHERE key = ?",
            ("_win_test_marker",),
        ).fetchone()
        assert row is not None
        assert row["value"] == "before"
    finally:
        restored.close()


def test_second_backup_folder_ready(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    second = tmp_path / "second-backup"
    second.mkdir()
    write_marker(second, installation_id(cfg))
    ensure_second_folder_ready(second, cfg)
    daily = ensure_second_subdir(second, "daily", cfg)
    assert daily.is_dir()
