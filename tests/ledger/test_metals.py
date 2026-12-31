"""What counts as gold or silver, and where it shows: the asset filters and the allocation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.core.clock import today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.extensions.plugins import discover_bundled_plugins
from chavanni.core.extensions.views import classify_holding_asset_class
from chavanni.core.ledger.engine import compute_holdings, load_ledger
from chavanni.core.ledger.models import Instrument
from chavanni.core.seed_demo import seed_demo_data
from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name

ETFS = "Exchange Traded Funds (ETFs)"
FOF = ("Other Scheme", "FoF Domestic")


def _inst(
    kind: str,
    name: str,
    heading: tuple[str | None, str | None] = (None, None),
    *,
    ticker: str | None = None,
    isin: str | None = None,
    currency: str = "INR",
    **metadata: Any,
) -> Instrument:
    return Instrument(
        1, kind, isin, None, ticker, None, name, None, *heading, None, None, None, None, None,
        currency, metadata,
    )


@pytest.mark.parametrize(
    ("inst", "metal"),
    [
        (_inst("sgb", "SGB SEP 2028"), "gold"),
        (_inst("etf", "SAMPLEAMC - NETFSILVER", (ETFS, "Silver ETF")), "silver"),
        # AMFI lists some metal ETFs under a wider heading; the scheme's own name settles them.
        (_inst("etf", "SAMPLEAMC", (ETFS, "Equity ETF"), amfi_name="Sample Gold ETF"), "gold"),
        (_inst("etf", "SAMPLEAMC - NETFSILVER"), "silver"),
        (_inst("etf", "SAMPLEAMC", ticker="GOLDIETF"), "gold"),
        (_inst("mutual_fund", "Sample Gold Savings Fund", FOF), "gold"),
        (_inst("mutual_fund", "Sample Silver ETF Fund of Fund", FOF), "silver"),
        (_inst("mutual_fund", "Sample Financial Gold Fund"), "gold"),
        (_inst("mutual_fund", "Sample Gold and Silver Passive FoF", FOF), "gold_silver"),
        (_inst("mutual_fund", "Sample GOLD SILVER PASSIVE FOF", FOF), "gold_silver"),
        (_inst("etf", "Sample Gold Trust", currency="USD"), "gold"),
        (_inst("equity", "Sample Silver Trust", currency="USD", company_share=False), "silver"),
        (_inst("etf", "Goldman Sachs Physical Gold ETF", currency="USD"), "gold"),
        (_inst("custom", "Gold jewellery"), "gold"),
        (_inst("custom", "Silver coins 50 g"), "silver"),
        (_inst("custom", "Mother's gold"), "gold"),
        (_inst("custom", "Gold and silver ornaments"), "gold_silver"),
        (_inst("custom", "Sovereign Gold Bond 2019"), "gold"),
    ],
    ids=lambda v: v.name if isinstance(v, Instrument) else None,
)
def test_gold_and_silver_holdings(inst: Instrument, metal: str) -> None:
    assert inst.metal == metal
    assert inst.matches_bucket("metals") and not inst.matches_bucket("fixed")
    assert inst.matches_bucket("gold") == (metal == "gold")
    assert inst.matches_bucket("silver") == (metal == "silver")


@pytest.mark.parametrize(
    "inst",
    [
        # Company shares, whatever the name.
        _inst("equity", "Goldiam International Ltd", ticker="GOLDIAM"),
        _inst("equity", "Silverline Technologies Ltd", ticker="SILVERLINE"),
        _inst("equity", "Sample Gold Mines Ltd"),
        _inst("equity", "Sample Gold Jewellers Ltd"),
        _inst("equity", "Sample Gold Loan Finance Ltd"),
        _inst("equity", "Royal Gold Inc", currency="USD", company_share=True),
        _inst("equity", "Sample Gold Trust", currency="USD"),  # nobody has said it's a fund
        # Funds that hold something else, or only some metal.
        _inst("etf", "Goldman Sachs Nifty ETF", ticker="GSNIFTY"),
        _inst("etf", "Goldman Sachs Hedge ETF", currency="USD"),
        _inst("etf", "Sample Gold Miners ETF", currency="USD"),
        _inst("mutual_fund", "Sample Golden Opportunities Fund"),
        _inst("mutual_fund", "Sample Gold Loan Fund"),
        _inst("mutual_fund", "Sample World Gold Fund", ("Other Scheme", "FoF Overseas")),
        _inst("mutual_fund", "Sample World Gold Fund"),
        _inst("mutual_fund", "Sample Equity, Debt and Gold Fund"),
        _inst("mutual_fund", "Sample Gold Plus Fund", ("Hybrid Scheme", "Multi Asset Allocation")),
        _inst("mutual_fund", "Sample Multi Asset Gold FoF", FOF),
        # Things a person entered that only sound like metal.
        _inst("custom", "Silver Oak apartment"),
        _inst("custom", "Golden Heights plot"),
        _inst("custom", "Gold loan to a friend"),
        _inst("custom", "Sample Gold Ltd shares"),
        _inst("custom", "Broker cash"),
        _inst("fixed_deposit", "Gold deposit"),
    ],
    ids=lambda v: v.name,
)
def test_holdings_that_only_sound_like_metal(inst: Instrument) -> None:
    assert inst.metal is None
    assert not any(inst.matches_bucket(b) for b in ("metals", "gold", "silver"))
    assert (inst.matches_bucket("fixed") or inst.matches_bucket("cash")) == inst.matches_bucket("fixed_gold")
    assert inst.allocation_label("other") not in ("Gold", "Silver", "Gold & Silver")


def test_metals_are_in_no_other_type_but_a_dollar_etf() -> None:
    ids = ("mutual_funds", "funds", "india_stocks", "us_stocks", "etfs", "fixed", "metals", "gold", "fixed_gold")

    def under(inst: Instrument) -> set[str]:
        return {b for b in ids if inst.matches_bucket(b)}

    assert under(_inst("etf", "Sample Gold ETF")) == {"etfs", "metals", "gold"}
    assert under(_inst("etf", "Sample Gold Trust", currency="USD")) == {
        "us_stocks", "etfs", "metals", "gold",
    }
    # Only the filter of the original screens has every fund: they have none for metals.
    assert under(_inst("mutual_fund", "Sample Gold Fund")) == {"mutual_funds", "metals", "gold"}
    assert under(_inst("mutual_fund", "Sample Golden Fund")) == {"mutual_funds", "funds"}
    assert under(_inst("etf", "Sample Bank ETF")) == {"india_stocks", "etfs"}
    # The older id keeps its meaning: gold bonds and entered metal, but no funds.
    assert under(_inst("sgb", "SGB SEP 2028")) == {"fixed_gold", "metals", "gold"}
    assert under(_inst("custom", "Gold coins")) == {"fixed_gold", "metals", "gold"}
    assert under(_inst("ppf", "PPF")) == {"fixed_gold"}


@pytest.mark.parametrize(
    ("inst", "label"),
    [
        (_inst("mutual_fund", "Sample Gold Fund"), "Gold"),
        (_inst("mutual_fund", "Sample Silver Fund"), "Silver"),
        (_inst("mutual_fund", "Sample Gold and Silver FoF"), "Gold & Silver"),
        (_inst("custom", "Gold jewellery"), "Gold"),
        (_inst("etf", "Sample Gold Trust", currency="USD"), "US Stocks & ETFs"),
        (_inst("mutual_fund", "Sample Golden Fund"), "Debt MFs"),
    ],
    ids=lambda v: v.name if isinstance(v, Instrument) else v,
)
def test_each_holding_has_one_allocation_row(inst: Instrument, label: str) -> None:
    assert inst.allocation_label("specified_mf") == label


def _demo(tmp_path: Path) -> Config:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    seed_demo_data(conn)
    conn.close()
    return cfg


def test_the_api_splits_metals_and_the_total_stays_whole(tmp_path: Path) -> None:
    cfg = _demo(tmp_path)
    conn = connect_rw(cfg.db_path)
    session = create_session(conn, scope="full")
    conn.close()
    client = TestClient(create_app(cfg), base_url="https://localhost")
    client.cookies.set(session_cookie_name(cfg), session.session_id)
    with client:

        def held(bucket: str) -> set[int]:
            rows = client.get(f"/api/holdings?bucket={bucket}").json()
            return {h["instrument_id"] for h in rows}

        assert held("gold") and held("gold") | held("silver") == held("metals")
        assert held("fixed") == held("fixed_gold") - held("metals") - held("epf") - held("ppf")
        # The old id still answers, so saved links and API clients keep working.
        assert held("fixed_gold") - held("fixed")

        data = client.get("/api/overview").json()
        rows = {r["label"]: r for r in data["allocation_rows"]}
        assert "Gold" in rows and "Gold & SGB" not in rows
        paise = [int(r["market_value"].replace(".", "")) for r in rows.values() if r["market_value"]]
        assert abs(sum(paise) - int(data["net_worth"].replace(".", ""))) <= len(paise)
        assert client.get("/api/overview?bucket=metals").json()["scope_label"].endswith("Metals")


def test_a_saved_gold_target_still_covers_both_metals(tmp_path: Path) -> None:
    """The Asset drift plugin reads `asset_class`, not the allocation label, so a target stays valid."""
    keys = {s.key for s in discover_bundled_plugins()["asset_drift"].manifest.settings}
    assert "target_gold_pct" in keys
    conn = connect_rw(_demo(tmp_path).db_path)
    conn.execute(
        "UPDATE instruments SET sub_category = 'Silver ETF', name = 'Sample Silver ETF',"
        " metadata = '{}' WHERE ticker = 'GOLDBEES'"
    )
    ledger = load_ledger(conn, as_of=today_ist())
    conn.close()
    metals = [
        h
        for h in compute_holdings(ledger)
        if ledger.instruments[h.instrument_id].matches_bucket("metals")
    ]
    assert {ledger.instruments[h.instrument_id].metal for h in metals} == {"gold", "silver"}
    assert {classify_holding_asset_class(ledger, h)[0] for h in metals} == {"gold"}
