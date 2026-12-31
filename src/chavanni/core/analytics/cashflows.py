"""Money put in and taken out by calendar month and financial year, for the family or one person."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Callable, Collection, Hashable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.returns import (
    INFLOW_TYPES,
    OUTFLOW_TYPES,
    dividend_cash_received,
    family_gift_match,
    gift_cashflow_outside,
    internal_return_event_ids,
    is_unvalued_transfer_out,
    own_moves_with_uncounted_money,
)
from chavanni.core.broker_deposits import BrokerDeposit, BrokerDepositsError, load_broker_deposits
from chavanni.core.clock import add_months, indian_fy
from chavanni.core.labels import join_notes
from chavanni.core.ledger.cash import is_summary_deposit
from chavanni.core.ledger.engine import (
    CASH_LEDGER_KINDS,
    acquisition_date,
    event_facts,
    statement_balance_adds_nothing,
)
from chavanni.core.ledger.models import (
    US_MONEY_BUCKETS,
    ZERO,
    CashBalanceState,
    Instrument,
    Ledger,
    LedgerEvent,
    classify_asset_label,
    normalize_currency,
)
from chavanni.core.ledger.settlement import is_market_sale
from chavanni.core.rounding import to_paisa

# Money that these move stays at the broker, so it is no money in or out for a person whose own bank
# transfers are saved. Vests and transfers bring in or take out something other than that money.
_BROKER_MONEY_TYPES = frozenset({"BUY", "OPENING_LOT", "SELL", "REDEMPTION", "DIVIDEND", "INTEREST"})

US_FLOWS_FROM_DEPOSITS = "deposits"
US_FLOWS_LEFT_OUT = "left_out"
US_FLOWS_UNKNOWN = "unknown"

# Why an amount on a day is left out, with the sentence for the month or year it falls in.
_GIFT = "Transfers between family members in this {period} could not be matched; their amounts are left out."
_FX = "An exchange rate is missing for a foreign transaction in this {period}; its amount is left out."
_COST = "An inflow in this {period} has no known cost; its amount is left out."
_OUTFLOW = "A transfer out or sale in this {period} has no known value; its amount is left out."
_US = "US trades in this {period} are left out."


@dataclass(slots=True)
class MonthlyCashflowData:
    month_key: str
    label: str
    inflow: str
    outflow: str
    net: str
    unclear: bool = False
    note: str | None = None


@dataclass(slots=True)
class AnnualCashflowData:
    fy: str
    label: str
    inflow: str
    outflow: str
    net: str
    is_current: bool = False
    unclear: bool = False
    note: str | None = None


@dataclass(slots=True)
class MonthlyCashflows:
    # Every month from the start to today, also those in which nothing moved.
    months: list[MonthlyCashflowData]
    # What came in less what went out over all of them.
    net: str
    # In the money in of the months, and in that of every year: what was moved from another fund. It is
    # money out of that one too, and no new money.
    switched: str
    switched_ever: str
    # How US money is treated: one of the US_FLOWS_* values, or None when nothing here depends on
    # saved broker deposits.
    us_basis: str | None
    # What is wrong with the saved deposits, when that keeps US money out.
    us_errors: list[str]
    # The first day money moved, also before the start.
    data_from: date | None
    # Every financial year from that day to today, whatever the start.
    years: list[AnnualCashflowData]
    # What is in no month or year, because nobody knows when it moved.
    notes: list[str]


def _moves_broker_money(ev: LedgerEvent, inst: Instrument) -> bool:
    """A trade or payout in dollars, or any row of a holding that stands for the broker's cash."""
    if normalize_currency(inst.currency) == "INR":
        return False
    return ev.event_type in _BROKER_MONEY_TYPES or (
        classify_asset_label(inst.effective_kind, "other", name=inst.name, currency=inst.currency)
        == "Cash"
    )


def _months(first: date, last: date) -> list[date]:
    out = [first.replace(day=1)]
    while (following := add_months(out[-1], 1)) <= last:
        out.append(following)
    return out


def _years(first: date, last: date) -> list[str]:
    return list(dict.fromkeys(indian_fy(month) for month in _months(first, last)))


def _by[K: Hashable](flows: Mapping[date, Decimal], key: Callable[[date], K | None]) -> dict[K, Decimal]:
    out: dict[K, Decimal] = defaultdict(Decimal)
    for day, amount in flows.items():
        if (group := key(day)) is not None:
            out[group] += amount
    return out


