"""Part of a bond's principal repaid by cutting its face value (docs/architecture.md)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal, InvalidOperation

from chavanni.core.ledger.models import ZERO, FaceValueCut, LedgerEvent
from chavanni.core.tax.fund_class import is_indian_bond_isin

PRINCIPAL_REPAYMENT = "PRINCIPAL_REPAYMENT"
FACE_VALUE_BEFORE_KEY = "face_value_before"
FACE_VALUE_AFTER_KEY = "face_value_after"


def can_repay_principal(kind: str | None, isin: str | None) -> bool:
    """Whether the holding is a bond that pays back part of its face value.

    Its ISIN is needed: holdings without one are told apart only by name, and a cut applies to
    everyone's units of the bond.
    """
    return str(kind or "").strip().lower() in ("equity", "custom") and is_indian_bond_isin(isin)


def face_value_cut(on: date, detail: Mapping[str, object]) -> FaceValueCut | None:
    """The cut a saved repayment names, or None when its face values can't be used."""
    try:
        before = Decimal(str(detail.get(FACE_VALUE_BEFORE_KEY)))
        after = Decimal(str(detail.get(FACE_VALUE_AFTER_KEY)))
    except InvalidOperation:
        return None
    if not (before.is_finite() and after.is_finite()) or not ZERO < after < before:
        return None
    return FaceValueCut(on, before, after)


def face_value_cuts(events: Iterable[LedgerEvent]) -> dict[int, tuple[FaceValueCut, ...]]:
    """Every bond's cuts, oldest first. Two people's rows for one repayment give one cut."""
    found: dict[int, set[FaceValueCut]] = defaultdict(set)
    for ev in events:
        if ev.event_type != PRINCIPAL_REPAYMENT:
            continue
        cut = face_value_cut(ev.trade_date, ev.raw_detail)
        if cut is not None:
            found[ev.instrument_id].add(cut)
    return {
        iid: tuple(sorted(cuts, key=lambda cut: (cut.on, -cut.before)))
        for iid, cuts in found.items()
    }
