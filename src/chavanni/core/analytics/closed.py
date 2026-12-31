"""Investments a person no longer has: what went in, what came back, and the profit or loss.

It covers every asset type. What came back is sales, withdrawals, dividends and interest, from the
same cashflows as XIRR, so a matured deposit counts as a sold share does. Something still partly
held isn't closed. The profit is in no net worth: what came back is in the bank, or was put into
something else.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.holdings_split import instrument_group
from chavanni.core.analytics.returns import (
    XirrResult,
    portfolio_cashflows,
    returns_left_out,
    xirr_for_instrument,
)
from chavanni.core.ledger.engine import compute_holdings
from chavanni.core.ledger.models import ZERO, Instrument, Ledger, LedgerEvent, ReplayResult
from chavanni.core.ledger.quality import RETURN_LEFT_OUT_LABELS

MOVED_NOTE = "some of it was moved to another account or fund, not sold"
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
    found = [
        _closed(ledger, replay, owner, instrument_id, events, bucket)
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
) -> ClosedInvestment:
    inst = ledger.instruments[instrument_id]
    codes = returns_left_out(ledger, replay, pan=owner, instrument_id=instrument_id).reasons.get(
        instrument_id, frozenset()
    )
    reasons = sorted(RETURN_LEFT_OUT_LABELS[code] for code in codes)
    if any(ev.event_type in _MOVED_TYPES for ev in events):
        reasons.append(MOVED_NOTE)
    flows = [] if reasons else portfolio_cashflows(ledger, pan=owner, instrument_id=instrument_id)
    return ClosedInvestment(
        instrument=inst,
        owner_pan=owner,
        group=instrument_group(inst, bucket),
        opened_on=min(ev.trade_date for ev in events),
        closed_on=max(ev.trade_date for ev in events),
        put_in=None if reasons else -sum((a for _, a in flows if a < ZERO), ZERO),
        came_back=None if reasons else sum((a for _, a in flows if a > ZERO), ZERO),
        xirr=None if reasons else xirr_for_instrument(ledger, instrument_id, pan=owner),
        reason="; ".join(reasons) or None,
    )
