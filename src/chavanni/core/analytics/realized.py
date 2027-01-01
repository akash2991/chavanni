"""Realized profit and loss: the money that came back from investments, less what it cost.

The only place that works it out: Realized profit and loss and the closed investments both read it,
so that realized + unrealized of an investment is its value + money back - money put in. It counts

- sales, less what the units cost and the charges on both, where the file with the trades gives them;
- withdrawals from a deposit or provident fund, less the part of the money paid in that they took;
- principal that a bond repaid, less the part of its cost that the repayment took out;
- dividends and paid-out interest. Interest added to a deposit counts once it is withdrawn.

What a property investment paid out counts, once it is closed, on the day its money came back: until
then it may be a part of that money. In a year of its own it would show as a profit, and the year of
the exit as a loss, on an investment that made neither.

This is what a person made, not what is taxed. It reads the sales that the ledger replay already
matched to purchases, first in, first out, and applies no holding period, 31-Jan-2018 value,
bonus-stripping or month-end-rate rule (see `core/tax/gains.py` for those). A fund switch is a sale
of the old units. Transfers, gifts, fund mergers and unit-cancelling charges aren't sales.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.date_range import DateRange
from chavanni.core.analytics.holdings_split import GROUP_LABELS, instrument_group
from chavanni.core.analytics.income import INCOME_EVENT_TYPES
from chavanni.core.analytics.returns import dividend_cash_received
from chavanni.core.analytics.trading_fees import trades_without_fees
from chavanni.core.clock import indian_fy
from chavanni.core.ledger.cash import CASH_LEDGER_KINDS
from chavanni.core.ledger.models import (
    ZERO,
    ClosedLotMatch,
    Instrument,
    Ledger,
    LedgerEvent,
    RepaidPrincipal,
    ReplayResult,
    normalize_currency,
    require_rupee_ledger,
)
from chavanni.core.ledger.principal_repayment import counted_repayments, is_underpaid
from chavanni.core.ledger.quality import fx_missing_reason
from chavanni.core.ledger.reported_sales import unmatched_sale_note
from chavanni.core.nps import is_nps_internal_move
from chavanni.core.rounding import to_paisa
from chavanni.core.tax.gains import MERGER_FRACTION_NOTE, SALE_PRICE_NOTE

_COST_UNKNOWN_NOTE = "What these units cost isn't known. Enter it in Holdings."
_REPAYMENT_UNMATCHED_NOTE = "This principal repayment doesn't match the units held that day."
_PAID_IN_UNKNOWN_NOTE = "How much of this withdrawal was money paid in isn't known."


@dataclass(slots=True)
class SaleFigures:
    """One sale, withdrawal, dividend or interest payment in one currency.

    The money covers only `known_units`. A dividend or interest payment has no units and no cost.
    """

    known_units: Decimal = ZERO
    unknown_units: Decimal = ZERO
    # What came in after the sale's charges, and what the units cost with purchase charges.
    sale_value: Decimal = ZERO
    cost: Decimal = ZERO
    # A dividend or interest received; None for a sale.
    income: Decimal | None = None
    # The sale, or the purchase of what was sold, has no charges on record: the money is before them.
    before_charges: bool = False
    # Why the unknown units, or a whole payment, are left out.
    reasons: list[str] = field(default_factory=list)

    def add(
        self, units: Decimal, sale_value: Decimal, cost: Decimal, *, before_charges: bool = False
    ) -> None:
        self.known_units += units
        self.sale_value += sale_value
        self.cost += cost
        self.before_charges |= before_charges

    def leave_out(self, units: Decimal, reason: str) -> None:
        self.unknown_units += units
        if reason not in self.reasons:
            self.reasons.append(reason)


@dataclass(frozen=True, slots=True)
class RealizedSale:
    event_id: int
    event_type: str
    instrument_id: int
    owner_pan: str | None
    sold_on: date
    units: Decimal
    # The day it counts on: `sold_on`, except for what a closed property paid out before.
    counted_on: date
    inr: SaleFigures
    # The same sale in the holding's own currency; None for a rupee holding.
    native: SaleFigures | None
    native_currency: str | None

    @property
    def fy(self) -> str:
        return indian_fy(self.counted_on)


@dataclass(frozen=True, slots=True)
class Totals:
    """Sums over sales and payments. A sale is in `sale_count` with its known part, in
    `unknown_count` with the rest."""

    sale_value: Decimal
    cost: Decimal
    income: Decimal
    sale_count: int
    income_count: int
    unknown_count: int
    # Of `sale_count`, those with a trade that has no charges on record.
    before_charges_count: int = 0

    @property
    def gain(self) -> Decimal:
        return self.came_back - self.cost

    @property
    def came_back(self) -> Decimal:
        return self.sale_value + self.income


@dataclass(frozen=True, slots=True)
class PeriodTotals:
    inr: Totals
    native: Totals | None


@dataclass(frozen=True, slots=True)
class RealizedRow:
    # Set when every sale in the row is in this one foreign currency.
    native_currency: str | None
    lifetime: PeriodTotals
    # Only the years with a sale.
    by_fy: dict[str, PeriodTotals]


@dataclass(frozen=True, slots=True)
class RealizedGroup:
    """An asset class, or the total, with a row for each person who sold something in it."""

    key: str
    label: str
    row: RealizedRow
    members: dict[str | None, RealizedRow]


@dataclass(frozen=True, slots=True)
class RealizedHolding:
    instrument: Instrument
    owner_pan: str | None
    row: RealizedRow
    # Newest first.
    sales: list[RealizedSale]


@dataclass(frozen=True, slots=True)
class RealizedReport:
    # Years with a sale, newest first.
    fys: list[str]
    classes: list[RealizedGroup]
    total: RealizedGroup | None
    holdings: list[RealizedHolding]
    # Securities transaction tax recorded on the counted sales; it is in no other figure.
    stt: Decimal
    # The day of the first sale, also one before the days asked for.
    data_from: date | None = None
    # The financial year that the first day asked for falls inside of, when it has a sale: only
    # its later part is counted.
    partial_fy: str | None = None


def _unknown_reason(inst: Instrument, m: ClosedLotMatch) -> str | None:
    """Why a matched sale has no gain; None when it has one. A missing purchase date is no reason."""
    missing_rate = m.sale_fx_missing_date or (None if m.cost_known else m.cost_fx_missing_date)
    if missing_rate is not None:
        return fx_missing_reason(inst.currency, missing_rate).detail
    if not m.sale_price_known:
        return MERGER_FRACTION_NOTE if m.sell_event_type == "MERGER" else SALE_PRICE_NOTE
    if not m.cost_known:
        return m.quality_note or _COST_UNKNOWN_NOTE
    return None


@dataclass(slots=True)
class _Found:
    event_type: str
    instrument_id: int
    owner_pan: str | None
    sold_on: date
    counted_on: date
    figures: SaleFigures = field(default_factory=SaleFigures)
    stt: Decimal = ZERO


_WITHDRAWALS = frozenset({"WITHDRAWAL", "SELL", "REDEMPTION"})


def _received(ev: LedgerEvent) -> Decimal:
    """A payment after charges and foreign tax. A reinvested one is what its new units cost."""
    return ev.amount + ev.fees if ev.event_type == "DIVIDEND_REINVEST" else dividend_cash_received(ev)


def _sales_in(ledger: Ledger, rep: ReplayResult, wanted: Callable[[int, int], bool]) -> dict[int, _Found]:
    """Every sale the replay closed or couldn't match, and every payment, by its event id."""
    found: dict[int, _Found] = {}
    without_fees = trades_without_fees(ledger)

    def sale(event_id: int, event_type: str, instrument_id: int, account_id: int, day: date) -> _Found:
        if event_id not in found:
            found[event_id] = _Found(
                event_type, instrument_id, ledger.accounts[account_id].owner_pan, day, day
            )
        return found[event_id]

    for m in rep.closed_matches:
        if not wanted(m.account_id, m.instrument_id):
            continue
        # A transfer, gift, fund merger or NPS charge. One with no known price is a market sale
        # that a depository statement lists as a debit.
        if m.sell_event_type in ("TRANSFER_OUT", "SWITCH_OUT_MERGER") and m.sale_price_known:
            continue
        s = sale(m.sell_event_id, m.sell_event_type, m.instrument_id, m.account_id, m.sell_date)
        reason = _unknown_reason(ledger.instruments[m.instrument_id], m)
        if reason is not None:
            s.figures.leave_out(m.units, reason)
            continue
        # The bonus-stripping adjustment is a tax rule's loss, not money paid.
        paid = m.cost_amount - m.bonus_stripping_adjustment + m.allocated_acq_fees
        bought = m.lot_id if m.origin_event_id is None else m.origin_event_id
        s.figures.add(
            m.units, m.sale_amount - m.allocated_sell_fees, paid,
            before_charges=not without_fees.isdisjoint((m.sell_event_id, bought)),
        )
        s.stt += m.stt
    for sm in rep.speculative_matches:
        if wanted(sm.account_id, sm.instrument_id):
            s = sale(sm.sell_event_id, "SELL", sm.instrument_id, sm.account_id, sm.trade_date)
            s.figures.add(
                sm.units, sm.sale_amount - sm.sale_fees, sm.buy_amount + sm.buy_fees,
                before_charges=not without_fees.isdisjoint((sm.sell_event_id, sm.buy_event_id)),
            )
            s.stt += sm.sale_stt
    for ud in rep.unmatched_disposals:
        if ud.taxable and wanted(ud.account_id, ud.instrument_id):
            s = sale(ud.event_id, ud.event_type, ud.instrument_id, ud.account_id, ud.date)
            s.figures.leave_out(ud.units, unmatched_sale_note(ledger, rep, ud))
    for ev in ledger.events:
        if ev.trade_date > ledger.as_of or not wanted(ev.account_id, ev.instrument_id):
            continue
        inst = ledger.instruments[ev.instrument_id]
        if inst.kind in CASH_LEDGER_KINDS:
            if ev.event_type in _WITHDRAWALS and ev.amount > ZERO:
                s = sale(ev.id, ev.event_type, inst.id, ev.account_id, ev.trade_date)
                paid_in = rep.cash_balances[ev.account_id, inst.id].withdrawal_cost.get(ev.id)
                if paid_in is None:
                    s.figures.leave_out(ev.amount, _PAID_IN_UNKNOWN_NOTE)
                else:
                    s.figures.add(ev.amount, ev.amount - ev.fees, paid_in)
        elif ev.event_type in INCOME_EVENT_TYPES and ev.amount > ZERO and not is_nps_internal_move(ev.detail):
            s = sale(ev.id, ev.event_type, inst.id, ev.account_id, ev.trade_date)
            if ev.fx_missing_date is not None:
                s.figures.leave_out(ZERO, fx_missing_reason(inst.currency, ev.fx_missing_date).detail)
            else:
                s.figures.income = to_paisa(_received(ev))
    _add_repaid_principal(ledger, rep, wanted, sale)
    for s in found.values():
        # Rounded once per sale, so that every sum adds up to the sales listed under it.
        s.figures.sale_value = to_paisa(s.figures.sale_value)
        s.figures.cost = to_paisa(s.figures.cost)
    _count_property_payments_at_the_end(ledger, rep, found)
    return found


