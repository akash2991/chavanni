"""Jewellery bought on invoices, and the monthly scheme that paid for it."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.bank.display import masked
from chavanni.core.jewellery.scheme import HoldingCheck, SchemeUse, check_holding, scheme_of
from chavanni.core.jewellery.store import (
    DIAMOND,
    OLD_GOLD,
    VOUCHER,
    Invoice,
    Item,
    Shop,
    load_shops,
)
from chavanni.core.ledger.models import ZERO
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.bank import bank_snapshot
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.routes.portfolio import _scope_holdings

router = APIRouter(tags=["portfolio"])


class JewelleryMoneyDto(BaseModel):
    """What was paid, by what it was for. Gold, stones, making and other, and tax come to the total."""

    gold: str
    diamonds: str
    other_stones: str
    stones: str = Field(description="Diamonds and other stones together.")
    making: str = Field(description="Making charges, after any discount.")
    tax: str = Field(
        description="GST, with the paisa or two the jeweller rounded off. 0.00 for one item, as it is on the whole invoice."
    )
    other: str = Field(description="Things that aren't gold.")
    making_and_other: str
    total: str


class JewelleryWeightDto(BaseModel):
    """Net grams of one purity."""

    carat: str | None = Field(description="Null when the paper doesn't print it.")
    grams: str
    rate: str | None = Field(description="Rupees for a gram of this purity that day, as printed.")


class JewelleryItemDto(BaseModel):
    what: str
    pieces: int
    carat: str | None = Field(description="Null when the paper doesn't print it, or it isn't gold.")
    grams: str | None = Field(description="Net, as printed. Null when it isn't gold.")
    rate: str | None
    grams_22: str | None
    money: JewelleryMoneyDto


class JewelleryPaidDto(BaseModel):
    by: Literal["scheme", "card", "cash", "old_gold", "voucher", "round_off"]
    amount: str


class JewelleryPurchaseDto(BaseModel):
    shop: str
    number: str
    day: str
    weights: list[JewelleryWeightDto] = Field(description="Purest first.")
    grams_22: str = Field(description="Grams of 22 carat. 18 carat counts as 18/22.")
    money: JewelleryMoneyDto
    items: list[JewelleryItemDto]
    paid: list[JewelleryPaidDto]
    note: str
    doubts: list[str] = Field(description="Where its printed figures don't follow from each other.")


class JewelleryTotalDto(BaseModel):
    weights: list[JewelleryWeightDto] = Field(description="Purest first, without a rate.")
    grams_22: str
    grams_unknown: str = Field(description="Gold whose purity isn't printed. It isn't in `grams_22`.")
    diamond_carats: str
    money: JewelleryMoneyDto
    old_gold: str = Field(description="Of the total, paid with gold handed in.")
    vouchers: str


class JewellerySchemeDto(BaseModel):
    """One purchase, and the instalments paid after the one before it."""

    shop: str
    days: list[str]
    used: str = Field(description="Scheme money on the invoices, and what was paid back.")
    paid_back: str
    paid: str | None = Field(description="Instalments in the bank. Null when no statement covers these days.")
    instalments: int
    difference: str | None = Field(description="Paid less used. Below 0 wasn't found in the bank.")
    note: str = Field(description="What may explain it. Nobody has proved it.")


class JewellerySchemeTotalDto(BaseModel):
    used: str
    paid: str | None
    difference: str | None
    waiting: str = Field(description="Paid in since the last purchase, in no other figure here.")


class JewelleryHoldingDto(BaseModel):
    """A holding that doesn't have the gold of its invoices."""

    holding: str
    grams: str
    gold: str
    held_grams: str | None = Field(description="Null when there is no such holding.")
    held_cost: str | None


class JewelleryResponse(BaseModel):
    purchases: list[JewelleryPurchaseDto] = Field(description="Newest first. Empty without any invoice.")
    total: JewelleryTotalDto
    scheme: list[JewellerySchemeDto] = Field(description="Newest first.")
    scheme_total: JewellerySchemeTotalDto
    not_as_held: list[JewelleryHoldingDto]


def _text(value: Decimal) -> str:
    return _s(value) or "0.00"


def _grams(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.3f}"


def _sum(values: Iterable[Decimal]) -> Decimal:
    return sum(values, ZERO)


def _weights(items: list[Item], *, rates: bool) -> list[JewelleryWeightDto]:
    grams: dict[tuple[Decimal | None, Decimal | None], Decimal] = {}
    for i in items:
        if i.grams:
            key = (i.carat, i.rate if rates else None)
            grams[key] = grams.get(key, ZERO) + i.grams
    return [
        JewelleryWeightDto(carat=None if carat is None else f"{carat:f}", grams=f"{total:.3f}", rate=_s(rate))
        for (carat, rate), total in sorted(grams.items(), key=lambda x: x[0][0] or ZERO, reverse=True)
    ]


