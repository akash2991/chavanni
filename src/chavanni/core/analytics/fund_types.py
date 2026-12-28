"""What kind of mutual fund a holding is, for the fund-type filter on Holdings.

AMFI's category decides, in its old wording and its new one. `Instrument.metal` and the allocation's
own label come from the shared rules, so a fund is never gold or liquid here and something else on
Summary. It never decides tax.
"""

from __future__ import annotations

import re

from chavanni.core.analytics.summary import DEBT_FUNDS_LABEL, LIQUID_FUNDS_LABEL
from chavanni.core.ledger.engine import scheme_class_on
from chavanni.core.ledger.models import Ledger
from chavanni.core.tax.fund_class import SOURCE_GUESS, names_overseas, normalize_name

# In the order they are shown.
FUND_TYPES = {
    "index": "Index",
    "flexi_multi_cap": "Flexi & multi cap",
    "large_cap": "Large cap",
    "large_mid_cap": "Large & mid cap",
    "mid_cap": "Mid cap",
    "small_cap": "Small cap",
    "value_focused": "Value & focused",
    "elss": "ELSS (tax saver)",
    "thematic": "Sectoral & thematic",
    "hybrid": "Hybrid",
    "arbitrage": "Arbitrage",
    "goal": "Retirement & children",
    "liquid": "Liquid & money market",
    "debt": "Debt",
    "gold_silver": "Gold & silver",
    "international": "International",
    "fund_of_funds": "Other fund of funds",
    "unknown": "Type not known",
}

# Read on "category sub-category" after `normalize_name`. The first that matches decides.
_HEADINGS = tuple(
    (fund_type, re.compile(pattern))
    for fund_type, pattern in (
        ("liquid", r"^(?:debt|income)\b.*\b(?:overnight|liquid|money market)\b"),
        # Also "Income/Debt Oriented Schemes - Sectoral Fund", so before the equity headings.
        ("debt", r"^(?:debt|income|gilt)\b"),
        ("index", r"^(?:other scheme )?index funds\b"),
        ("elss", r"\belss\b"),
        ("arbitrage", r"^hybrid\b.*\barbitrage\b"),
        ("hybrid", r"^hybrid\b|^life cycle\b"),
        ("goal", r"^(?:solution oriented|children)"),
        ("international", r"\boverseas\b"),
        ("fund_of_funds", r"\b(?:fof|fund of funds)\b"),
        ("thematic", r"^equity\b.*\b(?:sectoral|thematic)\b"),
        ("large_mid_cap", r"^equity\b.*\blarge & mid cap\b"),
        ("large_cap", r"^equity\b.*\blarge cap\b"),
        ("mid_cap", r"^equity\b.*\bmid cap\b"),
        ("small_cap", r"^equity\b.*\bsmall cap\b"),
        ("flexi_multi_cap", r"^equity\b.*\b(?:flexi|multi) cap\b"),
        ("value_focused", r"^equity\b.*\b(?:value|contra|focused|dividend yield)\b"),
    )
)


def type_of_heading(category: str | None, sub_category: str | None) -> str:
    """The type an AMFI heading names. `unknown` with no heading, or one that doesn't say, such as "Growth"."""
    heading = normalize_name(category, sub_category)
    return next((t for t, pattern in _HEADINGS if pattern.search(heading)), "unknown")


def fund_type(ledger: Ledger, instrument_id: int) -> str | None:
    """A key of `FUND_TYPES`, also for a fund sold since. None when it isn't a mutual fund."""
    inst = ledger.instruments[instrument_id]
    if not inst.matches_bucket("mutual_funds"):
        return None
    if inst.metal is not None:
        return "gold_silver"
    found = type_of_heading(inst.category, inst.sub_category)
    if found == "fund_of_funds" and names_overseas(inst.official_name or inst.name):
        return "international"
    if found in ("debt", "unknown"):
        # A bare "Income" heading, or a tax class the user set where there is no category.
        cls = scheme_class_on(ledger, instrument_id, ledger.as_of)
        label = inst.allocation_label(cls.basis, guessed=cls.source == SOURCE_GUESS)
        if label == LIQUID_FUNDS_LABEL:
            return "liquid"
        if label == DEBT_FUNDS_LABEL:
            return "debt"
    return found
