"""The jeweller's monthly scheme: what was paid in, as the bank has it, against what each purchase used."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import BankBook, Txn
from chavanni.core.bank.narration import payee_key
from chavanni.core.jewellery.store import GRAMS, SCHEME, Invoice, Shop, ShopRow
from chavanni.core.ledger.models import ZERO, HoldingSummary

# Invoices this close together are one purchase, which the same scheme money paid for.
SAME_PURCHASE = timedelta(days=7)


@dataclass(frozen=True, slots=True)
class SchemeUse:
    """One purchase, and the instalments paid after the one before it."""

    shop: Shop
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
        """On the invoices, and what was paid back."""
        return sum((i.paid_by(SCHEME) for i in self.invoices), ZERO) + self.paid_back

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
    """The gold on the invoices beside the holding that should have it."""

    shop: Shop
    grams: Decimal
    gold: Decimal
    # None when there is no such holding.
    held_grams: Decimal | None
    held_cost: Decimal | None

    @property
    def same(self) -> bool:
        # Each invoice's grams are rounded, here and in the holding.
        near = GRAMS * len(self.shop.invoices)
        return self.held_grams is not None and abs(self.held_grams - self.grams) <= near and self.held_cost == self.gold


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
            SchemeUse(shop, tuple(purchase), known, tuple(t for t in own if t.debit), tuple(t for t in own if t.credit))
        )
        before = last
    return Scheme(uses, [t for t in rows if t.posted > before and t.debit] if uses else [t for t in rows if t.debit])


def check_holding(shop: Shop, holdings: Sequence[HoldingSummary]) -> HoldingCheck:
    """`holdings` are those of the shop's person."""
    own = [h for h in holdings if h.name.casefold() == shop.holding.casefold()]
    costs = [h.cost_basis for h in own if h.cost_basis is not None]
    return HoldingCheck(
        shop,
        grams=sum((i.grams_22 for i in shop.invoices), ZERO), gold=sum((i.gold for i in shop.invoices), ZERO),
        held_grams=sum((h.units for h in own), ZERO) if own else None,
        held_cost=sum(costs, ZERO) if own and len(costs) == len(own) else None,
    )
