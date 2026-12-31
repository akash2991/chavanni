"""The indexes returns are compared with, their price sources and what figures from each are called."""

from __future__ import annotations

from dataclasses import dataclass

TRI_SOURCE = "mfapi_nifty50_tri"  # an index fund's NAV, which follows the total return index
PRICE_INDEX_SOURCE = "yahoo_nse"  # index points, without dividends
SP500_SOURCE = "yahoo_sp500_tr_inr"  # the total return index times the day's rupee rate

_LABELS = {
    TRI_SOURCE: "Nifty 50 TRI",
    PRICE_INDEX_SOURCE: "Nifty 50 (no dividends)",
    SP500_SOURCE: "S&P 500 TRI in ₹",
}


def benchmark_label(source: str) -> str:
    return _LABELS.get(source, "Nifty 50")


@dataclass(frozen=True, slots=True)
class BenchmarkIndex:
    ticker: str
    name: str


NIFTY50 = BenchmarkIndex("NIFTY50", "Nifty 50")
SP500 = BenchmarkIndex("SP500", "S&P 500")


def indexes_for(bucket: str | None, *, us_listed: bool = False) -> tuple[BenchmarkIndex, ...]:
    """What the growth chart compares an asset filter with, its main index first. `us_listed` says that
    everything held under RSUs or ESOPs trades in the US."""
    if not bucket or bucket == "all":
        return (NIFTY50, SP500)
    if bucket == "us_stocks" or (bucket in ("rsus", "esops") and us_listed):
        return (SP500,)
    return (NIFTY50,)