def _add_repaid_principal(
    ledger: Ledger,
    rep: ReplayResult,
    wanted: Callable[[int, int], bool],
    sale: Callable[[int, str, int, int, date], _Found],
) -> None:
    """One row per person, bond and day: the money can be recorded in another account than the units."""
    paid: dict[tuple[str | None, int, date], list[LedgerEvent]] = defaultdict(list)
    for ev in counted_repayments(ledger.events, ledger.accounts):
        if ev.trade_date <= ledger.as_of and wanted(ev.account_id, ev.instrument_id):
            paid[ledger.accounts[ev.account_id].owner_pan, ev.instrument_id, ev.trade_date].append(ev)
    if not paid:
        return
    parts: dict[tuple[str | None, int, date], list[RepaidPrincipal]] = defaultdict(list)
    for part in rep.repaid_principal:
        parts[ledger.accounts[part.account_id].owner_pan, part.instrument_id, part.on].append(part)
    for key, events in paid.items():
        _owner, instrument_id, day = key
        first = events[0]
        s = sale(first.id, first.event_type, instrument_id, first.account_id, day)
        units = sum((part.units for part in parts[key]), ZERO)
        underpaid = any(
            cut.on == day and is_underpaid(cut, parts[key], [ev.amount for ev in events])
            for cut in ledger.face_value_cuts.get(instrument_id, ())
        )
        if units <= ZERO or underpaid:
            s.figures.leave_out(units, _REPAYMENT_UNMATCHED_NOTE)
        elif not all(part.cost_known for part in parts[key]):
            s.figures.leave_out(units, _COST_UNKNOWN_NOTE)
        else:
            s.figures.add(
                units,
                sum((ev.amount for ev in events), ZERO),
                sum((part.cost for part in parts[key]), ZERO),
            )


