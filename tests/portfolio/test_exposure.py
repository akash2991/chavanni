"""Summary's two sections: how money is held, and what it really is."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.exposure import Money, asset_held, investment_type, parts_of
from chavanni.core.analytics.holdings_split import fit_to_paisa
from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from tests.portfolio.test_summary_and_attention import _bank
from tests.portfolio.test_us_wallet import UsWorld, transfer

D = Decimal
FILTERS = "all,mutual_funds,india_stocks,us_stocks,nps,epf,ppf,fixed,metals,gold,silver"
EQUITY = "Equity Scheme"
FOF_DOMESTIC = "Fund of Funds Scheme (Domestic)"


@pytest.fixture
def world(tmp_path: Path):
    w = UsWorld(tmp_path)
    yield w
    w.conn.close()


def _add(
    w: UsWorld,
    kind: str,
    name: str,
    *,
    heading: tuple[str, str] | None = None,
    account: int | None = None,
    value: str | None = "100",
    isin: str | None = None,
    metadata: dict[str, object] | None = None,
) -> int:
    """One unit of something new, worth `value`."""
    if isin is None and kind in ("mutual_fund", "etf"):
        isin = f"INF000A01{sum(map(ord, name)) % 900 + 100}"
    inst = w.instrument(kind, name, isin)
    with write_tx(w.conn):
        w.conn.execute(
            "UPDATE instruments SET category = ?, sub_category = ?, metadata = ? WHERE id = ?",
            (*(heading or (None, None)), json.dumps(metadata or {}), inst),
        )
    w.buy(account or w.acc_a, inst, "2024-05-02", "1", "80")
    if value is not None and kind == "custom":
        # It has no feed: the last value entered is its price.
        with write_tx(w.conn):
            w.conn.execute(
                "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, "
                "price, amount, fees, source_kind, dedup_key, detail, created_at, currency) "
                "VALUES ('VALUATION', ?, ?, '2026-12-09', '1', ?, ?, '0', 'manual', ?, '{}', '2026-01-01', 'INR')",
                (account or w.acc_a, inst, value, value, f"value-{inst}"),
            )
    elif value is not None:
        source = {"mutual_fund": "amfi_nav", "etf": "nse_bhavcopy", "equity": "nse_bhavcopy"}
        w.price(inst, value, source=source.get(kind, "manual"))
    return inst


def _gold(w: UsWorld) -> None:
    """The same metal, held three ways, by two people."""
    _add(w, "mutual_fund", "Sample Gold ETF Fund of Fund", heading=(FOF_DOMESTIC, FOF_DOMESTIC), value="300")
    _add(w, "etf", "Sample Gold ETF", heading=("Other Scheme", "Gold ETF"), value="500", account=w.acc_b)
    _add(w, "custom", "Gold coins 10 grams", value="200")


def _rows(client, **params: str) -> tuple[dict, dict, dict]:
    got = client.get("/api/overview", params=params).json()
    return (
        got,
        {r["label"]: r for r in got["investment_rows"]},
        {r["label"]: r for r in got["asset_rows"]},
    )


def _adds_up(got: dict, total: str | None = None) -> None:
    for rows in (got["investment_rows"], got["asset_rows"]):
        assert sum(D(r["market_value"] or 0) for r in rows) == D(total or got["total_assets"] or got["net_worth"])


def test_gold_held_three_ways_is_one_asset_with_three_parts(world: UsWorld) -> None:
    _gold(world)
    client = world.client()
    got, held, assets = _rows(client)
    _adds_up(got, "1000.00")
    assert set(assets) == {"Gold"} and assets["Gold"]["pct"] == "100.0"
    assert {k: r["market_value"] for k, r in held.items()} == {
        "Indian stocks & ETFs": "500.00", "Mutual funds": "300.00", "Physical gold & silver": "200.00",
    }
    detail = client.get("/api/summary-v2", params={"filters": FILTERS}).json()
    gold = detail["assets"]["Gold"]
    assert gold["filter"] == "gold"
    assert [(p["label"], p["market_value"], p["share_pct"]) for p in gold["parts"]] == [
        ("Indian stocks & ETFs", "500.00", "50.0"),
        ("Mutual funds", "300.00", "30.0"),
        ("Physical gold & silver", "200.00", "20.0"),
    ]
    assert [h["label"] for p in gold["parts"] for h in p["holdings"]] == [
        "Sample Gold ETF", "Sample Gold ETF Fund of Fund", "Gold coins 10 grams",
    ]
    funds = detail["investment_types"]["Mutual funds"]
    assert [(p["label"], p["share_pct"], p["holdings"]) for p in funds["parts"]] == [("Gold", "100.0", [])]
    assert [(p["label"], p["market_value"]) for p in funds["split"]["parts"]] == [("A", "300.00")]


def test_one_person_and_a_filter_add_up_too(world: UsWorld) -> None:
    _gold(world)
    _add(world, "equity", "Alpha Ltd", isin="INE000A01011", value="50")
    client = world.client()
    a = world.pan_id("QQQQQ1111Q")
    got, held, assets = _rows(client, pan_id=a)
    _adds_up(got, "550.00")
    assert set(held) == {"Mutual funds", "Physical gold & silver", "Indian stocks & ETFs"}
    assert assets["Gold"]["market_value"] == "500.00"
    own = client.get("/api/summary-v2", params={"pan_id": a}).json()
    split = own["investment_types"]["Mutual funds"]["split"]
    assert (split["by"], [p["label"] for p in split["parts"]]) == ("holding", ["Sample Gold ETF Fund of Fund"])

    got, held, assets = _rows(client, bucket="india_stocks")
    _adds_up(got, "550.00")
    assert set(held) == {"Indian stocks & ETFs"}
    assert {k: r["market_value"] for k, r in assets.items()} == {"Gold": "500.00", "Indian equity": "50.00"}


@pytest.mark.parametrize(
    ("kind", "name", "heading", "asset"),
    [
        ("mutual_fund", "Sample Liquid Fund", ("Debt Scheme", "Liquid Fund"), "Cash & liquid"),
        ("mutual_fund", "Sample Overnight Fund", ("Debt Scheme", "Overnight Fund"), "Cash & liquid"),
        ("etf", "Sample Nifty 1D Rate Liquid ETF", ("Other Scheme", "Other  ETFs"), "Cash & liquid"),
        ("mutual_fund", "Sample Gilt Fund", ("Debt Scheme", "Gilt Fund"), "Debt"),
        ("mutual_fund", "Sample Crisil IBX Gilt Index Fund", ("Other Scheme", "Index Funds"), "Debt"),
        ("mutual_fund", "Sample Flexi Cap Fund", (EQUITY, "Flexi Cap Fund"), "Indian equity"),
        ("mutual_fund", "Sample Nifty 50 Index Fund", ("Other Scheme", "Index Funds"), "Indian equity"),
        ("etf", "Sample Nifty 50 ETF", ("Other Scheme", "Other  ETFs"), "Indian equity"),
        ("mutual_fund", "Sample S&P 500 Index Fund", ("Other Scheme", "Index Funds"), "International equity"),
        ("mutual_fund", "Sample US Bluechip Equity Fund", (EQUITY, "Sectoral/ Thematic"), "International equity"),
        ("mutual_fund", "Sample Feeder Growth Fund", ("Other Scheme", "FoF Overseas"), "International equity"),
        ("mutual_fund", "Sample US Treasury Bond FoF", ("Other Scheme", "FoF Overseas"), "Debt"),
        ("etf", "Sample Silver ETF", ("Other Scheme", "Silver ETF"), "Silver"),
        ("mutual_fund", "Sample Gold and Silver Passive FoF", (FOF_DOMESTIC, FOF_DOMESTIC), "Gold & silver mixed"),
        ("mutual_fund", "Sample Hybrid Fund", ("Hybrid Scheme", "Aggressive Hybrid Fund"), "Mixed funds"),
        ("mutual_fund", "Sample Multi Asset FoF", (FOF_DOMESTIC, FOF_DOMESTIC), "Mixed funds"),
        ("mutual_fund", "Sample Nifty Plus 8-13 yr G-Sec 70:30 Index Fund", ("Other Scheme", "Index Funds"), "Mixed funds"),
        ("mutual_fund", "Sample Flexi Cap Fund", None, "Mix not known"),
        ("mutual_fund", "Sample Passive FoF", (FOF_DOMESTIC, FOF_DOMESTIC), "Mix not known"),
        ("nps", "Sample NPS Scheme E Tier I", None, "Retirement"),
        ("nps", "Sample NPS Scheme A Tier I", None, "Retirement"),
        ("nps", "Sample NPS Scheme G Tier II", None, "Retirement"),
        ("equity", "Alpha Ltd", None, "Indian equity"),
        ("custom", "Sample painting", None, "Other assets"),
    ],
)
def test_what_a_holding_is(
    world: UsWorld, kind: str, name: str, heading: tuple[str, str] | None, asset: str
) -> None:
    saved = _add(world, kind, name, heading=heading)
    found = asset_held(world.ledger(), saved)
    assert found.label == asset
    assert (found.missing is not None) == (asset == "Mix not known")


@pytest.mark.parametrize(
    ("kind", "name", "metadata", "held", "asset"),
    [
        ("custom", "Sample PMS", {"asset_type": "pms"}, "PMS", "Mix not known"),
        ("custom", "Sample options", {"asset_type": "esop"}, "ESOPs", "Mix not known"),
        ("custom", "Sample Gold Towers flat", {"asset_type": "property"}, "Property", "Property"),
        ("epf", "Sample EPF", None, "EPF", "Retirement"),
        ("ppf", "Sample PPF", None, "PPF", "Retirement"),
        ("nps", "Sample NPS Scheme C Tier I", None, "NPS", "Retirement"),
        ("fixed_deposit", "Sample SCSS deposit", None, "Fixed & recurring deposits", "Debt"),
        ("sgb", "Sovereign Gold Bond", None, "Gold bonds (SGB)", "Gold"),
        ("custom", "Silver coins 1 kg", None, "Physical gold & silver", "Silver"),
        ("custom", "Sample painting", None, "Other", "Other assets"),
        ("custom", "Cash at home", None, "Other", "Cash & liquid"),
    ],
)
def test_how_a_holding_is_held(
    world: UsWorld, kind: str, name: str, metadata: dict[str, object] | None, held: str, asset: str
) -> None:
    saved = _add(world, kind, name, metadata=metadata)
    ledger = world.ledger()
    assert (investment_type(ledger, saved), asset_held(ledger, saved).label) == (held, asset)


def test_us_shares_and_rsus(world: UsWorld) -> None:
    gold, bonds = world.us_holding("Sample Gold ETF"), world.us_holding("Sample Treasury Bond ETF")
    for inst in (world.share, gold, bonds):
        world.event(world.us_a, inst, "BUY", "2026-06-02", "1", "100")
    ledger = world.ledger()
    assert [asset_held(ledger, i).label for i in (world.share, gold, bonds)] == [
        "International equity", "Gold", "Debt",
    ]
    assert {investment_type(ledger, i) for i in (world.share, gold, bonds)} == {"US stocks & ETFs"}
    world.event(world.us_a, world.share, "RSU_VEST", "2026-06-03", "1", "100")
    ledger = world.ledger()
    assert investment_type(ledger, world.share) == "RSUs"
    assert asset_held(ledger, world.share).label == "International equity"


def test_retirement_opens_to_epf_ppf_and_nps(world: UsWorld) -> None:
    _add(world, "nps", "Sample NPS Scheme E Tier I", value="300")
    _add(world, "nps", "Sample NPS Scheme A Tier I", value="100")
    _add(world, "mutual_fund", "Sample Gilt Fund", heading=("Debt Scheme", "Gilt Fund"), value="50")
    client = world.client()
    got, held, assets = _rows(client)
    _adds_up(got, "450.00")
    assert {k: r["market_value"] for k, r in assets.items()} == {"Retirement": "400.00", "Debt": "50.00"}
    (nps,) = client.get("/api/summary-v2").json()["assets"]["Retirement"]["parts"]
    assert (nps["label"], len(nps["holdings"]), held["NPS"]["market_value"]) == ("NPS", 2, "400.00")


def test_no_value_is_never_zero_and_says_why(world: UsWorld) -> None:
    _add(world, "equity", "Beta Ltd", isin="INE000A01029", value=None)
    _add(world, "equity", "Alpha Ltd", isin="INE000A01011", value="50")
    _add(world, "custom", "Sample PMS", metadata={"asset_type": "pms"}, value=None)
    client = world.client()
    got, held, assets = _rows(client)
    _adds_up(got, "50.00")
    assert held["PMS"]["market_value"] is None and held["PMS"]["pct"] is None
    assert held["PMS"]["quality"]["state"] == "unknown"
    assert assets["Indian equity"]["unpriced_count"] == 1
    detail = client.get("/api/summary-v2").json()["assets"]
    (shares,) = detail["Indian equity"]["parts"]
    assert [(h["label"], h["market_value"], h["note"]) for h in shares["holdings"]] == [
        ("Alpha Ltd", "50.00", None), ("Beta Ltd", None, "No price"),
    ]
    (pms,) = detail["Mix not known"]["parts"]
    assert (pms["market_value"], pms["share_pct"]) == (None, None)
    assert pms["holdings"][0]["note"] == "No price · What this PMS holds isn't recorded."


def test_cash_adds_bank_wallet_and_liquid_funds(world: UsWorld) -> None:
    _bank(world, "2025-04-03", (today_ist() - timedelta(days=1)).isoformat())
    _add(world, "mutual_fund", "Sample Liquid Fund", heading=("Debt Scheme", "Liquid Fund"), value="500")
    save_broker_deposits(world.conn, [transfer("2026-06-01", "100")])
    client = world.client()
    got, held, assets = _rows(client)
    _adds_up(got, "19505.00")
    assert set(assets) == {"Cash & liquid"}
    # Rupees and dollars together have no one currency.
    assert assets["Cash & liquid"]["native_currency"] is None
    assert held["US wallet"]["native_market_value"] == "100.00"
    detail = client.get("/api/summary-v2").json()
    cash = detail["assets"]["Cash & liquid"]["parts"]
    assert [(p["label"], p["market_value"], p["native_market_value"]) for p in cash] == [
        ("Bank accounts", "10005.00", None), ("US wallet", "9000.00", "100.00"), ("Liquid mutual funds", "500.00", None),
    ]
    assert cash[0]["holdings"][0]["label"] == "A, HDFC Bank ••1111"
    ages = client.get("/api/data-age").json()
    assert "Bank accounts" in ages["investment_types"] and "Cash & liquid" in ages["assets"]
    # Bank money has no filter, so a filtered view leaves it out of both sections.
    got, held, _assets = _rows(client, bucket="mutual_funds")
    _adds_up(got, "500.00")
    assert set(held) == {"Mutual funds"}


def test_rounding_never_loses_a_paisa() -> None:
    third = D("10") / 3
    assert sum(fit_to_paisa([third] * 3, D("10"))) == D("10.00")
    parts = parts_of([Money("A", third, 1), Money("A", third, 2), Money("B", third, 3), Money("B", None, 4)], D("10.00"))
    assert sum(p.value or 0 for p in parts) == D("10.00")
    for part in parts:
        assert sum(v for _, v in part.items if v is not None) == part.value
    assert parts[-1].items[-1] == (4, None) or parts[0].items[-1] == (4, None)
