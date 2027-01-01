"""Totals of the bank data, and whether each loop closes: accounts, family transfers, investments."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank import reconcile as rec
from chavanni.core.bank.book import BankBook, Txn, categorize, load_book
from chavanni.core.bank.broker_funds import BrokerFunds, SavedBrokerFunds, load_broker_funds
from chavanni.core.bank.store import BankAccount
from chavanni.core.ledger.models import ZERO, Ledger

# Taxes and charges on share trades are well under this part of what was traded.
CHARGES_PART = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class BrokerCheck:
    """A broker's funds statement against the trades recorded for the same days."""

    owner_id: str
    funds: BrokerFunds
    # Bought less sold, fees included, in your records. None when they have no trade with this broker.
    traded: Decimal | None
    # The part of `traded` that is fees in your records: ₹0 for a tradebook, which has none.
    recorded_fees: Decimal = ZERO

    @property
    def settled(self) -> Decimal:
        """Bought less sold as the broker settled it, its taxes and charges on trades included."""
        return self.funds.purchases - self.funds.sales

    @property
    def trade_gap(self) -> Decimal | None:
        return None if self.traded is None else self.settled - self.traded

    @property
    def same_trades(self) -> bool:
        """Whether the gap is small enough to be only taxes and charges, so no trade is missing."""
        turnover = self.funds.purchases + self.funds.sales
        return self.trade_gap is not None and ZERO <= self.trade_gap <= turnover * CHARGES_PART

    @property
    def trade_charges(self) -> Decimal | None:
        """Taxes and charges on all the trades; None when the two sides may hold different trades."""
        return self.trade_gap + self.recorded_fees if self.trade_gap is not None and self.same_trades else None


@dataclass(frozen=True, slots=True)
class BrokerTotal:
    """What several funds statements charged in all."""

    period_from: date
    period_to: date
    # None when any statement's isn't known, as a part of it would look like all of it.
    trade_charges: Decimal | None
    other_charges: Decimal


def broker_total(checks: Sequence[BrokerCheck]) -> BrokerTotal | None:
    if not checks:
        return None
    known = [c.trade_charges for c in checks if c.trade_charges is not None]
    return BrokerTotal(
        min(c.funds.period_from for c in checks),
        max(c.funds.period_to for c in checks),
        sum(known, ZERO) if len(known) == len(checks) else None,
        sum((c.funds.charges for c in checks), ZERO),
    )


def broker_check(ledger: Ledger, saved: SavedBrokerFunds) -> BrokerCheck:
    funds, traded, fees = saved.funds, None, ZERO
    for ev in ledger.events:
        account = ledger.accounts.get(ev.account_id)
        if (
            ev.event_type not in ("BUY", "SELL") or account is None or not account.owner_pan
            or account.institution.casefold() != funds.broker.casefold()
            or not funds.period_from <= ev.trade_date <= funds.period_to
        ):
            continue
        owner, inst = ledger.pans.get(account.owner_pan), ledger.instruments.get(ev.instrument_id)
        # Funds bought through a broker are paid for from the bank, not from its balance.
        if owner is None or str(owner.pan_id) != saved.owner_id or inst is None:
            continue
        if inst.effective_kind == "mutual_fund":
            continue
        cost = ev.amount + ev.fees if ev.event_type == "BUY" else ev.fees - ev.amount
        traded = (traded or ZERO) + cost
        fees += ev.fees
    return BrokerCheck(saved.owner_id, funds, traded, fees)


@dataclass(slots=True)
class BankSnapshot:
    book: BankBook
    reconciliation: rec.Reconciliation
    broker_checks: list[BrokerCheck]


def load_snapshot(conn: sqlite3.Connection, ledger: Ledger) -> BankSnapshot:
    """Everything the Bank page shows, worked out from what is saved. Needs the bank tables."""
    book = load_book(conn)
    reconciliation = rec.reconcile(conn, ledger, book)
    categorize(book, reconciliation.matched_categories())
    return BankSnapshot(
        book, reconciliation, [broker_check(ledger, s) for s in load_broker_funds(conn)]
    )


