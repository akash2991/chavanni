"""The type of a mutual fund, and Holdings under an asset filter: one filter, one group."""

from __future__ import annotations

from pathlib import Path

import pytest

from chavanni.core.analytics.fund_types import FUND_TYPES, type_of_heading
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.tax.fund_class import _HEADING_GROUPS, _split_heading
from tests.support.corporate_action_world import World


@pytest.fixture
def world(tmp_path: Path):
    w = World(tmp_path)
    yield w
    w.conn.close()


def _fund(world: World, n: int, name: str, category: str | None, sub: str | None, kind="mutual_fund") -> int:
    fund = world.instrument(kind, name, f"INF000A010{n:02d}")
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE instruments SET category = ?, sub_category = ? WHERE id = ?", (category, sub, fund)
        )
    return fund


@pytest.mark.parametrize(
    ("heading", "expected"),
    [
        ("Other Scheme - Index Funds", "index"),
        ("Index Funds - Debt Funds", "index"),
        ("Equity Scheme - Flexi Cap Fund", "flexi_multi_cap"),
        ("Equity Schemes - Large & Mid Cap Fund", "large_mid_cap"),
        ("Equity Schemes - Large Cap Fund", "large_cap"),
        ("Equity Schemes - Mid Cap Fund", "mid_cap"),
        ("Equity Scheme - Small Cap Fund", "small_cap"),
        ("Equity Scheme - Contra Fund", "value_focused"),
        ("Equity Schemes - ELSS- Tax Saver Fund", "elss"),
        ("ELSS", "elss"),
        ("Equity Scheme - Sectoral/ Thematic", "thematic"),
        ("Income/Debt Oriented Schemes - Sectoral Fund", "debt"),
        ("Hybrid Schemes - Arbitrage Fund", "arbitrage"),
        ("Hybrid Scheme - Equity Savings", "hybrid"),
        ("Life Cycle Funds - Life Cycle Fund with Maturity of 5 Years", "hybrid"),
        ("Children’s Fund - Childrens' Fund", "goal"),
        ("Solution Oriented Schemes ** - Retirement Fund", "goal"),
        ("Debt Scheme - Money Market Fund", "liquid"),
        ("Income/Debt Oriented Schemes - Overnight Fund", "liquid"),
        ("Income/Debt Oriented Schemes - Ultra Short Term Fund", "debt"),
        ("Gilt", "debt"),
        ("Overseas Fund of Funds - Fund of Funds investing overseas", "international"),
        ("Fund of Funds Scheme (Domestic) - Fund of Funds Scheme (Domestic)", "fund_of_funds"),
        # An old heading that doesn't say what the fund holds.
        ("Growth", "unknown"),
        ("", "unknown"),
    ],
)
def test_a_heading_has_one_type(heading: str, expected: str) -> None:
    assert type_of_heading(*_split_heading(heading)) == expected


def test_every_amfi_heading_for_a_mutual_fund_has_a_type() -> None:
    headings = {h for _resolver, names in _HEADING_GROUPS for h in names}
    unknown = {h for h in headings if type_of_heading(*_split_heading(h)) == "unknown"}
    # The rest are only for ETFs, which aren't in the Mutual funds group.
    assert {h for h in unknown if "ETF" not in h} == {"Growth"}