def _count_property_payments_at_the_end(
    ledger: Ledger, rep: ReplayResult, found: dict[int, _Found]
) -> None:
    held = {
        (ledger.accounts[lot.account_id].owner_pan, lot.instrument_id)
        for lot in rep.open_lots
        if lot.remaining_units > ZERO
    }
    by_property: dict[tuple[str | None, int], list[_Found]] = defaultdict(list)
    for s in found.values():
        key = (s.owner_pan, s.instrument_id)
        if key not in held and instrument_group(ledger.instruments[s.instrument_id], None) == "property":
            by_property[key].append(s)
    for rows in by_property.values():
        sold = [s.sold_on for s in rows if s.event_type not in INCOME_EVENT_TYPES]
        for s in rows:
            if sold and s.event_type in INCOME_EVENT_TYPES:
                s.counted_on = max(s.sold_on, *sold)


def _totals(figures: Iterable[SaleFigures]) -> Totals:
    rows = list(figures)
    return Totals(
        sale_value=sum((f.sale_value for f in rows), ZERO),
        cost=sum((f.cost for f in rows), ZERO),
        income=sum((f.income for f in rows if f.income is not None), ZERO),
        sale_count=sum(1 for f in rows if f.known_units > ZERO),
        income_count=sum(1 for f in rows if f.income is not None),
        unknown_count=sum(1 for f in rows if f.reasons),
        before_charges_count=sum(1 for f in rows if f.before_charges),
    )