def _figures(came_in: Decimal, went_out: Decimal) -> dict[str, str]:
    return {
        "inflow": f"{to_paisa(came_in):.2f}",
        "outflow": f"{to_paisa(went_out):.2f}",
        "net": f"{to_paisa(came_in - went_out):.2f}",
    }


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _scope_notes(
    ledger: Ledger,
    cash_balances: Mapping[tuple[int, int], CashBalanceState],
    *,
    unknown_dates: int,
    pan: str | None,
    bucket: str,
) -> list[str]:
    summary_deposits = unplaced = 0
    for (acc_id, inst_id), state in cash_balances.items():
        acc = ledger.accounts.get(acc_id)
        inst = ledger.instruments.get(inst_id)
        if acc is None or inst is None or inst.kind not in CASH_LEDGER_KINDS:
            continue
        if acc.status == "superseded" or acc.superseded_by is not None:
            continue
        if (pan and acc.owner_pan != pan) or not inst.matches_bucket(bucket):
            continue
        if is_summary_deposit(inst.kind, inst.metadata):
            summary_deposits += 1
        elif inst.kind in ("epf", "ppf") and state.returns_unknown:
            unplaced += 1
    notes = []
    if unknown_dates:
        notes.append(
            f"{_count(unknown_dates, 'holding row has', 'holding rows have')} an unknown purchase date; "
            "their amounts are left out of cashflow totals rather than assigned to the statement date."
        )
    if summary_deposits:
        notes.append(
            f"{_count(summary_deposits, 'summary fixed deposit has', 'summary fixed deposits have')} "
            f"no transaction history and {'is' if summary_deposits == 1 else 'are'} left out of cashflow totals."
        )
    if unplaced:
        notes.append(
            f"{_count(unplaced, 'provident fund holding has', 'provident fund holdings have')} a stated "
            "balance that does not match the recorded rows; unplaced amounts are left out of cashflow totals."
        )
    return notes


