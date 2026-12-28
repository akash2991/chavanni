"""Tests for cross-platform file locking and Windows-standard default paths."""

from __future__ import annotations

from pathlib import Path

import pytest

from chavanni.core.config import Config, _default_config_dir, _default_data_dir
from chavanni.core.file_lock import lock_file, unlock_file
from chavanni.core.jobs import JobAlreadyRunning, _execute_locked_job
from chavanni.core.permissions import open_private_lock_file


def test_exclusive_lock_blocks_second_handle(tmp_path: Path) -> None:
    lock_path = tmp_path / "test.lock"
    with lock_path.open("a+b") as fh1, lock_path.open("a+b") as fh2:
        lock_file(fh1.fileno(), exclusive=True, blocking=False)
        with pytest.raises(BlockingIOError):
            lock_file(fh2.fileno(), exclusive=True, blocking=False)
        unlock_file(fh1.fileno())
        lock_file(fh2.fileno(), exclusive=True, blocking=False)
        unlock_file(fh2.fileno())


def test_shared_locks_allow_multiple_readers(tmp_path: Path) -> None:
    lock_path = tmp_path / "shared.lock"
    with lock_path.open("a+b") as fh1, lock_path.open("a+b") as fh2:
        lock_file(fh1.fileno(), exclusive=False, blocking=False)
        lock_file(fh2.fileno(), exclusive=False, blocking=False)
        unlock_file(fh1.fileno())
        unlock_file(fh2.fileno())


def test_windows_default_dirs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    local = tmp_path / "Local"
    roaming = tmp_path / "Roaming"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))

    assert _default_data_dir(windows=True) == local / "Chavanni"
    assert _default_config_dir(windows=True) == roaming / "Chavanni"


def test_unlock_on_unlocked_file_is_noop(tmp_path: Path) -> None:
    lock_path = tmp_path / "not-locked.lock"
    with lock_path.open("a+b") as fh:
        unlock_file(fh.fileno())


def test_execute_locked_job_raises_when_already_locked(tmp_path: Path) -> None:
    cfg = Config.load_paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    cfg.ensure_dirs()
    lock_fh = open_private_lock_file(cfg.locks_dir / "test-busy.lock", "w")
    try:
        lock_file(lock_fh.fileno(), exclusive=True, blocking=False)
        with pytest.raises(JobAlreadyRunning):
            _execute_locked_job(cfg, "test-busy", lambda _conn: {"ok": True})
    finally:
        try:
            unlock_file(lock_fh.fileno())
        finally:
            lock_fh.close()
