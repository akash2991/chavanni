from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.bank.world import World


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    """Asha and Ravi, with bank statements and investments to compare with."""
    w = World(tmp_path)
    yield w
    w.conn.close()
