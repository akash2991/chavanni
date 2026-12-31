"""The Credit cards page: the card bills the bank shows, by card and by month."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.date_range import date_range
from chavanni.core.bank.book import BankBook
from chavanni.core.bank.cards import card_bills
from chavanni.core.bank.display import masked
from chavanni.core.clock import today_ist
from chavanni.core.ledger.models import ZERO
from chavanni.web.auth import require_full_session
from chavanni.web.routes.bank import OwnerQuery, _snapshot, _text
from chavanni.web.routes.common import DbDep, PeriodQuery, get_config, range_dto
from chavanni.web.schemas import RangeDto

router = APIRouter(tags=["bank"])


class CardPayerDto(BaseModel):
    owner_id: str
    owner_label: str


class CardDto(BaseModel):
    id: int = Field(description="Its place in this answer. It can change with the next one.")
    bank: str = Field(description="Empty when no payment names the card's bank.")
    last4: str = Field(description="Empty when no payment has the card's digits.")
    through: str = Field(description="The app that passed the payments on, when nothing says which card it was.")
    payers: list[CardPayerDto] = Field(description="Who paid its bills, the latest first. Not always the card holder.")
    last_paid: str
    last_amount: str
    paid: str = Field(description="Bills paid in the chosen days.")
    count: int = Field(description="How many payments that is.")


class CardPaymentDto(BaseModel):
    txn_id: int
    day: str
    amount: str
    card_id: int
    account: str
    owner_label: str


class CardMonthDto(BaseModel):
    month: str
    total: str | None = Field(description="Null when no statement covers any day of it.")
    by_card: dict[str, str] = Field(description="By the card's id.")
    by_payer: dict[str, str] = Field(description="By `owner_id`.")


class CardGapDto(BaseModel):
    account: str
    owner_label: str
    start: str
    end: str


class CardsResponse(BaseModel):
    """Bills only. What was bought, a balance, a limit and a due date are on card statements, which aren't read."""

    has_statements: bool = Field(description="Whether this person, or anyone, has a bank statement here.")
    range: RangeDto
    total: str | None = Field(description="Bills paid in the chosen days; null when no statement covers them.")
    cards: list[CardDto] = Field(description="Every card ever paid for, the latest paid first.")
    payers: list[CardPayerDto]
    months: list[CardMonthDto]
    payments: list[CardPaymentDto] = Field(description="Every payment of the chosen days, newest first.")
    gaps: list[CardGapDto] = Field(description="A month or more without a statement, in which a bill may have been paid.")


@router.get("/api/bank/cards", response_model=CardsResponse)
def get_cards(
    request: Request, conn: DbDep, owner: OwnerQuery = None, period: PeriodQuery = "1Y",
) -> CardsResponse:
    """Credit cards, as far as bank statements show them."""
    require_full_session(request, conn, get_config(request))
    snapshot, days = _snapshot(request, conn), date_range(period, today_ist())
    book = snapshot.book if snapshot else BankBook()
    found = card_bills(book, owner, days)
    labels = {a.owner_id: masked(a.owner_label) for a in book.accounts}

    def payers(ids: list[str]) -> list[CardPayerDto]:
        return [CardPayerDto(owner_id=i, owner_label=labels[i]) for i in ids]

    def card(n: int) -> CardDto:
        c = found.cards[n]
        paid = [t.debit for t, place in found.payments if place == n]
        return CardDto(
            id=n, bank=c.name.bank, last4=c.name.last4, through=c.name.through, payers=payers(c.payers),
            last_paid=c.payments[0].posted.isoformat(), last_amount=_text(c.payments[0].debit),
            paid=_text(sum(paid, ZERO)), count=len(paid),
        )

    return CardsResponse(
        has_statements=any(not owner or a.owner_id == owner for a in book.accounts),
        range=range_dto(days, found.data_from), total=None if found.total is None else _text(found.total),
        cards=[card(n) for n in range(len(found.cards))],
        payers=payers(list(dict.fromkeys(i for c in found.cards for i in c.payers))),
        months=[
            CardMonthDto(
                month=f"{m.month:%Y-%m}", total=None if m.total is None else _text(m.total),
                by_card={str(n): _text(v) for n, v in m.by_card.items()},
                by_payer={i: _text(v) for i, v in m.by_payer.items()},
            )
            for m in found.months
        ],
        payments=[
            CardPaymentDto(
                txn_id=t.id, day=t.posted.isoformat(), amount=_text(t.debit), card_id=n, account=t.account.label,
                owner_label=labels[t.account.owner_id],
            )
            for t, n in found.payments
        ],
        gaps=[
            CardGapDto(account=a.label, owner_label=labels[a.owner_id], start=g.start.isoformat(), end=g.end.isoformat())
            for a, g in found.gaps
        ],
    )
