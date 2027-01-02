"""The income-tax rebate of the new regime, and what a capital gain does to it.

A long-term equity gain inside the yearly exemption carries no capital gains tax, but it is still part
of total income. Where it takes total income over the rebate line, the rebate on the other income goes.
See docs/tax-rules.md#rebate-line. Not verified against the Acts; the app uses it only to warn.
"""

from __future__ import annotations

from decimal import Decimal

from chavanni.core.tax.rules import _fy_start_year

ZERO = Decimal(0)
# New regime, from FY 2025-26: nil tax up to this total income, by a rebate of the tax on it.
REBATE_INCOME_LIMIT = Decimal("1200000")
# (upper end of the slab, rate %); the last slab has no end.
NEW_REGIME_SLABS: tuple[tuple[Decimal | None, Decimal], ...] = (
    (Decimal("400000"), Decimal(0)),
    (Decimal("800000"), Decimal(5)),
    (Decimal("1200000"), Decimal(10)),
    (Decimal("1600000"), Decimal(15)),
    (Decimal("2000000"), Decimal(20)),
    (Decimal("2400000"), Decimal(25)),
    (None, Decimal(30)),
)
CESS_PCT = Decimal(4)
_FIRST_FY_START = 2025
# The income the new regime's slabs leave untaxed.
BASIC_EXEMPTION = Decimal("400000")


def slab_tax(income: Decimal) -> Decimal:
    """Tax at the new regime's slab rates, before rebate and cess."""
    tax, floor = ZERO, ZERO
    for end, rate in NEW_REGIME_SLABS:
        top = income if end is None else min(income, end)
        if top > floor:
            tax += (top - floor) * rate / 100
        if end is None or income <= end:
            break
        floor = end
    return tax


def tax_on_other_income(other_income: Decimal, capital_gains: Decimal, fy: str) -> Decimal | None:
    """New-regime tax and cess on income other than capital gains, with `capital_gains` in total income.

    Up to the line the rebate takes all of it. Just above the line, the tax is no more than the income
    above the line (marginal relief). The gains' own tax is not in this figure. Surcharge is left out:
    it starts at ₹50 lakh. None for a year before the line was ₹12 lakh.
    """
    if _fy_start_year(fy) < _FIRST_FY_START:
        return None
    total = other_income + max(ZERO, capital_gains)
    if total <= REBATE_INCOME_LIMIT:
        return ZERO
    tax = min(slab_tax(other_income), total - REBATE_INCOME_LIMIT)
    return (tax * (100 + CESS_PCT) / 100).quantize(Decimal(1))


def rebate_lost_to_gains(
    other_income: Decimal, gains_before: Decimal, gains_after: Decimal, fy: str
) -> Decimal | None:
    """More tax on the other income because capital gains grow from `gains_before` to `gains_after`."""
    before = tax_on_other_income(other_income, gains_before, fy)
    after = tax_on_other_income(other_income, gains_after, fy)
    return None if before is None or after is None else max(ZERO, after - before)


def unused_basic_exemption(income_besides: Decimal, fy: str) -> Decimal:
    """The part of the new regime's basic exemption a resident's income leaves for a long-term gain.

    `income_besides` is total income without that gain: the other income and every other capital gain.
    The gain is lowered by what comes back, before its own free limit. Not verified; see
    docs/tax-rules.md#basic-exemption-and-gains. Nothing for a year before these slabs.
    """
    if _fy_start_year(fy) < _FIRST_FY_START:
        return ZERO
    return max(ZERO, BASIC_EXEMPTION - max(ZERO, income_besides))
