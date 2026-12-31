"""Holdings grouped by asset type, and each family holding split into one line per person."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, localcontext

from chavanni.core.analytics.fund_types import fund_type
from chavanni.core.analytics.returns import (
    XirrResult,
    portfolio_cashflows,
    returns_left_out,
    wallets_left_out,
    xirr,
)
from chavanni.core.analytics.summary import asset_label, share_pct
from chavanni.core.ledger.cash import FIXED_DEPOSIT_KIND, is_summary_deposit
from chavanni.core.ledger.fixed_deposits import deposit_terms
from chavanni.core.ledger.metals import GOLD, SILVER
from chavanni.core.ledger.models import (
    ZERO,
    ForeignHoldingBreakdown,
    HoldingSummary,
    Instrument,
    Ledger,
    ReplayResult,
    classify_asset_label,
    normalize_currency,
)
from chavanni.core.rounding import PAISE, to_paisa

# Leftover dust that a person's own list drops still counts for the family. Anything above these is
# a real difference and is reported, never spread over the lines.
UNITS_TOLERANCE = Decimal("0.0000001")
MONEY_TOLERANCE = PAISE

# In the order they are shown.
GROUP_LABELS = {
    "us_stocks": "US stocks & ETFs",
    "india_stocks": "Indian stocks & ETFs",
    "mutual_funds": "Mutual funds",
    "metals": "Gold & silver",
    "nps": "NPS",
    "epf": "EPF",
    "ppf": "PPF",
    "fixed_deposits": "Fixed deposits",
    "esops": "ESOPs",
    "pms": "PMS",
    "property": "Property",
    "cash": "Cash",
    "other": "Other assets",
}
_GROUP_OF_LABEL = {
    "US Stocks & ETFs": "us_stocks",
    "Indian Stocks & ETFs": "india_stocks",
    "Equity Mutual Funds": "mutual_funds",
    "Debt MFs": "mutual_funds",
    "Liquid & Money Market MFs": "mutual_funds",
    "Hybrid & Other MFs": "mutual_funds",
    "Gold": "metals",
    "Silver": "metals",
    "Gold & Silver": "metals",
    "NPS (Retirement)": "nps",
    "EPF": "epf",
    "PPF": "ppf",
    "ESOPs": "esops",
    "PMS": "pms",
    "Property": "property",
    "Fixed Deposits": "fixed_deposits",
    "Cash": "cash",
}
# Prices that don't come from a market feed.
_OWN_PRICES = frozenset({"manual", "trade", "statement"})
_NO_UNITS_KINDS = frozenset({"epf", "ppf", FIXED_DEPOSIT_KIND})


# A few filters have holdings of two groups, such as gold funds under every fund. They show them as
# one, so that the filter isn't split in two: (group under All, group under the filter).
_GROUP_UNDER_FILTER = {
    "mutual_funds": ("metals", "mutual_funds"),
    "metals": ("us_stocks", "metals"),
    GOLD: ("us_stocks", "metals"),
    SILVER: ("us_stocks", "metals"),
}


def _group_of_label(label: str, bucket: str | None) -> str:
    group = _GROUP_OF_LABEL.get(label, "other")
    usual, shown = _GROUP_UNDER_FILTER.get(bucket or "all", (None, group))
    return shown if group == usual else group


# The wider filter with a type's metal funds or ETFs in it too.
_WITH_METALS = {"india_stocks": "equity", "funds": "mutual_funds"}


def under_metals(
    ledger: Ledger, metals: Callable[[], Sequence[HoldingSummary]], bucket: str
) -> list[HoldingSummary]:
    """Of the holdings under Metals, the ETFs or funds that someone may look for under this type."""
    wider = _WITH_METALS.get(bucket)
    if wider is None:
        return []
    return [
        h
        for h in metals()
        if (inst := ledger.instruments[h.instrument_id]).matches_bucket(wider)
        and not inst.matches_bucket(bucket)
        and normalize_currency(inst.currency) == "INR"
    ]


def holding_group(ledger: Ledger, h: HoldingSummary, bucket: str | None = None) -> str:
    """The one group a holding is listed in under an asset filter. It follows the allocation's label."""
    return _group_of_label(asset_label(ledger, h), bucket)


def instrument_group(inst: Instrument, bucket: str | None) -> str:
    """The group of an instrument that may no longer be held. A fund's tax class doesn't change it."""
    label = classify_asset_label(
        inst.effective_kind,
        "",
        isin=inst.isin,
        name=inst.name,
        sub_category=inst.sub_category,
        currency=inst.currency,
        metal=inst.metal,
        asset_type=inst.asset_type,
    )
    return _group_of_label(label, bucket)


