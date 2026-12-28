"""Money put in and taken out by calendar month, for the family or one person."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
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
    own_moves_with_uncounted_money,
)
from chavanni.core.broker_deposits import BrokerDeposit, BrokerDepositsError, load_broker_deposits
from chavanni.core.clock import add_months
from chavanni.core.labels import join_notes
from chavanni.core.ledger.engine import (
    CASH_LEDGER_KINDS,
    acquisition_date,
    event_facts,
    statement_balance_adds_nothing,
)
from chavanni.core.ledger.models import (
    US_MONEY_BUCKETS,
    ZERO,
    Instrument,
    Ledger,
    LedgerEvent,
    classify_asset_label,
    normalize_currency,
)
from chavanni.core.rounding import to_paisa

# Money that these move stays at the broker, so it is no money in or out for a person whose own bank
# transfers are saved. Vests and transfers bring in or take out something other than that money.
_BROKER_MONEY_TYPES = frozenset({"BUY", "OPENING_LOT", "SELL", "REDEMPTION", "DIVIDEND", "INTEREST"})

US_FLOWS_FROM_DEPOSITS = "deposits"
US_FLOWS_LEFT_OUT = "left_out"
US_FLOWS_UNKNOWN = "unknown"

_GIFT_NOTE = (
    "Transfers between family members in this month could not be matched; their amounts are left out."
)
_FX_NOTE = (
    "An exchange rate is missing for a foreign transaction in this month; its amount is left out."
)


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
class MonthlyCashflows:
    # Every month from the start to today, also those in which nothing moved.
    months: list[MonthlyCashflowData]
    # What came in less what went out over all of them.
    net: str
    # How US money is treated: one of the US_FLOWS_* values, or None when nothing here depends on
    # saved broker deposits.
    us_basis: str | None
    # What is wrong with the saved deposits, when that keeps US money out.
    us_errors: list[str]
    # The first day money moved, also before the start.
    data_from: date | None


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


def monthly_cashflows(
    ledger: Ledger,
    conn: sqlite3.Connection,
    *,
    pan: str | None,
    bucket: str,
    start: date | None,
    today: date,
) -> MonthlyCashflows:
    """Money in and out from `start` to `today`, both included; without a start, all of it."""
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
    gift_unclear_days: set[date] = set()
    fx_unclear_days: set[date] = set()
    us_left_out_days: set[date] = set()
    for ev in ledger.events:
        if ev.id in internal_ids or statement_balance_adds_nothing(ev):
            continue
        acc = ledger.accounts.get(ev.account_id)
        if acc is None or acc.status == "superseded":
            continue
        if pan and acc.owner_pan != pan:
            continue
        inst = ledger.instruments[ev.instrument_id]
        if not inst.matches_bucket(bucket):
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
            gift_unclear_days.add(ev.trade_date)
            continue
        if getattr(ev, "fx_missing_date", None) is not None and (
            ev.event_type in INFLOW_TYPES
            or ev.event_type in OUTFLOW_TYPES
            or (ev.event_type == "INTEREST" and inst.kind not in CASH_LEDGER_KINDS)
        ):
            fx_unclear_days.add(
                acquisition_date(ev) if ev.event_type in INFLOW_TYPES else ev.trade_date
            )
            continue
        inflow_details = event_facts(ledger, ev) if ev.event_type in INFLOW_TYPES else None
        if inflow_details is not None:
            if not (inflow_details.cost_known and inflow_details.acquired_known):
                # Unknown cost, or cost entered without its purchase date: not money put in.
                continue
            flow_date = acquisition_date(ev)
        else:
            flow_date = ev.trade_date
        inside = gift_inside.get(ev.id, ZERO)
        if inside > ZERO and inside >= abs(ev.quantity):
            continue
        if ev.event_type in INFLOW_TYPES:
            amount = ev.amount + ev.fees
            moved_in[flow_date] += (
                gift_cashflow_outside(amount, ev, inside) if inside > ZERO else amount
            )
        elif ev.event_type in OUTFLOW_TYPES:
            amount = dividend_cash_received(ev)
            moved_out[flow_date] += (
                gift_cashflow_outside(amount, ev, inside) if inside > ZERO else amount
            )
        elif ev.event_type == "INTEREST" and inst.kind not in CASH_LEDGER_KINDS and ev.amount > ZERO:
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

    days = moved_in.keys() | moved_out.keys() | gift_unclear_days | fx_unclear_days
    data_from = min((day for day in days if day <= today), default=None)
    first = start or data_from

    def by_month(flows: dict[date, Decimal]) -> dict[date, Decimal]:
        out: dict[date, Decimal] = defaultdict(Decimal)
        for day, amount in flows.items():
            if shown(day):
                out[day.replace(day=1)] += amount
        return out

    ins, outs = by_month(moved_in), by_month(moved_out)
    gift_months = {day.replace(day=1) for day in gift_unclear_days if shown(day)}
    fx_months = {day.replace(day=1) for day in fx_unclear_days if shown(day)}
    return MonthlyCashflows(
        months=[
            MonthlyCashflowData(
                month_key=f"{month:%Y-%m}",
                label=f"{month:%b %y}",
                inflow=f"{to_paisa(ins[month]):.2f}",
                outflow=f"{to_paisa(outs[month]):.2f}",
                net=f"{to_paisa(ins[month] - outs[month]):.2f}",
                unclear=month in gift_months or month in fx_months,
                note=join_notes(
                    _GIFT_NOTE if month in gift_months else None,
                    _FX_NOTE if month in fx_months else None,
                ),
            )
            for month in (_months(first, today) if first else [])
        ],
        net=f"{to_paisa(sum(ins.values(), ZERO) - sum(outs.values(), ZERO)):.2f}",
        us_basis=us_basis,
        us_errors=list(deposit_errors) if us_basis == US_FLOWS_UNKNOWN else [],
        data_from=data_from,
    )
