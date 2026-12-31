"""How a person's US account has done in rupees: its shares and its dollar cash together."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

from chavanni.core.analytics.returns import XirrResult, xirr
from chavanni.core.ledger.engine import compute_holdings
from chavanni.core.ledger.models import ZERO, Ledger, ReplayResult
from chavanni.core.ledger.us_account import account_flows, gain_on_dollars_spent, rupee_wallets


@dataclass(frozen=True, slots=True)
class UsAccountReturns:
    """`gain` = value + taken_out - put_in = shares_gain + cash_gain + currency_gain."""

    put_in: Decimal
    taken_out: Decimal
    shares_value: Decimal
    cash_value: Decimal
    # The cost of the cash still there.
    cash_cost: Decimal
    # Held, sold and dividends, at the rupees the ledger counts for each trade.
    shares_gain: Decimal
    cash_gain: Decimal
    # On dollars already spent or sent back.
    currency_gain: Decimal
    xirr: XirrResult

    @property
    def value(self) -> Decimal:
        return self.shares_value + self.cash_value

    @property
    def gain(self) -> Decimal:
        return self.value + self.taken_out - self.put_in


def us_account_returns(
    ledger: Ledger, replay: ReplayResult, *, pan: str | None = None
) -> UsAccountReturns | None:
    """For everyone in scope with a counted wallet.

    None without one, and when something in it isn't known: a price, a rupee amount, or shares that
    came or went without being paid from the cash, or that are at another broker as well.
    """
    wallets = rupee_wallets(ledger, pan=pan)
    account_ids = {a for w in wallets for a in w.wallet.account_ids}
    flows = account_flows(ledger, pan=pan, until=ledger.as_of)
    rate = ledger.fx_store.lookup("USD", ledger.as_of) if ledger.fx_store is not None else None
    if not wallets or rate is None:
        return None
    rows = [ev for ev in ledger.events if ev.account_id in account_ids]
    if any(ev.id not in flows.inside for ev in rows):
        return None
    traded = {ev.instrument_id for ev in rows}
    shares = [
        h
        for h in compute_holdings(ledger, replay, pan=pan)
        if h.instrument_id in traded and not h.us_wallet
    ]
    if any(h.market_value is None or not set(h.account_ids) <= account_ids for h in shares):
        return None
    with localcontext() as ctx:
        ctx.prec = 60
        shares_value = sum((h.market_value or ZERO for h in shares), ZERO)
        last = [w.steps[-1] for w in wallets]
        cash_value = sum((s.usd for s in last), ZERO) * rate.rate
        cash_cost = sum((s.cost for s in last), ZERO)
        spent = sum(
            (m.rupees for w in wallets for m in w.movements if m.event is not None), ZERO
        )
        cashflows: list[tuple[date, Decimal]] = [(day, -amount) for day, amount in flows.outside]
        cashflows.append((ledger.as_of, shares_value + cash_value))
        return UsAccountReturns(
            put_in=sum((a for _, a in flows.outside if a > ZERO), ZERO),
            taken_out=-sum((a for _, a in flows.outside if a < ZERO), ZERO),
            shares_value=shares_value,
            cash_value=cash_value,
            cash_cost=cash_cost,
            shares_gain=shares_value + spent,
            cash_gain=cash_value - cash_cost,
            currency_gain=gain_on_dollars_spent(wallets),
            xirr=xirr(cashflows),
        )
