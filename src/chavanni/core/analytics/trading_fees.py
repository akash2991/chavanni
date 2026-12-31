"""Fees on buying and selling shares and ETFs, by person and financial year.

A file without a fee column is stored with a fee of 0, so 0 often means "not in the file":

- On an Indian trade 0 is never taken as a fee: every one of them pays at least securities
  transaction tax. Zerodha's tradebook has no fees.
- On a foreign trade 0 is a fee of nothing, unless no trade of that account has any fee.

A percentage divides the known fees by the amount of just the trades they were paid on. GST on money
sent to the US isn't a trading fee; `us_transfers.py` has it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.by_year import Amount, Grouped, group_by_year
from chavanni.core.analytics.date_range import DateRange
from chavanni.core.ledger.models import ZERO, Ledger, LedgerEvent, normalize_currency
from chavanni.core.ledger.us_wallet import BUY, EVENT_KINDS, SELL, paid_in_cash


@dataclass(frozen=True, slots=True)
class Trade:
    event: LedgerEvent
    owner_pan: str | None
    # BUY or SELL.
    side: str
    fee_known: bool

    @property
    def amount_known(self) -> bool:
        return self.event.raw_amount > ZERO


@dataclass(slots=True)
class FeeSide:
    trades: int = 0
    # Everything bought or sold, before fees, whose amount is on record.
    traded: Amount = field(default_factory=Amount)
    amount_unknown: int = 0
    fees: Amount = field(default_factory=Amount)
    fees_unknown: int = 0
    # What `pct` is worked out from: trades with both on record.
    _rated_fees: Amount = field(default_factory=Amount)
    _rated_amount: Amount = field(default_factory=Amount)

    def add(self, row: Trade) -> None:
        ev = row.event
        rate = ev.fx_missing_date is None
        amount = (abs(ev.raw_amount), abs(ev.amount) if rate else None)
        fee = (ev.raw_fees, ev.fees if rate else None)
        self.trades += 1
        if row.amount_known:
            self.traded.add(*amount)
        else:
            self.amount_unknown += 1
        if row.fee_known:
            self.fees.add(*fee)
        else:
            self.fees_unknown += 1
        if row.amount_known and row.fee_known:
            self._rated_fees.add(*fee)
            self._rated_amount.add(*amount)

    @property
    def fees_known(self) -> bool:
        return self.fees_unknown < self.trades

    def pct(self, currency: str | None) -> Decimal | None:
        """In the one currency of the trades, else in rupees."""
        fees, amount = self._rated_fees, self._rated_amount
        if currency is not None:
            return fees.native / amount.native * 100 if amount.native > ZERO else None
        if fees.inr is None or not amount.inr:
            return None
        return fees.inr / amount.inr * 100


@dataclass(slots=True)
class FeeSums:
    buys: FeeSide = field(default_factory=FeeSide)
    sales: FeeSide = field(default_factory=FeeSide)
    total: FeeSide = field(default_factory=FeeSide)

    def add(self, row: Trade) -> None:
        (self.buys if row.side == BUY else self.sales).add(row)
        self.total.add(row)


@dataclass(frozen=True, slots=True)
class FeeReport:
    grouped: Grouped[FeeSums]
    currency: str | None
    data_from: date | None


def trades_without_fees(ledger: Ledger) -> frozenset[int]:
    """The event ids of the share and ETF trades whose fee isn't on record."""
    if (kept := ledger.memo.get("trades_without_fees")) is not None:
        return kept
    trades = [
        ev
        for ev in ledger.events
        if (inst := ledger.instruments.get(ev.instrument_id)) is not None
        and inst.matches_bucket("equity")
        and ((side := EVENT_KINDS.get(ev.event_type)) == SELL or (side == BUY and paid_in_cash(ev)))
    ]
    foreign = {ev.id for ev in trades if normalize_currency(ev.raw_currency) != "INR"}
    # Looked for in every year, so the range chosen can't change what a 0 means.
    with_fees = {ev.account_id for ev in trades if ev.id in foreign and ev.raw_fees > ZERO}
    found = frozenset(
        ev.id
        for ev in trades
        if ev.raw_fees <= ZERO and not (ev.id in foreign and ev.account_id in with_fees)
    )
    ledger.memo["trades_without_fees"] = found
    return found


def trading_fees(
    ledger: Ledger, days: DateRange, *, bucket: str, pan: str | None = None
) -> FeeReport:
    found: list[tuple[LedgerEvent, str | None, str]] = []
    for ev in ledger.events:
        side = EVENT_KINDS.get(ev.event_type)
        account, inst = ledger.accounts.get(ev.account_id), ledger.instruments.get(ev.instrument_id)
        if (
            side not in (BUY, SELL)
            or account is None or account.status == "superseded" or account.superseded_by is not None
            or (pan and account.owner_pan != pan)
            or inst is None or not inst.matches_bucket(bucket)
            or (side == BUY and not paid_in_cash(ev))
        ):
            continue
        found.append((ev, account.owner_pan, side))
    without = trades_without_fees(ledger)
    trades = [
        Trade(ev, owner, side, ev.id not in without)
        for ev, owner, side in found
        if days.has(ev.trade_date)
    ]
    currencies = {t.event.raw_currency for t in trades}
    return FeeReport(
        grouped=group_by_year(
            trades, FeeSums, day=lambda t: t.event.trade_date, owner=lambda t: t.owner_pan
        ),
        currency=currencies.pop() if len(currencies) == 1 else None,
        data_from=days.first(ev.trade_date for ev, _, _ in found),
    )
