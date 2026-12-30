"""Works out Summary's figures before anyone asks.

The first look after a start or a change to the data takes seconds of calculation: every event is
replayed and every bank payment is matched. This thread does it as soon as the data has changed, so
a page finds the answers ready. It only fills `LedgerCache`, through the same functions and keys as
the pages, so it can't show anything a page wouldn't have worked out itself.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable

from chavanni.core.clock import today_ist
from chavanni.core.confidence.report import day_totals
from chavanni.core.confidence.store import save_day
from chavanni.core.config import Config
from chavanni.core.data_mode import DataModeController
from chavanni.core.db.connect import connect_rw
from chavanni.core.ledger.cache import LedgerCache
from chavanni.web.restore_coordinator import RestoreCoordinator
from chavanni.web.routes.bank import bank_snapshot
from chavanni.web.routes.confidence import rated
from chavanni.web.routes.portfolio import build_overview, data_health

log = logging.getLogger(__name__)

# The period Summary opens with, and the one its table of people always uses.
_PERIOD = "1Y"
_MAX_WAIT_SECONDS = 5.0
# The filters the page asks for by itself, right after Summary (`PREFETCH_BUCKETS`).
_FILTERS = ("mutual_funds", "india_stocks", "us_stocks")

Step = Callable[[LedgerCache, sqlite3.Connection, Config], object]


def _steps(cache: LedgerCache) -> list[Step]:
    """In the order Summary needs them."""
    people = list(cache.get().pans)
    return [
        lambda c, conn, cfg: build_overview(c, conn, cfg, None, "all", _PERIOD),
        lambda c, conn, cfg: data_health(c, conn, cfg, None, "all"),
        lambda c, conn, _cfg: bank_snapshot(c, conn),
        *(
            lambda c, conn, cfg, pan=pan: build_overview(c, conn, cfg, pan, "all", _PERIOD)
            for pan in people
        ),
        *(
            lambda c, conn, cfg, bucket=bucket: build_overview(c, conn, cfg, None, bucket, _PERIOD)
            for bucket in _FILTERS
        ),
        # Last, as it is only for the Quality page. Also what keeps the levels of each day.
        lambda c, conn, cfg: save_day(conn, today_ist(), day_totals(rated(c, conn, cfg))),
    ]


class WarmUp:
    def __init__(
        self,
        data_mode: DataModeController,
        coordinator: RestoreCoordinator,
        *,
        poll_seconds: float = 1.0,
    ) -> None:
        self._data_mode = data_mode
        self._coordinator = coordinator
        self._poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="warm-up", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=10)

    def _run(self) -> None:
        done: object = None
        before: object = None
        while not self._stop.is_set():
            try:
                now = self._as_a_request(lambda cache, _cfg: (id(cache), today_ist(), cache.commits()))
                # An import or a price sync commits many times: wait until it has been quiet.
                if now is not None and now != done and (done is None or now == before):
                    done = now
                    self._fill()
                before = now
            except Exception as exc:  # the pages work the same figures out themselves
                log.warning("Could not prepare the figures: %s", type(exc).__name__)
            self._stop.wait(self._poll_seconds)

    def _fill(self) -> None:
        for step in self._as_a_request(lambda cache, _cfg: _steps(cache)) or []:
            # A page being opened goes first: everything here shares one processor with it. Not for
            # long, as a connected app can keep a request open all day.
            give_up = time.monotonic() + _MAX_WAIT_SECONDS
            while (
                self._coordinator.requests_in_flight
                and time.monotonic() < give_up
                and not self._stop.wait(0.05)
            ):
                pass
            if self._stop.is_set():
                return
            self._as_a_request(lambda cache, cfg, step=step: self._with_connection(step, cache, cfg))

    @staticmethod
    def _with_connection(step: Step, cache: LedgerCache, cfg: Config) -> None:
        conn = connect_rw(cfg.db_path)
        try:
            step(cache, conn, cfg)
        finally:
            conn.close()

    def _as_a_request[T](self, work: Callable[[LedgerCache, Config], T]) -> T | None:
        """Do `work` as a page's request would, so a restore or a switch to sample data waits for
        it. None while a restore runs."""
        if not self._coordinator.enter_request():
            return None
        try:
            ctx = self._data_mode.pin()
            try:
                return work(ctx.ledger_cache, ctx.config)
            finally:
                self._data_mode.unpin(ctx)
        finally:
            self._coordinator.exit_request()
