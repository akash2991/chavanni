"""The new Summary's extra figures: one row per person, and the filter that shows each asset type."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from tests.support.corporate_action_world import World

FILTERS = "all,funds,india_stocks,us_stocks,etfs,nps,fixed,metals,gold,silver"


@pytest.fixture
def world(tmp_path: Path):
    w = World(tmp_path)
    yield w
    w.conn.close()


def _hold(world: World, account: int, kind: str, name: str, isin: str, units: str) -> None:
    inst = world.instrument(kind, name, isin)
    world.buy(account, inst, "2024-05-02", units, "1000")
    world.price(inst, "50", source="amfi_nav" if kind == "mutual_fund" else "nse_bhavcopy")


def test_each_row_is_that_persons_own_summary(world: World) -> None:
    _hold(world, world.acc_a, "equity", "Alpha Ltd", "INE000A01011", "30")
    _hold(world, world.acc_b, "mutual_fund", "Sample Flexi Cap Fund", "INF000A01012", "10")
    client = world.client()
    got = client.get("/api/summary-v2").json()
    assert [p["label"] for p in got["people"]] == ["A", "B"]
    assert [p["share_pct"] for p in got["people"]] == ["75.0", "25.0"]
    assert got["no_owner_net_worth"] is None
    for person in got["people"]:
        asked = {"pan_id": person["pan_id"], "period": "1Y"}
        own = client.get("/api/overview", params=asked).json()
        same = set(person) - {"pan_id", "label", "share_pct"}
        assert {k: person[k] for k in same} == {k: own[k] for k in same}
    family = client.get("/api/overview").json()
    assert sum(Decimal(p["net_worth"]) for p in got["people"]) == Decimal(family["net_worth"])

    funds = client.get("/api/summary-v2", params={"bucket": "mutual_funds"}).json()
    assert [(p["label"], p["share_pct"]) for p in funds["people"]] == [("B", "100.0")]


def test_unknown_values_stay_unknown_and_money_without_an_owner_is_named(world: World) -> None:
    unpriced = world.instrument("equity", "Beta Ltd", "INE000A01029")
    world.buy(world.acc_b, unpriced, "2024-05-02", "1", "100")
    _hold(world, world.acc_a, "equity", "Alpha Ltd", "INE000A01011", "30")
    nobody = world.account(None, "C1")
    _hold(world, nobody, "mutual_fund", "Sample Flexi Cap Fund", "INF000A01012", "10")
    got = world.client().get("/api/summary-v2").json()
    b = next(p for p in got["people"] if p["label"] == "B")
    assert (b["net_worth"], b["share_pct"], b["total_gain"]) == (None, None, None)
    assert got["no_owner_net_worth"] == "500.00"


def test_every_asset_type_opens_the_narrowest_filter_that_shows_it(world: World) -> None:
    _hold(world, world.acc_a, "equity", "Alpha Ltd", "INE000A01011", "30")
    _hold(world, world.acc_a, "mutual_fund", "Sample Flexi Cap Fund", "INF000A01012", "10")
    _hold(world, world.acc_a, "sgb", "Sovereign Gold Bond", "IN0020190115", "2")
    _hold(world, world.acc_a, "etf", "Sample Silver ETF", "INF000A01020", "2")
    _hold(world, world.acc_a, "mutual_fund", "Sample Gold and Silver Passive FoF", "INF000A01038", "2")
    client = world.client()
    overview = client.get("/api/overview").json()

    def filters(section: str, offered: str = FILTERS) -> dict[str, str | None]:
        got = client.get("/api/summary-v2", params={"filters": offered}).json()[section]
        return {label: t["filter"] for label, t in got.items()}

    for section, rows in (("investment_types", "investment_rows"), ("assets", "asset_rows")):
        assert set(filters(section)) == {r["label"] for r in overview[rows]}
    # A silver ETF is with the other metals, each of which is an asset of its own.
    assert filters("investment_types") == {
        "Indian stocks & ETFs": "india_stocks", "Mutual funds": "funds", "Gold & silver": "metals",
    }
    assert {k: v for k, v in filters("assets").items() if "old" in k or "ilver" in k} == {
        "Gold": "gold", "Silver": "silver", "Gold & silver mixed": "metals",
    }
    narrow = "equity,india_stocks,nps"
    assert filters("investment_types", narrow)["Indian stocks & ETFs"] in ("equity", "india_stocks")
    assert set(filters("assets", narrow).values()) <= {"equity", "india_stocks", None}
    assert set(filters("assets", "").values()) == {None}


def test_one_person_has_no_rows_and_strangers_are_refused(world: World) -> None:
    _hold(world, world.acc_a, "equity", "Alpha Ltd", "INE000A01011", "30")
    client = world.client()
    pan_id = client.get("/api/summary-v2").json()["people"][0]["pan_id"]
    assert client.get("/api/summary-v2", params={"pan_id": pan_id}).json()["people"] == []
    assert client.get("/api/summary-v2", params={"pan_id": "nobody"}).status_code == 404
    client.cookies.clear()
    assert client.get("/api/summary-v2").status_code == 401
