"""Loans in net worth: what is taken off, for assistants and Summary, and each property's equity."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TypedDict

from chavanni.core.analytics.returns import PortfolioTotals
from chavanni.core.ledger.engine import compute_holdings, custom_value_is_stated
from chavanni.core.ledger.models import ZERO, Ledger, ReplayResult
from chavanni.core.ledger.quality import LOAN_ESTIMATED, QualityReason, make_reason
from chavanni.core.loans.owed import LoanPart
from chavanni.core.loans.store import KINDS
from chavanni.core.log_redaction import redact_text
from chavanni.core.rounding import to_paisa


def loan_name(part: LoanPart) -> str:
    """Such as "Home loan from Sample Bank"."""
    return f"{KINDS.get(part.loan.terms.kind, KINDS['other'])} from {redact_text(part.loan.terms.lender)}"


def loan_reasons(parts: Iterable[LoanPart], day: date) -> list[QualityReason]:
    found = [
        (part, owed)
        for part in parts
        if (owed := part.loan.owed(day)) is not None and owed.estimated
    ]
    if not found:
        return []
    return [
        make_reason(
            LOAN_ESTIMATED,
            count=len(found),
            value=sum((owed.amount * (p.owes + p.lent) for p, owed in found), ZERO),
            detail=f"{', '.join(loan_name(p) for p, _ in found)}.",
        )
    ]


class LoanPayload(TypedDict):
    loan: str
    owed: str
    lent: str
    lender_here: bool
    as_of: str
    how: str
    estimated: bool


class LoansPayload(TypedDict):
    total_assets: str | None
    loans_owed: str | None
    lent_to_family: str | None
    loans: list[LoanPayload]


def _money(value: Decimal) -> str:
    return f"{to_paisa(value):.2f}"


def loans_payload(totals: PortfolioTotals, parts: Iterable[LoanPart], day: date) -> LoansPayload:
    """For assistants and the command line. `net_worth` is `total_assets` less the loans."""
    return {
        "total_assets": None if totals.total_assets is None else _money(totals.total_assets),
        "loans_owed": _money(totals.loans.owed) if totals.loans else None,
        "lent_to_family": _money(totals.loans.lent) if totals.loans else None,
        "loans": [
            {
                "loan": loan_name(p), "owed": _money(owed.amount * p.owes),
                "lent": _money(owed.amount * p.lent), "lender_here": bool(p.lent),
                "as_of": owed.as_of.isoformat(), "how": owed.how, "estimated": owed.estimated,
            }
            for p in parts
            if (owed := p.loan.owed(day)) is not None
        ],
    }


@dataclass(frozen=True, slots=True)
class PropertyEquity:
    instrument_id: int
    name: str
    # None without a price.
    value: Decimal | None
    value_date: date | None
    # The value is what was paid, not one the owner entered later.
    at_purchase_price: bool
    # None when no loan is linked to it.
    owed: Decimal | None

    @property
    def equity(self) -> Decimal | None:
        return None if self.value is None else self.value - (self.owed or ZERO)


def property_equity(
    ledger: Ledger, replay: ReplayResult, parts: Iterable[LoanPart], *, pan: str | None = None
) -> list[PropertyEquity]:
    """Each property of the scope, with what the scope owes on the loans linked to it."""
    owed: dict[int, Decimal] = {}
    for p in parts:
        now, linked = p.loan.owed(ledger.as_of), p.loan.terms.property_id
        if now is not None and linked is not None and p.owes:
            owed[linked] = owed.get(linked, ZERO) + now.amount * p.owes
    return [
        PropertyEquity(
            h.instrument_id, h.name, h.market_value, h.price_date,
            h.price_date is not None and not custom_value_is_stated(ledger, h.instrument_id, h.price_date),
            owed.get(h.instrument_id),
        )
        for h in compute_holdings(ledger, replay, pan=pan, bucket="property")
    ]
