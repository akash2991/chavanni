"""Loans in net worth: what is taken off, for assistants and Summary, and each property's equity."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TypedDict

from chavanni.core.analytics.returns import PortfolioTotals
from chavanni.core.ledger.engine import compute_holdings, property_not_valued
from chavanni.core.ledger.models import ZERO, Ledger, ReplayResult
from chavanni.core.ledger.quality import LOAN_ESTIMATED, LOAN_UNKNOWN, QualityReason, make_reason
from chavanni.core.loans.owed import UNKNOWN, LoanPart
from chavanni.core.loans.store import KINDS
from chavanni.core.log_redaction import redact_text
from chavanni.core.rounding import to_paisa


def loan_name(part: LoanPart) -> str:
    """Such as "Home loan from Sample Bank", or "TV: Loan from Sample Finance"."""
    t = part.loan.terms
    lender = f" from {redact_text(t.lender)}" if t.lender else ", lender not known"
    return f"{redact_text(t.purpose)}: " * bool(t.purpose) + KINDS.get(t.kind, KINDS["other"]) + lender


def loans_not_known(parts: Iterable[LoanPart], day: date) -> list[LoanPart]:
    """Loans that had begun by then with no known amount: net worth leaves them out."""
    return [p for p in parts if (start := p.loan.terms.start) and day >= start and p.loan.owed(day) is None]


def loan_reasons(parts: Sequence[LoanPart], day: date) -> list[QualityReason]:
    unknown = loans_not_known(parts, day)
    estimated = [
        (part, owed)
        for part in parts
        if (owed := part.loan.owed(day)) is not None and owed.estimated
    ]
    out = []
    if unknown:
        out.append(make_reason(LOAN_UNKNOWN, count=len(unknown), detail=f"{', '.join(map(loan_name, unknown))}."))
    if estimated:
        out.append(
            make_reason(
                LOAN_ESTIMATED,
                count=len(estimated),
                value=sum((owed.amount * (p.owes + p.lent) for p, owed in estimated), ZERO),
                detail=f"{', '.join(loan_name(p) for p, _ in estimated)}.",
            )
        )
    return out


class LoanPayload(TypedDict):
    loan: str
    # None, with `how` "unknown", when no statement says it. The totals leave such a loan out.
    owed: str | None
    lent: str | None
    lender_here: bool
    as_of: str | None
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
                "loan": loan_name(p), "owed": _money(owed.amount * p.owes) if owed else None,
                "lent": _money(owed.amount * p.lent) if owed else None, "lender_here": bool(p.lent),
                "as_of": owed.as_of.isoformat() if owed and owed.as_of else None, "how": owed.how if owed else UNKNOWN,
                "estimated": owed is not None and owed.estimated,
            }
            for p in parts
            if p.loan.terms.start is None or day >= p.loan.terms.start
            for owed in (p.loan.owed(day),)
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
            property_not_valued(ledger, h.instrument_id, pan=pan),
            owed.get(h.instrument_id),
        )
        for h in compute_holdings(ledger, replay, pan=pan, bucket="property")
    ]