def monthly_cashflows(
    ledger: Ledger,
    conn: sqlite3.Connection,
    *,
    pan: str | None,
    bucket: str,
    start: date | None,
    today: date,
    cash_balances: Mapping[tuple[int, int], CashBalanceState],
) -> MonthlyCashflows:
    """Money in and out from `start` to `today`, both included; without a start, all of it.

    `cash_balances` are those of the ledger's replay.
    """
    internal_ids = internal_return_event_ids(
        ledger, today, pan=pan, bucket=bucket
    ) - own_moves_with_uncounted_money(ledger, today)
    gift_match = family_gift_match(ledger, today) if pan is None else None
    gift_inside = gift_match.inside_units if gift_match is not None else {}
    gift_unclear = gift_match.unclear_event_ids if gift_match is not None else frozenset()
    deposits: tuple[BrokerDeposit, ...] = ()
    deposit_errors: tuple[str, ...] = ()
    try:
        deposits = load_broker_deposits(conn)
    except BrokerDepositsError as exc:
        deposit_errors = exc.problems
    pan_of = {info.pan_id: info.pan for info in ledger.pans.values()}
    deposits = tuple(d for d in deposits if pan is None or pan_of.get(d.owner_id) == pan)
    depositors = {pan_of.get(d.owner_id) for d in deposits}

    # By day: what came in and went out, and the days with an amount nobody knows.
    moved_in: dict[date, Decimal] = defaultdict(Decimal)
    moved_out: dict[date, Decimal] = defaultdict(Decimal)
    switched: dict[date, Decimal] = defaultdict(Decimal)
    unclear_days: dict[str, set[date]] = {_GIFT: set(), _FX: set(), _COST: set(), _OUTFLOW: set()}
    us_left_out_days: set[date] = set()
    unknown_dates = 0
    for ev in ledger.events:
        if ev.id in internal_ids or statement_balance_adds_nothing(ev):
            continue
        acc = ledger.accounts.get(ev.account_id)
        if acc is None or acc.status == "superseded" or acc.superseded_by is not None:
            continue
        if pan and acc.owner_pan != pan:
            continue
        inst = ledger.instruments[ev.instrument_id]
        if not inst.matches_bucket(bucket) or is_summary_deposit(inst.kind, inst.metadata):
            continue
        # With a damaged list nobody knows whose trades the deposits stand for, so all are left out.
        if (
            acc.owner_pan is not None
            and (deposit_errors or acc.owner_pan in depositors)
            and _moves_broker_money(ev, inst)
        ):
            us_left_out_days.add(ev.trade_date)
            continue
        if ev.id in gift_unclear:
            unclear_days[_GIFT].add(ev.trade_date)
            continue
        is_inflow = ev.event_type in INFLOW_TYPES
        facts = event_facts(ledger, ev) if is_inflow else None
        is_interest = ev.event_type == "INTEREST" and inst.kind not in CASH_LEDGER_KINDS
        if not (is_inflow or is_interest or ev.event_type in OUTFLOW_TYPES):
            continue
        if facts is not None and not facts.acquired_known:
            # Bought on an unknown day, so it belongs to no month: not on the statement's day.
            unknown_dates += 1
            continue
        flow_date = acquisition_date(ev) if is_inflow else ev.trade_date
        if ev.fx_missing_date is not None:
            unclear_days[_FX].add(flow_date)
            continue
        if facts is not None and not facts.cost_known:
            unclear_days[_COST].add(flow_date)
            continue
        if is_market_sale(ev.event_type, ev.detail) or is_unvalued_transfer_out(ev):
            unclear_days[_OUTFLOW].add(flow_date)
            continue
        inside = gift_inside.get(ev.id, ZERO)
        if inside > ZERO and inside >= abs(ev.quantity):
            continue
        if is_inflow:
            amount = ev.amount + ev.fees
            moved_in[flow_date] += (
                gift_cashflow_outside(amount, ev, inside) if inside > ZERO else amount
            )
            if ev.event_type == "SWITCH_IN":
                switched[flow_date] += amount
        elif ev.event_type in OUTFLOW_TYPES:
            amount = dividend_cash_received(ev)
            moved_out[flow_date] += (
                gift_cashflow_outside(amount, ev, inside) if inside > ZERO else amount
            )
        elif ev.amount > ZERO:
            moved_out[flow_date] += max(ZERO, ev.amount - ev.fees)

    def shown(day: date) -> bool:
        return day <= today and (start is None or day >= start)

    us_left_out = any(shown(day) for day in us_left_out_days)
    us_basis: str | None = None
    if deposit_errors:
        us_basis = US_FLOWS_UNKNOWN if bucket in US_MONEY_BUCKETS or us_left_out else None
    elif bucket not in US_MONEY_BUCKETS:
        # A deposit can't be split between narrower asset types.
        us_basis = US_FLOWS_LEFT_OUT if us_left_out else None
    elif deposits:
        us_basis = US_FLOWS_FROM_DEPOSITS
        for d in deposits:
            (moved_out if d.is_withdrawal else moved_in)[d.paid_on] += to_paisa(d.amount_inr)

    if us_basis in (US_FLOWS_LEFT_OUT, US_FLOWS_UNKNOWN):
        year_reasons = {**unclear_days, _US: us_left_out_days}
    else:
        year_reasons = unclear_days
    days = moved_in.keys() | moved_out.keys() | set().union(*unclear_days.values())
    data_from = min((day for day in days if day <= today), default=None)
    first = start or data_from

    ins = _by(moved_in, lambda day: day.replace(day=1) if shown(day) else None)
    outs = _by(moved_out, lambda day: day.replace(day=1) if shown(day) else None)
    ins_fy = _by(moved_in, lambda day: indian_fy(day) if day <= today else None)
    outs_fy = _by(moved_out, lambda day: indian_fy(day) if day <= today else None)

    def unclear_note(
        reasons: Mapping[str, Collection[date]], word: str, inside: Callable[[date], bool]
    ) -> str | None:
        return join_notes(
            *(
                text.format(period=word) if any(map(inside, left_out)) else None
                for text, left_out in reasons.items()
            )
        )

    months = []
    for month in _months(first, today) if first else []:
        note = unclear_note(
            unclear_days, "month", lambda day, month=month: shown(day) and day.replace(day=1) == month
        )
        months.append(
            MonthlyCashflowData(
                month_key=f"{month:%Y-%m}",
                label=f"{month:%b %y}",
                **_figures(ins[month], outs[month]),
                unclear=note is not None,
                note=note,
            )
        )
    years = []
    for fy in _years(data_from, today) if data_from else []:
        note = unclear_note(
            year_reasons, "financial year", lambda day, fy=fy: day <= today and indian_fy(day) == fy
        )
        years.append(
            AnnualCashflowData(
                fy=fy,
                label=f"FY {fy}",
                **_figures(ins_fy[fy], outs_fy[fy]),
                is_current=fy == indian_fy(today),
                unclear=note is not None,
                note=note,
            )
        )
    return MonthlyCashflows(
        months=months,
        switched=f"{to_paisa(sum((a for day, a in switched.items() if shown(day)), ZERO)):.2f}",
        switched_ever=f"{to_paisa(sum((a for day, a in switched.items() if day <= today), ZERO)):.2f}",
        net=_figures(sum(ins.values(), ZERO), sum(outs.values(), ZERO))["net"],
        us_basis=us_basis,
        us_errors=list(deposit_errors) if us_basis == US_FLOWS_UNKNOWN else [],
        data_from=data_from,
        years=years,
        notes=_scope_notes(ledger, cash_balances, unknown_dates=unknown_dates, pan=pan, bucket=bucket),
    )
