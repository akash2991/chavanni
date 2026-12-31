"""Summary's two sections: how money is held, and what it really is."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.exposure import Money, asset_held, held_as, investment_type, parts_of
from chavanni.core.analytics.holdings_split import fit_to_paisa
from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from tests.portfolio.test_summary_and_attention import _bank
from tests.portfolio.test_us_wallet import UsWorld, transfer

D = Decimal
FILTERS = "all,funds,india_stocks,us_stocks,nps,epf,ppf,fixed,metals,gold,silver"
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
    assert {k: r["market_value"] for k, r in held.items()} == {"Gold & silver": "1000.00"}
    detail = client.get("/api/summary-v2", params={"filters": FILTERS}).json()
    gold = detail["assets"]["Gold"]
    assert gold["filter"] == "gold"
    assert [(p["label"], p["market_value"], p["share_pct"]) for p in gold["parts"]] == [
        ("Gold ETFs", "500.00", "50.0"),
        ("Gold funds", "300.00", "30.0"),
        ("Physical gold & silver", "200.00", "20.0"),
    ]
    assert [h["label"] for p in gold["parts"] for h in p["holdings"]] == [
        "Sample Gold ETF", "Sample Gold ETF Fund of Fund", "Gold coins 10 grams",
    ]
    metals = detail["investment_types"]["Gold & silver"]
    assert [(p["label"], p["share_pct"], p["holdings"]) for p in metals["parts"]] == [("Gold", "100.0", [])]
    assert [(p["label"], p["market_value"]) for p in metals["split"]["parts"]] == [("A", "500.00"), ("B", "500.00")]


def test_a_name_has_the_same_figures_on_every_screen(world: UsWorld) -> None:
    """Summary's types, the groups under All in Holdings, each type's own page, and Realized."""
    _gold(world)
    _add(world, "mutual_fund", "Sample Flexi Cap Fund", heading=(EQUITY, "Flexi Cap Fund"), value="90")
    _add(world, "equity", "Alpha Ltd", isin="INE000A01011", value="50")
    for kind, name, price in (("etf", "Sample Silver ETF", "95"), ("mutual_fund", "Sample Silver Fund", "60"),
                              ("etf", "Sample Bank ETF", "70"), ("mutual_fund", "Sample Mid Cap Fund", "99")):
        sold = _add(world, kind, name)
        world.sell(world.acc_a, sold, "2025-06-02", "1", price)
    client = world.client()
    _got, held, _assets = _rows(client)

    def get(path: str, bucket: str) -> dict:
        return client.get(path, params={"bucket": bucket}).json()

    realized = {c["key"]: c["row"]["lifetime"] for c in get("/api/realized-profit", "all")["classes"]}
    groups = {g["id"]: g for g in get("/api/holdings-v2", "all")["groups"]}
    pages = {"mutual_funds": "funds", "india_stocks": "india_stocks", "metals": "metals"}
    assert set(groups) == set(pages) == set(realized)
    for key, page in pages.items():
        own = get("/api/overview", page)
        row = held[groups[key]["label"]]
        assert row["market_value"] == own["net_worth"]
        assert row["unrealized_gain"] == own["total_gain"]
        assert groups[key]["xirr"]["pct"] == own["xirr_pct"] is not None
        assert get("/api/realized-profit", page)["total"]["row"]["lifetime"] == realized[key]
        assert {r["label"] for r in own["investment_rows"]} == {groups[key]["label"]}
        holdings = {r["instrument_id"] for r in groups[key]["rows"]}
        assert {h["instrument_id"] for h in get("/api/holdings", page)} == holdings


def test_one_person_and_a_filter_add_up_too(world: UsWorld) -> None:
    _gold(world)
    _add(world, "equity", "Alpha Ltd", isin="INE000A01011", value="50")
    client = world.client()
    a = world.pan_id("QQQQQ1111Q")
    got, held, assets = _rows(client, pan_id=a)
    _adds_up(got, "550.00")
    assert set(held) == {"Gold & silver", "Indian stocks & ETFs"}
    assert assets["Gold"]["market_value"] == "500.00"
    own = client.get("/api/summary-v2", params={"pan_id": a}).json()
    split = own["investment_types"]["Gold & silver"]["split"]
    assert (split["by"], [p["label"] for p in split["parts"]]) == (
        "holding", ["Sample Gold ETF Fund of Fund", "Gold coins 10 grams"],
    )

    got, held, assets = _rows(client, bucket="metals")
    _adds_up(got, "1000.00")
    assert (set(held), set(assets)) == ({"Gold & silver"}, {"Gold"})


@pytest.mark.parametrize(
    ("kind", "name", "heading", "asset"),
    [
        ("mutual_fund", "Sample Liquid Fund", ("Debt Scheme", "Liquid Fund"), "Liquid"),
        ("mutual_fund", "Sample Overnight Fund", ("Debt Scheme", "Overnight Fund"), "Liquid"),
        ("etf", "Sample Nifty 1D Rate Liquid ETF", ("Other Scheme", "Other  ETFs"), "Liquid"),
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
        ("sgb", "Sovereign Gold Bond", None, "Gold & silver", "Gold"),
        ("custom", "Silver coins 1 kg", None, "Gold & silver", "Silver"),
        ("etf", "Sample Silver ETF", None, "Gold & silver", "Silver"),
        ("custom", "Sample painting", None, "Other", "Other assets"),
        ("custom", "Cash at home", None, "Cash in hand", "Liquid"),
    ],
)
def test_how_a_holding_is_held(
    world: UsWorld, kind: str, name: str, metadata: dict[str, object] | None, held: str, asset: str
) -> None:
    saved = _add(world, kind, name, metadata=metadata)
    ledger = world.ledger()
    assert (investment_type(ledger, saved), asset_held(ledger, saved).label) == (held, asset)


@pytest.mark.parametrize(
    ("kind", "name", "form"),
    [
        ("sgb", "Sovereign Gold Bond", "Gold bonds (SGB)"),
        ("custom", "Silver coins 1 kg", "Physical gold & silver"),
        ("etf", "Sample Silver ETF", "Silver ETFs"),
        ("mutual_fund", "Sample Gold and Silver Passive FoF", "Gold & silver funds"),
        ("mutual_fund", "Sample Flexi Cap Fund", "Mutual funds"),
    ],
)
def test_the_form_a_metal_is_held_in(world: UsWorld, kind: str, name: str, form: str) -> None:
    saved = _add(world, kind, name)
    assert held_as(world.ledger(), saved) == form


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
    assert set(assets) == {"Liquid"}
    # Rupees and dollars together have no one currency.
    assert assets["Liquid"]["native_currency"] is None
    assert held["US wallet"]["native_market_value"] == "100.00"
    detail = client.get("/api/summary-v2").json()
    cash = detail["assets"]["Liquid"]["parts"]
    assert [(p["label"], p["market_value"], p["native_market_value"]) for p in cash] == [
        ("Bank accounts", "10005.00", None), ("US wallet", "9000.00", "100.00"), ("Liquid mutual funds", "500.00", None),
    ]
    assert cash[0]["holdings"][0]["label"] == "A, HDFC Bank ••1111"
    ages = client.get("/api/data-age").json()
    assert "Bank accounts" in ages["investment_types"] and "Liquid" in ages["assets"]
    # Bank money has no filter, so a filtered view leaves it out of both sections.
    got, held, _assets = _rows(client, bucket="funds")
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
