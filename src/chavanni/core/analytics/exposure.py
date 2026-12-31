"""Two ways to add up the same money: how it is held, and what it really is.

The investment types are the groups of Holdings, so gold and silver are one however they are held; the
metal's own parts say if that is in a fund, an ETF or a locker. A fund isn't looked through: it counts whole under what it mostly is,
and one whose contents its category doesn't settle is never guessed. None of this decides tax.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from chavanni.core.analytics.fund_types import fund_type
from chavanni.core.analytics.holdings_split import GROUP_LABELS, fit_to_paisa
from chavanni.core.analytics.summary import LIQUID_FUNDS_LABEL
from chavanni.core.ledger.asset_types import ESOP, PMS, PROPERTY
from chavanni.core.ledger.cash import FIXED_DEPOSIT_KIND
from chavanni.core.ledger.disclosure_rows import is_government_security_isin
from chavanni.core.ledger.engine import automatic_fund_class, scheme_class_on
from chavanni.core.ledger.metals import BOTH, GOLD, SGB_NAME_RE
from chavanni.core.ledger.models import (
    ZERO,
    HoldingSummary,
    Instrument,
    Ledger,
    classify_asset_label,
)
from chavanni.core.tax.fund_class import (
    EQUITY_ORIENTED,
    SOURCE_GUESS,
    SPECIFIED_MF,
    names_debt,
    names_mix,
    names_overseas,
)

# How it is held.
MUTUAL_FUNDS = GROUP_LABELS["mutual_funds"]
INDIAN_SHARES = GROUP_LABELS["india_stocks"]
US_SHARES = GROUP_LABELS["us_stocks"]
METALS = GROUP_LABELS["metals"]
RSUS = "RSUs"
DEPOSITS = "Fixed & recurring deposits"
BANK_ACCOUNTS = "Bank accounts"
US_WALLET = "US wallet"
CASH_IN_HAND = "Cash in hand"
# What Liquid has besides funds.
CASH_TYPES = (BANK_ACCOUNTS, US_WALLET, CASH_IN_HAND)
OTHER = "Other"
_OWN_TYPES = {PMS: "PMS", ESOP: "ESOPs", PROPERTY: "Property"}

# What it is.
INDIAN_EQUITY = "Indian equity"
INTERNATIONAL_EQUITY = "International equity"
RETIREMENT = "Retirement"
DEBT = "Debt"
CASH = "Liquid"
MIXED_FUNDS = "Mixed funds"
NOT_KNOWN = "Mix not known"
OTHER_ASSETS = "Other assets"
# One holding of both metals has a group of its own, as its split isn't known.
_METALS = {GOLD: "Gold", BOTH: "Gold & silver mixed"}
# How a metal is held, inside its asset.
_METAL_NAMES = {GOLD: "Gold", BOTH: "Gold & silver"}
GOLD_BONDS = "Gold bonds (SGB)"
PHYSICAL_METAL = "Physical gold & silver"

_RETIREMENT_KINDS = {"epf": "EPF", "ppf": "PPF", "nps": "NPS"}
_MIXED_TYPES = frozenset({"hybrid", "arbitrage", "goal"})
# Fund types that hold shares by their category; only the country is left to settle.
_SHARE_TYPES = frozenset(
    {
        "flexi_multi_cap", "large_cap", "large_mid_cap", "mid_cap", "small_cap", "value_focused",
        "elss", "thematic",
    }
)


@dataclass(frozen=True, slots=True)
class Asset:
    label: str
    # For `NOT_KNOWN`, why.
    missing: str | None = None


def investment_type(ledger: Ledger, instrument_id: int) -> str:
    """The one way a holding is held. Shares from an employer are RSUs, with any bought beside them."""
    inst = ledger.instruments[instrument_id]
    kind = inst.effective_kind
    if inst.has_rsu_vest:
        return RSUS
    for bucket, label in (
        ("us_stocks", US_SHARES),
        ("metals", METALS),
        ("funds", MUTUAL_FUNDS),
        ("india_stocks", INDIAN_SHARES),
    ):
        if inst.matches_bucket(bucket):
            return label
    if kind in _RETIREMENT_KINDS:
        return _RETIREMENT_KINDS[kind]
    if kind == FIXED_DEPOSIT_KIND and inst.asset_type is None:
        return DEPOSITS
    # The wallets Chavanni works out, and dollar cash typed in for a broker without one.
    if inst.is_dollar_cash:
        return US_WALLET
    if inst.is_cash_in_hand:
        return CASH_IN_HAND
    if inst.asset_type is not None:
        return _OWN_TYPES[inst.asset_type]
    return OTHER


def held_as(ledger: Ledger, instrument_id: int) -> str:
    """A part of an asset: the investment type, but for a metal the form it is held in."""
    held = investment_type(ledger, instrument_id)
    if held != METALS:
        return held
    inst = ledger.instruments[instrument_id]
    if inst.effective_kind in ("mutual_fund", "etf"):
        name = _METAL_NAMES.get(inst.metal or "", "Silver")
        return f"{name} {'ETFs' if inst.effective_kind == 'etf' else 'funds'}"
    is_bond = inst.effective_kind == "sgb" or (inst.metal == GOLD and SGB_NAME_RE.search(inst.name))
    return GOLD_BONDS if is_bond else PHYSICAL_METAL


def asset_held(ledger: Ledger, instrument_id: int) -> Asset:
    """The one asset a holding counts under."""
    inst = ledger.instruments[instrument_id]
    kind = inst.effective_kind
    if kind in _RETIREMENT_KINDS:
        return Asset(RETIREMENT)
    if kind == FIXED_DEPOSIT_KIND and inst.asset_type is None:
        return Asset(DEBT)
    if inst.asset_type == PROPERTY:
        return Asset("Property")
    if inst.asset_type == PMS:
        return Asset(NOT_KNOWN, "What this PMS holds isn't recorded.")
    if inst.asset_type == ESOP:
        return Asset(NOT_KNOWN, "Whether the company is Indian isn't recorded.")
    if inst.metal is not None:
        return Asset(_METALS.get(inst.metal, "Silver"))
    if inst.matches_bucket("us_stocks"):
        # A share is never debt, whatever its name.
        return Asset(DEBT if inst.is_etf and names_debt(inst.name) else INTERNATIONAL_EQUITY)
    if kind in ("mutual_fund", "etf"):
        return _fund(ledger, inst)
    if is_government_security_isin(inst.isin):
        return Asset(DEBT)
    if kind == "equity":
        return Asset(INDIAN_EQUITY)
    return Asset(CASH if inst.matches_bucket("cash") else OTHER_ASSETS)


def _fund(ledger: Ledger, inst: Instrument) -> Asset:
    """An Indian fund or ETF: AMFI's category first, then what the tax rules settled it holds."""
    found = fund_type(ledger, inst.id)
    name = inst.official_name or inst.name
    overseas = names_overseas(name) or names_overseas(inst.ticker)
    auto = automatic_fund_class(ledger, inst.id)
    basis = auto.basis_on(ledger.as_of)
    settled = auto.source_on(ledger.as_of) != SOURCE_GUESS
    if found == "liquid":
        return Asset(CASH)
    if found == "debt" and scheme_class_on(ledger, inst.id, ledger.as_of).source != SOURCE_GUESS:
        return Asset(DEBT)
    if not inst.category and not inst.sub_category:
        return Asset(NOT_KNOWN, "This fund has no category yet. Sync feeds looks it up.")
    if found == "goal" and settled:
        return Asset(DEBT)  # Only a "pure debt" plan is settled.
    if found in _MIXED_TYPES or (found not in _SHARE_TYPES and names_mix(name)):
        return Asset(MIXED_FUNDS)
    if basis == EQUITY_ORIENTED and settled:
        return Asset(INDIAN_EQUITY)
    if overseas or found == "international":
        return Asset(DEBT if settled and basis == SPECIFIED_MF else INTERNATIONAL_EQUITY)
    if settled and basis == SPECIFIED_MF:
        # An ETF has no fund type, so the shared rule reads its name for cash.
        liquid = classify_asset_label("mutual_fund", basis, name=name) == LIQUID_FUNDS_LABEL
        return Asset(CASH if liquid else DEBT)
    if settled and found == "fund_of_funds":
        return Asset(INDIAN_EQUITY)
    return Asset(NOT_KNOWN, "Its category and name don't say what it holds.")