@dataclass(slots=True)
class Flow:
    """Money in and out. Family transfers and reversed payments only moved, so they stay apart."""

    money_in: Decimal = ZERO
    money_out: Decimal = ZERO
    family_in: Decimal = ZERO
    family_out: Decimal = ZERO
    reversed_in: Decimal = ZERO
    reversed_out: Decimal = ZERO
    # The parts of `money_in` and `money_out` that came from investments, or went into them.
    sold: Decimal = ZERO
    invested: Decimal = ZERO
    # The part of `money_out` paid towards buying property.
    property_paid: Decimal = ZERO
    # The part of `money_in` that insurers paid: claims and maturity money aren't income.
    insurance_in: Decimal = ZERO
    # What was borrowed, and what was paid back with its interest, which the bank doesn't tell apart.
    borrowed: Decimal = ZERO
    repaid: Decimal = ZERO
    count: int = 0

    @property
    def income(self) -> Decimal:
        return self.money_in - self.sold - self.insurance_in - self.borrowed

    @property
    def spending(self) -> Decimal:
        return self.money_out - self.invested - self.property_paid - self.repaid

    @property  # noqa: V106 -- the Bank route reads it by name
    def left_over(self) -> Decimal:
        """Money in less money out, without your own investments, property, loans and what insurers paid."""
        return self.income - self.spending

    @property
    def net(self) -> Decimal:
        return self.money_in - self.money_out

    @property
    def family_net(self) -> Decimal:
        return self.family_in - self.family_out

    @property  # noqa: V106 -- the Bank route reads it by name
    def balance_change(self) -> Decimal:
        """What the bank balances changed by: equal to closing less opening."""
        return (
            self.net + self.family_net + self.reversed_in - self.reversed_out
        )

    def add(self, payment: Txn) -> None:
        self.count += 1
        for t in payment.counted:
            self._add(t)

    def _add(self, t: Txn) -> None:
        if t.category == cat.FAMILY:
            self.family_in += t.credit
            self.family_out += t.debit
        elif t.category == cat.REVERSED:
            self.reversed_in += t.credit
            self.reversed_out += t.debit
        else:
            self.money_in += t.credit
            self.money_out += t.debit
            if t.category in (cat.INVESTMENTS, cat.INVESTMENT_SOLD):
                self.sold += t.credit
                self.invested += t.debit
            elif t.category == cat.PROPERTY:
                self.property_paid += t.debit
            elif t.category == cat.INSURANCE_IN:
                self.insurance_in += t.credit
            elif t.category == cat.BORROWED:
                self.borrowed += t.credit
            elif t.category == cat.LOAN_REPAYMENT:
                self.repaid += t.debit


@dataclass(slots=True)
class CategoryTotal:
    category: str
    direction: str
    amount: Decimal = ZERO
    count: int = 0


@dataclass(slots=True)
class BankSummary:
    total: Flow = field(default_factory=Flow)
    months: dict[str, Flow] = field(default_factory=dict)
    categories: list[CategoryTotal] = field(default_factory=list)


def summarize(txns: Iterable[Txn]) -> BankSummary:
    summary = BankSummary()
    totals: dict[tuple[str, str], CategoryTotal] = {}
    for t in txns:
        summary.total.add(t)
        summary.months.setdefault(f"{t.day:%Y-%m}", Flow()).add(t)
        for p in t.counted:
            found = totals.setdefault((p.category, p.direction), CategoryTotal(p.category, p.direction))
            found.amount += p.amount
            found.count += 1
    summary.months = dict(sorted(summary.months.items()))
    summary.categories = sorted(totals.values(), key=lambda c: (-c.amount, c.category))
    return summary


SPENDING = "spending"
INCOME = "income"
INVESTED = "investments"
MOVED = "moved"


@dataclass(frozen=True, slots=True)
class CategoryLine:
    """A category's total, its share of the income or spending, and how it changed."""

    total: CategoryTotal
    group: str
    # A percentage; None for what is shown apart.
    share: Decimal | None
    # None when there is no earlier period to compare with.
    change: Decimal | None = None


def _group(c: CategoryTotal) -> str:
    if c.category in (cat.FAMILY, cat.REVERSED, cat.PROPERTY, cat.INSURANCE_IN, cat.BORROWED, cat.LOAN_REPAYMENT):
        return MOVED
    if c.category in (cat.INVESTMENTS, cat.INVESTMENT_SOLD):
        return INVESTED
    return INCOME if c.direction == cat.IN else SPENDING


def category_lines(
    summary: BankSummary, compared: tuple[BankSummary, BankSummary] | None
) -> list[CategoryLine]:
    """`compared` holds the same days of this period and the one before."""
    whole = {INCOME: summary.total.income, SPENDING: summary.total.spending}
    now, before = (
        ({(c.category, c.direction): c.amount for c in s.categories} for s in compared) if compared else ({}, {})
    )
    lines = []
    for c in summary.categories:
        key, group = (c.category, c.direction), _group(c)
        lines.append(
            CategoryLine(
                c, group, c.amount / whole[group] * 100 if whole.get(group) else None,
                now.get(key, ZERO) - before.get(key, ZERO) if compared else None,
            )
        )
    return lines


@dataclass(slots=True)
class AccountLoop:
    """One unbroken run of an account's statements: opening + in - out = closing."""

    account: BankAccount
    start: date
    end: date
    opening: Decimal
    money_in: Decimal
    money_out: Decimal
    closing: Decimal

    @property
    def closes(self) -> bool:
        return not self.difference

    @property
    def difference(self) -> Decimal:
        """What the closing balance has that the transactions don't explain."""
        return self.closing - (self.opening + self.money_in - self.money_out)


