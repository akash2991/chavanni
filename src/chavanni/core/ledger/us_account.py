"""The US account in rupees: what its dollar cash cost, and the money that went in and came out.

For returns, a person's shares and dollar cash at one broker are one account. Money goes in when a
transfer leaves the bank and comes out when one reaches it. Buying, selling and dividends only move
money inside it.

- In: the rupees that left the bank, GST and charges included. TCS isn't, when the record gives it:
  it is income tax paid ahead, which comes back with the tax return.
- Out: the rupees that reached the bank.
- Cost of the cash: one average for all of a wallet's dollars. A transfer adds its rupees. A sale, a
  dividend or interest adds what those dollars were worth that day, at the rate everything is valued
  at. Whatever is paid out takes its share.
- Gain on the cash: its value at today's rate less that cost. What the dollars already spent or sent
  back had gained is `CashStep.currency_gain`. It also has the difference between a sale's worth that
  day and the ledger's rupees for it, which are at the rate of the person's last transfer.

So for the whole account, to the paisa: value + money out - money in = the shares' gains, dividends
and interest + the gain on the cash + its currency gain so far. Tax figures use none of this.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, localcontext

from chavanni.core.ledger.models import LEDGER_BASIS_BOOK, ZERO, Ledger, LedgerEvent
from chavanni.core.ledger.shared import shared
from chavanni.core.ledger.us_wallet import (
    BUY,
    DEPOSIT,
    WITHDRAWAL,
    UsWallet,
    WalletEntry,
    wallets_in_scope,
)


@dataclass(frozen=True, slots=True)
class CashStep:
    """A wallet after one entry."""

    day: date
    usd: Decimal
    cost: Decimal
    # On all the dollars paid out up to now, and from the rate of money received.
    currency_gain: Decimal


@dataclass(frozen=True, slots=True)
class _Movement:
    day: date
    kind: str
    # What it brought into the wallet; less than 0 when it took money out.
    rupees: Decimal
    # The trade on the other side, while the ledger counts it.
    event: LedgerEvent | None


@dataclass(frozen=True, slots=True)
class RupeeWallet:
    wallet: UsWallet
    steps: tuple[CashStep, ...]
    movements: tuple[_Movement, ...]

    def on(self, day: date) -> CashStep | None:
        """How it stood at the end of a day; None before its first entry."""
        at = bisect_right(self.steps, day, key=lambda s: s.day)
        return self.steps[at - 1] if at else None


@dataclass(slots=True)
class AccountFlows:
    """What the US accounts change in a list of cashflows."""

    # Trades paid from or into a counted wallet: no money of the investor moved.
    inside: set[int] = field(default_factory=set)
    # Money put in; less than 0 when it was taken out.
    outside: list[tuple[date, Decimal]] = field(default_factory=list)
    first_day: date | None = None


def _rupees(entry: WalletEntry, ev: LedgerEvent | None) -> Decimal | None:
    """What an entry brought in, in the rupees the rest of the ledger counts for it."""
    if entry.kind == DEPOSIT:
        return entry.rupees
    if entry.kind == WITHDRAWAL:
        return None if entry.rupees is None else -entry.rupees
    if ev is None or ev.fx_missing_date is not None or ev.currency != "INR":
        return None
    if entry.kind == BUY:
        return -(ev.amount + ev.fees)
    return ev.amount - ev.fees - Decimal(str(ev.detail.get("foreign_tax_withheld") or 0))


def _in_rupees(ledger: Ledger, wallet: UsWallet) -> RupeeWallet | None:
    counted = {ev.id: ev for ev in ledger.events if ev.account_id in wallet.account_ids}
    steps: list[CashStep] = []
    movements: list[_Movement] = []
    usd = cost = gained = ZERO
    with localcontext() as ctx:
        ctx.prec = 60
        for entry in wallet.entries:
            event_id = entry.event_id
            ev = None if event_id is None else counted.get(event_id)
            recorded = ev or (None if event_id is None else ledger.source_events.get(event_id))
            rupees = _rupees(entry, recorded)
            if rupees is None or entry.amount is None:
                return None
            if entry.amount >= ZERO:
                worth = rupees
                if entry.kind != DEPOSIT and ledger.fx_store is not None:
                    fx = ledger.fx_store.lookup("USD", entry.day)
                    # Without that day's rate, the one the ledger used stands.
                    worth = rupees if fx is None else entry.amount * fx.rate
                cost += worth
                gained += worth - rupees
            else:
                # The last cents can be overspent by the broker's rounding.
                spent = cost if -entry.amount >= usd else cost * -entry.amount / usd
                gained += -rupees - spent
                cost -= spent
            usd += entry.amount
            steps.append(CashStep(entry.day, max(usd, ZERO), cost, gained))
            movements.append(_Movement(entry.day, entry.kind, rupees, ev))
    return RupeeWallet(wallet, tuple(steps), tuple(movements))


def rupee_wallets(
    ledger: Ledger,
    *,
    pan: str | None = None,
    bucket: str | None = None,
    exclude: Collection[int] = (),
) -> list[RupeeWallet]:
    """The counted wallets of a scope, on a `book` ledger.

    Those at one broker are one holding, so one with an unknown rupee amount leaves out all of them.
    """
    if ledger.basis != LEDGER_BASIS_BOOK:
        return []
    found: dict[int, list[RupeeWallet | None]] = defaultdict(list)
    for w in wallets_in_scope(ledger, pan=pan, bucket=bucket):
        if w.counted and w.instrument_id not in exclude:
            key = ("rupee_wallet", w.owner_pan, w.instrument_id)
            # In a tuple, as `shared` can't keep a None.
            found[w.instrument_id].append(
                shared(ledger, None, key, lambda w=w: (_in_rupees(ledger, w),))[0]
            )
    return [w for group in found.values() if None not in group for w in group if w is not None]


def gain_on_dollars_spent(wallets: Iterable[RupeeWallet]) -> Decimal:
    """What dollars already spent or sent back had gained. XIRR has it, and the gain on the cash still
    there doesn't: the two together are what the cash has made."""
    return sum((w.steps[-1].currency_gain for w in wallets), ZERO)


def account_flows(
    ledger: Ledger,
    *,
    pan: str | None = None,
    bucket: str | None = None,
    exclude: Collection[int] = (),
    until: date,
) -> AccountFlows:
    """A trade in something that isn't counted here is money out of the account, or into it."""
    out = AccountFlows()
    for w in rupee_wallets(ledger, pan=pan, bucket=bucket, exclude=exclude):
        for m in w.movements:
            if m.day > until:
                break
            out.first_day = m.day if out.first_day is None else min(out.first_day, m.day)
            if (
                m.event is not None
                and m.event.instrument_id not in exclude
                and ledger.instruments[m.event.instrument_id].matches_bucket(bucket)
            ):
                out.inside.add(m.event.id)
            elif m.rupees != ZERO:
                out.outside.append((m.day, m.rupees))
    return out
