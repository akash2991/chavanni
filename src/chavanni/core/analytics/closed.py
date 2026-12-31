"""Investments a person no longer has: what went in, what came back, and the profit or loss.

It covers every asset type. What went in and came back is `realized.py`'s, so the profit here and in
Realized profit and loss can't differ. Something still partly
held isn't closed. The profit is in no net worth: what came back is in the bank, or was put into
something else.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.holdings_split import instrument_group
from chavanni.core.analytics.realized import Made, made_by_investment
from chavanni.core.analytics.returns import (
    XirrResult,
    returns_left_out,
    xirr_for_instrument,
)
from chavanni.core.ledger.engine import compute_holdings
from chavanni.core.ledger.models import ZERO, Instrument, Ledger, LedgerEvent, ReplayResult

MOVED_NOTE = "some of it was moved to another account or fund, not sold"
NOTHING_BACK_NOTE = "no record says what came back"
_MOVED_TYPES = frozenset({"TRANSFER_OUT", "SWITCH_OUT_MERGER"})


@dataclass(frozen=True, slots=True)
class ClosedInvestment:
    instrument: Instrument
    owner_pan: str
    # As in Holdings: `GROUP_LABELS` has its name.
    group: str
    opened_on: date
    closed_on: date
    # None, with the reason, when a part of it isn't known.
    put_in: Decimal | None
    came_back: Decimal | None
    xirr: XirrResult | None
    reason: str | None
    # A trade of it has no charges on record, so the profit is before them.
    before_charges: bool = False

    @property
    def profit(self) -> Decimal | None:
        if self.put_in is None or self.came_back is None:
            return None
        return self.came_back - self.put_in


def closed_investments(
    ledger: Ledger, replay: ReplayResult, *, pan: str | None = None, bucket: str | None = None
) -> list[ClosedInvestment]:
    """One for each person and investment. The last closed first."""
    records: dict[tuple[str, int], list[LedgerEvent]] = defaultdict(list)
    for ev in ledger.events:
        account = ledger.accounts.get(ev.account_id)
        if account is None or account.status == "superseded" or not account.owner_pan:
            continue
        inst = ledger.instruments[ev.instrument_id]
        if inst.kind == "benchmark" or inst.matches_bucket("cash") or not inst.matches_bucket(bucket):
            continue
        if ev.trade_date <= ledger.as_of and (not pan or account.owner_pan == pan):
            records[account.owner_pan, ev.instrument_id].append(ev)
    held = {
        (owner, h.instrument_id)
        for owner in {owner for owner, _ in records}
        for h in compute_holdings(ledger, replay, pan=owner, bucket=bucket)
        if h.units > ZERO
    }
    made = made_by_investment(ledger, replay, pan=pan, bucket=bucket)
    found = [
        _closed(ledger, replay, owner, instrument_id, events, bucket, made.get((owner, instrument_id)))
        for (owner, instrument_id), events in records.items()
        if (owner, instrument_id) not in held
    ]
    return sorted(found, key=lambda c: (c.closed_on, c.instrument.name), reverse=True)


def _closed(
    ledger: Ledger,
    replay: ReplayResult,
    owner: str,
    instrument_id: int,
    events: list[LedgerEvent],
    bucket: str | None,
    made: Made | None,
) -> ClosedInvestment:
    inst = ledger.instruments[instrument_id]
    totals, reason = None, NOTHING_BACK_NOTE
    if any(ev.event_type in _MOVED_TYPES for ev in events):
        reason = MOVED_NOTE
    elif made is not None:
        reason = " ".join(made.reasons).rstrip(".") or None
        totals = made.totals if reason is None else None
    dated = not returns_left_out(ledger, replay, pan=owner, instrument_id=instrument_id).reasons
    return ClosedInvestment(
        instrument=inst,
        owner_pan=owner,
        group=instrument_group(inst, bucket),
        opened_on=min(ev.trade_date for ev in events),
        closed_on=max(ev.trade_date for ev in events),
        put_in=totals.cost if totals else None,
        came_back=totals.came_back if totals else None,
        xirr=xirr_for_instrument(ledger, instrument_id, pan=owner) if totals and dated else None,
        reason=reason,
        before_charges=totals is not None and totals.before_charges_count > 0,
    )
