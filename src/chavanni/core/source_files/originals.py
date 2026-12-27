"""Read a saved original from `imports/`, proving first that it is the file that was imported."""

from __future__ import annotations

import hashlib
from pathlib import Path

from chavanni.core.config import Config
from chavanni.core.source_files.model import ORIGINAL_CHANGED, ORIGINAL_MISSING, FileCheck


def sha256_of(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def original_state(config: Config, sha: str) -> tuple[bytes | None, str]:
    """The bytes, or None with what is wrong. A symbolic link is never followed."""
    path: Path = config.imports_dir / sha
    if path.is_symlink() or not path.is_file():
        return None, ORIGINAL_MISSING
    try:
        raw = path.read_bytes()
    except OSError:
        return None, ORIGINAL_MISSING
    return (raw, "") if sha256_of(raw) == sha else (None, ORIGINAL_CHANGED)


def take_original(config: Config, sha: str, check: FileCheck) -> bytes | None:
    """As `original_state`, writing the result on the check."""
    raw, wrong = original_state(config, sha)
    check.original_kept = raw is not None
    if wrong:
        check.status = wrong
        check.why = (
            "The saved copy is no longer the file that was imported."
            if wrong == ORIGINAL_CHANGED else "No copy of this file was kept."
        )
    return raw