@dataclass(frozen=True, slots=True)
class GroupReturn:
    xirr: XirrResult
    # Holdings its XIRR leaves out.
    left_out: int


def group_returns(
    ledger: Ledger,
    replay: ReplayResult,
    held: Mapping[str, Sequence[HoldingSummary]],
    *,
    pan: str | None = None,
    bucket: str | None = None,
) -> dict[str, GroupReturn]:
    """XIRR of each group by the rules of `portfolio_totals`, with what was sold from it since."""
    group_of: dict[int, str | None] = {
        i: instrument_group(inst, bucket) for i, inst in ledger.instruments.items()
    }
    return _returns(ledger, replay, held, group_of, pan=pan, bucket=bucket)


def fund_type_returns(
    ledger: Ledger,
    replay: ReplayResult,
    held: Mapping[str, Sequence[HoldingSummary]],
    *,
    pan: str | None = None,
    bucket: str | None = None,
) -> dict[str, GroupReturn]:
    """XIRR of each fund type, by the rules of `group_returns`."""
    traded = {e.instrument_id for e in ledger.events}
    type_of = {i: fund_type(ledger, i) if i in traded else None for i in ledger.instruments}
    return _returns(ledger, replay, held, type_of, pan=pan, bucket=bucket)


def _returns(
    ledger: Ledger,
    replay: ReplayResult,
    held: Mapping[str, Sequence[HoldingSummary]],
    group_of: Mapping[int, str | None],
    *,
    pan: str | None,
    bucket: str | None,
) -> dict[str, GroupReturn]:
    group_of = group_of | {h.instrument_id: group for group, rows in held.items() for h in rows}
    out: dict[str, GroupReturn] = {}
    with localcontext() as ctx:
        # The same room for large edits as `portfolio_totals`.
        ctx.prec, ctx.Emax, ctx.Emin = 120, 999_999_999, -999_999_999
        left_out = returns_left_out(ledger, replay, pan=pan, bucket=bucket)
        for group, rows in held.items():
            others = {i for i, g in group_of.items() if g != group}
            excluded = left_out.xirr_ids | others | wallets_left_out(rows)
            valued = [h for h in rows if h.market_value is not None]
            value = sum(
                (
                    h.market_value
                    for h in valued
                    if h.market_value is not None and h.instrument_id not in excluded
                ),
                ZERO,
            )
            flows = portfolio_cashflows(
                ledger,
                pan=pan,
                bucket=bucket,
                current_value=value if valued else None,
                exclude_instruments=excluded,
            )
            counted = left_out.counted_ids({h.instrument_id for h in rows})
            out[group] = GroupReturn(xirr(flows), len(counted - others))
    return out


def has_units(h: HoldingSummary) -> bool:
    """False for a balance, whose stored "1 unit" means nothing."""
    return not h.is_cash and h.kind not in _NO_UNITS_KINDS


def latest_price_day(holdings: Iterable[HoldingSummary]) -> date | None:
    """The newest day these holdings have a price for: one typed in or read from a trade or
    statement counts only when no feed has any."""
    priced = [h for h in holdings if h.price_date is not None and h.price_source != "ledger"]
    fed = [h.price_date for h in priced if h.price_source not in _OWN_PRICES]
    return max((d for d in fed or [h.price_date for h in priced] if d is not None), default=None)


@dataclass(frozen=True, slots=True)
class DepositFigures:
    rate_pct: str | None
    maturity_date: str | None
    principal: Decimal | None
    # None when no interest is recorded, or the bank gave only a balance.
    interest: Decimal | None


def deposit_figures(
    ledger: Ledger, replay: ReplayResult, instrument_id: int, *, pan: str | None = None
) -> DepositFigures | None:
    """Terms and recorded money of a fixed deposit; None for anything else."""
    inst = ledger.instruments[instrument_id]
    if inst.kind != FIXED_DEPOSIT_KIND:
        return None
    states = [
        s
        for (_account, iid), s in replay.cash_balances.items()
        if iid == instrument_id and s.balance > ZERO and (pan is None or s.owner_pan == pan)
    ]
    summary = is_summary_deposit(inst.kind, inst.metadata)
    terms = [s.fd_summary_terms if summary else deposit_terms(inst.metadata) for s in states]

    def same(key: str) -> str | None:
        found = {t.get(key) for t in terms}
        return found.pop() if len(found) == 1 else None

    principals = [
        (Decimal(t["principal"]) if t.get("principal") else None)
        if summary
        else (s.total_contributions or None)
        for s, t in zip(states, terms, strict=True)
    ]
    known = [p for p in principals if p is not None]
    interest = ZERO if summary else sum((s.taxable_interest for s in states), ZERO)
    return DepositFigures(
        rate_pct=same("rate_pct"),
        maturity_date=same("maturity_date"),
        principal=sum(known, ZERO) if known and len(known) == len(principals) else None,
        interest=interest or None,
    )


