"""The value, cost and gain of several holdings together, by one rule for every screen.

Invested and gain cover just the holdings with both a known cost and a value: the cost of one without
a price is left out too, never taken off the gain as a made-up loss.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from chavanni.core.ledger.models import (
    ZERO,
    ForeignHoldingBreakdown,
    HoldingSummary,
)


@dataclass(frozen=True, slots=True)
class Amounts:
    """One holding, in one currency. None is not known."""

    value: Decimal | None
    cost: Decimal | None
    # What the gain is on; it has a bonus-stripping adjustment that `cost` doesn't. `cost` when None.
    tax_cost: Decimal | None
    # None also where value less cost isn't one, as for a property still at the price paid.
    gain: Decimal | None


@dataclass(frozen=True, slots=True)
class HoldingsSum:
    value: Decimal | None
    invested: Decimal | None
    gain: Decimal | None
    gain_pct: Decimal | None
    # The part of `invested` that `gain` is on.
    gain_cost: Decimal | None
    # With a value, but no known cost.
    without_cost_count: int
    unpriced_count: int


def add_up(rows: Sequence[Amounts]) -> HoldingsSum:
    valued = [r.value for r in rows if r.value is not None]
    costed = [r.cost for r in rows if r.value is not None and r.cost is not None]
    on_gain = [
        (r.gain, r.cost, r.cost if r.tax_cost is None else r.tax_cost)
        for r in rows
        if r.value is not None and r.cost is not None and r.gain is not None
    ]
    gain = sum((g for g, _cost, _tax in on_gain), ZERO) if on_gain else None
    tax_cost = sum((tax for _g, _cost, tax in on_gain), ZERO)
    return HoldingsSum(
        value=sum(valued, ZERO) if valued or not rows else None,
        invested=sum(costed, ZERO) if costed or not rows else None,
        gain=gain,
        gain_pct=gain / tax_cost * 100 if gain is not None and tax_cost > ZERO else None,
        gain_cost=sum((cost for _g, cost, _tax in on_gain), ZERO) if on_gain else None,
        without_cost_count=len(valued) - len(costed),
        unpriced_count=len(rows) - len(valued),
    )


def rupee_sum(holdings: Sequence[HoldingSummary]) -> HoldingsSum:
    return add_up(
        [Amounts(h.market_value, h.cost_basis, h.tax_cost_basis, h.unrealized_gain) for h in holdings]
    )


def native_sum(
    holdings: Sequence[HoldingSummary], native: dict[int, ForeignHoldingBreakdown]
) -> tuple[str, HoldingsSum] | None:
    """In the one foreign currency that all of them are in, or None.

    A holding's own `currency` is rupees once it is converted, so only its breakdown says which it is in.
    """
    own = [native[h.instrument_id] for h in holdings if h.instrument_id in native]
    currencies = {n.native_currency for n in own}
    if len(own) != len(holdings) or len(currencies) != 1:
        return None
    return currencies.pop(), add_up(
        [Amounts(n.native_market_value, n.native_cost_basis, None, n.native_unrealized_gain) for n in own]
    )
