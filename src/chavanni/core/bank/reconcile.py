"""Does every investment have its bank payment, and every investment payment its record?

Investment movements come from the ledger (mutual funds, deposits, EPF withdrawals, dividends, PMS
accounts), the saved deposits to a US broker, and the saved transfers to a share broker. They are
matched with bank payments by exact amount only, then by reference, owner and nearest date inside a window. One
payment may cover several purchases and several payments one purchase, when the sum is exact. Equal
candidates are never chosen between: they are Ambiguous until a person links them. Last, a payment
the bank gives no reason for is matched by its amount and date alone, when that amount is unusual.

Nothing here changes the ledger. It reads and reports.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.analytics.contributions import _MOVED_RE, _is_new_money
from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import BankBook, Txn, unexplained
from chavanni.core.bank.broker_funds import TO_BROKER, load_broker_transfers
from chavanni.core.bank.narration import deposit_numbers, references
from chavanni.core.bank.pairing import exact_parts, pair_best
from chavanni.core.bank.providers import (
    DEPOSIT_NAME,
    DIVIDEND_NAME,
    MUTUAL_FUND_NAME,
    OTHER_NAME,
    PMS_NAME,
    PROVIDENT_NAME,
    house_of,
    house_paid,
)
from chavanni.core.bank.store import covers
from chavanni.core.broker_deposits import BrokerDeposit, BrokerDepositsError, load_broker_deposits
from chavanni.core.clock import indian_fy
from chavanni.core.ledger.asset_types import PMS, PROPERTY
from chavanni.core.ledger.cash import DEPOSIT_TDS_KEY, FIXED_DEPOSIT_KIND
from chavanni.core.ledger.engine import event_facts
from chavanni.core.ledger.fixed_deposits import deposit_terms
from chavanni.core.ledger.models import ZERO, Ledger, LedgerEvent
from chavanni.core.rounding import to_paisa

# In the detail of a property's record that a bank payment is behind.
PAID_BY_BANK = "paid_by_bank"

# (days the bank may be before the record, days it may be after). A purchase is recorded on its
# NAV date, after the money left; a redemption is recorded before the money arrives. Weekends and
# holidays stretch both.
WINDOWS: dict[tuple[str, str], tuple[int, int]] = {
    (cat.MUTUAL_FUNDS, cat.OUT): (7, 3),
    (cat.MUTUAL_FUNDS, cat.IN): (0, 10),
    (cat.US, cat.OUT): (5, 5),
    (cat.US, cat.IN): (3, 15),
    (cat.BROKER, cat.OUT): (4, 4),
    (cat.BROKER, cat.IN): (4, 5),
    (cat.DEPOSITS, cat.OUT): (3, 3),
    (cat.DEPOSITS, cat.IN): (3, 5),
    (cat.DIVIDENDS, cat.IN): (5, 100),
    # The passbook has the day a claim was settled; the bank gets the money within days.
    (cat.PROVIDENT, cat.IN): (3, 10),
    # A portfolio manager counts money from the day it can invest it, and sells before it pays out.
    (cat.OTHER_INVESTMENT, cat.OUT): (7, 7),
    (cat.OTHER_INVESTMENT, cat.IN): (3, 15),
}
# Without a reference, a payment by another member is taken as theirs only when the owner's own
# statements show they didn't pay, or when nobody else has this amount this near.
FAMILY_UNIQUE_DAYS = 45
# A payment this close to a record is pointed out, never matched: a record may hold stamp duty twice.
NEAR_MISS = Decimal("1")
# A US deposit's rupees may differ this much when its dollars agree: each side has its own rate.
RATE_MARGIN = Decimal("0.02")
TINY_CREDIT = Decimal("10")
# Part payments of one investment are at most this far apart.
PARTS_WITHIN_DAYS = 2
# An amount in whole rupees is unusual enough to match by itself from here up. One with paise always is.
LARGE_AMOUNT = Decimal("100000")
BY_AMOUNT = "Matched by amount and date: the bank's text doesn't say what this payment is for."

MATCHED = "matched"
MATCHED_FAMILY = "matched_family"
AMBIGUOUS = "ambiguous"
NO_PAYMENT = "no_payment"
NO_INVESTMENT = "no_investment"
NOT_CHECKABLE = "not_checkable"
STATUSES = (MATCHED, MATCHED_FAMILY, AMBIGUOUS, NO_PAYMENT, NO_INVESTMENT, NOT_CHECKABLE)

@dataclass(slots=True, eq=False)
class Movement:
    """One investment record that should have a bank payment."""

    # Stays the same when its file is imported again, so a link made by hand survives.
    key: str
    channel: str
    # Who the money went to, as Reconcile lists it.
    provider: str
    owner_id: str
    day: date
    # Out of the bank for a purchase or deposit, into it for a sale or withdrawal.
    direction: str
    amount: Decimal
    name: str
    refs: frozenset[str] = frozenset()
    usd: Decimal | None = None
    # What the bank may show instead: the amount with a tax it charged separately.
    other_amounts: tuple[Decimal, ...] = ()
    # A deposit's interest paid out, rather than its principal coming back.
    interest: bool = False


@dataclass(slots=True, eq=False)
class Payment:
    """One bank payment that looks like an investment; a forex deal and its taxes are one."""

    txns: list[Txn]
    channels: tuple[str, ...]
    provider: str
    amount: Decimal
    # GST and TCS the bank took in rows of their own.
    extra: Decimal = ZERO
    usd: Decimal | None = None
    # Set when this could be a loan's payment: only a deposit with this company makes it an investment.
    lender: str = ""
    # The payment itself; the matching reads it millions of times.
    first: Txn = field(init=False)

    def __post_init__(self) -> None:
        self.first = self.txns[0]

    @property
    def amounts(self) -> tuple[Decimal, ...]:
        return (self.amount, self.amount + self.extra) if self.extra else (self.amount,)

    @property
    def refs(self) -> frozenset[str]:
        return self.first.refs


@dataclass(slots=True)
class Item:
    """One line of the reconciliation: the records on one side and the payments on the other."""

    status: str
    channel: str
    owner_id: str
    direction: str
    day: date
    movements: list[Movement] = field(default_factory=list)
    payments: list[Payment] = field(default_factory=list)
    # auto, or user for a link made by hand.
    source: str = "auto"
    why: str = ""
    # Bank rows a person could link: equal candidates, or an unlabelled payment of this amount.
    candidate_txns: list[int] = field(default_factory=list)
    candidate_movements: list[str] = field(default_factory=list)
    # The amounts are within a rupee of each other.
    near: bool = False
    # Only another member's payment fits, and nothing proves it was for this.
    another_payer: bool = False

    @property
    def same_dollars(self) -> bool:
        """Matched dollar for dollar, with rupees as near as two exchange rates for one day are."""
        return (
            self.status in (MATCHED, MATCHED_FAMILY)
            and all(m.usd is not None for m in self.movements)
            and all(p.usd is not None for p in self.payments)
            and sum((m.usd or ZERO for m in self.movements), ZERO)
            == sum((p.usd or ZERO for p in self.payments), ZERO)
            and abs(self.difference) <= self.recorded * RATE_MARGIN
        )

    @property
    def tiny_credit(self) -> bool:
        """A few rupees from a clearing corporation: a rounding or interest payout, not a sale."""
        return (
            self.status == NO_INVESTMENT and self.channel == cat.MUTUAL_FUNDS
            and self.direction == cat.IN and self.amount < TINY_CREDIT and not self.near
        )

    @property
    def needs_attention(self) -> bool:
        """Whether a person, or something they import, could still settle this."""
        if self.status in (MATCHED, MATCHED_FAMILY):
            return bool(self.difference) and not self.same_dollars
        return self.status != NOT_CHECKABLE and not self.tiny_credit

    @property
    def recorded(self) -> Decimal:
        return sum((m.amount for m in self.movements), ZERO)

    @property
    def banked(self) -> Decimal:
        return sum((p.amount for p in self.payments), ZERO)

    @property
    def bank_extra(self) -> Decimal:
        """GST and TCS the bank took in rows of their own."""
        return sum((p.extra for p in self.payments), ZERO)

    @property
    def difference(self) -> Decimal:
        """Records less bank. ₹0 when they agree with or without GST, TCS or TDS."""
        paid = self.banked + self.bank_extra
        with_tax = sum((m.other_amounts[0] if m.other_amounts else m.amount for m in self.movements), ZERO)
        if {self.recorded, with_tax} & {self.banked, paid}:
            return ZERO
        return self.recorded - paid

    @property
    def amount(self) -> Decimal:
        return self.recorded or self.banked

    @property
    def provider(self) -> str:
        return self.movements[0].provider if self.movements else self.payments[0].provider

    @property
    def fy(self) -> str:
        return indian_fy(self.day)


@dataclass(slots=True)
class Reconciliation:
    items: list[Item] = field(default_factory=list)
    problems: tuple[str, ...] = ()

    def matched_categories(self) -> dict[int, str]:
        """The category of each bank payment that has its investment record."""
        return {
            t.id: _matched_category(i, p, t.direction)
            for i in self.items if i.status in (MATCHED, MATCHED_FAMILY)
            for p in i.payments for t in p.txns
        }


def _matched_category(item: Item, payment: Payment, direction: str) -> str:
    if item.channel == cat.DIVIDENDS:
        return "dividend"
    if direction == cat.OUT:
        return cat.INVESTMENTS
    # A group may hold both a deposit's interest and its principal: the amount says which this is.
    paid_out = [m for m in item.movements if payment.amount in (m.amount, *m.other_amounts)] or item.movements
    return "interest" if all(m.interest for m in paid_out) else cat.INVESTMENT_SOLD


# --- What was invested -----------------------------------------------------------------------


# Providers of what the ledger records. A fund purchase is one kind whichever app placed it.
_LEDGER_PROVIDERS = {
    cat.MUTUAL_FUNDS: MUTUAL_FUND_NAME,
    cat.DEPOSITS: DEPOSIT_NAME,
    cat.DIVIDENDS: DIVIDEND_NAME,
    cat.PROVIDENT: PROVIDENT_NAME,
    cat.OTHER_INVESTMENT: PMS_NAME,
}


def _provider_name(t: Txn) -> str:
    return t.provider.name if t.provider else OTHER_NAME


def _key(*parts: object) -> str:
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode()).hexdigest()[:24]


def _event_movement(ledger: Ledger, ev: LedgerEvent) -> Movement | None:
    account = ledger.accounts.get(ev.account_id)
    inst = ledger.instruments.get(ev.instrument_id)
    if (
        account is None or inst is None or ev.currency != "INR" or ev.native_currency
        or account.status == "superseded" or account.superseded_by is not None
    ):
        return None
    kind = inst.effective_kind
    if ev.event_type == "BUY" and kind == "mutual_fund":
        if not _is_new_money(ledger, ev, None, None) or not event_facts(ledger, ev).cost_known:
            return None
        channel, direction, amount = cat.MUTUAL_FUNDS, cat.OUT, ev.amount + ev.fees
    elif ev.event_type == "SELL" and kind == "mutual_fund":
        text = str(ev.detail.get("description") or "")
        if ev.detail.get("merger") or _MOVED_RE.search(text):
            return None
        channel, direction, amount = cat.MUTUAL_FUNDS, cat.IN, ev.amount - ev.fees
    elif ev.event_type in ("CONTRIBUTION", "WITHDRAWAL") and kind in (FIXED_DEPOSIT_KIND, "ppf"):
        # INTEREST stays inside the deposit. Paid out, it has a WITHDRAWAL of its own.
        channel = cat.DEPOSITS
        direction = cat.OUT if ev.event_type == "CONTRIBUTION" else cat.IN
        amount = ev.amount
    elif ev.event_type == "WITHDRAWAL" and kind == "epf":
        # An employer pays contributions out of the salary, so they never cross the bank.
        channel, direction, amount = cat.PROVIDENT, cat.IN, ev.amount
    elif ev.event_type in ("BUY", "SELL") and inst.asset_type == PMS:
        buying = ev.event_type == "BUY"
        if buying and not event_facts(ledger, ev).cost_known:
            return None
        channel, direction = cat.OTHER_INVESTMENT, cat.OUT if buying else cat.IN
        amount = ev.amount + ev.fees if buying else ev.amount - ev.fees
    elif ev.event_type in ("BUY", "SELL", "INTEREST") and inst.asset_type == PROPERTY and ev.detail.get(PAID_BY_BANK):
        # Money placed with a builder. Cash or a loan can pay for a property too, so its record says which this is.
        buying = ev.event_type == "BUY"
        channel, direction = cat.DEPOSITS, cat.OUT if buying else cat.IN
        amount = ev.amount + ev.fees if buying else ev.amount - ev.fees
    elif ev.event_type == "DIVIDEND":
        channel, direction, amount = cat.DIVIDENDS, cat.IN, ev.amount
    else:
        return None  # Shares settle against the broker's balance, never the bank.
    owner = ledger.pans.get(account.owner_pan) if account.owner_pan else None
    if amount <= ZERO or owner is None:
        return None
    tds = ev.detail.get(DEPOSIT_TDS_KEY)
    refs = references(str(ev.detail.get("description") or ""), "")
    if channel == cat.DEPOSITS:
        refs = references(deposit_terms(inst.metadata).get("reference", ""), "")
    return Movement(
        key="ev:" + _key(ev.source_kind, account.institution, account.external_id, ev.dedup_key, ev.occurrence_index),
        channel=channel,
        provider=_LEDGER_PROVIDERS[channel],
        owner_id=str(owner.pan_id),
        day=ev.trade_date,
        direction=direction,
        amount=to_paisa(amount),
        name=inst.name,
        refs=refs,
        other_amounts=(to_paisa(amount - Decimal(str(tds))),) if tds else (),
        interest=ev.event_type == "INTEREST",
    )


def deposit_keys(deposits: Iterable[BrokerDeposit]) -> list[str]:
    """The `Movement.key` of each saved transfer to or from a US broker; equal ones are numbered."""
    twins: dict[object, int] = defaultdict(int)
    keys: list[str] = []
    for d in deposits:
        same = d.same_transfer_key()
        keys.append("us:" + _key(*same, twins[same]))
        twins[same] += 1
    return keys


def ledger_movements(ledger: Ledger) -> Iterator[tuple[LedgerEvent, Movement]]:
    """Each record in the ledger that has a bank side, with the movement it is."""
    # Interest a deposit paid out is recorded as earned and withdrawn on one day.
    earned = Counter(
        (ev.account_id, ev.instrument_id, ev.trade_date, ev.amount)
        for ev in ledger.events if ev.event_type == "INTEREST"
    )
    for ev in ledger.events:
        movement = _event_movement(ledger, ev)
        if movement is None:
            continue
        payout = (ev.account_id, ev.instrument_id, ev.trade_date, ev.amount)
        if ev.event_type == "WITHDRAWAL" and earned[payout]:
            earned[payout] -= 1
            movement.interest = True
        yield ev, movement


def load_movements(conn: sqlite3.Connection, ledger: Ledger) -> tuple[list[Movement], tuple[str, ...]]:
    """Every investment movement that has a bank side, and what kept some from being read."""
    found = [movement for _event, movement in ledger_movements(ledger)]
    problems: tuple[str, ...] = ()
    try:
        deposits = load_broker_deposits(conn)
    except BrokerDepositsError as exc:
        deposits, problems = (), exc.problems
    for d, key in zip(deposits, deposit_keys(deposits), strict=True):
        found.append(
            Movement(
                key=key,
                channel=cat.US,
                provider=d.broker,
                owner_id=d.owner_id,
                day=d.paid_on,
                direction=cat.IN if d.is_withdrawal else cat.OUT,
                amount=to_paisa(d.amount_inr),
                name=f"{d.broker} {'withdrawal' if d.is_withdrawal else 'deposit'}",
                usd=d.usd,
                other_amounts=(to_paisa(d.amount_inr + d.gst_inr),) if d.gst_inr else (),
            )
        )
    for t in load_broker_transfers(conn):
        going_in = t.direction == TO_BROKER
        found.append(
            Movement(
                key="br:" + _key(t.owner_id, t.broker, t.paid_on, t.amount, t.direction, t.reference, t.occurrence),
                channel=cat.BROKER,
                provider=t.broker,
                owner_id=t.owner_id,
                day=t.paid_on,
                direction=cat.OUT if going_in else cat.IN,
                amount=t.amount,
                name=f"{t.broker}: {'money added' if going_in else 'money withdrawn'}",
                refs=references(t.reference, ""),
            )
        )
    return sorted(found, key=lambda m: (m.day, m.key)), problems


# --- What the bank shows ---------------------------------------------------------------------

_DEAL_RE = re.compile(r"\b(\d{6}BTT\d{5})\b")
_DEAL_USD_RE = re.compile(r"USD\s?([\d.]+)@")
_INVESTED = (cat.INVESTMENTS, cat.INVESTMENT_SOLD, "dividend")


def investment_payments(book: BankBook) -> list[Payment]:
    """Bank rows that name a fund, broker, clearing corporation, deposit or forex deal."""
    deals: dict[tuple[int, str], list[Txn]] = defaultdict(list)
    payments: list[Payment] = []
    for t in book.txns:
        chosen = book.choices.get(t.id) or book.rules.get((t.party.payee, t.direction))
        if t.pair_id is not None or t.other_owner or t.amount <= cat.TEST_PAYMENT_MAX:
            continue
        claimed = chosen in _INVESTED
        # Interest is what a deposit pays, so calling a payment that doesn't rule a deposit out.
        may_be_interest = (
            chosen == "interest" and t.provider is not None and t.provider.channels == (cat.DEPOSITS,)
        )
        if chosen and not claimed and not may_be_interest:
            continue
        # The whole row is matched, unless the person said that no part of it is an investment.
        if t.id in book.splits and not any(p.category in _INVESTED for p in book.splits[t.id]):
            continue
        if deal := _DEAL_RE.search(t.narration):
            deals[(t.account.id, deal[1])].append(t)
        elif t.channels:
            payments.append(Payment([t], t.channels, _provider_name(t), t.amount))
        elif t.provider is not None:
            lender = "" if claimed else t.provider.name
            payments.append(Payment([t], t.provider.channels, t.provider.name, t.amount, lender=lender))
        elif chosen:
            payments.append(Payment([t], (cat.OTHER_INVESTMENT,), _provider_name(t), t.amount))
    for rows in deals.values():
        rows.sort(key=lambda t: (_DEAL_USD_RE.search(t.narration) is None, t.posted, t.id))
        usd = _DEAL_USD_RE.search(rows[0].narration)
        payments.append(
            Payment(
                rows, (cat.US,), _provider_name(rows[0]), rows[0].amount,
                extra=sum((t.amount for t in rows[1:]), ZERO),
                usd=Decimal(usd[1]) if usd else None,
            )
        )
    return sorted(payments, key=lambda p: (p.first.posted, p.first.id))


# --- Matching --------------------------------------------------------------------------------


class _Matcher:
    def __init__(
        self, book: BankBook, movements: list[Movement], payments: list[Payment],
        rejected: set[tuple[int, str]],
    ) -> None:
        self.book = book
        self.movements = movements
        self.payments = payments
        self.rejected = rejected
        # Only a number on both sides tells equal items apart. Banks number every payment, and
        # records also hold others, such as an adviser's registration.
        self.shared_refs = frozenset().union(*(p.refs for p in payments)) & frozenset().union(
            *(m.refs for m in movements)
        )
        self.days_by_amount: dict[tuple[str, Decimal], list[date]] = defaultdict(list)
        for m in movements:
            self.days_by_amount[("record", m.amount)].append(m.day)
        for p in payments:
            self.days_by_amount[("bank", p.amount)].append(p.first.posted)
        # The days of payments that name a fund house, by house, direction and amount.
        self.named_days: dict[tuple[str | None, str, Decimal], list[date]] = defaultdict(list)
        for p in payments:
            if house := house_paid(p.first.narration):
                self.named_days[(house, p.first.direction, p.amount)].append(p.first.posted)
        self.found: list[tuple[list[Movement], list[Payment]]] = []
        self.all_movements = movements
        # Payments matched by amount and date alone.
        self.guessed: set[int] = set()
        # Whether a payment to an app may now be for a deposit: only once funds and US are matched.
        self.last_resorts = False
        # Payment -> whether its payer has a record of nearly this amount, until one is taken.
        self.payer_has_near: dict[Payment, bool] = {}

    def in_window(self, m: Movement, p: Payment) -> bool:
        if m.channel not in p.channels or m.direction != p.first.direction:
            return False
        before, after = WINDOWS[(m.channel, m.direction)]
        if not -before <= (p.first.posted - m.day).days <= after:
            return False
        # A payment to one share broker is never a deposit with another.
        if m.channel == cat.BROKER and m.provider.casefold() != p.provider.casefold():
            return False
        # Money for a portfolio manager is the holder's own, and never pays NPS, which is also "other".
        if m.channel == cat.OTHER_INVESTMENT and (
            p.first.account.owner_id != m.owner_id or p.provider not in (m.provider, OTHER_NAME)
        ):
            return False
        if (p.first.id, m.key) in self.rejected:
            return False
        if m.channel == cat.MUTUAL_FUNDS and _another_house(m, p):
            return False
        if p.lender and not _names(m.name, p.lender):
            return False  # A deposit with someone else.
        if _last_resort(m, p) and (m.direction != cat.OUT or not self.last_resorts):
            return False
        if m.channel == cat.DEPOSITS and m.refs:
            printed = deposit_numbers(p.first.narration)
            if printed and not printed & m.refs:
                return False  # The bank names another deposit.
        return True

    def trusted(self, m: Movement, p: Payment) -> bool:
        """Whether this pair may be made without asking, as far as who paid goes."""
        if p.first.account.owner_id == m.owner_id or m.refs & p.refs:
            return True
        near = self.payer_has_near.get(p)
        if near is None:
            payer = p.first.account.owner_id
            near = self.payer_has_near[p] = any(
                o.owner_id == payer and self.near_miss(o, p) for o in self.movements
            )
        if near:
            return False
        if _covered(self.book, m.owner_id, *_window(m)):
            return True
        return all(
            sum(abs((day - m.day).days) <= FAMILY_UNIQUE_DAYS for day in self.days_by_amount[key]) <= 1
            for key in (("record", m.amount), ("bank", m.amount))
        )

    def near_miss(self, m: Movement, p: Payment) -> bool:
        return self.in_window(m, p) and ZERO < abs(m.amount - p.amount) <= NEAR_MISS

    def may_pair(self, m: Movement, p: Payment) -> bool:
        return self.in_window(m, p) and self.trusted(m, p)

    def same_amount(self, m: Movement, p: Payment) -> bool:
        if m.usd is not None and p.usd is not None:
            return m.usd == p.usd
        return bool({m.amount, *m.other_amounts} & set(p.amounts))

    def rank(self, m: Movement, p: Payment) -> tuple[int, ...] | None:
        if not self.in_window(m, p) or not self.same_amount(m, p):
            return None
        days = (p.first.posted - m.day).days
        # Money leaves before a purchase is recorded and arrives after a sale is.
        wrong_side = days > 0 if m.direction == cat.OUT else days < 0
        return (
            0 if m.refs & p.refs else 1,
            0 if p.first.account.owner_id == m.owner_id else 1,
            p.channels.index(m.channel),
            int(wrong_side),
            abs(days),
        )

    def take(self, movements: Sequence[Movement], payments: Sequence[Payment]) -> None:
        self.found.append((list(movements), list(payments)))
        gone_m, gone_p = {id(m) for m in movements}, {id(p) for p in payments}
        self.movements = [m for m in self.movements if id(m) not in gone_m]
        self.payments = [p for p in self.payments if id(p) not in gone_p]
        self.payer_has_near.clear()

    def one_to_one(
        self, allowed: Callable[[tuple[int, ...]], bool], without: Collection[int] = ()
    ) -> None:
        by_day: dict[date, list[int]] = defaultdict(list)
        for j, p in enumerate(self.payments):
            by_day[p.first.posted].append(j)

        def near(m: Movement) -> Iterable[int]:
            before, after = WINDOWS[(m.channel, m.direction)]
            for shift in range(-before, after + 1):
                yield from by_day.get(m.day + timedelta(days=shift), ())

        def rank(m: Movement, p: Payment) -> tuple[int, ...] | None:
            if id(p) in without:
                return None
            score = self.rank(m, p)
            return score if score is not None and allowed(score) and self.trusted(m, p) else None

        movements, payments = self.movements, self.payments
        pairs = pair_best(
            movements, payments, rank, twin_left=self.twin_movement, twin_right=self.twin_payment, near=near
        )
        for lefts, rights in pairs:
            self.take([movements[i] for i in lefts], [payments[j] for j in rights])

    def whole_days(self, *, own: bool) -> None:
        """All of a day's payments from one account for all of a day's purchases, if equal.

        With `own`, only from the owner's account; without, from anyone's and for the whole family.
        """
        days: dict[tuple[object, ...], list[Movement]] = defaultdict(list)
        for m in self.movements:
            days[(m.channel, m.direction, m.day)].append(m)
        for (_channel, direction, _day), group in days.items():
            start, end = _window(group[0])
            by_owner: dict[str, list[Movement]] = defaultdict(list)
            for m in group:
                by_owner[m.owner_id].append(m)
            for wanted in ([group] if len(by_owner) > 1 and not own else []) + list(by_owner.values()):
                if any(m not in self.movements for m in wanted):
                    continue
                paid: dict[tuple[int, date], list[Payment]] = defaultdict(list)
                for p in self.payments:
                    if (
                        p.channels[0] == wanted[0].channel
                        and p.first.direction == direction
                        and start <= p.first.posted <= end
                        and (not own or p.first.account.owner_id == wanted[0].owner_id)
                        and all(self.may_pair(m, p) for m in wanted)
                    ):
                        paid[(p.first.account.id, p.first.posted)].append(p)
                total = sum((m.amount for m in wanted), ZERO)
                equal = [
                    ps for ps in paid.values() if sum((p.amount for p in ps), ZERO) == total
                    and (len(by_owner) == 1 or sorted(p.amount for p in ps) == sorted(m.amount for m in wanted))
                ]
                same_day = [ps for ps in equal if ps[0].first.posted == wanted[0].day] or equal
                theirs = [ps for ps in same_day if ps[0].first.account.owner_id == wanted[0].owner_id]
                best = theirs or same_day
                if len(best) == 1 and len(best[0]) + len(wanted) > 2:
                    self.take(wanted, best[0])

    def sums(self) -> None:
        """One purchase paid in parts, then one payment for several purchases of one day."""
        for m in list(self.movements):
            near = [p for p in self.payments if p.amount < m.amount and self.may_pair(m, p)]
            for account in dict.fromkeys(p.first.account.id for p in near):
                mine = [p for p in near if p.first.account.id == account]
                parts = exact_parts(
                    mine, lambda ps, m=m: _close(ps) and sum((p.amount for p in ps), ZERO) == m.amount,
                    self.twin_payment,
                )
                if parts:
                    self.take([m], parts)
                    break
        for p in list(self.payments):
            near = [m for m in self.movements if m.amount < p.amount and self.may_pair(m, p)]
            groups: dict[tuple[str, date], list[Movement]] = defaultdict(list)
            for m in near:
                groups[(m.owner_id, m.day)].append(m)
            sets = [
                parts for ms in groups.values()
                if (parts := exact_parts(
                    ms, lambda chosen, p=p: sum((m.amount for m in chosen), ZERO) == p.amount,
                    self.twin_movement,
                ))
            ]
            if len(sets) == 1:
                self.take(sets[0], [p])

    def run(self) -> None:
        self.one_to_one(lambda r: r[0] == 0)
        self.one_to_one(lambda r: r[1] == 0 and r[4] == 0)
        self.whole_days(own=True)
        self.sums_same_day()
        self.one_to_one(lambda r: r[1] == 0)
        # Only now another member's payments: a person's own exact payment comes first.
        self.whole_days(own=False)
        self.sums()
        self.one_to_one(lambda _r: True)
        self.sums()
        self.equal_groups()
        self.closed_groups()
        self.app_deposits()

    def app_deposits(self) -> None:
        """A payment to an app that also sells deposits, when no fund or US record fits it."""
        fits_better = {
            id(p) for p in self.payments if any(self.rank(m, p) is not None for m in self.movements)
        }
        self.last_resorts = True
        self.payer_has_near.clear()
        self.one_to_one(lambda _r: True, without=fits_better)

    def twin_movement(self, m: Movement) -> tuple[object, ...]:
        # Two funds bought for the same amount on one day are paid by two equal debits: either way
        # of pairing them gives the same figures.
        return (
            m.channel, m.provider, m.owner_id, m.day, m.direction, m.amount, m.usd,
            m.refs & self.shared_refs, self.named_house(m),
        )

    def named_house(self, m: Movement) -> str | None:
        """The fund's house, when a payment that could be for it names that house."""
        house = house_of(m.name) if m.channel == cat.MUTUAL_FUNDS else None
        start, end = _window(m)
        paid = self.named_days.get((house, m.direction, m.amount), ())
        return house if any(start <= day <= end for day in paid) else None

    def twin_payment(self, p: Payment) -> tuple[object, ...]:
        return (
            p.first.account.id, p.first.posted, p.first.direction, p.amount, p.extra, p.usd,
            p.channels, p.provider, p.lender, p.refs & self.shared_refs, house_paid(p.first.narration),
        )

    def equal_groups(self) -> None:
        """As many equal payments as equal records, where each could be for any: all of them match.

        Which paid for which stays unknown, and the figures are the same either way. One more or one
        fewer on either side, or a pair that can't be, and the whole group stays Ambiguous.
        """
        groups: dict[tuple[object, ...], list[Movement]] = defaultdict(list)
        for m in self.movements:
            if m.usd is None and not m.other_amounts:
                groups[(m.channel, m.provider, m.owner_id, m.direction, m.amount)].append(m)
        for (*_, amount), wanted in groups.items():
            equal = [p for p in self.payments if p.amount == amount and not p.extra]
            left = list(wanted)
            while left:
                ms, ps = [left.pop(0)], []
                # Everything that one of the group could pair with belongs to the group.
                grew = True
                while grew:
                    more_p = [p for p in equal if p not in ps and any(self.may_pair(m, p) for m in ms)]
                    ps += more_p
                    more_m = [m for m in left if any(self.may_pair(m, p) for p in ps)]
                    ms += more_m
                    left = [m for m in left if m not in more_m]
                    grew = bool(more_p or more_m)
                if len(ms) == len(ps) > 1 and all(self.may_pair(m, p) for m in ms for p in ps):
                    self.take(ms, ps)

    def closed_groups(self) -> None:
        """A day's payments for purchases recorded over the next days, when nothing else fits either.

        Five debits of ₹2,000 may buy four funds at ₹2,500. They match only as a whole: every open
        record these payments could be for, every open payment those records could have, and equal sums.
        A payment that names its fund house is for one fund, so it is never part of such a group.
        """
        mixed = [
            p for p in self.payments
            if p.channels[0] == cat.MUTUAL_FUNDS and p.first.direction == cat.OUT and not p.extra
            and house_paid(p.first.narration) is None
        ]
        paid: dict[tuple[object, ...], list[Payment]] = defaultdict(list)
        for p in mixed:
            paid[(p.first.account.id, p.first.posted)].append(p)
        for ps in paid.values():
            owner = ps[0].first.account.owner_id
            ms = [
                m for m in self.movements
                if m.owner_id == owner and any(self.in_window(m, p) for p in ps)
            ]
            if (
                not ms or len(ms) + len(ps) <= 2
                or (max(m.day for m in ms) - min(m.day for m in ms)).days > PARTS_WITHIN_DAYS
                or sum((m.amount for m in ms), ZERO) != sum((p.amount for p in ps), ZERO)
                or not all(self.in_window(m, p) for m in ms for p in ps)
                or any(p not in ps and any(self.in_window(m, p) for m in ms) for p in mixed)
            ):
                continue
            self.take(ms, ps)

    def by_amount(self, rows: Sequence[Txn]) -> None:
        """Pair a payment the bank doesn't explain with the one record of exactly that amount.

        `rows` are the unexplained ones. An amount with paise must have no equal still open on
        either side; one in whole rupees must be large, be the only one at all, and name nobody.
        """
        pairs: list[tuple[Movement, Payment]] = []
        for m in self.movements:
            start, end = _window(m)
            mine = [
                Payment([t], (m.channel,), m.provider, t.amount) for t in rows
                if t.account.owner_id == m.owner_id and t.direction == m.direction
                and start <= t.posted <= end and t.amount in (m.amount, *m.other_amounts)
            ]
            if len(mine) == 1 and self.in_window(m, mine[0]) and self.unusual(m, mine[0].first):
                pairs.append((m, mine[0]))
        times: dict[int, int] = defaultdict(int)
        for _, p in pairs:
            times[p.first.id] += 1
        for m, p in pairs:
            if times[p.first.id] == 1:
                self.take([m], [p])
                self.guessed.add(id(p))

    def unusual(self, m: Movement, t: Txn) -> bool:
        if m.channel == cat.DIVIDENDS and not _names(t.narration, m.name):
            return False  # Small amounts that may arrive months later need the company's name too.
        whole = t.amount == t.amount.to_integral_value()
        if whole and (t.amount < LARGE_AMOUNT or t.party.name):
            return False
        before, after = WINDOWS[(m.channel, m.direction)]
        reach = before + after
        records = self.all_movements if whole else self.movements
        paid = {id(x) for p in self.payments for x in p.txns}
        return not any(
            o is not m and o.direction == m.direction and t.amount in (o.amount, *o.other_amounts)
            and (whole or o.owner_id == m.owner_id) and abs((o.day - m.day).days) <= reach
            for o in records
        ) and not any(
            o is not t and o.direction == t.direction and o.amount == t.amount
            and o.account.owner_id == m.owner_id and abs((o.posted - m.day).days) <= reach
            and (whole or id(o) in paid)
            for o in self.book.txns
        )

    def sums_same_day(self) -> None:
        """Parts paid on the very day come before a single payment some days away."""
        for m in list(self.movements):
            mine = [
                p for p in self.payments
                if self.in_window(m, p) and p.first.posted == m.day and p.amount < m.amount
                and p.first.account.owner_id == m.owner_id
            ]
            parts = exact_parts(
                mine, lambda ps, m=m: sum((p.amount for p in ps), ZERO) == m.amount, self.twin_payment
            )
            if parts:
                self.take([m], parts)


