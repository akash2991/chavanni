"""What the new Summary screen needs beyond `compute_overview`."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

from chavanni.core.ledger.models import HUNDRED, ZERO, HoldingSummary, Ledger, classify_asset_label


def share_pct(part: Decimal | None, whole: Decimal | None) -> Decimal | None:
    """`part` as a percentage of `whole`. None when either isn't known or there is nothing to share."""
    if part is None or whole is None or whole <= ZERO:
        return None
    return part / whole * HUNDRED


def filters_by_asset_type(
    ledger: Ledger, holdings: Iterable[HoldingSummary], filters: Iterable[str]
) -> dict[str, str]:
    """The narrowest of `filters` that shows everything counted under each asset type's label."""
    held: dict[str, set[int]] = {}
    for h in holdings:
        label = classify_asset_label(
            h.kind,
            h.scheme_basis,
            isin=h.isin,
            name=h.name,
            category=h.category,
            sub_category=h.sub_category,
            ticker=h.ticker,
            guessed=h.scheme_basis_source == "guess",
            currency=ledger.instruments[h.instrument_id].currency,
        )
        held.setdefault(label, set()).add(h.instrument_id)
    everything = set().union(*held.values()) if held else set()
    shown = {f: {i for i in everything if ledger.instruments[i].matches_bucket(f)} for f in filters}
    found = {
        label: min((f for f in shown if ids <= shown[f]), key=lambda f: len(shown[f]), default=None)
        for label, ids in held.items()
    }
    return {label: f for label, f in found.items() if f is not None}
