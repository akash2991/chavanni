"""One rule for what counts as gold or silver: the Metals filters and the allocation rows read it.

It never decides tax. `chavanni.core.tax.fund_class` does that, and settles more names as "gold"
than this does, because a gold-mining fund and a gold fund can share a tax class.
"""

from __future__ import annotations

import re
from decimal import Decimal
from functools import lru_cache

from chavanni.core.ledger.disclosure_rows import valid_isin
from chavanni.core.tax.fund_class import (
    GOLD_WORD,
    SILVER_WORD,
    heading_leaves_metal_to_name,
    normalize_name,
)

GOLD = "gold"
SILVER = "silver"
# A fund, or an asset entered as one line, that holds both. Its split isn't known, so it isn't guessed.
BOTH = "gold_silver"

SGB_NAME_RE = re.compile(r"^\s*(?:sgb|sovereign\s+gold\s+bond)\b", re.IGNORECASE)

# Exchange symbols and depository names run words together: HDFCGOLD, GOLDIETF, NETFSILVER.
_GOLD_IN_ETF_RE = re.compile(r"gold(?!en|man|iam)")
_SILVER_IN_ETF_RE = re.compile(r"silv(?!erline)|slvr")
# Shares of miners, lenders and jewellers, bets against the metal, and funds holding other assets too.
_NOT_THE_METAL_RE = re.compile(
    r"\b(?:min(?:ers?|es|ing)|explorers?|producers?|royalt(?:y|ies)|jewell?ers?|"
    r"loans?|gold financ(?:e|ing)|inverse|bear|(?:ultra)?short|"
    r"equity|equities|stocks?|debt|hybrid|balanced|nifty|sensex|multi[- ]?assets?|asset allocation)\b"
)
# An Indian "World Gold" fund holds the shares of mining companies abroad.
_OVERSEAS_RE = re.compile(r"\b(?:world|global|overseas|international)\b")
# For an asset the user named, the metal's name alone could be a building or a company.
_PHYSICAL_RE = re.compile(
    r"\b(?:jewel(?:le)?ry|ornaments?|coins?|bars?|biscuits?|bullion|physical|digital|utensils?|"
    r"articles?|necklaces?|bangles?|chains?|rings?|purity|cara?ts?|karats?|"
    r"mmtc|pamp|augmont|safegold|locker|"
    r"grams?|\d+\s?(?:g|gms?|grams?|kgs?|tolas?)|(?:9|1[0-9]|2[0-4])\s?(?:k|kt|ct)|91[67]|99[59]|9999?)\b"
)
_ENDS_IN_METAL_RE = re.compile(r"\b(?:gold|silver)\W*$")
_COMPANY_OR_PAPER_RE = re.compile(
    r"\b(?:ltd|limited|pvt|llp|inc|corp(?:oration)?|company|shares?|bonds?|ncds?|debentures?|"
    r"deposits?|funds?|cash)\b"
)


def in_22_carat(grams: Decimal, carat: Decimal) -> Decimal:
    """Gold of any purity as the grams of 22 carat that hold as much gold: 18 carat counts as 18/22."""
    return grams * carat / 22


def _named(gold: bool, silver: bool) -> str | None:
    if gold and silver:
        return BOTH
    return GOLD if gold else SILVER if silver else None


@lru_cache(maxsize=8192)
def metal_held(
    *,
    kind: str,
    name: str | None,
    official_name: str | None = None,
    category: str | None = None,
    sub_category: str | None = None,
    ticker: str | None = None,
    isin: str | None = None,
    foreign: bool = False,
    foreign_fund: bool = False,
) -> str | None:
    """`GOLD`, `SILVER`, `BOTH`, or None for a holding that isn't one of these metals.

    `kind` is `Instrument.effective_kind`. `foreign_fund` says a foreign holding saved as a share is
    really an ETF. The AMFI sub-category decides first, then the official scheme name, then the name.
    """
    if kind == "sgb":
        return GOLD
    if kind == "custom":
        return _custom_metal(name, isin)
    if kind not in ("mutual_fund", "etf") and not (kind == "equity" and foreign_fund):
        return None

    heading = normalize_name(sub_category)
    by_heading = _named(bool(GOLD_WORD.search(heading)), bool(SILVER_WORD.search(heading)))
    if by_heading is not None:
        return by_heading
    if not foreign and not heading_leaves_metal_to_name(category, sub_category):
        return None
    for raw in (official_name, name, ticker if kind == "etf" else None):
        text = normalize_name(raw)
        if _NOT_THE_METAL_RE.search(text) or (not foreign and _OVERSEAS_RE.search(text)):
            return None
        gold, silver = (
            (_GOLD_IN_ETF_RE, _SILVER_IN_ETF_RE)
            if kind == "etf" and not foreign
            else (GOLD_WORD, SILVER_WORD)
        )
        found = _named(bool(gold.search(text)), bool(silver.search(text)))
        if found is not None:
            return found
    return None


def _custom_metal(name: str | None, isin: str | None) -> str | None:
    """Metal the user entered by hand, such as "Gold jewellery" or "Silver coins"."""
    if SGB_NAME_RE.search(name or ""):
        return GOLD
    text = normalize_name(name)
    if valid_isin(isin) or _COMPANY_OR_PAPER_RE.search(text) or _NOT_THE_METAL_RE.search(text):
        return None
    metal = _named(bool(GOLD_WORD.search(text)), bool(SILVER_WORD.search(text)))
    if metal is None or not (_PHYSICAL_RE.search(text) or _ENDS_IN_METAL_RE.search(text)):
        return None
    return metal