def _another_house(m: Movement, p: Payment) -> bool:
    """Whether the payment names a fund house, and this is another one's fund."""
    named = house_paid(p.first.narration)
    if named is None:
        return False
    house = house_of(m.name)
    return house is not None and house != named


def _last_resort(m: Movement, p: Payment) -> bool:
    """Whether this is a deposit and a payment to an app that is more often for something else."""
    return m.channel == cat.DEPOSITS and p.channels[0] != cat.DEPOSITS


def _names(narration: str, company: str) -> bool:
    """Whether a text holds the start of a company's name, spaced or not."""
    key = re.sub(r"[^A-Z0-9]", "", re.sub(r"\b(?:LTD|LIMITED)\b", "", company.upper()))[:8]
    return len(key) >= 3 and key in re.sub(r"[^A-Z0-9]", "", narration.upper())


def _close(payments: Sequence[Payment]) -> bool:
    days = [p.first.posted for p in payments]
    return (max(days) - min(days)).days <= PARTS_WITHIN_DAYS


def reconcile(conn: sqlite3.Connection, ledger: Ledger, book: BankBook) -> Reconciliation:
    """Match everything, then say for each item where it stands."""
    movements, problems = load_movements(conn, ledger)
    payments = investment_payments(book)
    result = Reconciliation(problems=problems)
    links = conn.execute("SELECT txn_id, movement, link_group, state FROM bank_links").fetchall()
    rejected = {(int(r[0]), str(r[1])) for r in links if r[3] == "rejected"}
    movements, payments = _apply_links(result, book, movements, payments, links)

    matcher = _Matcher(book, movements, payments, rejected)
    matcher.run()
    linked = {t.id for i in result.items for p in i.payments for t in p.txns}
    # One that names a company is explained as far as it can be: by that company's records.
    matcher.by_amount([t for t in unexplained(book) if t.id not in linked and t.provider is None])
    for ms, ps in matcher.found:
        _add_match(result, ms, ps, "auto", BY_AMOUNT if id(ps[0]) in matcher.guessed else "")
    _add_open(result, book, matcher, conn)
    result.items.sort(key=lambda i: (-i.amount, i.day))
    return result


