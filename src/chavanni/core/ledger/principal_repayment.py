"""Part of a bond's principal repaid by cutting its face value (docs/architecture.md)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation

from chavanni.core.ledger.models import (
    ZERO,
    Account,
    FaceValueCut,
    Ledger,
    LedgerEvent,
    RepaidPrincipal,
)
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


def counted_repayments(
    events: Iterable[LedgerEvent], accounts: Mapping[int, Account]
) -> Iterator[LedgerEvent]:
    """Principal repayments, without those of an account that another one replaced."""
    for ev in events:
        if ev.event_type == PRINCIPAL_REPAYMENT:
            acc = accounts[ev.account_id]
            if acc.status != "superseded" and acc.superseded_by is None:
                yield ev


def face_value_cuts(
    events: Iterable[LedgerEvent], accounts: Mapping[int, Account]
) -> dict[int, tuple[FaceValueCut, ...]]:
    """Every bond's cuts, oldest first. Two people's rows for one repayment give one cut.

    Saving refuses rows of one day that disagree. If a restored ledger has them, the last one
    entered counts, so that the cost never falls twice.
    """
    found: dict[int, dict[date, tuple[int, FaceValueCut]]] = defaultdict(dict)
    for ev in counted_repayments(events, accounts):
        cut = face_value_cut(ev.trade_date, ev.raw_detail)
        if cut is None:
            continue
        seen = found[ev.instrument_id].get(cut.on)
        if seen is None or ev.id > seen[0]:
            found[ev.instrument_id][cut.on] = (ev.id, cut)
    return {
        iid: tuple(cut for _on, (_event_id, cut) in sorted(by_day.items()))
        for iid, by_day in found.items()
    }


def is_underpaid(cut: FaceValueCut, repaid: Iterable[RepaidPrincipal], paid: Sequence[Decimal]) -> bool:
    """Whether the money recorded for one person is less than the principal their units had back.

    Accounts are added up: a statement's demat and a broker's trades can be the same units, so
    the money may be recorded in either. A payment can be rounded down to a rupee.
    """
    due = sum((part.units for part in repaid), ZERO) * (cut.before - cut.after)
    return sum(paid, ZERO) + len(paid) < due


def unmatched_repayments(
    ledger: Ledger, repaid: Iterable[RepaidPrincipal], cutoff: date
) -> set[tuple[str | None, int, date]]:
    """Owner, bond and date of repayments whose money or units aren't all recorded."""
    if not ledger.face_value_cuts:
        return set()
    paid: dict[tuple[str | None, int, date], list[Decimal]] = defaultdict(list)
    for ev in counted_repayments(ledger.events, ledger.accounts):
        if ev.trade_date <= cutoff:
            owner = ledger.accounts[ev.account_id].owner_pan
            paid[(owner, ev.instrument_id, ev.trade_date)].append(ev.amount)
    parts: dict[tuple[str | None, int, date], list[RepaidPrincipal]] = defaultdict(list)
    for part in repaid:
        owner = ledger.accounts[part.account_id].owner_pan
        parts[(owner, part.instrument_id, part.on)].append(part)
    unmatched = set(paid) ^ set(parts)
    for key in set(paid) & set(parts):
        cut = next(cut for cut in ledger.face_value_cuts[key[1]] if cut.on == key[2])
        if is_underpaid(cut, parts[key], paid[key]):
            unmatched.add(key)
    return unmatched