def _row(sales: Sequence[RealizedSale]) -> RealizedRow:
    currencies = {s.native_currency for s in sales}
    currency = currencies.pop() if len(currencies) == 1 else None

    def totals(rows: Iterable[RealizedSale]) -> PeriodTotals:
        rows = list(rows)
        return PeriodTotals(
            inr=_totals(s.inr for s in rows),
            native=_totals(s.native for s in rows if s.native is not None) if currency else None,
        )

    return RealizedRow(
        native_currency=currency,
        lifetime=totals(sales),
        by_fy={fy: totals(rows) for fy, rows in _grouped(sales, lambda s: s.fy).items()},
    )


def _grouped[K: Hashable](
    sales: Iterable[RealizedSale], key: Callable[[RealizedSale], K]
) -> dict[K, list[RealizedSale]]:
    out: dict[K, list[RealizedSale]] = defaultdict(list)
    for s in sales:
        out[key(s)].append(s)
    return dict(out)


def _group(key: str, label: str, sales: Sequence[RealizedSale]) -> RealizedGroup:
    return RealizedGroup(
        key=key,
        label=label,
        row=_row(sales),
        members={pan: _row(rows) for pan, rows in _grouped(sales, lambda s: s.owner_pan).items()},
    )


def _in_scope(
    ledger: Ledger, pan: str | None, bucket: str | None
) -> Callable[[int, int], bool]:
    def wanted(account_id: int, instrument_id: int) -> bool:
        acc = ledger.accounts.get(account_id)
        if acc is None or acc.status == "superseded" or acc.superseded_by is not None:
            return False
        inst = ledger.instruments.get(instrument_id)
        return (
            (not pan or acc.owner_pan == pan)
            and inst is not None
            and inst.matches_bucket(bucket)
            and (bucket == "cash" or not inst.matches_bucket("cash"))
        )

    return wanted