@dataclass(frozen=True, slots=True)
class Figures:
    """The amounts of one row that add up across people. None is not known."""

    cost_basis: Decimal | None = None
    market_value: Decimal | None = None
    gain: Decimal | None = None
    native_cost_basis: Decimal | None = None
    native_market_value: Decimal | None = None
    native_gain: Decimal | None = None


ADDED_FIGURES = tuple(Figures.__dataclass_fields__)


def figures_of(h: HoldingSummary, native: ForeignHoldingBreakdown | None) -> Figures:
    return Figures(
        cost_basis=h.cost_basis,
        market_value=h.market_value,
        gain=h.unrealized_gain,
        native_cost_basis=native.native_cost_basis if native else None,
        native_market_value=native.native_market_value if native else None,
        native_gain=native.native_unrealized_gain if native else None,
    )


@dataclass(frozen=True, slots=True)
class PersonLine:
    owner_pan: str
    holding: HoldingSummary
    native: ForeignHoldingBreakdown | None
    # Rounded so that the lines add up to the rounded total.
    figures: Figures
    share_pct: Decimal | None


@dataclass(frozen=True, slots=True)
class HoldingSplit:
    lines: tuple[PersonLine, ...]
    # Total less the lines, for each figure where that is more than the tolerance.
    gaps: Mapping[str, Decimal]


def round_to_total(parts: Sequence[Decimal], total: Decimal) -> list[Decimal] | None:
    """The parts to the paisa, adding up to the rounded total. None when they really differ."""
    if not parts or abs(sum(parts, ZERO) - total) > MONEY_TOLERANCE:
        return None
    return fit_to_paisa(parts, total)


def fit_to_paisa(parts: Sequence[Decimal], total: Decimal) -> list[Decimal]:
    """The parts to the paisa, adding up to the rounded total, which they do but for rounding."""
    if not parts:
        return []
    rounded = [to_paisa(p) for p in parts]
    left = to_paisa(total) - sum(rounded, ZERO)
    step = PAISE if left > ZERO else -PAISE
    # Those that lost the most by rounding get it back first.
    order = sorted(range(len(parts)), key=lambda i: (rounded[i] - parts[i]) * step)
    for n in range(int(abs(left) / PAISE)):
        rounded[order[n % len(order)]] += step
    return rounded


def split_by_person(
    whole: HoldingSummary,
    whole_native: ForeignHoldingBreakdown | None,
    own: Sequence[tuple[str, HoldingSummary, ForeignHoldingBreakdown | None]],
) -> HoldingSplit:
    """One line per person who holds it, from each person's own holdings, checked against the total."""
    total = figures_of(whole, whole_native)
    figures = [figures_of(h, native) for _pan, h, native in own]
    gaps: dict[str, Decimal] = {}
    for name in ADDED_FIGURES:
        want: Decimal | None = getattr(total, name)
        parts: list[Decimal | None] = [getattr(f, name) for f in figures]
        fitted = None
        if want is not None:
            fitted = round_to_total([p for p in parts if p is not None], want)
            if fitted is None or None in parts:
                fitted = None
                gaps[name] = want - sum((p for p in parts if p is not None), ZERO)
        values = fitted or [None if p is None else to_paisa(p) for p in parts]
        figures = [replace(f, **{name: v}) for f, v in zip(figures, values, strict=True)]
    if has_units(whole):
        units_left = whole.units - sum((h.units for _pan, h, _n in own), ZERO)
        if abs(units_left) > UNITS_TOLERANCE:
            gaps["units"] = units_left
    return HoldingSplit(
        lines=tuple(
            PersonLine(pan, h, native, f, share_pct(h.market_value, whole.market_value))
            for (pan, h, native), f in zip(own, figures, strict=True)
        ),
        gaps=gaps,
    )