def _money_dto(items: list[Item], tax: Decimal) -> JewelleryMoneyDto:
    diamonds = _sum(i.stones_of(DIAMOND) for i in items)
    stones = _sum(s.value for i in items for s in i.stones)
    making, other = _sum(i.making for i in items), _sum(i.other for i in items)
    return JewelleryMoneyDto(
        gold=_text(_sum(i.gold for i in items)), diamonds=_text(diamonds),
        other_stones=_text(stones - diamonds), stones=_text(stones), making=_text(making), tax=_text(tax),
        other=_text(other), making_and_other=_text(making + other),
        total=_text(_sum(i.price for i in items) + tax),
    )


def _item_dto(i: Item) -> JewelleryItemDto:
    return JewelleryItemDto(
        what=masked(i.what), pieces=i.pieces, carat=None if i.carat is None else f"{i.carat:f}", grams=_grams(i.grams),
        rate=_s(i.rate), grams_22=_grams(i.grams_22), money=_money_dto([i], ZERO),
    )


def _purchase_dto(shop: Shop, i: Invoice) -> JewelleryPurchaseDto:
    return JewelleryPurchaseDto(
        shop=masked(shop.name), number=i.number, day=i.day.isoformat(), weights=_weights(list(i.items), rates=True),
        grams_22=f"{i.grams_22:.3f}", money=_money_dto(list(i.items), i.tax),
        items=[_item_dto(x) for x in i.items],
        paid=[JewelleryPaidDto(by=by, amount=_text(amount)) for by, amount in i.paid],  # type: ignore[arg-type]
        note=masked(i.note), doubts=[masked(d) for d in i.doubts],
    )


def _total_dto(invoices: list[Invoice]) -> JewelleryTotalDto:
    items = [x for i in invoices for x in i.items]
    return JewelleryTotalDto(
        weights=_weights(items, rates=False), grams_22=f"{_sum(i.grams_22 for i in invoices):.3f}",
        grams_unknown=f"{_sum(x.grams for x in items if x.grams and x.carat is None):.3f}",
        diamond_carats=f"{_sum(s.carats or ZERO for x in items for s in x.stones if s.kind == DIAMOND):.3f}",
        money=_money_dto(items, _sum(i.tax for i in invoices)),
        old_gold=_text(_sum(i.paid_by(OLD_GOLD) for i in invoices)),
        vouchers=_text(_sum(i.paid_by(VOUCHER) for i in invoices)),
    )


def _scheme_dto(use: SchemeUse) -> JewellerySchemeDto:
    return JewellerySchemeDto(
        shop=masked(use.shop.name), days=sorted({i.day.isoformat() for i in use.invoices}), used=_text(use.used),
        paid_back=_text(use.paid_back), paid=_s(use.paid), instalments=len(use.instalments),
        difference=_s(use.difference), note=masked(" ".join(i.scheme_note for i in use.invoices if i.scheme_note)),
    )


def _all_known(values: list[Decimal | None]) -> str | None:
    return None if None in values else _text(_sum(v for v in values if v is not None))


def _holding_dto(check: HoldingCheck) -> JewelleryHoldingDto:
    return JewelleryHoldingDto(
        holding=masked(check.shop.holding), grams=f"{check.grams:.3f}", gold=_text(check.gold),
        held_grams=_grams(check.held_grams), held_cost=_s(check.held_cost),
    )


@router.get("/api/jewellery", response_model=JewelleryResponse)
def get_jewellery(request: Request, conn: DbDep, pan_id: str | None = Query(default=None)) -> JewelleryResponse:
    """Each jewellery invoice, and the scheme money it used beside what the bank shows was paid in.

    The gold's grams and value count in net worth through its own holding, never from here.
    """
    require_full_session(request, conn, get_config(request))
    pan = _scope_pan(conn, pan_id)
    cache = get_ledger_cache(request)
    ledger = cache.get()
    pans = {p.pan_id: p.pan for p in ledger.pans.values()}
    shops = [s for s in load_shops(conn) if s.person in pans and pan in (None, pans[s.person])]
    bought = sorted(((i.day, n, i, s) for s in shops for n, i in enumerate(s.invoices)), key=lambda x: x[:2], reverse=True)
    snapshot = bank_snapshot(cache, conn) if shops else None
    schemes = [scheme_of(s, snapshot.book if snapshot else None) for s in shops]
    uses = sorted((u for s in schemes for u in s.uses), key=lambda u: u.invoices[-1].day, reverse=True)
    checks = [check_holding(s, _scope_holdings(cache, ledger, pans[s.person], "metals")) for s in shops]
    return JewelleryResponse(
        purchases=[_purchase_dto(s, i) for _day, _n, i, s in bought],
        total=_total_dto([i for _day, _n, i, _s in bought]),
        scheme=[_scheme_dto(u) for u in uses],
        scheme_total=JewellerySchemeTotalDto(
            used=_text(_sum(u.used for u in uses)), paid=_all_known([u.paid for u in uses]),
            difference=_all_known([u.difference for u in uses]),
            waiting=_text(_sum(t.moved for s in schemes for t in s.waiting)),
        ),
        not_as_held=[_holding_dto(c) for c in checks if not c.same],
    )
