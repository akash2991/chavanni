"""Net worth at the end of each calendar or financial year, and how much each year added.

The same money as the net worth chart: holdings, bank and cash in hand, less loans. An account
whose statements begin in a year, or cash first counted in it, was there before, so that part isn't
in what the year added.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from chavanni.core.analytics.returns import _portfolio_values_on_dates
from chavanni.core.bank.money import bank_in_scope, bank_total_on
from chavanni.core.clock import indian_fy
from chavanni.core.ledger.cash_in_hand import cash_in_hand_in_scope, cash_in_hand_on
from chavanni.core.ledger.models import ZERO, Ledger
from chavanni.core.loans.owed import loan_totals, loans_in_scope

YearKind = Literal["calendar", "financial"]


@dataclass(frozen=True, slots=True)
class YearWorth:
    # "2026", or "2026-27" for a financial year.
    year: str
    # 31 December or 31 March, or today in the current year.
    as_of: date
    # None when a holding can't be valued that day.
    net_worth: Decimal | None
    # Opening balances of accounts whose statements begin in the year, and cash first counted in it.
    first_counted: Decimal
    # None for the first year, which has nothing before it, and next to an unknown net worth.
    added: Decimal | None


def year_name(day: date, kind: YearKind) -> str:
    return str(day.year) if kind == "calendar" else indian_fy(day)


def yearly_worth(ledger: Ledger, kind: YearKind, *, pan: str | None = None) -> list[YearWorth]:
    """Oldest first, from the year of the first record. Empty without any."""
    today = ledger.as_of
    bank = bank_in_scope(ledger, pan=pan)
    cash = cash_in_hand_in_scope(ledger, pan=pan)
    loans = loans_in_scope(ledger, pan=pan)
    starts = [m.days[0] for m in (*bank, *cash) if m.days]
    for ev in ledger.events:
        account = ledger.accounts.get(ev.account_id)
        if account is None or account.status == "superseded" or (pan and account.owner_pan != pan):
            continue
        if ledger.instruments[ev.instrument_id].kind != "benchmark":
            starts.append(ev.trade_date)
    starts = [day for day in starts if day <= today]
    if not starts:
        return []
    first = min(starts)
    month = 12 if kind == "calendar" else 3
    ends = [
        end for y in range(first.year, today.year + 1) if first <= (end := date(y, month, 31)) < today
    ]
    ends.append(today)
    no_rate: dict[int, set[int]] = {}
    split_unsafe: dict[int, set[int]] = {}
    split_missing: dict[int, set[int]] = {}
    held = _portfolio_values_on_dates(
        ledger, ends, pan=pan, fx_missing_by_date=no_rate, split_unsafe=split_unsafe,
        split_missing_by_date=split_missing,
    )
    unknown = no_rate.keys() | split_unsafe.keys() | split_missing.keys()
    out: list[YearWorth] = []
    after = date.min
    for i, (end, (value, _invested)) in enumerate(zip(ends, held, strict=True)):
        owed = loan_totals(ledger, loans, end)
        worth = None if i in unknown else (
            value
            + (bank_total_on(bank, end) or ZERO)
            + (cash_in_hand_on(cash, end) or ZERO)
            - (owed.net if owed is not None else ZERO)
        )
        joined = sum((b.opening or ZERO for b in bank if b.days and after < b.days[0] <= end), ZERO)
        joined += sum((c.amounts[0] or ZERO for c in cash if after < c.days[0] <= end), ZERO)
        before = out[-1].net_worth if out else None
        added = worth - before - joined if worth is not None and before is not None else None
        out.append(YearWorth(year_name(end, kind), end, worth, joined, added))
        after = end
    return out
