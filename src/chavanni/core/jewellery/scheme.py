"""The jeweller's monthly scheme beside the bank, and the jewellery beside the holding that has its gold."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.analytics.returns import XirrResult, xirr
from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import BankBook, Txn
from chavanni.core.bank.narration import payee_key
from chavanni.core.jewellery.store import (
    CARD,
    CASH,
    GRAMS,
    OLD_GOLD,
    SCHEME,
    VOUCHER,
    Invoice,
    Shop,
    ShopRow,
)
from chavanni.core.ledger.models import ZERO, HoldingSummary

# Invoices this close together are one purchase, which the same scheme money paid for.
SAME_PURCHASE = timedelta(days=7)
# What can make up the shortfall when the scheme money is used.
_REST = (CASH, CARD, OLD_GOLD, VOUCHER)


@dataclass(frozen=True, slots=True)
class SchemeUse:
    """One purchase, and the instalments paid after the one before it."""

    invoices: tuple[Invoice, ...]
    # False when no bank statement covers a day of it, so what was paid in isn't known.
    known: bool
    instalments: tuple[Txn, ...]
    returned: tuple[Txn, ...]

    @property
    def paid_back(self) -> Decimal:
        """By the jeweller, into a bank account."""
        return _sum(self.returned)

    @property
    def used(self) -> Decimal:
        """For the invoices, as the person said where they did, and what was paid back."""
        return sum((i.paid_by(SCHEME) for i in self.invoices), ZERO) + self.paid_back

    @property
    def rest(self) -> list[tuple[str, Decimal]]:
        """How the rest of the invoices was paid."""
        return rest_of(self.invoices)

    @property
    def paid(self) -> Decimal | None:
        return _sum(self.instalments) if self.known else None

    @property
    def difference(self) -> Decimal | None:
        """Below 0 is scheme money that the bank doesn't show being paid in."""
        return None if self.paid is None else self.paid - self.used


@dataclass(frozen=True, slots=True)
class Scheme:
    uses: list[SchemeUse]
    # Instalments since the last purchase.
    waiting: list[Txn]


@dataclass(frozen=True, slots=True)
class HoldingCheck:
    """The invoices beside the holding that should have their gold, at the cost of all that was paid."""

    shop: Shop
    grams: Decimal
    # Of every invoice. One without gold has its cost on another purchase in the holding, so only the sums compare.
    cost: Decimal
    # None when there is no such holding.
    held_grams: Decimal | None
    held_cost: Decimal | None

    @property
    def same(self) -> bool:
        # Each invoice's grams are rounded, here and in the holding.
        near = GRAMS * len(self.shop.invoices)
        return self.held_grams is not None and abs(self.held_grams - self.grams) <= near and self.held_cost == self.cost


@dataclass(frozen=True, slots=True)
class Gain:
    """What the gold is worth now, against one way to count what it cost."""

    cost: Decimal
    gain: Decimal | None
    xirr: XirrResult

    @property
    def pct(self) -> Decimal | None:
        return None if self.gain is None or not self.cost else self.gain * 100 / self.cost


@dataclass(frozen=True, slots=True)
class ShopReturn:
    # As the holding has it. None without a price, or when the holding isn't this gold.
    worth: Decimal | None
    # Stones, making charges and tax are in the cost and never in the worth, so they count as lost.
    everything: Gain
    gold_only: Gain


def rest_of(invoices: Iterable[Invoice]) -> list[tuple[str, Decimal]]:
    """What was paid by each way but the scheme."""
    invoices = list(invoices)
    sums = [(way, sum((i.paid_by(way) for i in invoices), ZERO)) for way in _REST]
    return [(way, amount) for way, amount in sums if amount]


def _sum(rows: Iterable[Txn]) -> Decimal:
    return sum((t.moved for t in rows), ZERO)


def shop_rows(shop: Shop, book: BankBook | None) -> list[Txn]:
    """Every payment to or from the jeweller, from any account of the family, oldest first."""
    names = [f" {payee_key(p)} " for p in shop.payees]
    rows = [
        t for t in (book.txns if book and names else ())
        # A payment the bank sent back never reached the jeweller.
        if not (t.category == cat.REVERSED and t.pair_id is not None)
        and any(name in f" {payee_key(t.narration)} " for name in names)
    ]
    return sorted(rows, key=lambda t: (t.posted, t.id))


def rows_named(row: ShopRow, rows: Iterable[Txn]) -> list[Txn]:
    return [
        t for t in rows
        if t.debit and (t.posted, t.moved) == (row.day, row.amount) and row.last4 in ("", t.account.last4)
    ]


def scheme_of(shop: Shop, book: BankBook | None) -> Scheme:
    rows = shop_rows(shop, book)
    others = {t.id for row in shop.not_instalments for t in rows_named(row, rows)}
    rows = [t for t in rows if t.id not in others]
    purchases: list[list[Invoice]] = []
    for invoice in shop.invoices:
        if not invoice.paid_by(SCHEME):
            continue
        if purchases and invoice.day - purchases[-1][-1].day <= SAME_PURCHASE:
            purchases[-1].append(invoice)
        else:
            purchases.append([invoice])
    uses = []
    before = date.min
    for purchase in purchases:
        last = purchase[-1].day
        own = [t for t in rows if before < t.posted <= last]
        known = book is not None and any(c.start <= last and c.end > before for c in book.coverage)
        uses.append(
            SchemeUse(tuple(purchase), known, tuple(t for t in own if t.debit), tuple(t for t in own if t.credit))
        )
        before = last
    return Scheme(uses, [t for t in rows if t.posted > before and t.debit] if uses else [t for t in rows if t.debit])


def _own(shop: Shop, holdings: Iterable[HoldingSummary]) -> list[HoldingSummary]:
    return [h for h in holdings if h.name.casefold() == shop.holding.casefold()]


def check_holding(shop: Shop, holdings: Sequence[HoldingSummary]) -> HoldingCheck:
    """`holdings` are those of the shop's person."""
    own = _own(shop, holdings)
    costs = [h.cost_basis for h in own if h.cost_basis is not None]
    return HoldingCheck(
        shop,
        grams=sum((i.grams_22 for i in shop.invoices), ZERO), cost=sum((i.total for i in shop.invoices), ZERO),
        held_grams=sum((h.units for h in own), ZERO) if own else None,
        held_cost=sum(costs, ZERO) if own and len(costs) == len(own) else None,
    )


def return_of(check: HoldingCheck, holdings: Sequence[HoldingSummary], today: date) -> ShopReturn:
    """`holdings` as for `check_holding`. Its value and its own XIRR are the holding's, not worked out again."""
    invoices = check.shop.invoices
    own = _own(check.shop, holdings) if check.same else []
    worth = own[0].market_value if len(own) == 1 else None
    gold = sum((i.gold for i in invoices), ZERO)
    unknown = XirrResult(rate_pct=None, annualised=True)
    if worth is None:
        return ShopReturn(None, Gain(check.cost, None, unknown), Gain(gold, None, unknown))
    flows = [(i.day, -i.gold) for i in invoices if i.gold]
    return ShopReturn(
        worth, Gain(check.cost, worth - check.cost, XirrResult(own[0].xirr_pct, own[0].xirr_annualised)),
        Gain(gold, worth - gold, xirr([*flows, (today, worth)])),
    )
