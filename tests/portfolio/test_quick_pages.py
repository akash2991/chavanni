"""How much work a page costs: one ledger load and one replay however many requests and people it
has, nothing at all for a visit that changes nothing, and fresh figures after every change."""

from __future__ import annotations

import dataclasses
import threading
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx
from chavanni.core.ledger import cache as cache_module
from chavanni.core.ledger import engine
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import compute_holdings, compute_reconcile
from chavanni.core.ledger.shared import is_shared
from chavanni.web.app import create_app
from chavanni.web.auth import session_cookie_name
from tests.portfolio.test_report_cache import _setup

SUMMARY = (
    "/api/overview?period=1Y",
    "/api/data-health",
    "/api/overview?period=1Y&bucket=india_stocks",
    "/api/holdings",
    "/api/contributions?bucket=all",
    "/api/realized-profit?bucket=all",
    "/api/summary-v2?bucket=all&filters=all,mutual_funds,india_stocks",
    "/api/reconcile",
)


def _counted(monkeypatch: pytest.MonkeyPatch, *targets: tuple[Any, str]) -> Counter[str]:
    calls: Counter[str] = Counter()
    for module, name in targets:
        real = getattr(module, name)

        def count(*args: Any, _real: Callable[..., Any] = real, _name: str = name, **kwargs: Any) -> Any:
            calls[_name] += 1
            return _real(*args, **kwargs)

        monkeypatch.setattr(module, name, count)
    return calls


def _open(client: TestClient) -> dict[str, Any]:
    answers = {}
    for url in SUMMARY:
        response = client.get(url)
        assert response.status_code == 200, (url, response.text)
        answers[url] = response.json()
    return answers


def _set_price(cfg: Config, price: str) -> None:
    conn = connect_rw(cfg.db_path)
    with write_tx(conn):
        conn.execute("UPDATE prices SET price = ?", (price,))
    conn.close()


def test_a_page_loads_the_ledger_once_until_something_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, client = _setup(tmp_path)
    calls = _counted(
        monkeypatch,
        (cache_module, "load_ledger"),
        (engine, "load_ledger"),
        (cache_module, "_fingerprint_and_foreign"),
    )
    first = _open(client)
    assert calls["load_ledger"] == 1

    calls.clear()
    assert _open(client) == first
    assert not calls

    _set_price(cfg, "240")
    changed = _open(client)
    assert calls["load_ledger"] == 1
    url = "/api/holdings"
    assert first[url][0]["market_value"] == "1200.00"
    assert changed[url][0]["market_value"] == "2400.00"


def test_noting_that_a_browser_was_seen_does_not_check_the_ledger_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, client = _setup(tmp_path)
    first = _open(client)
    calls = _counted(monkeypatch, (cache_module, "_fingerprint_and_foreign"))
    conn = connect_rw(cfg.db_path)
    old = "2020-01-01T00:00:00+00:00"
    with client.app.state.ledger_cache.harmless_write(conn):
        conn.execute("UPDATE sessions SET last_seen_at = ?", (old,))
    assert _open(client) == first
    assert conn.execute("SELECT last_seen_at FROM sessions").fetchone()[0] > old
    assert not calls
    conn.close()


def test_a_change_saved_around_a_harmless_write_is_still_noticed(tmp_path: Path) -> None:
    cfg, client = _setup(tmp_path)
    cache: LedgerCache = client.app.state.ledger_cache
    conn = connect_rw(cfg.db_path)
    before = cache.version()
    _set_price(cfg, "130")
    with cache.harmless_write(conn):
        conn.execute("UPDATE sessions SET last_seen_at = '2020-01-01T00:00:00+00:00'")
    after_earlier_change = cache.version()
    assert after_earlier_change != before

    with cache.harmless_write(conn):
        conn.execute("UPDATE sessions SET last_seen_at = '2020-01-02T00:00:00+00:00'")
    _set_price(cfg, "140")
    assert cache.version() != after_earlier_change
    conn.close()


def test_answers_are_shared_only_for_the_cached_ledger(tmp_path: Path) -> None:
    cfg, _client = _setup(tmp_path)
    cache = LedgerCache(cfg.db_path)
    try:
        ledger = cache.get()
        replay = cache.replay(ledger)
        assert compute_holdings(ledger, replay=replay)[0].market_value == 1200
        assert is_shared(ledger)

        # A preview changes a copy, whose figures must be its own.
        copy = dataclasses.replace(ledger, events=[], memo=dict(ledger.memo))
        assert not is_shared(copy)
        assert compute_holdings(copy) == []
        assert compute_reconcile(copy) == []
        assert compute_holdings(ledger, replay=replay)[0].market_value == 1200
    finally:
        cache.close()


def _wait_until(ready: Callable[[], bool]) -> None:
    end = time.monotonic() + 20
    while not ready():
        assert time.monotonic() < end, "the figures were never prepared"
        time.sleep(0.02)


def test_the_figures_are_ready_before_the_first_page_and_after_a_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from chavanni.web import warm_up

    cfg, signed_in = _setup(tmp_path)
    fills: list[int] = []
    real_fill = warm_up.WarmUp._fill

    def fill(self: warm_up.WarmUp) -> None:
        real_fill(self)
        fills.append(1)

    monkeypatch.setattr(warm_up.WarmUp, "_fill", fill)
    calls = _counted(monkeypatch, (cache_module, "load_ledger"))
    cookie = session_cookie_name(cfg)
    app = create_app(cfg, warm_up=True)
    with TestClient(app, base_url="https://localhost") as client:
        client.cookies.set(cookie, signed_in.cookies[cookie])
        _wait_until(lambda: len(fills) == 1)
        calls.clear()
        assert client.get("/api/holdings").json()[0]["market_value"] == "1200.00"
        assert client.get("/api/overview?period=1Y").status_code == 200
        assert not calls

        _set_price(cfg, "240")
        # Never the old figures, even before they have been prepared again.
        assert client.get("/api/holdings").json()[0]["market_value"] == "2400.00"
        _wait_until(lambda: len(fills) == 2)
        assert calls["load_ledger"] == 1
    assert "warm-up" not in {t.name for t in threading.enumerate()}


def test_figures_are_not_prepared_unless_asked(tmp_path: Path) -> None:
    cfg, _client = _setup(tmp_path)
    with TestClient(create_app(cfg), base_url="https://localhost"):
        assert "warm-up" not in {t.name for t in threading.enumerate()}
