"""What the new Summary screen needs beyond `compute_overview`."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal

from chavanni.core.ledger.models import HUNDRED, ZERO, HoldingSummary, Ledger, classify_asset_label

LIQUID_FUNDS_LABEL = "Liquid & Money Market MFs"
DEBT_FUNDS_LABEL = "Debt MFs"
# A metal fund is also under Mutual funds or ETFs, which can happen to be narrower.
_METAL_FILTERS = {"Gold": "gold", "Silver": "silver", "Gold & silver mixed": "metals"}


def share_pct(part: Decimal | None, whole: Decimal | None) -> Decimal | None:
    """`part` as a percentage of `whole`. None when either isn't known or there is nothing to share."""
    if part is None or whole is None or whole <= ZERO:
        return None
    return part / whole * HUNDRED


def thinned[T](points: Sequence[T], most: int = 60) -> list[T]:
    """At most `most` of `points`, evenly spread, always with the first and the last."""
    if len(points) <= most:
        return list(points)
    last = len(points) - 1
    return [points[i * last // (most - 1)] for i in range(most)]


def asset_label(ledger: Ledger, h: HoldingSummary) -> str:
    """The asset type a holding counts under in the allocation."""
    inst = ledger.instruments[h.instrument_id]
    return classify_asset_label(
        h.kind,
        h.scheme_basis,
        isin=h.isin,
        name=h.name,
        sub_category=h.sub_category,
        guessed=h.scheme_basis_source == "guess",
        currency=inst.currency,
        metal=inst.metal,
        asset_type=inst.asset_type,
    )


def filters_by_label(
    ledger: Ledger,
    holdings: Iterable[HoldingSummary],
    filters: Iterable[str],
    label_of: Callable[[int], str],
) -> dict[str, str]:
    """The narrowest of `filters` that shows everything `label_of` puts under each label.

    A metal opens its own filter whenever that one is offered.
    """
    held: dict[str, set[int]] = {}
    for h in holdings:
        held.setdefault(label_of(h.instrument_id), set()).add(h.instrument_id)
    everything = set().union(*held.values()) if held else set()
    shown = {f: {i for i in everything if ledger.instruments[i].matches_bucket(f)} for f in filters}
    found = {
        label: min((f for f in shown if ids <= shown[f]), key=lambda f: len(shown[f]), default=None)
        for label, ids in held.items()
    }
    found |= {m: f for m, f in _METAL_FILTERS.items() if m in found and f in shown}
    return {label: f for label, f in found.items() if f is not None}
