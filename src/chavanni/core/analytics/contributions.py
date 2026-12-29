"""New money put in, split into SIP instalments and lump sums.

Mutual fund purchases come from the ledger, deposits to a US broker from the saved list in
`core/broker_deposits.py`. They come from different bank payments, so `new_money` can add them. US
purchases are never added: the deposits paid for them. Nothing here feeds net worth or invested
capital, which is only the cost of what is still held.

An instalment is one that its own record calls a SIP, or one of at least three equal amounts paid
at regular dates. The second kind is an estimate and is also counted on its own.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from chavanni.core.analytics.date_range import DateRange
from chavanni.core.broker_deposits import KIND_LUMP_SUM, KIND_SIP, BrokerDeposit
from chavanni.core.ledger.engine import event_facts
from chavanni.core.ledger.models import US_MONEY_BUCKETS, ZERO, Ledger, LedgerEvent
from chavanni.core.ledger.quality import is_bonus_credit
from chavanni.core.pans import pan_id_for
from chavanni.core.rounding import to_paisa

SIP_PATTERN = "sip_pattern"

# Equal amounts on this many dates, none further apart than this, are taken as a SIP. A monthly
# date can slip by a week over a holiday.
MIN_RUN_DATES = 3
MAX_RUN_GAP_DAYS = 38
# Stamp duty moves an instalment by a few paise or rupees, so amounts are compared to the nearest ₹10.
_AMOUNT_STEP = Decimal("10")

_SIP_RE = re.compile(
    r"\bsip\b|\bsys(?:tematic|\.)?[\s-]*(?:investment|purchase)\b", re.IGNORECASE
)
_NOT_SIP_RE = re.compile(
    r"cancel|reject|dishono|bounce|revers|\bs[tw]p\b|systematic\s+(?:transfer|withdrawal)",
    re.IGNORECASE,
)
# Money moved from another fund, whatever the row's type says.
_MOVED_RE = re.compile(r"\bstp\b|systematic\s+transfer", re.IGNORECASE)


@dataclass(slots=True)
class Split:
    """Totals of one person (or everyone). The SIP and lump sum parts always add up to `total`."""

    sip: Decimal = ZERO
    sip_by_pattern: Decimal = ZERO
    lump_sum: Decimal = ZERO
    sip_count: int = 0
    sip_by_pattern_count: int = 0
    lump_sum_count: int = 0
    # Payments with no known amount. They are in no figure above.
    unknown_count: int = 0

    @property
    def total(self) -> Decimal:
        return self.sip + self.lump_sum

    @property
    def sip_pct(self) -> Decimal | None:
        """The SIP part to one decimal; None when a part or the total isn't known."""
        if self.total <= ZERO or (self.unknown_count and not (self.sip_count and self.lump_sum_count)):
            return None
        return (self.sip / self.total * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    def add(self, amount: Decimal, how: str) -> None:
        if how == KIND_LUMP_SUM:
            self.lump_sum += amount
            self.lump_sum_count += 1
            return
        self.sip += amount
        self.sip_count += 1
        if how == SIP_PATTERN:
            self.sip_by_pattern += amount
            self.sip_by_pattern_count += 1


@dataclass(slots=True)
class DepositSplit:
    inr: Split = field(default_factory=Split)
    usd: Split = field(default_factory=Split)
    gst_inr: Decimal = ZERO
    gst_unknown_count: int = 0

    def add(self, deposit: BrokerDeposit, how: str) -> None:
        self.inr.add(to_paisa(deposit.amount_inr), how)
        if deposit.usd is None:
            self.usd.unknown_count += 1
        else:
            self.usd.add(to_paisa(deposit.usd), how)
        if deposit.gst_inr is None:
            self.gst_unknown_count += 1
        else:
            self.gst_inr += to_paisa(deposit.gst_inr)


@dataclass(frozen=True, slots=True)
class _Payment:
    paid_on: date
    # Who paid and into what: only payments with the same one can form a run.
    series: Hashable
    amount: Decimal
    # KIND_SIP or KIND_LUMP_SUM when the record says so.
    stated: str | None


def is_marked_sip(description: object) -> bool:
    """Whether a statement's own words call a purchase a SIP instalment."""
    text = str(description or "")
    return bool(_SIP_RE.search(text)) and not _NOT_SIP_RE.search(text)


def _classify(payments: list[_Payment]) -> list[str]:
    """How each payment was made, in the order given."""

    def key(p: _Payment) -> tuple[Hashable, Decimal]:
        return p.series, (p.amount / _AMOUNT_STEP).quantize(Decimal(1), rounding=ROUND_HALF_UP)

    dates: dict[tuple[Hashable, Decimal], set[date]] = defaultdict(set)
    for p in payments:
        if p.stated != KIND_LUMP_SUM:
            dates[key(p)].add(p.paid_on)
    regular = {k: _dates_in_runs(days) for k, days in dates.items()}
    return [
        p.stated or (SIP_PATTERN if p.paid_on in regular[key(p)] else KIND_LUMP_SUM) for p in payments
    ]


def _dates_in_runs(days: Iterable[date]) -> set[date]:
    found: set[date] = set()
    run: list[date] = []
    for day in sorted(days):
        if run and (day - run[-1]).days > MAX_RUN_GAP_DAYS:
            run = []
        run.append(day)
        if len(run) >= MIN_RUN_DATES:
            found.update(run)
    return found


def _is_new_money(ledger: Ledger, ev: LedgerEvent, pan: str | None, bucket: str | None) -> bool:
    """A fund purchase paid for with new money, in scope.

    Switches, reinvested dividends, transfers and opening balances have event types of their own.
    """
    if ev.event_type != "BUY":
        return False
    acc = ledger.accounts.get(ev.account_id)
    if acc is None or acc.status == "superseded" or acc.superseded_by is not None:
        return False
    if pan and acc.owner_pan != pan:
        return False
    inst = ledger.instruments.get(ev.instrument_id)
    if inst is None or inst.effective_kind != "mutual_fund" or not inst.matches_bucket(bucket):
        return False
    return not (
        is_bonus_credit(ev.detail)
        or ev.detail.get("merger")
        or _MOVED_RE.search(str(ev.detail.get("description") or ""))
    )


def first_contribution(
    ledger: Ledger,
    deposits: Iterable[BrokerDeposit],
    days: DateRange,
    *,
    pan: str | None = None,
    bucket: str | None = None,
) -> date | None:
    """The day new money first went in, also before `days` start."""
    owner_id = pan_id_for(ledger, pan)
    return days.first(
        [
            *(ev.trade_date for ev in ledger.events if _is_new_money(ledger, ev, pan, bucket)),
            *(d.paid_on for d in _deposits_of(deposits, owner_id)),
        ]
    )


def fund_contributions(
    ledger: Ledger,
    *,
    pan: str | None = None,
    bucket: str | None = None,
    days: DateRange | None = None,
) -> dict[str | None, Split]:
    """Mutual fund purchases, stamp duty included, by owner PAN (None: account without an owner).

    Those outside `days` aren't counted, but still show whether one inside is part of a SIP.
    """
    splits: dict[str | None, Split] = defaultdict(Split)
    owners: list[str | None] = []
    payments: list[_Payment] = []
    for ev in ledger.events:
        if not _is_new_money(ledger, ev, pan, bucket):
            continue
        owner = ledger.accounts[ev.account_id].owner_pan
        if not event_facts(ledger, ev).cost_known:
            if days is None or days.has(ev.trade_date):
                splits[owner].unknown_count += 1
            continue
        owners.append(owner)
        payments.append(
            _Payment(
                paid_on=ev.trade_date,
                series=(owner, ev.instrument_id),
                amount=to_paisa(ev.amount + ev.fees),
                stated=KIND_SIP if is_marked_sip(ev.detail.get("description")) else None,
            )
        )
    for owner, payment, how in zip(owners, payments, _classify(payments), strict=True):
        if days is None or days.has(payment.paid_on):
            splits[owner].add(payment.amount, how)
    return dict(splits)


def _deposits_of(deposits: Iterable[BrokerDeposit], owner_id: str | None) -> list[BrokerDeposit]:
    return [
        d for d in deposits if not d.is_withdrawal and (owner_id is None or d.owner_id == owner_id)
    ]


def deposit_contributions(
    deposits: Iterable[BrokerDeposit],
    *,
    owner_id: str | None = None,
    days: DateRange | None = None,
) -> dict[str, DepositSplit]:
    """Deposits to a US broker by the owner's opaque id: rupees paid, GST included, and dollars.

    Withdrawals are left out: they are money taken back, not less money put in.
    """
    rows = _deposits_of(deposits, owner_id)
    splits: dict[str, DepositSplit] = defaultdict(DepositSplit)
    for row, how in zip(rows, deposit_kinds(rows), strict=True):
        if days is None or days.has(row.paid_on):
            splits[row.owner_id].add(row, how)
    return dict(splits)


def deposit_kinds(rows: Sequence[BrokerDeposit]) -> list[str]:
    """KIND_SIP, SIP_PATTERN or KIND_LUMP_SUM for each. Give every deposit, or a run may not show."""
    payments = [
        _Payment(
            paid_on=d.paid_on,
            series=(d.owner_id, d.broker.casefold()),
            amount=d.amount_inr,
            stated=d.kind,
        )
        for d in rows
    ]
    return _classify(payments)


def sum_splits(splits: Iterable[Split]) -> Split:
    out = Split()
    for s in splits:
        out.sip += s.sip
        out.sip_by_pattern += s.sip_by_pattern
        out.lump_sum += s.lump_sum
        out.sip_count += s.sip_count
        out.sip_by_pattern_count += s.sip_by_pattern_count
        out.lump_sum_count += s.lump_sum_count
        out.unknown_count += s.unknown_count
    return out


def sum_deposit_splits(splits: Iterable[DepositSplit]) -> DepositSplit:
    rows = list(splits)
    return DepositSplit(
        inr=sum_splits(r.inr for r in rows),
        usd=sum_splits(r.usd for r in rows),
        gst_inr=sum((r.gst_inr for r in rows), ZERO),
        gst_unknown_count=sum(r.gst_unknown_count for r in rows),
    )


def us_buyers(
    ledger: Ledger,
    *,
    pan: str | None = None,
    bucket: str | None = None,
    days: DateRange | None = None,
) -> set[str | None]:
    """Owners who bought a US share or ETF, when `bucket` covers US money."""
    if (bucket or "all") not in US_MONEY_BUCKETS:
        return set()
    found: set[str | None] = set()
    for ev in ledger.events:
        acc = ledger.accounts.get(ev.account_id)
        inst = ledger.instruments.get(ev.instrument_id)
        if (
            ev.event_type == "BUY"
            and (days is None or days.has(ev.trade_date))
            and acc is not None
            and acc.status != "superseded"
            and acc.superseded_by is None
            and (not pan or acc.owner_pan == pan)
            and inst is not None
            and inst.matches_bucket("us_stocks")
        ):
            found.add(acc.owner_pan)
    return found


def new_money(
    funds: Mapping[str | None, Split], deposits: Mapping[str, DepositSplit]
) -> Split | None:
    """Fund purchases and US deposits together, in rupees; None when there are neither."""
    parts = [*funds.values(), *(d.inr for d in deposits.values())]
    return sum_splits(parts) if parts else None