def no_value_reason(h: HoldingSummary) -> str | None:
    """Why a holding has no value. None when it has one."""
    if h.market_value is not None:
        return None
    if h.cash_in_hand:
        return h.quality_note
    if h.fx_missing_date is not None:
        return "No exchange rate"
    if h.priced_part is not None:
        without, accounts, _value = h.priced_part
        return f"No price in {without} of {accounts} accounts"
    return "No price"


@dataclass(frozen=True, slots=True)
class Money:
    """One holding or bank account, by the label it has on the other side."""

    label: str
    value: Decimal | None
    key: int | str


@dataclass(frozen=True, slots=True)
class Part:
    label: str
    # None when nothing in it has a known value.
    value: Decimal | None
    # Largest first, and those without a value last. Rounded so that they add up to `value`.
    items: tuple[tuple[int | str, Decimal | None], ...]


def _fitted(values: Mapping[int | str, Decimal | None], total: Decimal) -> dict[int | str, Decimal | None]:
    known = {k: v for k, v in values.items() if v is not None}
    fitted = dict(zip(known, fit_to_paisa(list(known.values()), total), strict=True))
    return {k: fitted.get(k) for k in sorted(values, key=lambda k: (k not in known, -known.get(k, ZERO)))}


def parts_of(held: Sequence[Money], total: Decimal | None) -> list[Part]:
    """What one investment type or asset is made of. The parts add up to `total`, its shown value."""
    by_label: dict[str, dict[int | str, Decimal | None]] = defaultdict(dict)
    for m in held:
        by_label[m.label][m.key] = m.value
    sums: dict[int | str, Decimal | None] = {}
    for label, items in by_label.items():
        known = [v for v in items.values() if v is not None]
        sums[label] = sum(known, ZERO) if known else None
    return [
        Part(str(label), value, tuple(_fitted(by_label[str(label)], value or ZERO).items()))
        for label, value in _fitted(sums, total or ZERO).items()
    ]