@dataclass(frozen=True, slots=True)
class Made:
    """What one person's investment has brought back so far, and why a part of it is left out."""

    totals: Totals
    reasons: list[str]


def made_by_investment(
    ledger: Ledger, replay: ReplayResult, *, pan: str | None = None, bucket: str | None = None
) -> dict[tuple[str | None, int], Made]:
    """By owner PAN and instrument, in the ledger's own currency."""
    found: dict[tuple[str | None, int], list[SaleFigures]] = defaultdict(list)
    for s in _sales_in(ledger, replay, _in_scope(ledger, pan, bucket)).values():
        found[s.owner_pan, s.instrument_id].append(s.figures)
    return {
        key: Made(_totals(rows), list(dict.fromkeys(r for f in rows for r in f.reasons)))
        for key, rows in found.items()
    }


def realized_profit(
    ledger: Ledger,
    replay: ReplayResult,
    *,
    native_ledger: Ledger | None = None,
    native_replay: ReplayResult | None = None,
    pan: str | None = None,
    bucket: str | None = None,
    days: DateRange | None = None,
) -> RealizedReport:
    """Every sale and payment in scope, summed by asset class, person, holding and Indian financial year.

    With `days`, only those on them.

    `native_ledger` and its replay add the dollar figures of foreign holdings, which can be known
    where the rupee ones aren't (a missing exchange rate).
    """
    require_rupee_ledger(ledger, "realized_profit")

    wanted = _in_scope(ledger, pan, bucket)

    def foreign_and_wanted(account_id: int, instrument_id: int) -> bool:
        return wanted(account_id, instrument_id) and (
            normalize_currency(ledger.instruments[instrument_id].currency) != "INR"
        )

    found = _sales_in(ledger, replay, wanted)
    data_from = min((s.counted_on for s in found.values()), default=None)
    if days is not None:
        found = {event_id: s for event_id, s in found.items() if days.has(s.counted_on)}
    native = (
        _sales_in(native_ledger, native_replay, foreign_and_wanted)
        if native_ledger is not None and native_replay is not None
        else {}
    )
    sales = [
        RealizedSale(
            event_id=event_id,
            event_type=s.event_type,
            instrument_id=s.instrument_id,
            owner_pan=s.owner_pan,
            sold_on=s.sold_on,
            counted_on=s.counted_on,
            units=s.figures.known_units + s.figures.unknown_units,
            inr=s.figures,
            native=native[event_id].figures if event_id in native else None,
            native_currency=(
                normalize_currency(ledger.instruments[s.instrument_id].currency)
                if event_id in native
                else None
            ),
        )
        for event_id, s in found.items()
    ]
    sales.sort(key=lambda s: (s.sold_on, s.event_id), reverse=True)
    years = {s.fy for s in sales}
    start = days.start if days is not None else None
    cut = indian_fy(start) if start and (start.month, start.day) != (4, 1) else None
    by_class = _grouped(sales, lambda s: instrument_group(ledger.instruments[s.instrument_id], bucket))
    by_holding = _grouped(sales, lambda s: (s.instrument_id, s.owner_pan))
    return RealizedReport(
        fys=sorted(years, reverse=True),
        classes=[
            _group(key, label, by_class[key]) for key, label in GROUP_LABELS.items() if key in by_class
        ],
        total=_group("total", "Total", sales) if sales else None,
        holdings=[
            RealizedHolding(
                instrument=ledger.instruments[instrument_id],
                owner_pan=owner,
                row=_row(rows),
                sales=rows,
            )
            for (instrument_id, owner), rows in by_holding.items()
        ],
        stt=to_paisa(sum((s.stt for s in found.values()), ZERO)),
        data_from=data_from,
        partial_fy=cut if cut in years and data_from and start and data_from < start else None,
    )
