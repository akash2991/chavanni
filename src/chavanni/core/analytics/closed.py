"""Investments a person no longer has: what went in, what came back, and the profit or loss.

It covers every asset type. What went in and came back is `realized.py`'s, so the profit here and in
Realized profit and loss can't differ. Something still partly
held isn't closed. The profit is in no net worth: what came back is in the bank, or was put into
something else.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.holdings_split import instrument_group
from chavanni.core.analytics.realized import Made, made_by_investment
from chavanni.core.analytics.returns import (
    XirrResult,
    portfolio_cashflows,
    returns_left_out,
    xirr,
)
from chavanni.core.ledger.engine import compute_holdings
from chavanni.core.ledger.models import ZERO, Instrument, Ledger, LedgerEvent, ReplayResult
from chavanni.core.ledger.quality import left_out_labels

MOVED_NOTE = "some of it was moved to another account or fund, not sold"
NOTHING_BACK_NOTE = "no record says what came back"
_MOVED_TYPES = frozenset({"TRANSFER_OUT", "SWITCH_OUT_MERGER"})


type Span = tuple[date, date]

# Something held this long at less than this rate a year has mostly cost its time.
_A_YEAR_DAYS = 365
_NO_GROWTH_PCT = Decimal(1)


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
    reason: str | None
    # The days it was held, and each payment in and out. None, with the reason, when a date or
    # value they need isn't known.
    spans: tuple[Span, ...] | None
    flows: tuple[tuple[date, Decimal], ...] | None
    undated_reason: str | None
    # A trade of it has no charges on record, so the profit is before them.
    before_charges: bool = False

    @property
    def profit(self) -> Decimal | None:
        if self.put_in is None or self.came_back is None:
            return None
        return self.came_back - self.put_in


@dataclass(frozen=True, slots=True)
class ClosedTotal:
    """Closed investments taken together, or just one of them.

    The amounts are of those whose profit is known. The time and the rate need every one of them.
    """

    count: int
    unknown_count: int
    before_charges_count: int
    put_in: Decimal
    came_back: Decimal
    # Without a rate, and so without a time: what isn't known, or has no payment dates.
    undated: tuple[ClosedInvestment, ...]
    # The days on which any of it was held: a time between two of them, with nothing held, isn't in it.
    held_days: int | None
    # Of every payment in and out together, not an average of their rates.
    xirr: XirrResult | None

    @property
    def profit(self) -> Decimal:
        return self.came_back - self.put_in

    @property
    def no_growth(self) -> bool:
        """Held for a year or more and made next to nothing, or lost."""
        if self.held_days is None or self.held_days < _A_YEAR_DAYS:
            return False
        if self.xirr is None or self.xirr.rate_pct is None:
            return self.profit <= ZERO
        return self.xirr.annualised and self.xirr.rate_pct < _NO_GROWTH_PCT


def closed_total(closed: Sequence[ClosedInvestment]) -> ClosedTotal:
    known = [c for c in closed if c.profit is not None]
    undated = tuple(c for c in closed if c.spans is None or c.flows is None)
    return ClosedTotal(
        count=len(closed),
        unknown_count=len(closed) - len(known),
        before_charges_count=sum(1 for c in known if c.before_charges),
        put_in=sum((c.put_in or ZERO for c in known), ZERO),
        came_back=sum((c.came_back or ZERO for c in known), ZERO),
        undated=undated,
        held_days=None if undated else _days_in(span for c in closed for span in c.spans or ()),
        xirr=None if undated else xirr([flow for c in closed for flow in c.flows or ()]),
    )


def _days_in(spans: Iterable[Span]) -> int:
    """The days in any of them, each once."""
    days, until = 0, date.min
    for start, end in sorted(spans):
        if end > until:
            days += (end - max(start, until)).days
            until = end
    return days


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
    account_ids = {ev.account_id for ev in events}
    opened_on, closed_on = min(ev.trade_date for ev in events), max(ev.trade_date for ev in events)
    totals, reason = None, NOTHING_BACK_NOTE
    if any(ev.event_type in _MOVED_TYPES for ev in events):
        reason = MOVED_NOTE
    elif made is not None:
        reason = " ".join(made.reasons).rstrip(".") or None
        totals = made.totals if reason is None else None
    left_out = returns_left_out(ledger, replay, pan=owner, instrument_id=instrument_id).reasons
    undated_reason = reason or left_out_labels(left_out.get(instrument_id, ()))
    spans, flows = None, None
    if undated_reason is None:
        flows = tuple(portfolio_cashflows(ledger, pan=owner, instrument_id=instrument_id))
        # Shares that came by gift or merger keep an older purchase date. A deposit has no lots.
        spans = tuple({
            (max(m.acq_date, opened_on), m.sell_date)
            for m in replay.closed_matches
            if m.instrument_id == instrument_id and m.account_id in account_ids
        } | {
            (m.trade_date, m.trade_date)
            for m in replay.speculative_matches
            if m.instrument_id == instrument_id and m.account_id in account_ids
        }) or ((opened_on, closed_on),)
    return ClosedInvestment(
        instrument=inst,
        owner_pan=owner,
        group=instrument_group(inst, bucket),
        opened_on=opened_on,
        closed_on=closed_on,
        put_in=totals.cost if totals else None,
        came_back=totals.came_back if totals else None,
        reason=reason,
        spans=spans,
        flows=flows,
        undated_reason=undated_reason,
        before_charges=totals is not None and totals.before_charges_count > 0,
    )
