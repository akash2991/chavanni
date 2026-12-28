"""Money that can be used soon: bank balances, dollar cash at US brokers and liquid mutual funds."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from chavanni.core.analytics.summary import asset_label
from chavanni.core.bank.balances import BankBalance
from chavanni.core.bank.money import bank_total
from chavanni.core.ledger.models import ZERO, HoldingSummary, Ledger
from chavanni.core.rounding import to_paisa

LIQUID_FUNDS_LABEL = "Liquid & Money Market MFs"


@dataclass(frozen=True, slots=True)
class Amount:
    """One part of the money. `value` is what is known of it; None when none of it is."""

    value: Decimal | None
    complete: bool = True
    # In dollars, for a part held only in dollars.
    usd: Decimal | None = None


@dataclass(slots=True)
class OwnerLiquids:
    """One person's, or one HUF's. A part is None when there is none, which isn't an unknown."""

    owner_id: str | None
    label: str | None
    bank: Amount | None = None
    us_wallet: Amount | None = None
    liquid_funds: Amount | None = None

    @property
    def total(self) -> Amount:
        parts = [p for p in (self.bank, self.us_wallet, self.liquid_funds) if p is not None]
        return Amount(_added([p.value for p in parts]), all(p.complete for p in parts))


@dataclass(frozen=True, slots=True)
class Liquids:
    owners: list[OwnerLiquids]
    banks: list[BankBalance]
    bank: Amount | None
    us_wallet: Amount | None
    liquid_funds: Amount | None
    total: Amount
    # What `total` leaves out, as its amount isn't known.
    missing: list[str] = field(default_factory=list)


def _added(values: Iterable[Decimal | None]) -> Decimal | None:
    known = [v for v in values if v is not None]
    return sum(known, ZERO) if known else None


def _sum(parts: Iterable[Amount | None]) -> Amount | None:
    held = [p for p in parts if p is not None]
    if not held:
        return None
    return Amount(
        _added([p.value for p in held]), all(p.complete for p in held), _added([p.usd for p in held])
    )


def _held(holdings: Sequence[HoldingSummary]) -> Amount | None:
    if not holdings:
        return None
    # To the paisa here, so the figures shown add up to the total shown.
    values = [None if h.market_value is None else to_paisa(h.market_value) for h in holdings]
    return Amount(_added(values), None not in values)


def _from_holdings(ledger: Ledger, pan: str, holdings: Sequence[HoldingSummary]) -> OwnerLiquids:
    info = ledger.pans[pan]
    wallets = [w for w in ledger.us_wallets if w.owner_pan == pan]
    wallet = _held([h for h in holdings if h.us_wallet])
    if wallets:
        counted = [w for w in wallets if w.counted]
        wallet = Amount(
            wallet.value if wallet else None,
            len(counted) == len(wallets) and (wallet is None or wallet.complete),
            # A balance below zero isn't money to spend.
            _added([max(w.balance, ZERO) for w in counted]),
        )
    funds = [h for h in holdings if asset_label(ledger, h) == LIQUID_FUNDS_LABEL]
    return OwnerLiquids(info.pan_id, info.label, us_wallet=wallet, liquid_funds=_held(funds))


def build_liquids(
    ledger: Ledger,
    holdings_by_owner: Mapping[str, Sequence[HoldingSummary]],
    banks: list[BankBalance],
    everyone: Sequence[HoldingSummary] | None = None,
) -> Liquids:
    """The three parts by owner and in all.

    `holdings_by_owner` is each person's own holdings, by PAN. `everyone` is the family's together,
    which can also have funds in an account without an owner.
    """
    owners = [_from_holdings(ledger, pan, held) for pan, held in holdings_by_owner.items()]
    by_id = {o.owner_id: o for o in owners}
    grouped: dict[str, list[BankBalance]] = {}
    for b in banks:
        grouped.setdefault(b.account.owner_id, []).append(b)
    for owner_id, mine in grouped.items():
        # A HUF, or a holder who isn't in the family, is a line of its own.
        owner = by_id.get(owner_id)
        if owner is None:
            owner = OwnerLiquids(owner_id, mine[0].account.owner_label)
            owners.append(owner)
        owner.bank = Amount(bank_total(mine), all(b.balance is not None for b in mine))

    all_holdings = everyone if everyone is not None else [h for v in holdings_by_owner.values() for h in v]
    if everyone is not None:
        funds = _held([h for h in everyone if asset_label(ledger, h) == LIQUID_FUNDS_LABEL])
        named = _added([o.liquid_funds.value for o in owners if o.liquid_funds]) or ZERO
        rest = ((funds.value if funds else None) or ZERO) - named
        if abs(rest) >= 1:
            owners.append(OwnerLiquids(None, None, liquid_funds=Amount(rest)))
    owners = [o for o in owners if o.bank or o.us_wallet or o.liquid_funds]

    missing = [f"{b.account.label} has no statement" for b in banks if b.balance is None]
    missing += [
        f"The US wallet of {ledger.pans[w.owner_pan].label} at {w.broker} isn't fully known"
        for w in ledger.us_wallets
        if w.owner_pan in holdings_by_owner and not w.counted
    ]
    missing += [
        f"{h.name} has no price or exchange rate"
        for h in all_holdings
        if h.market_value is None and (h.us_wallet or asset_label(ledger, h) == LIQUID_FUNDS_LABEL)
    ]
    missing += ledger.us_wallet_errors
    total = _sum([o.total for o in owners]) or Amount(None)
    return Liquids(
        owners=owners,
        banks=banks,
        bank=_sum([o.bank for o in owners]),
        us_wallet=_sum([o.us_wallet for o in owners]),
        liquid_funds=_sum([o.liquid_funds for o in owners]),
        total=Amount(total.value, total.complete and not missing),
        missing=missing,
    )