def _apply_links(
    result: Reconciliation, book: BankBook, movements: list[Movement], payments: list[Payment],
    links: Sequence[sqlite3.Row],
) -> tuple[list[Movement], list[Payment]]:
    by_key = {m.key: m for m in movements}
    by_txn = {t.id: p for p in payments for t in p.txns}
    txns = book.by_id()
    groups: dict[str, tuple[dict[str, Movement], dict[int, Payment]]] = {}
    for txn_id, key, group, state in links:
        if state != "linked" or key not in by_key or txn_id not in txns:
            continue
        ms, ps = groups.setdefault(group, ({}, {}))
        ms[key] = by_key[key]
        payment = by_txn.get(txn_id) or Payment(
            [txns[txn_id]], (by_key[key].channel,), by_key[key].provider, txns[txn_id].amount
        )
        ps[payment.first.id] = payment
    used_m = {k for ms, _ in groups.values() for k in ms}
    used_p = {k for _, ps in groups.values() for k in ps}
    for ms, ps in groups.values():
        _add_match(result, list(ms.values()), list(ps.values()), "user")
    return (
        [m for m in movements if m.key not in used_m],
        [p for p in payments if p.first.id not in used_p],
    )


def _add_match(
    result: Reconciliation, ms: list[Movement], ps: list[Payment], source: str, why: str = ""
) -> None:
    """One item per owner when each record has an equal payment, else one for the whole group."""
    owners = dict.fromkeys(m.owner_id for m in ms)
    if len(owners) > 1:
        left = list(ps)
        shares: dict[str, list[Payment]] = defaultdict(list)
        for m in ms:
            equal = next((p for p in left if p.amount == m.amount), None)
            if equal is not None:
                left.remove(equal)
                shares[m.owner_id].append(equal)
        if not left and sum(len(share) for share in shares.values()) == len(ms):
            for owner in owners:
                _add_match(result, [m for m in ms if m.owner_id == owner], shares[owner], source)
            return
    payer = {p.first.account.owner_id for p in ps}
    first = min(ms, key=lambda m: m.day)
    result.items.append(
        Item(
            status=MATCHED if payer <= {first.owner_id} else MATCHED_FAMILY,
            channel=first.channel, owner_id=first.owner_id, direction=first.direction, day=first.day,
            movements=ms, payments=ps, source=source, why=why,
        )
    )


