"""ETFs in the asset filters, and the names they go by."""

from __future__ import annotations

from typing import Any

import pytest

from chavanni.core.ledger.models import Instrument


def _instrument(
    kind: str, currency: str = "INR", *, ticker: str | None = None, name: str = "Sample",
    metadata: dict[str, Any] | None = None,
) -> Instrument:
    return Instrument(
        1, kind, None, None, ticker, None, name, None, None, None, None, None, None, None, None,
        currency, metadata or {},
    )


@pytest.mark.parametrize(
    ("company_share", "in_etfs"), [(False, True), (True, False), (None, False)]
)
def test_us_etf_saved_as_a_share_is_under_etfs(company_share: bool | None, in_etfs: bool) -> None:
    meta = {} if company_share is None else {"company_share": company_share}
    inst = _instrument("equity", "USD", ticker="VOO", metadata=meta)
    assert inst.matches_bucket("etfs") is in_etfs
    assert inst.matches_bucket("us_stocks") and not inst.matches_bucket("india_stocks")


def test_the_answer_for_foreign_shares_does_not_move_an_indian_share() -> None:
    inst = _instrument("equity", ticker="SAMPLE", metadata={"company_share": False})
    assert inst.matches_bucket("india_stocks") and not inst.matches_bucket("etfs")


def test_an_etf_goes_by_its_symbol_with_the_scheme_name_below() -> None:
    inst = _instrument(
        "etf", ticker="SILVERBEES", name="NIPPONAMC - NETFSILVER",
        metadata={"amfi_name": "Nippon India Silver ETF - Direct Plan - Growth"},
    )
    assert (inst.display_name, inst.full_name) == ("SILVERBEES", "Nippon India Silver ETF")
    unnamed = _instrument("etf", ticker="SILVERBEES", name="NIPPONAMC - NETFSILVER")
    assert unnamed.full_name == "NIPPONAMC - NETFSILVER"


@pytest.mark.parametrize(
    ("kind", "ticker"), [("etf", None), ("etf", " "), ("etf", "590000"), ("equity", "SAMPLE")]
)
def test_other_holdings_keep_their_name(kind: str, ticker: str | None) -> None:
    inst = _instrument(kind, ticker=ticker, name="Sample Holding")
    assert (inst.display_name, inst.full_name) == ("Sample Holding", None)