def account_loops(conn: sqlite3.Connection, book: BankBook) -> list[AccountLoop]:
    """Checked again from the saved rows, so a damaged database shows too."""
    by_id = {a.id: a for a in book.accounts}
    loops: list[AccountLoop] = []
    for c in book.coverage:
        rows = [
            t for t in book.txns if t.account.id == c.account_id
            and (c.start <= t.posted <= c.end or (t.value_date and c.start <= t.value_date <= c.end))
        ]
        opening = conn.execute(
            "SELECT opening FROM bank_statements WHERE account_id = ? AND period_from = ?",
            (c.account_id, c.start.isoformat()),
        ).fetchone()[0]
        closing = conn.execute(
            "SELECT closing FROM bank_statements WHERE account_id = ? AND period_to = ? "
            "ORDER BY id DESC LIMIT 1",
            (c.account_id, c.end.isoformat()),
        ).fetchone()[0]
        loops.append(
            AccountLoop(
                by_id[c.account_id], c.start, c.end, Decimal(opening),
                sum((t.credit for t in rows), ZERO), sum((t.debit for t in rows), ZERO),
                Decimal(closing),
            )
        )
    return loops


TREND_POINTS = 60


def balance_trend(
    book: BankBook, loop: AccountLoop, start: date | None = None
) -> list[tuple[date, Decimal]]:
    """The bank's own balance at the end of up to 60 days of an unbroken run, from `start` on."""
    by_day = {
        t.posted: t.balance
        for t in book.txns
        if t.account.id == loop.account.id and loop.start <= t.posted < loop.end
    }
    first = max(loop.start, start or loop.start)
    span = (loop.end - first).days
    steps = min(span, TREND_POINTS - 1)
    if steps < 1:
        return []
    known = sorted(by_day.items())
    out: list[tuple[date, Decimal]] = []
    balance, at = loop.opening, 0
    for i in range(steps):
        day = first + timedelta(days=i * span // steps)
        while at < len(known) and known[at][0] <= day:
            balance, at = known[at][1], at + 1
        out.append((day, balance))
    return [*out, (loop.end, loop.closing)]


CLOSED = "closed"
OPEN = "open"
PARTLY_CHECKED = "partly_checked"


@dataclass(slots=True)
class ProviderLoop:
    """One person, year, provider and direction: what the records say and what the bank shows."""

    owner_id: str
    fy: str
    provider: str
    direction: str
    recorded: Decimal = ZERO
    banked: Decimal = ZERO
    # GST and TCS the bank took on top, in rows of their own.
    bank_extra: Decimal = ZERO
    difference: Decimal = ZERO
    # Items to look at, and matched ones among them: their rupees still differ.
    open_count: int = 0
    uneven: int = 0
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(rec.STATUSES, 0))
    amounts: dict[str, Decimal] = field(default_factory=lambda: dict.fromkeys(rec.STATUSES, ZERO))

    @property
    def checkable_pct(self) -> Decimal | None:
        """The share of the money, on either side, that a statement lets us check."""
        total = sum(self.amounts.values(), ZERO)
        return (total - self.amounts[rec.NOT_CHECKABLE]) / total * 100 if total else None

    @property
    def state(self) -> str:
        if self.open_count:
            return OPEN
        return PARTLY_CHECKED if self.counts[rec.NOT_CHECKABLE] else CLOSED


def provider_loops(items: Iterable[rec.Item]) -> list[ProviderLoop]:
    """Closed only when nothing needs attention and nothing waits for a statement."""
    loops: dict[tuple[str, str, str, str], ProviderLoop] = {}
    for i in items:
        key = (i.owner_id, i.fy, i.provider, i.direction)
        loop = loops.setdefault(key, ProviderLoop(*key))
        loop.recorded += i.recorded
        loop.banked += i.banked
        loop.bank_extra += i.bank_extra
        loop.counts[i.status] += 1
        loop.amounts[i.status] += i.amount
        if i.status != rec.NOT_CHECKABLE:
            loop.difference += i.difference
        if i.needs_attention:
            loop.open_count += 1
            loop.uneven += i.status in (rec.MATCHED, rec.MATCHED_FAMILY)
    return [loops[key] for key in sorted(loops, key=lambda k: (k[0], k[2], k[3], k[1]))]


@dataclass(slots=True)
class ProviderTotal:
    """Everything with one provider, for the people and years chosen."""

    name: str
    matched: int = 0
    still_open: int = 0
    not_checkable: int = 0
    states: set[str] = field(default_factory=set)

    @property
    def state(self) -> str:
        return next((s for s in (OPEN, PARTLY_CHECKED) if s in self.states), CLOSED)


