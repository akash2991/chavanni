"""Overview dashboard calculations: totals, returns, allocation, freshness and cashflows."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from chavanni.core.analytics.bank_worth import (
    BankInNetWorth,
    bank_in_net_worth,
    bank_reasons,
    shares_with_bank,
)
from chavanni.core.analytics.cashflows import (
    AnnualCashflowData,
    MonthlyCashflowData,
    monthly_cashflows,
)
from chavanni.core.analytics.exposure import (
    BANK_ACCOUNTS,
    CASH,
    US_WALLET,
    asset_held,
    investment_type,
)
from chavanni.core.analytics.holdings_split import fit_to_paisa
from chavanni.core.analytics.loan_worth import loan_reasons
from chavanni.core.analytics.lookthrough import (
    compute_look_through,
    equity_market_cap_eligibility,
)
from chavanni.core.analytics.returns import (
    LongStep,
    day_change_summary,
    merge_twr_period_exclusions,
    portfolio_totals,
    returns_left_out,
    twr_and_series,
)
from chavanni.core.analytics.risk_notes import compute_risk_notes
from chavanni.core.analytics.summary import thinned
from chavanni.core.bank.money import BANK_LABEL, BankMoney, bank_total_on
from chavanni.core.clock import add_months
from chavanni.core.config import Config
from chavanni.core.jobs import latest_feed_check, latest_feed_data_date
from chavanni.core.ledger.cash_in_hand import (
    CashInHand,
    cash_in_hand_in_scope,
    cash_in_hand_on,
)
from chavanni.core.ledger.engine import (
    compute_holdings,
    compute_reconcile,
    foreign_holding_breakdowns,
    has_scope_events,
    replay_lots,
    scheme_class_on,
)
from chavanni.core.ledger.models import (
    HUNDRED,
    ZERO,
    ForeignHoldingBreakdown,
    HoldingSummary,
    Ledger,
    ReplayResult,
)
from chavanni.core.ledger.quality import (
    COST_UNKNOWN,
    FD_BALANCE_ESTIMATED,
    FD_SNAPSHOT_ONLY,
    GIFT_MATCH_AMBIGUOUS,
    PRINCIPAL_REPAYMENT_UNMATCHED,
    PURCHASE_DATE_UNKNOWN,
    RETURN_LEFT_OUT_LABELS,
    TWR_LEFT_OUT_REASONS,
    UNITS_MISMATCH,
    UNRECORDED_US_SPLIT,
    QualityReason,
    figure_quality,
    holding_quality,
    make_reason,
    mismatch_reasons,
    provenance_dates,
    reasons_except,
    returns_quality,
    split_date_left_out_note,
)
from chavanni.core.ledger.us_wallet import us_wallet_reasons
from chavanni.core.loans.owed import LoanPart, LoanTotals, loan_totals, loans_in_scope
from chavanni.core.log_redaction import redact_text
from chavanni.core.pans import pan_ids
from chavanni.core.rounding import to_paisa
from chavanni.core.settings import effective_staleness_days, source_staleness_limit

_MAX_CHART_POINTS = 400


@dataclass(slots=True)
class FreshnessChipData:
    source_kind: str
    label: str
    last_date: str | None
    age_days: int | None
    stale: bool
    last_checked_at: str | None


@dataclass(slots=True)
class AllocationRowData:
    label: str
    cost_basis: str | None
    market_value: str | None
    pct: str | None
    day_change: str | None
    unrealized_gain: str | None
    unrealized_gain_pct: str | None
    bonus_stripping_adjustment: str
    cost_unknown_count: int
    cost_unknown_value: str | None
    unpriced_count: int
    rate_missing_count: int
    quality: Any
    # Set only when every holding in the row is in this one foreign currency.
    native_currency: str | None = None
    native_cost_basis: str | None = None
    native_market_value: str | None = None
    native_unrealized_gain: str | None = None
    native_unrealized_gain_pct: str | None = None


@dataclass(slots=True)
class BreakdownSliceData:
    label: str
    value: str
    pct: str


@dataclass(slots=True)
class TwrPointData:
    as_of: str
    # Holdings, dollar cash and bank money less loans, as in net worth.
    portfolio_value: str
    invested: str
    twr_pct: str | None
    benchmark_pct: str | None
    # The bank's part of `portfolio_value`. None on a day no statement covers yet.
    bank_value: str | None = None
    second_benchmark_pct: str | None = None
    # What the loans took off `portfolio_value`. None before the first one began.
    loans_value: str | None = None


@dataclass(slots=True)
class OverviewHoldingData:
    instrument_id: int
    name: str
    kind: str
    market_value: str
    cost_basis: str | None
    weight_pct: str
    unrealized_gain: str | None
    unrealized_gain_pct: str | None
    day_change: str | None
    day_change_pct: str | None
    pending_bonus_note: str | None
    native_currency: str | None = None
    native_market_value: str | None = None
    native_unrealized_gain: str | None = None
    native_unrealized_gain_pct: str | None = None


@dataclass(slots=True)
class BenchmarkEquivalentData:
    benchmark_xirr_pct: str | None = None
    benchmark_annualised: bool = True
    simulated_value: str | None = None
    counted_value: str | None = None
    diff_amount: str | None = None
    reason_code: str | None = None
    reason: str | None = None


@dataclass(slots=True)
class OverviewData:
    as_of: str
    scope_label: str
    net_worth: str | None
    total_invested: str | None
    total_gain: str | None
    gain_cost: str | None
    total_gain_pct: str | None
    bonus_stripping_adjustment: str
    day_change: str | None
    day_change_pct: str | None
    day_change_holdings_count: int
    day_change_dates: list[str]
    twr_pct: str | None
    twr_annualised: bool
    benchmark_twr_pct: str | None
    benchmark_label: str | None
    second_benchmark_twr_pct: str | None
    second_benchmark_label: str | None
    xirr_pct: str | None
    xirr_annualised: bool
    xirr_multi_root_warning: bool
    benchmark_equivalent: BenchmarkEquivalentData
    lead_sentence: str
    freshness_chips: list[FreshnessChipData]
    allocation_rows: list[AllocationRowData]
    # The same money by how it is held and by what it is: see `exposure`.
    investment_rows: list[AllocationRowData]
    asset_rows: list[AllocationRowData]
    twr_series: list[TwrPointData]
    recent_events: list[Any]
    risk_notes: list[Any]
    holdings_count: int
    asset_mix: list[BreakdownSliceData]
    market_cap_mix: list[BreakdownSliceData]
    market_cap_eligible_count: int
    market_cap_unpriced_count: int
    market_cap_rate_missing_count: int
    sector_mix: list[BreakdownSliceData]
    top_holdings: list[OverviewHoldingData]
    top_gainers: list[OverviewHoldingData]
    top_losers: list[OverviewHoldingData]
    monthly_cashflows: list[MonthlyCashflowData]
    annual_cashflows: list[AnnualCashflowData]
    cashflow_notes: list[str]
    switched_between_funds: str
    cost_unknown_count: int
    cost_unknown_value: str | None
    fd_snapshot_value: str | None
    us_wallet_value: str | None
    us_wallet_cost_unknown: str | None
    unpriced_count: int
    rate_missing_count: int
    xirr_excluded_count: int
    pending_bonus_note: str | None
    twr_excluded_count: int
    returns_left_out: list[tuple[str, str, int, bool]]
    # (instrument id, name) of shares this period's TWR leaves out until a split date is checked.
    twr_split_date_shares: list[tuple[int, str]]
    twr_long_steps: list[tuple[str, LongStep]]
    net_worth_quality: Any
    day_change_quality: Any
    invested_quality: Any
    gain_quality: Any
    xirr_quality: Any
    twr_quality: Any
    price_dates: list[str]
    statement_dates: dict[str, Any]
    import_dates: dict[str, Any]
    # How Monthly Cashflows treats US money: one of the US_FLOWS_* values, or None when nothing in it
    # depends on saved broker deposits.
    us_cashflow_basis: str | None
    # What is wrong with the saved deposits, when that keeps US money out of the chart.
    us_cashflow_errors: list[str]
    look_through_dates: list[str]
    bank: BankInNetWorth
    # What `net_worth` is before `loans` are taken off.
    total_assets: str | None
    # None without a loan in the scope.
    loans: LoanTotals | None


def _s(v: Decimal | None, places: int = 2) -> str | None:
    if v is None:
        return None
    if places == 4:
        return f"{v:.4f}"
    if places == 1:
        return f"{v:.1f}"
    # Money on every screen uses the same paisa rounding as tax and holdings.
    return f"{to_paisa(v):.2f}"


def bucket_label(bucket: str) -> str:
    return {
        "mutual_funds": "Mutual Funds",
        "funds": "Mutual Funds",
        "us_stocks": "US Stocks",
        "india_stocks": "India Stocks",
        "stocks": "Stocks",
        "etfs": "ETFs",
        "equity": "Stocks & ETFs",
        "nps": "NPS",
        "epf": "EPF",
        "ppf": "PPF",
        "rsus": "RSUs",
        "esops": "ESOPs",
        "pms": "PMS",
        "fixed_gold": "Fixed & Gold",
    }.get(bucket, bucket.replace("_", " ").title())


def period_start(period: str, today: date) -> date:
    if period == "1M":
        return today - timedelta(days=30)
    if period == "6M":
        return today - timedelta(days=182)
    if period == "1Y":
        return today - timedelta(days=365)
    if period == "5Y":
        return today - timedelta(days=365 * 5)
    if period == "FY":
        yr = today.year if today.month >= 4 else today.year - 1
        return date(yr, 4, 1)
    if period == "CY":
        return date(today.year, 1, 1)
    return date(2000, 1, 1)


def _money_on(
    accounts: Sequence[BankMoney], cash: Sequence[CashInHand], day: date
) -> Decimal | None:
    known = [v for v in (bank_total_on(accounts, day), cash_in_hand_on(cash, day)) if v is not None]
    return sum(known, ZERO) if known else None


def _bank_only_series(
    ledger: Ledger, accounts: Sequence[BankMoney], cash: Sequence[CashInHand],
    loans: Sequence[LoanPart], start: date, today: date,
) -> list[TwrPointData]:
    """Net worth over time of someone with only bank money or cash in hand, ever. Nothing is invested."""
    known = [m.days[0] for m in (*accounts, *cash) if m.days and m.days[0] <= today]
    if not known:
        return []
    first = max(start, min(known))
    days = thinned([first + timedelta(days=n) for n in range((today - first).days + 1)], _MAX_CHART_POINTS)
    return [
        TwrPointData(
            as_of=day.isoformat(), portfolio_value=_s(value - (off.net if off is not None else ZERO)),
            invested="0.00", twr_pct=None, benchmark_pct=None, bank_value=_s(bank_total_on(accounts, day)),
            loans_value=_s(off.net if off is not None else None),
        )
        for day in days
        if (value := _money_on(accounts, cash, day)) is not None
        for off in (loan_totals(ledger, loans, day),)
    ]


def format_inr_lead(val: Decimal) -> str:
    abs_v = abs(val)
    sign = "−" if val < ZERO else ""
    if abs_v >= Decimal("10000000"):
        return f"{sign}₹{(abs_v / Decimal('10000000')):.2f} Cr"
    if abs_v >= Decimal("100000"):
        return f"{sign}₹{(abs_v / Decimal('100000')):.2f} L"
    return f"{sign}₹{abs_v:,.0f}"


def _native_row_figures(
    holdings: list[HoldingSummary],
    foreign: Mapping[int, ForeignHoldingBreakdown],
) -> dict[str, str | None]:
    """An allocation row's figures in the one foreign currency all its holdings share.

    Counts the same holdings as the rupee figures: priced ones, and for cost and gain only those
    whose cost is known. A figure missing for any counted holding leaves the total unknown.
    """
    parts = [foreign.get(h.instrument_id) for h in holdings]
    currencies = {p.native_currency if p is not None else None for p in parts}
    if len(currencies) != 1 or None in currencies:
        return {}

    def total(values: list[Decimal | None]) -> Decimal | None:
        known = [v for v in values if v is not None]
        return sum(known, ZERO) if known and len(known) == len(values) else None

    priced = [
        (h, p) for h, p in zip(holdings, parts, strict=True) if p and h.market_value is not None
    ]
    costed = [p for h, p in priced if h.cost_basis is not None]
    gain = total([p.native_unrealized_gain for p in costed])
    costed_value = total([p.native_market_value for p in costed])
    # Value less gain is the tax cost, which the rupee percentage is also taken on.
    gain_base = costed_value - gain if costed_value is not None and gain is not None else None
    gain_pct = (
        gain / gain_base * HUNDRED
        if gain is not None and gain_base is not None and gain_base > ZERO
        else None
    )
    return {
        "native_currency": currencies.pop(),
        "native_cost_basis": _s(total([p.native_cost_basis for p in costed])),
        "native_market_value": _s(total([p.native_market_value for _, p in priced])),
        "native_unrealized_gain": _s(gain),
        "native_unrealized_gain_pct": _s(gain_pct, 1),
    }


_ROW_SUMS = (
    "cost", "adj", "gain", "gain_cost", "val", "day", "known", "gain_known", "unknown",
    "unknown_val", "unpriced", "rate_missing", "priced", "day_has",
)


def _allocation_label(ledger: Ledger, instrument_id: int) -> str:
    fund_class = scheme_class_on(ledger, instrument_id, ledger.as_of)
    return ledger.instruments[instrument_id].allocation_label(
        fund_class.basis, guessed=fund_class.guessed
    )


def _snapshot_only_reasons(holdings: Sequence[HoldingSummary]) -> list[QualityReason]:
    """Deposits known only by a balance: their cost and history are missing from the row."""
    snapshots = [h for h in holdings if h.balance_only and not h.is_cash]
    values = [h.market_value for h in snapshots if h.market_value is not None]
    return [make_reason(FD_SNAPSHOT_ONLY, count=len(values), value=sum(values, ZERO))] if values else []


def _allocation_rows(
    ledger: Ledger,
    holdings: Sequence[HoldingSummary],
    label_of: Callable[[int], str],
    bank: BankInNetWorth,
    bank_label: str,
    *,
    left_out: Mapping[str, Sequence[QualityReason]],
    mismatches: Sequence[Any],
    qualities: Mapping[int, Any],
    foreign: Mapping[int, ForeignHoldingBreakdown],
    pan: str | None,
    exact: bool = False,
) -> list[AllocationRowData]:
    """Holdings and bank money added up by `label_of`, largest first.

    `exact` rounds the values so that they add up to the rounded total. `left_out` is what a label
    lacks besides its holdings: it has a row for that alone, without a value.
    """
    mismatches_by_label: dict[str, list] = {}
    for r in mismatches:
        if r.instrument_id in ledger.instruments:
            mismatches_by_label.setdefault(label_of(r.instrument_id), []).extend(
                mismatch_reasons(ledger, [r], pan=pan)
            )
    alloc_map: dict[str, dict[str, Decimal]] = {}
    alloc_holdings: dict[str, list] = {}
    for h in holdings:
        lbl = label_of(h.instrument_id)
        alloc_holdings.setdefault(lbl, []).append(h)
        entry = alloc_map.setdefault(lbl, dict.fromkeys(_ROW_SUMS, ZERO))
        if h.market_value is None:
            # A holding with no price counts only as unpriced, whatever its cost.
            entry["unpriced"] += Decimal("1")
            if h.fx_missing_date is not None:
                entry["rate_missing"] += Decimal("1")
        else:
            entry["priced"] += Decimal("1")
            entry["val"] += h.market_value
            if h.cost_basis is None:
                entry["unknown"] += Decimal("1")
                entry["unknown_val"] += h.market_value
            else:
                entry["known"] += Decimal("1")
                entry["cost"] += h.cost_basis
                entry["adj"] += h.bonus_stripping_adjustment
                # A property without a value of its own has a cost but no gain.
                if h.unrealized_gain is not None:
                    entry["gain_known"] += Decimal("1")
                    entry["gain"] += h.unrealized_gain
                    entry["gain_cost"] += h.cost_basis + h.bonus_stripping_adjustment
        if h.market_value is not None and h.day_change is not None:
            entry["day_has"] += Decimal("1")
            entry["day"] += h.day_change

    if bank.accounts:
        # Only a value: bank money has no cost, gain or price.
        entry = alloc_map.setdefault(bank_label, dict.fromkeys(_ROW_SUMS, ZERO))
        entry["val"] += bank.value or ZERO
        entry["priced"] += ZERO if bank.value is None else Decimal("1")

    for lbl in left_out:
        alloc_map.setdefault(lbl, dict.fromkeys(_ROW_SUMS, ZERO))

    # Cost and gain per row cover only priced holdings whose cost is known, as the headline
    # invested does, so the rows add up to it; the rest is reported per row as
    # cost_unknown_* (priced) and unpriced_count (no price).
    alloc_rows: list[AllocationRowData] = []
    ordered = sorted(alloc_map.items(), key=lambda x: x[1]["val"], reverse=True)
    tot_v = sum((d["val"] for _, d in ordered), ZERO)
    shown = {lbl: d["val"] for lbl, d in ordered if d["priced"] > ZERO}
    if exact:
        shown = dict(zip(shown, fit_to_paisa(list(shown.values()), tot_v), strict=True))
    for lbl, d in ordered:
        banked = lbl == bank_label and bool(bank.accounts)
        any_known = d["known"] > ZERO
        ug = d["gain"] if d["gain_known"] > ZERO else None
        ug_pct = (ug / d["gain_cost"] * HUNDRED) if ug is not None and d["gain_cost"] > ZERO else None
        pct = (d["val"] / tot_v * HUNDRED) if d["priced"] > ZERO and tot_v > ZERO else None
        row_quality = figure_quality(
            "allocation",
            reasons_except(
                (qualities[h.instrument_id] for h in alloc_holdings.get(lbl, ())),
                {UNITS_MISMATCH},
            )
            + mismatches_by_label.get(lbl, [])
            + _snapshot_only_reasons(alloc_holdings.get(lbl, ()))
            + (bank_reasons(bank) if banked else [])
            + list(left_out.get(lbl, ())),
            figure_known=d["priced"] > ZERO,
        )
        alloc_rows.append(
            AllocationRowData(
                label=lbl,
                cost_basis=(_s(d["cost"]) or "0.00") if any_known else None,
                market_value=_s(shown.get(lbl)),
                pct=f"{pct:.1f}" if pct is not None else None,
                day_change=_s(d["day"]) if d["day_has"] > ZERO else None,
                unrealized_gain=_s(ug),
                unrealized_gain_pct=_s(ug_pct, 1),
                bonus_stripping_adjustment=_s(d["adj"]) or "0.00",
                cost_unknown_count=int(d["unknown"]),
                cost_unknown_value=_s(d["unknown_val"]) if d["unknown"] > ZERO else None,
                unpriced_count=int(d["unpriced"]),
                rate_missing_count=int(d["rate_missing"]),
                quality=row_quality,
                **({} if banked else _native_row_figures(alloc_holdings.get(lbl, []), foreign)),
            )
        )
    return alloc_rows


def _map_overview_holding(
    h: HoldingSummary,
    total_market_value: Decimal,
    foreign: Mapping[int, ForeignHoldingBreakdown],
    ledger: Ledger,
) -> OverviewHoldingData:
    mv = h.market_value or ZERO
    wt = (mv / total_market_value * HUNDRED) if total_market_value > ZERO else ZERO
    native = foreign.get(h.instrument_id)
    inst = ledger.instruments.get(h.instrument_id)
    return OverviewHoldingData(
        instrument_id=h.instrument_id,
        name=inst.display_name if inst is not None else h.name,
        kind=h.kind,
        market_value=_s(mv) or "0.00",
        cost_basis=_s(h.cost_basis),
        weight_pct=f"{wt:.1f}",
        unrealized_gain=_s(h.unrealized_gain),
        unrealized_gain_pct=_s(h.unrealized_gain_pct, 1),
        day_change=_s(h.day_change),
        day_change_pct=_s(h.day_change_pct, 1),
        pending_bonus_note=h.pending_bonus_note,
        native_currency=native.native_currency if native is not None else None,
        native_market_value=_s(native.native_market_value) if native is not None else None,
        native_unrealized_gain=_s(native.native_unrealized_gain) if native is not None else None,
        native_unrealized_gain_pct=(
            _s(native.native_unrealized_gain_pct, 1) if native is not None else None
        ),
    )


def freshness_chips(
    ledger: Ledger,
    conn: sqlite3.Connection,
    *,
    today: date,
    staleness: Mapping[str, int],
) -> list[FreshnessChipData]:
    """How old each kind of statement and price feed is, against the limits in Settings.

    Always for the whole family, whatever the person filter.
    """
    nav_thresh = int(staleness.get("amfi_nav", 3))
    bhav_thresh = int(staleness.get("nse_bhavcopy", 4))

    chips: list[FreshnessChipData] = []
    cas_chip_labels = {
        "cas_cams": "CAMS/KFintech CAS",
        "cas_kfintech": "CAMS/KFintech CAS",
        "cas_mfcentral": "MFCentral CAS",
        "cas_nsdl": "NSDL Demat CAS",
        "cas_cdsl": "CDSL Demat CAS",
    }
    cas_candidates = [
        (k, ledger.import_latest_dates[k])
        for k in ("cas_cams", "cas_kfintech", "cas_mfcentral", "cas_nsdl", "cas_cdsl")
        if k in ledger.import_latest_dates
    ]
    if cas_candidates:
        cas_kind, cas_last = max(cas_candidates, key=lambda kv: kv[1])
        cas_age = (today - cas_last).days
        cas_thresh = source_staleness_limit(cas_kind, staleness)
        chips.append(
            FreshnessChipData(
                source_kind=cas_kind,
                label=cas_chip_labels.get(cas_kind, "CAS"),
                last_date=cas_last.isoformat(),
                age_days=cas_age,
                stale=(cas_age > cas_thresh),
                last_checked_at=None,
            )
        )
    for sk, label in [
        ("zerodha_tradebook", "Zerodha"),
        ("cdsl_dpc9", "CDSL transaction file"),
    ]:
        last_d = ledger.import_latest_dates.get(sk)
        if last_d is not None:
            age = (today - last_d).days
            thresh = source_staleness_limit(sk, staleness)
            chips.append(
                FreshnessChipData(
                    source_kind=sk,
                    label=label,
                    last_date=last_d.isoformat(),
                    age_days=age,
                    stale=(age > thresh),
                    last_checked_at=None,
                )
            )
    # Feed freshness chips: age is the date of the data fetched, not when the job last ran, so a
    # job that succeeds but only finds old prices still shows as old.
    # Omit feed chips on an empty ledger so a fresh install doesn't show stale-feed noise in Inbox.
    # Use a ledger-wide check so feed chips don't flicker inconsistently across PAN/bucket filters
    # or import formats.
    has_any_snapshots = any(
        snap.as_of <= ledger.as_of
        and (acc := ledger.accounts.get(snap.account_id)) is not None
        and acc.status != "superseded"
        and acc.superseded_by is None
        for snap in ledger.snapshots
    )
    has_ledger_data = bool(has_scope_events(ledger) or has_any_snapshots or chips)
    if has_ledger_data:
        for jname, label, thresh in [
            ("sync-nav", "AMFI NAV", nav_thresh),
            ("sync-bhavcopy", "NSE Bhavcopy", bhav_thresh),
        ]:
            check = latest_feed_check(conn, jname)
            ld = latest_feed_data_date(conn, jname)
            age = (today - ld).days if ld else None
            chips.append(
                FreshnessChipData(
                    source_kind=jname,
                    label=label,
                    last_date=ld.isoformat() if ld else None,
                    age_days=age,
                    stale=(age is None or age > thresh),
                    last_checked_at=check.last_checked_at,
                )
            )
        bld = latest_feed_data_date(conn, "sync-benchmark")
        bage = (today - bld).days if bld else None
        chips.append(
            FreshnessChipData(
                source_kind="sync-benchmark",
                label="Nifty 50",
                last_date=bld.isoformat() if bld else None,
                age_days=bage,
                stale=(bage is None or bage > max(nav_thresh, 5)),
                last_checked_at=latest_feed_check(conn, "sync-benchmark").last_checked_at,
            )
        )
    return chips


def compute_overview(
    ledger: Ledger,
    conn: sqlite3.Connection,
    cfg: Config,
    *,
    pan: str | None,
    bucket: str,
    period: str,
    today: date,
    replay: ReplayResult | None = None,
    native_ledger: Ledger | None = None,
    native_replay: ReplayResult | None = None,
) -> OverviewData:
    """Compute every figure the Overview page and API show for one scope and period.

    `native_ledger` adds the dollar figures of foreign holdings; without it they stay unset.
    """
    from chavanni.core.ledger.models import require_rupee_ledger

    require_rupee_ledger(ledger, "compute_overview")
    rep = replay if replay is not None else replay_lots(ledger)
    holdings_list = compute_holdings(ledger, rep, pan=pan or None, bucket=bucket)
    foreign_map = foreign_holding_breakdowns(
        ledger,
        native_ledger,
        holdings_list,
        native_replay=native_replay,
        pan=pan or None,
        bucket=bucket,
    )

    # Invested, gain and XIRR leave out holdings whose cost or purchase date is unknown
    # (core/ledger/quality.py); net worth still includes their market value.
    totals = portfolio_totals(ledger, holdings_list, pan=pan or None, bucket=bucket, replay=rep)
    net_worth_opt = totals.net_worth
    total_gain = totals.gain
    total_gain_pct = totals.gain_pct
    day_summary = day_change_summary(holdings_list)
    day_change = day_summary.change
    day_chg_pct = day_summary.change_pct

    start_d = period_start(period.upper(), today)
    twr_res = twr_and_series(
        ledger,
        start_d,
        today,
        pan=pan or None,
        bucket=bucket,
        max_points=_MAX_CHART_POINTS,
        replay=rep,
    )
    xirr_res = totals.xirr

    staleness = effective_staleness_days(conn, cfg)
    reconcile_rows_ov = compute_reconcile(ledger, pan=pan or None, bucket=bucket)
    ov_left_out = returns_left_out(ledger, rep, pan=pan or None, bucket=bucket)
    hq_by_inst = {
        h.instrument_id: holding_quality(
            ledger,
            h,
            replay=rep,
            reconcile_rows=reconcile_rows_ov,
            pan=pan or None,
            bucket=bucket,
            staleness_days=staleness,
            left_out=ov_left_out,
        )
        for h in holdings_list
    }
    has_events_ov = has_scope_events(ledger, pan=pan or None, bucket=bucket)
    scope_mismatches = mismatch_reasons(ledger, reconcile_rows_ov, pan=pan or None)
    bank = bank_in_net_worth(
        ledger, today=today, staleness=staleness, pan=pan or None, bucket=bucket
    )
    cash = cash_in_hand_in_scope(ledger, pan=pan or None, bucket=bucket)
    loan_parts = loans_in_scope(ledger, pan=pan or None, bucket=bucket)
    is_empty_ov = (
        not holdings_list and not has_events_ov and not scope_mismatches and not bank.accounts
        and totals.loans is None
    )
    total_parts = (
        reasons_except(hq_by_inst.values(), {UNITS_MISMATCH})
        + scope_mismatches
        + us_wallet_reasons(ledger, pan=pan or None, bucket=bucket)
    )
    net_quality = figure_quality(
        "net_worth",
        total_parts + bank_reasons(bank) + loan_reasons(loan_parts, ledger.as_of),
        figure_known=net_worth_opt is not None,
        empty=is_empty_ov,
    )
    day_quality = figure_quality(
        "day_change",
        total_parts,
        figure_known=day_change is not None,
        empty=is_empty_ov,
    )
    invested_quality = figure_quality(
        "invested",
        hq_by_inst.values(),
        figure_known=totals.invested is not None,
        empty=is_empty_ov,
    )
    gain_quality = figure_quality(
        "unrealized_gain",
        total_parts,
        figure_known=total_gain is not None,
        empty=is_empty_ov,
    )
    xirr_quality = returns_quality(
        ov_left_out,
        holdings_list,
        hq_by_inst,
        ledger=ledger,
        reconcile_rows=reconcile_rows_ov,
        pan=pan or None,
        mode="xirr",
        figure_known=xirr_res.rate_pct is not None,
        empty=is_empty_ov,
    )
    twr_quality = returns_quality(
        ov_left_out,
        holdings_list,
        hq_by_inst,
        ledger=ledger,
        reconcile_rows=reconcile_rows_ov,
        pan=pan or None,
        mode="twr",
        figure_known=twr_res.twr_pct is not None,
        empty=is_empty_ov,
        old_price_ids=twr_res.old_price_ids,
        extra_fx_excluded_dates=twr_res.fx_missing_dates,
        extra_split_excluded_ids=twr_res.split_excluded_ids,
        extra_split_date_ids=twr_res.split_date_ids,
    )
    provenance = provenance_dates(ledger, holdings_list, pan=pan or None)

    scope_label = (
        f"PAN {redact_text(ledger.pans[pan].label)}" if pan and pan in ledger.pans else "Family"
    )
    if bucket != "all":
        scope_label = f"{scope_label} · {bucket_label(bucket)}"

    if is_empty_ov:
        lead = f"{scope_label} has no holdings yet."
    elif net_worth_opt is None and totals.unpriced_count == totals.rate_missing_count:
        lead = (
            f"{scope_label} has no holdings with a value yet. Enter the missing exchange rates in "
            "Settings to value positions."
        )
    elif net_worth_opt is None and totals.rate_missing_count:
        lead = (
            f"{scope_label} has no holdings with a value yet. Sync prices, and enter the missing "
            "exchange rates in Settings, to value positions."
        )
    elif net_worth_opt is None:
        lead = f"{scope_label} has no priced holdings yet. Sync AMFI NAVs or NSE Bhavcopy to value positions."
    else:
        twr_txt = (
            f"{twr_res.twr_pct:.1f}%{' p.a.' if twr_res.annualised else ''}"
            if twr_res.twr_pct is not None
            else "—"
        )
        xirr_txt = (
            f"{xirr_res.rate_pct:.1f}%{' p.a.' if xirr_res.annualised else ''}"
            if xirr_res.rate_pct is not None
            else "—"
        )
        if total_gain_pct is not None:
            gain_word = "up" if total_gain_pct >= ZERO else "down"
            cost_txt = f"{gain_word} {abs(total_gain_pct):.1f}% on cost"
        elif total_gain is not None:
            cost_txt = f"gain is {format_inr_lead(total_gain)}"
        elif not holdings_list and bank.accounts and totals.loans is None:
            cost_txt = "all of it in bank accounts"
        elif holdings_list and all(h.balance_only for h in holdings_list):
            cost_txt = (
                "all of it in cash"
                if any(h.cash_in_hand for h in holdings_list)
                else "gain is unknown on cash at US brokers"
                if all(h.us_wallet for h in holdings_list)
                else "gain is unavailable for FD snapshots"
            )
        else:
            from chavanni.core.ledger.quality import FX_RATE_MISSING

            gain_codes = {r.code for r in gain_quality.reasons}
            if FX_RATE_MISSING in gain_codes and COST_UNKNOWN not in gain_codes:
                cost_txt = "gain unknown until missing exchange rates are available"
            elif FX_RATE_MISSING in gain_codes and COST_UNKNOWN in gain_codes:
                cost_txt = "gain unknown until costs and exchange rates are available"
            else:
                cost_txt = "gain unknown until costs are entered"
        lead = (
            f"{scope_label} net worth is {format_inr_lead(net_worth_opt)}, {cost_txt}. "
            f"TWR · portfolio is {twr_txt}; XIRR · your money is {xirr_txt}"
        )
        if not lead.endswith("."):
            lead += "."
    if totals.cost_unknown_count:
        unknown_cost = [
            h for h in holdings_list if h.market_value is not None and h.cost_basis is None and not h.balance_only
        ]
        left_out_unknown = sum(
            1 for h in unknown_cost if ov_left_out.reasons.get(h.instrument_id)
        )
        included_unknown = max(0, len(unknown_cost) - left_out_unknown)
        if included_unknown == 0:
            n_unknown = totals.cost_unknown_count
            lead += (
                f" {n_unknown} holding{'s' if n_unknown != 1 else ''} with an unknown cost "
                f"{'are' if n_unknown != 1 else 'is'} left out of invested, gain and XIRR."
            )
        elif left_out_unknown == 0:
            lead += (
                f" {included_unknown} holding{'s' if included_unknown != 1 else ''} with an "
                f"unknown cost {'are' if included_unknown != 1 else 'is'} left out of invested "
                "and gain."
            )
        else:
            lead += (
                f" {left_out_unknown} holding{'s' if left_out_unknown != 1 else ''} with an "
                f"unknown cost {'are' if left_out_unknown != 1 else 'is'} left out of invested, "
                f"gain and XIRR; {included_unknown} more "
                f"{'are' if included_unknown != 1 else 'is'} left out of invested and gain."
            )
    for n_unvalued, missing in (
        (totals.unpriced_count - totals.rate_missing_count, "price"),
        (totals.rate_missing_count, "exchange rate"),
    ):
        if n_unvalued:
            lead += (
                f" {n_unvalued} holding{'s' if n_unvalued != 1 else ''} with no {missing} "
                f"{'are' if n_unvalued != 1 else 'is'} left out of invested and gain."
            )
    # Holdings whose open lots have a known cost but whose history does not (issue #84 review).
    # Count what the family/person return actually leaves out, not a holding's own return: a linked
    # merger's single-fund return is left out, while the portfolio return includes it.
    portfolio_left = ov_left_out.reasons
    n_date_only = sum(
        1
        for h in holdings_list
        if h.cost_basis is not None
        and PURCHASE_DATE_UNKNOWN in portfolio_left.get(h.instrument_id, ())
    )
    n_sold_cost = sum(
        1
        for h in holdings_list
        if h.cost_basis is not None
        and COST_UNKNOWN in portfolio_left.get(h.instrument_id, ())
        and PURCHASE_DATE_UNKNOWN not in portfolio_left.get(h.instrument_id, ())
    )
    if n_date_only > 0:
        lead += (
            f" XIRR also leaves out {n_date_only} holding{'s' if n_date_only != 1 else ''} "
            "with an unknown purchase date."
        )
    if n_sold_cost > 0:
        lead += (
            f" XIRR also leaves out {n_sold_cost} holding{'s' if n_sold_cost != 1 else ''} "
            "with an unknown cost for units already sold."
        )
    n_price_missing = sum(n for code, n in totals.left_out_counts if code == "price_missing")
    n_provident = sum(
        n for code, n in totals.left_out_counts if code == "provident_invested_unknown"
    )
    n_gift_ambiguous = sum(
        n for code, n in totals.left_out_counts if code == GIFT_MATCH_AMBIGUOUS
    )
    n_repayment = sum(
        n for code, n in totals.left_out_counts if code == PRINCIPAL_REPAYMENT_UNMATCHED
    )
    from chavanni.core.ledger.quality import FX_RATE_MISSING

    n_fx_excluded = sum(
        FX_RATE_MISSING in codes for codes in ov_left_out.twr_reasons.values()
    )
    n_fd_excluded = sum(
        FD_SNAPSHOT_ONLY in codes or FD_BALANCE_ESTIMATED in codes
        for codes in ov_left_out.twr_reasons.values()
    )
    xirr_split = {i for i, codes in portfolio_left.items() if UNRECORDED_US_SPLIT in codes}
    all_periods_split = {
        i for i, codes in ov_left_out.twr_reasons.items() if UNRECORDED_US_SPLIT in codes
    }
    twr_split = all_periods_split | twr_res.split_excluded_ids
    n_sales = max(
        0,
        totals.twr_excluded_count
        - n_price_missing
        - n_provident
        - n_gift_ambiguous
        - n_repayment
        - n_fd_excluded
        - n_fx_excluded
        - len(all_periods_split),
    )
    if n_sales > 0:
        lead += (
            f" XIRR and TWR leave out {n_sales} instrument{'s' if n_sales != 1 else ''} "
            "with a sale or transfer out whose price, value or earlier purchase is unknown."
        )
    if n_fx_excluded > 0:
        lead += (
            f" XIRR and TWR also leave out {n_fx_excluded} instrument"
            f"{'s' if n_fx_excluded != 1 else ''} with a missing exchange rate."
        )
    for who, split_ids in (
        ("XIRR and TWR also leave", xirr_split & twr_split),
        ("XIRR also leaves", xirr_split - twr_split),
        ("TWR also leaves", twr_split - xirr_split),
    ):
        if split_ids:
            lead += (
                f" {who} out {len(split_ids)} instrument{'s' if len(split_ids) != 1 else ''} "
                "with a split that isn't recorded."
            )
    if twr_res.split_date_ids:
        lead += f" {split_date_left_out_note(ledger, twr_res.split_date_ids)}"
    if n_provident > 0:
        lead += (
            f" XIRR and TWR also leave out {n_provident} provident fund holding"
            f"{'s' if n_provident != 1 else ''} whose stated balance does not match the rows."
        )
    if n_gift_ambiguous > 0:
        lead += (
            f" XIRR and TWR also leave out {n_gift_ambiguous} instrument"
            f"{'s' if n_gift_ambiguous != 1 else ''} whose transfers between family members "
            "could not be matched clearly."
        )
    if n_repayment > 0:
        lead += (
            f" XIRR and TWR also leave out {n_repayment} bond{'s' if n_repayment != 1 else ''} "
            "with a principal repayment that doesn't match the units held."
        )
    if n_price_missing > 0:
        lead += (
            f" XIRR and TWR also leave out {n_price_missing} instrument"
            f"{'s' if n_price_missing != 1 else ''} with no price."
        )
    if any(h.balance_only and not h.is_cash for h in holdings_list):
        lead += " FD snapshot balances count toward net worth. Invested, gain, XIRR and TWR omit them."
    if any(h.cash_in_hand for h in holdings_list):
        lead += " Cash in hand counts toward net worth. Invested, gain, XIRR and TWR omit it."
    if any(h.us_wallet for h in holdings_list):
        lead += (
            " Cash at US brokers counts in rupees, with the shares bought from it: money goes in when "
            "it leaves the bank."
        )
    if totals.us_wallet_cost_unknown is not None:
        lead += (
            " The rupee cost of some cash at US brokers isn't known, so only net worth counts it."
        )
    if bank.value is not None:
        lead += " Bank balances count toward net worth. Invested, gain, XIRR and TWR omit them."
    if bank.old_value is not None:
        lead += f" {format_inr_lead(bank.old_value)} of net worth is from old bank statements."

    if totals.loans is not None and totals.loans.owed:
        lead += (
            f" It is after {format_inr_lead(totals.loans.owed)} of loans, which invested, gain, XIRR and "
            "TWR leave out."
        )

    chips = freshness_chips(ledger, conn, today=today, staleness=staleness)

    # Allocation table and look-through coverage
    lt = compute_look_through(
        ledger,
        pan=pan or None,
        bucket=bucket,
        holdings_list=holdings_list,
        staleness_days=staleness,
        replay=rep,
    )
    wallet_reasons = us_wallet_reasons(ledger, pan=pan or None, bucket=bucket)

    def rows_by(
        label_of: Callable[[int], str], bank_label: str, wallet_label: str | None = None
    ) -> list[AllocationRowData]:
        return _allocation_rows(
            ledger, holdings_list, label_of, bank, bank_label,
            left_out={wallet_label: wallet_reasons} if wallet_label and wallet_reasons else {},
            mismatches=[r for r in reconcile_rows_ov if r.status == "mismatch"],
            qualities=hq_by_inst, foreign=foreign_map, pan=pan or None, exact=wallet_label is not None,
        )

    alloc_rows = rows_by(lambda i: _allocation_label(ledger, i), BANK_LABEL)
    investment_rows = rows_by(lambda i: investment_type(ledger, i), BANK_ACCOUNTS, US_WALLET)
    asset_rows = rows_by(lambda i: asset_held(ledger, i).label, CASH, CASH)

    # Recent events (top 12)
    recent = []
    for ev in reversed(ledger.listed_events):
        ev = ledger.settlement_remainders.get(ev.id, ev)
        acc = ledger.accounts[ev.account_id]
        inst = ledger.instruments[ev.instrument_id]
        if pan and acc.owner_pan != pan:
            continue
        if not inst.matches_bucket(bucket):
            continue
        recent.append(ev)
        if len(recent) >= 12:
            break

    dismissed = {
        r["note_key"]: (r["action"], r["until_date"])
        for r in conn.execute("SELECT * FROM dismissed_notes")
    }
    notes = compute_risk_notes(
        ledger,
        cfg,
        dismissed=dismissed,
        pan_ids=pan_ids(conn),
        pan=pan or None,
        holdings_list=holdings_list,
        lookthrough=lt,
        replay=rep,
        staleness_days=staleness,
    )

    # Visual dashboard slices: top holdings, gainers, losers, 12M cashflow pace
    priced_h = [h for h in holdings_list if h.market_value is not None and h.market_value > ZERO]
    tot_mv_h = sum((h.market_value for h in priced_h if h.market_value is not None), ZERO)
    top_holdings = [_map_overview_holding(h, tot_mv_h, foreign_map, ledger) for h in priced_h[:8]]
    gainers = sorted(
        [
            h
            for h in priced_h
            if not h.us_wallet
            and h.unrealized_gain_pct is not None
            and h.unrealized_gain_pct > ZERO
        ],
        key=lambda h: h.unrealized_gain_pct or ZERO,
        reverse=True,
    )[:5]
    losers = sorted(
        [
            h
            for h in priced_h
            if not h.us_wallet
            and h.unrealized_gain_pct is not None
            and h.unrealized_gain_pct < ZERO
        ],
        key=lambda h: h.unrealized_gain_pct or ZERO,
    )[:5]

    flows = monthly_cashflows(
        ledger, conn, pan=pan, bucket=bucket, start=add_months(today.replace(day=1), -11), today=today,
        cash_balances=rep.cash_balances,
    )

    asset_mix_slices = [
        BreakdownSliceData(label=s.label, value=_s(s.value) or "0.00", pct=f"{s.pct:.1f}")
        for s in lt.asset_allocation
    ]
    if asset_mix_slices and bank.value is not None and bank.value > ZERO:
        mix_pcts, bank_pct = shares_with_bank(
            [Decimal(s.value) for s in asset_mix_slices], bank.value
        )
        for s, pct in zip(asset_mix_slices, mix_pcts, strict=True):
            s.pct = f"{pct or ZERO:.1f}"
        asset_mix_slices.append(
            BreakdownSliceData(
                label=BANK_LABEL, value=_s(bank.value) or "0.00", pct=f"{bank_pct or ZERO:.1f}"
            )
        )
        asset_mix_slices.sort(key=lambda s: Decimal(s.value), reverse=True)
    if not asset_mix_slices and alloc_rows:
        asset_mix_slices = [
            BreakdownSliceData(label=r.label, value=r.market_value, pct=r.pct)
            for r in alloc_rows
            if r.market_value is not None and r.pct is not None
        ]

    market_cap_eligible_count, market_cap_unpriced_count, market_cap_rate_missing_count = (
        equity_market_cap_eligibility(ledger, holdings_list)
    )

    combined_twr_excluded_count, combined_left_out_counts = merge_twr_period_exclusions(
        ov_left_out,
        totals.left_out_counts,
        twr_res,
    )

    return OverviewData(
        as_of=today.isoformat(),
        scope_label=scope_label,
        net_worth=_s(net_worth_opt),
        total_invested=_s(totals.invested),
        total_gain=_s(total_gain),
        gain_cost=_s(totals.gain_cost),
        total_gain_pct=_s(total_gain_pct, 1),
        bonus_stripping_adjustment=_s(totals.bonus_stripping_adjustment) or "0.00",
        day_change=_s(day_change),
        day_change_pct=_s(day_chg_pct, 1),
        day_change_holdings_count=day_summary.holdings_count,
        day_change_dates=[d.isoformat() for d in day_summary.dates],
        twr_pct=_s(twr_res.twr_pct, 1),
        twr_annualised=twr_res.annualised,
        benchmark_twr_pct=_s(twr_res.benchmark_twr_pct, 1),
        benchmark_label=twr_res.benchmark_label,
        second_benchmark_twr_pct=_s(twr_res.second_benchmark_twr_pct, 1),
        second_benchmark_label=twr_res.second_benchmark_label,
        xirr_pct=_s(xirr_res.rate_pct, 1),
        xirr_annualised=xirr_res.annualised,
        xirr_multi_root_warning=xirr_res.multi_root_warning,
        benchmark_equivalent=BenchmarkEquivalentData(
            benchmark_xirr_pct=_s(totals.benchmark_equivalent.benchmark_xirr_pct, 1),
            benchmark_annualised=totals.benchmark_equivalent.benchmark_annualised,
            simulated_value=_s(totals.benchmark_equivalent.simulated_value),
            counted_value=_s(totals.benchmark_equivalent.counted_value),
            diff_amount=_s(totals.benchmark_equivalent.diff_amount),
            reason_code=totals.benchmark_equivalent.reason_code,
            reason=totals.benchmark_equivalent.reason,
        ),
        lead_sentence=lead,
        freshness_chips=chips,
        allocation_rows=alloc_rows,
        investment_rows=investment_rows,
        asset_rows=asset_rows,
        twr_series=[
            TwrPointData(
                as_of=p.as_of.isoformat(),
                portfolio_value=_s(
                    p.portfolio_value + (_money_on(bank.accounts, cash, p.as_of) or ZERO)
                    - (off.net if off is not None else ZERO)
                )
                or "0.00",
                invested=_s(p.invested) or "0.00",
                twr_pct=_s(p.twr_pct, 1),
                benchmark_pct=_s(p.benchmark_pct, 1),
                second_benchmark_pct=_s(p.second_benchmark_pct, 1),
                bank_value=_s(bank_total_on(bank.accounts, p.as_of)),
                loans_value=_s(off.net if off is not None else None),
            )
            for p in twr_res.points
            for off in (loan_totals(ledger, loan_parts, p.as_of),)
        ]
        or _bank_only_series(ledger, bank.accounts, cash, loan_parts, start_d, today),
        recent_events=recent,
        risk_notes=list(notes),
        holdings_count=len(holdings_list),
        asset_mix=asset_mix_slices,
        market_cap_mix=[
            BreakdownSliceData(label=s.label, value=_s(s.value) or "0.00", pct=f"{s.pct:.1f}")
            for s in lt.market_cap_allocation
        ],
        market_cap_eligible_count=market_cap_eligible_count,
        market_cap_unpriced_count=market_cap_unpriced_count,
        market_cap_rate_missing_count=market_cap_rate_missing_count,
        sector_mix=[
            BreakdownSliceData(label=s.label, value=_s(s.value) or "0.00", pct=f"{s.pct:.1f}")
            for s in lt.sector_allocation[:8]
        ],
        top_holdings=top_holdings,
        top_gainers=[_map_overview_holding(h, tot_mv_h, foreign_map, ledger) for h in gainers],
        top_losers=[_map_overview_holding(h, tot_mv_h, foreign_map, ledger) for h in losers],
        monthly_cashflows=flows.months,
        annual_cashflows=flows.years,
        cashflow_notes=flows.notes,
        switched_between_funds=flows.switched_ever,
        us_cashflow_basis=flows.us_basis,
        us_cashflow_errors=flows.us_errors,
        cost_unknown_count=totals.cost_unknown_count,
        cost_unknown_value=_s(totals.cost_unknown_value) if totals.cost_unknown_count else None,
        fd_snapshot_value=_s(totals.fd_snapshot_value),
        us_wallet_value=_s(totals.us_wallet_value),
        us_wallet_cost_unknown=_s(totals.us_wallet_cost_unknown),
        unpriced_count=totals.unpriced_count,
        rate_missing_count=totals.rate_missing_count,
        xirr_excluded_count=totals.xirr_excluded_count,
        pending_bonus_note=(
            " ".join(h.pending_bonus_note for h in holdings_list if h.pending_bonus_note) or None
        ),
        twr_excluded_count=combined_twr_excluded_count,
        twr_long_steps=[
            (redact_text(ledger.instruments[s.instrument_id].name), s) for s in twr_res.long_steps
        ],
        twr_split_date_shares=sorted(
            ((i, redact_text(ledger.instruments[i].name)) for i in twr_res.split_date_ids),
            key=lambda share: share[1],
        ),
        returns_left_out=[
            (code, RETURN_LEFT_OUT_LABELS[code], n, code in TWR_LEFT_OUT_REASONS)
            for code, n in combined_left_out_counts
        ],
        net_worth_quality=net_quality,
        day_change_quality=day_quality,
        invested_quality=invested_quality,
        gain_quality=gain_quality,
        xirr_quality=xirr_quality,
        twr_quality=twr_quality,
        price_dates=list(provenance["price_dates"]),
        statement_dates=dict(provenance["statement_dates"]),
        import_dates=dict(provenance["import_dates"]),
        look_through_dates=list(provenance["look_through_dates"]),
        bank=bank,
        total_assets=_s(totals.total_assets),
        loans=totals.loans,
    )