def _window(m: Movement) -> tuple[date, date]:
    before, after = WINDOWS[(m.channel, m.direction)]
    return m.day - timedelta(days=before), m.day + timedelta(days=after)


def _covered(book: BankBook, owner_id: str, start: date, end: date) -> bool:
    ids = {a.id for a in book.accounts if a.owner_id == owner_id}
    return covers(book.coverage, ids, start, end)


def _mark_ambiguous(item: Item, matcher: _Matcher, pairs: list[tuple[Movement, Payment]]) -> None:
    item.status = AMBIGUOUS
    item.another_payer = not any(matcher.trusted(m, p) for m, p in pairs)
    item.why = (
        "Another member may have paid for this. The amount and dates fit, but nothing proves it."
        if item.another_payer else "More than one payment and record fit equally well."
    )


def _why_near(channel: str) -> str:
    if channel == cat.DIVIDENDS:
        return "Some companies pay a dividend in whole rupees."
    return "The record may count stamp duty twice."


def _add_open(result: Reconciliation, book: BankBook, matcher: _Matcher, conn: sqlite3.Connection) -> None:
    unlabelled: dict[tuple[str, Decimal], list[Txn]] = defaultdict(list)
    for t in book.txns:
        if not t.channels and t.pair_id is None and not t.other_owner and t.id not in book.choices and t.id not in book.splits:
            unlabelled[(t.direction, t.amount)].append(t)
    for m in matcher.movements:
        rivals = [p for p in matcher.payments if matcher.rank(m, p) is not None]
        start, end = _window(m)
        near = [p for p in matcher.payments if matcher.near_miss(m, p)]
        item = Item(NO_PAYMENT, m.channel, m.owner_id, m.direction, m.day, movements=[m])
        if rivals:
            _mark_ambiguous(item, matcher, [(m, p) for p in rivals])
            item.candidate_txns = [p.first.id for p in rivals]
        elif near:
            item.near = True
            item.why = (
                "The bank shows a slightly different amount. "
                + _why_near(m.channel)
            )
            item.candidate_txns = [p.first.id for p in near]
        elif not _covered(book, m.owner_id, start, end):
            item.status = NOT_CHECKABLE
            item.why = "No bank statement covers this person around this date."
        else:
            item.why = "The bank statement for these dates has no payment of this amount."
        if not item.candidate_txns:
            item.candidate_txns = [
                t.id for t in unlabelled[(m.direction, m.amount)] if start <= t.posted <= end
            ]
        result.items.append(item)
    broker_days = conn.execute(
        "SELECT broker, min(period_from), max(period_to) FROM bank_broker_statements GROUP BY owner_id, broker"
    ).fetchall()
    for p in matcher.payments:
        rivals_m = [m for m in matcher.movements if matcher.rank(m, p) is not None]
        if p.lender and not rivals_m:
            continue  # Perhaps a loan's payment, so nothing says an investment is missing.
        t = p.first
        item = Item(NO_INVESTMENT, p.channels[0], t.account.owner_id, t.direction, t.posted, payments=[p])
        if rivals_m:
            item.channel = rivals_m[0].channel
            _mark_ambiguous(item, matcher, [(m, p) for m in rivals_m])
            item.candidate_movements = [m.key for m in rivals_m]
        elif near_m := [m for m in matcher.movements if matcher.near_miss(m, p)]:
            item.near = True
            item.why = "A record has a slightly different amount. " + _why_near(near_m[0].channel)
            item.candidate_movements = [m.key for m in near_m]
        elif item.channel == cat.BROKER and not any(
            str(r[0]).casefold() == p.provider.casefold() and r[1] <= t.posted.isoformat() <= r[2]
            for r in broker_days
        ):
            item.status = NOT_CHECKABLE
            item.why = "No funds statement from the broker covers this date."
        elif item.channel in (cat.DEPOSITS, cat.PROVIDENT, cat.OTHER_INVESTMENT):
            item.why = "This investment isn't in your records."
        else:
            item.why = "No investment record has this amount around this date."
        result.items.append(item)