def test_the_type_agrees_with_the_shared_rules_and_is_never_a_guess(world: World) -> None:
    expected = {
        _fund(world, 1, "Sample Gold Fund of Fund", "Other Scheme", "FoF Domestic"): "gold_silver",
        _fund(world, 2, "Sample US Equity Fund of Fund", "Other Scheme", "FoF Domestic"): "international",
        _fund(world, 3, "Sample Passive Fund of Fund", "Other Scheme", "FoF Domestic"): "fund_of_funds",
        # Only a name to go by, and nobody has settled what it is.
        _fund(world, 4, "Sample Liquid Fund", None, None): "unknown",
        _fund(world, 5, "Sample Liquid Plan", "Income", None): "liquid",
        _fund(world, 6, "Sample Money Market Fund", None, None): "liquid",
        _fund(world, 7, "Sample Nifty ETF", "Other Scheme", "Other  ETFs", kind="etf"): None,
    }
    settled = list(expected)[5]
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO scheme_classification (instrument_id, basis, effective_from, source) "
            "VALUES (?, 'specified_mf', '2000-01-01', 'user')",
            (settled,),
        )
    for fund in expected:
        world.buy(world.acc_a, fund, "2024-05-02", "10", "500")
        world.price(fund, "60", source="amfi_nav")
    body = world.client().get("/api/holdings-v2").json()
    assert {r["instrument_id"]: r["fund_type"] for g in body["groups"] for r in g["rows"]} == expected
    assert {t["id"]: t["count"] for t in body["fund_types"]} == {
        "liquid": 2, "gold_silver": 1, "international": 1, "fund_of_funds": 1, "unknown": 1,
    }
    assert [t["id"] for t in body["fund_types"]] == [
        t for t in FUND_TYPES if t in {x["id"] for x in body["fund_types"]}
    ]


def test_an_asset_filter_has_one_group_with_one_return(world: World) -> None:
    index = _fund(world, 1, "Sample Nifty 50 Index Fund", "Other Scheme", "Index Funds")
    gold = _fund(world, 2, "Sample Gold Fund of Fund", "Other Scheme", "FoF Domestic")
    sold_gold = _fund(world, 3, "Sample Gold Savings Fund", "Other Scheme", "FoF Domestic")
    gold_etf = _fund(world, 4, "Sample Gold ETF", "Other Scheme", "Gold ETF", kind="etf")
    share = world.instrument("equity", "Sample Ltd", "INE000A01018")
    us_gold = world.us_holding("Sample Gold Trust ETF")
    world.dollar_rate("2024-05-02", "80")
    world.dollar_rate(today_ist().isoformat(), "90")
    for n, held in enumerate((index, gold, sold_gold, gold_etf, share, us_gold)):
        world.buy(world.acc_a, held, "2024-05-02", "10", "500")
        world.price(held, str(55 + 10 * n))
    world.sell(world.acc_a, sold_gold, "2025-05-02", "10", "300")
    client = world.client()

    def groups(bucket: str) -> dict[str, set[int]]:
        body = client.get("/api/holdings-v2", params={"bucket": bucket}).json()
        ages = client.get("/api/data-age", params={"bucket": bucket}).json()["groups"]
        types = {f"fund_type:{t['id']}" for t in body["fund_types"]}
        assert set(ages) == {g["id"] for g in body["groups"]} | types
        if len(body["groups"]) == 1:
            # What was sold counts too, and it is worked out together, not averaged.
            assert body["groups"][0]["xirr"] == body["xirr"]
        return {g["id"]: {r["instrument_id"] for r in g["rows"]} for g in body["groups"]}

    assert groups("mutual_funds") == {"mutual_funds": {index, gold}}
    assert groups("funds") == {"mutual_funds": {index}}
    assert groups("india_stocks") == {"india_stocks": {share}}
    assert groups("us_stocks") == {"us_stocks": {us_gold}}
    assert groups("metals") == groups("gold") == {"metals": {gold, gold_etf, us_gold}}
    assert groups("all") == {
        "us_stocks": {us_gold}, "india_stocks": {share}, "mutual_funds": {index}, "metals": {gold, gold_etf},
    }
    types = {t["id"]: t for t in client.get("/api/holdings-v2").json()["fund_types"]}
    alone = client.get("/api/holdings", params={"bucket": "mutual_funds"}).json()
    own = {h["instrument_id"]: h["xirr_pct"] for h in alone}
    assert types["index"]["xirr"]["pct"] == own[index]
    # The gold type's return also has the fund that was sold at a loss.
    assert float(types["gold_silver"]["xirr"]["pct"]) < float(own[gold])
