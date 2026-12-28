"""Answers worked out once for a ledger that many requests read.

One page asks for the same holdings, statement checks and replays several times: for its own
figures, for each person's and for the notes. `LedgerCache` marks the ledgers it hands out, which
nobody changes, and `shared()` then keeps such an answer with that ledger. Any other ledger, such as
a copy made for a preview, is worked out afresh each time.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable

from chavanni.core.ledger.models import Ledger, ReplayResult

_MARK = "shared_ledger"


def mark_shared(ledger: Ledger) -> None:
    """Say that `ledger` won't change any more. A copy isn't marked, even one that copies `memo`."""
    ledger.memo[_MARK] = id(ledger)


def is_shared(ledger: Ledger) -> bool:
    return ledger.memo.get(_MARK) == id(ledger)


def shared[T](
    ledger: Ledger, replay: ReplayResult | None, key: Hashable, compute: Callable[[], T]
) -> T:
    """`compute()`, or what it gave before for this ledger, replay and key. Treat it as read-only."""
    if not is_shared(ledger):
        return compute()
    full = ("shared", key, id(replay))
    found = ledger.memo.get(full)
    if found is None:
        # The replay is kept too, so its id can't come to mean another one.
        found = ledger.memo[full] = (replay, compute())
    return found[1]