def provider_totals(loops: Iterable[ProviderLoop]) -> list[ProviderTotal]:
    totals: dict[str, ProviderTotal] = {}
    for x in loops:
        total = totals.setdefault(x.provider, ProviderTotal(x.provider))
        total.matched += x.counts[rec.MATCHED] + x.counts[rec.MATCHED_FAMILY] - x.uneven
        total.still_open += x.open_count
        total.not_checkable += x.counts[rec.NOT_CHECKABLE]
        total.states.add(x.state)
    return sorted(totals.values(), key=lambda t: (-t.matched - t.still_open - t.not_checkable, t.name))


@dataclass(slots=True)
class MissingStatement:
    """A statement that would let more items be checked."""

    owner_id: str
    # "bank", or "broker" for a broker's funds statement.
    kind: str
    # Months, as YYYY-MM.
    start: str
    end: str
    # Banks this person is known to use, from family transfers and their other statements, or the
    # broker's name.
    sources: tuple[str, ...]
    count: int = 0
    amount: Decimal = ZERO


_BANK_CODES = {
    "HDFC": "HDFC Bank", "SBIN": "SBI", "UTIB": "Axis Bank", "ICIC": "ICICI Bank", "ICI": "ICICI Bank",
    "KKBK": "Kotak Mahindra Bank", "UBIN": "Union Bank", "PUNB": "Punjab National Bank",
    "IDFB": "IDFC First Bank", "YESB": "Yes Bank", "INDB": "IndusInd Bank", "BARB": "Bank of Baroda",
    "CNRB": "Canara Bank", "DBSS": "DBS Bank", "FDRL": "Federal Bank",
    "CITI": "Citibank", "IBKL": "IDBI Bank", "MAHB": "Bank of Maharashtra",
}


def bank_name(code: str) -> str | None:
    """The bank behind the four letters a narration prints."""
    return _BANK_CODES.get(code[:4].upper())


def _known_banks(book: BankBook) -> dict[str, tuple[str, ...]]:
    seen: dict[str, dict[str, None]] = defaultdict(dict)
    for a in book.accounts:
        seen[a.owner_id][a.bank] = None
    for t in book.txns:
        if t.other_owner and t.pair_id is None and (name := bank_name(t.party.bank)):
            seen[t.other_owner][name] = None
    return {owner: tuple(banks) for owner, banks in seen.items()}


def missing_statements(snapshot: BankSnapshot) -> list[MissingStatement]:
    """Whose statements, for which months, would let the rest be checked. Largest amount first."""
    wanted: dict[tuple[str, str], dict[str, tuple[int, Decimal]]] = defaultdict(dict)

    # A broker's statement is wanted by its name, a bank's by "".
    def want(owner: str, broker: str, day: date, amount: Decimal) -> None:
        month = f"{day:%Y-%m}"
        count, total = wanted[(owner, broker)].get(month, (0, ZERO))
        wanted[(owner, broker)][month] = (count + 1, total + amount)

    for i in snapshot.reconciliation.items:
        if i.status == rec.NOT_CHECKABLE:
            want(i.owner_id, "" if i.movements else i.provider, i.day, i.amount)
    for t in snapshot.book.txns:
        if t.category == cat.FAMILY and t.pair_id is None and t.other_owner:
            want(t.other_owner, "", t.posted, t.amount)
    banks = _known_banks(snapshot.book)
    found: list[MissingStatement] = []
    for (owner, broker), months in wanted.items():
        found += [
            MissingStatement(
                owner, "broker" if broker else "bank", run.start, run.end,
                (broker,) if broker else banks.get(owner, ()), run.count, run.amount,
            )
            for run in month_runs(months)
        ]
    return sorted(found, key=lambda m: (-m.amount, m.owner_id, m.start))


@dataclass(slots=True)
class MonthRun:
    """Nearby months, as YYYY-MM, that one statement would cover."""

    start: str
    end: str
    count: int = 0
    amount: Decimal = ZERO


def month_runs(months: Mapping[str, tuple[int, Decimal]]) -> list[MonthRun]:
    """`months` has how many payments each one waits for, and their amount."""
    runs: list[MonthRun] = []
    for month in sorted(months):
        if not runs or not _within_a_quarter(runs[-1].end, month):
            runs.append(MonthRun(month, month))
        runs[-1].end = month
        runs[-1].count += months[month][0]
        runs[-1].amount += months[month][1]
    return runs


def _within_a_quarter(earlier: str, later: str) -> bool:
    """Nearby months are one request: a person downloads a statement for a period."""
    a, b = date.fromisoformat(f"{earlier}-01"), date.fromisoformat(f"{later}-01")
    return b - a <= timedelta(days=93)
