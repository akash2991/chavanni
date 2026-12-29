"""Our Holdings screen: every holding in one group, and lines per person that add up to the total."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.holdings_split import (
    ADDED_FIGURES,
    MONEY_TOLERANCE,
    UNITS_TOLERANCE,
    round_to_total,
)
from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from tests.support.corporate_action_world import PAN_A, PAN_B, World

FIELD = {
    "cost_basis": "cost_basis",
    "market_value": "market_value",
    "gain": "unrealized_gain",
    "native_cost_basis": "native_cost_basis",
    "native_market_value": "native_market_value",
    "native_gain": "native_unrealized_gain",
}


@pytest.fixture
def world(tmp_path: Path):
    w = World(tmp_path)
    yield w
    w.conn.close()


def _rows(client, **params: str) -> dict[int, dict]:
    got = client.get("/api/holdings-v2", params=params).json()
    rows = [r | {"group": g["id"]} for g in got["groups"] for r in g["rows"]]
    assert len({r["instrument_id"] for r in rows}) == len(rows)
    return {r["instrument_id"]: r for r in rows}


def _check_adds_up(client, rows: dict[int, dict]) -> None:
    holdings = {h["instrument_id"]: h for h in client.get("/api/holdings").json()}
    assert set(holdings) == set(rows)
    for iid, row in rows.items():
        assert row["gaps"] == {}
        for field in FIELD.values():
            if holdings[iid][field] is not None:
                total = sum(Decimal(p[field]) for p in row["people"])
                assert abs(total - Decimal(holdings[iid][field])) <= MONEY_TOLERANCE, field
        if row["has_units"]:
            units = sum(Decimal(p["units"]) for p in row["people"])
            assert abs(units - Decimal(row["units"])) <= UNITS_TOLERANCE


def _dollars(world: World) -> int:
    share = world.us_holding("Sample US Co", "equity")
    for day, rate in (("2026-06-01", "90"), ("2026-07-01", "95"), (today_ist().isoformat(), "96")):
        world.dollar_rate(day, rate)
    world.price(share, "130.37", "2026-12-08", "yahoo_us")
    return share


def test_lines_add_up_to_the_family_row_in_both_currencies(world: World) -> None:
    share = _dollars(world)
    world.buy(world.acc_a, share, "2026-06-02", "1.33333333", "133.33")
    world.buy(world.acc_b, share, "2026-07-02", "2.77777777", "301.01")
    fund = world.instrument("mutual_fund", "Sample Flexi Cap Fund", "INF000A01012")
    world.buy(world.acc_a, fund, "2024-05-02", "10.123", "1000.55")
    world.price(fund, "123.4567", source="amfi_nav")
    client = world.client()
    rows = _rows(client)
    _check_adds_up(client, rows)
    a, b = rows[share]["people"]
    assert (a["label"], b["label"]) == ("A", "B")
    assert Decimal(a["share_pct"]) + Decimal(b["share_pct"]) == 100
    assert [p["label"] for p in rows[fund]["people"]] == ["A"]
    assert (rows[share]["group"], rows[fund]["group"]) == ("us_stocks", "mutual_funds")
    # Each line is that person's own holding.
    own = client.get("/api/holdings", params={"pan_id": b["pan_id"]}).json()
    (mine,) = [h for h in own if h["instrument_id"] == share]
    for field in ("avg_cost", "native_avg_cost", "xirr_pct", "unrealized_gain_pct"):
        assert b[field] == mine[field]
    alone = _rows(client, pan_id=b["pan_id"])
    assert set(alone) == {share}
    assert alone[share]["people"] == []


def test_shares_are_of_what_the_filter_shows_and_leave_out_what_has_no_price(world: World) -> None:
    held = {"INE000A01011": "300", "INE000B01010": "100", "INE000C01018": None}
    ids = [world.instrument("equity", f"Sample {isin[6]} Ltd", isin) for isin in held]
    for share, price in zip(ids, held.values(), strict=True):
        world.buy(world.acc_a, share, "2026-06-02", "1", "50")
        if price:
            world.price(share, price)
    world.buy(world.acc_b, ids[0], "2026-06-02", "1", "50")
    fund = world.instrument("mutual_fund", "Sample Flexi Cap Fund", "INF000A01012")
    world.buy(world.acc_a, fund, "2024-05-02", "7", "100")
    world.price(fund, "100", source="amfi_nav")
    client = world.client()

    def shares(**params: str) -> list[str | None]:
        rows = _rows(client, **params)
        return [rows[i]["share_pct"] for i in ids]

    # A share two people hold is one holding.
    assert shares(bucket="india_stocks") == ["85.7143", "14.2857", None]
    assert shares() == ["42.8571", "7.1429", None]
    (first, *_rest) = _rows(client)[ids[0]]["people"]
    assert shares(bucket="india_stocks", pan_id=first["pan_id"]) == ["75.0000", "25.0000", None]


def test_dust_is_not_a_person_but_a_real_gap_is_reported(world: World) -> None:
    share = _dollars(world)
    world.buy(world.acc_a, share, "2026-06-02", "3", "300")
    world.buy(world.acc_b, share, "2026-06-02", "1.000000015", "100")
    world.sell(world.acc_b, share, "2026-06-03", "1", "110")
    client = world.client()
    rows = _rows(client)
    assert [p["label"] for p in rows[share]["people"]] == ["A"]
    _check_adds_up(client, rows)

    # More than dust, in an account that belongs to nobody.
    nobody = world.account(None, "C1")
    world.buy(nobody, share, "2026-06-02", "0.5", "50")
    row = _rows(client)[share]
    assert Decimal(row["gaps"]["units"]) == pytest.approx(Decimal("0.500000015"))
    assert Decimal(row["gaps"]["native_market_value"]) > 65
    assert set(row["gaps"]) == {"units", *ADDED_FIGURES}


def test_an_unknown_cost_stays_unknown_for_that_person_only(world: World) -> None:
    share = world.instrument()
    world.buy(world.acc_a, share, "2024-05-02", "10", "500")
    world.event(world.acc_b, share, "OPENING_LOT", "2024-05-02", "5", "0", detail={"cost_known": False})
    world.price(share, "60")
    client = world.client()
    a, b = _rows(client)[share]["people"]
    assert (a["cost_basis"], a["unrealized_gain"]) == ("500.00", "100.00")
    assert (b["cost_basis"], b["unrealized_gain"], b["avg_cost"]) == (None, None, None)
    assert b["market_value"] == "300.00"


def test_a_missing_rate_leaves_rupees_unknown_and_dollars_known(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("chavanni.core.fx.load_bundled_sbi_usd_rates", dict)
    share = world.us_holding("Sample US Co", "equity")
    world.price(share, "130", "2026-12-08", "yahoo_us")
    world.buy(world.acc_a, share, "2026-06-02", "2", "200")
    row = _rows(world.client())[share]
    (a,) = row["people"]
    assert (a["market_value"], a["cost_basis"]) == (None, None)
    assert (a["native_market_value"], a["native_cost_basis"]) == ("260.00", "200.00")
    assert row["gaps"] == {}


def test_the_us_wallet_splits_by_person_without_units(world: World) -> None:
    for pan, ext in ((PAN_A, "U1"), (PAN_B, "U2")):
        world.account(pan, ext, "Sample US Broker")
    world.dollar_rate(today_ist().isoformat(), "90")
    transfer = {
        "date": "2026-06-01", "broker": "Sample US Broker", "bank": None, "amount_inr": "9000",
        "gst_inr": None, "tcs_inr": None, "bank_fee_inr": None, "rate": "90", "kind": None,
        "source_file": "a.xlsx",
    }
    with write_tx(world.conn):
        save_broker_deposits(
            world.conn,
            [transfer | {"owner_label": "A", "usd": "100.10"}, transfer | {"owner_label": "B", "usd": "50.05"}],
        )
    client = world.client()
    rows = _rows(client)
    (row,) = rows.values()
    assert (row["group"], row["has_units"]) == ("cash", False)
    assert [(p["units"], p["native_market_value"]) for p in row["people"]] == [
        (None, "100.10"), (None, "50.05"),
    ]
    _check_adds_up(client, rows)


def test_a_fixed_deposit_has_terms_principal_and_interest(world: World) -> None:
    fd = world.instrument("fixed_deposit", "Sample Bank FD", None)
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE instruments SET metadata = ? WHERE id = ?",
            ('{"fixed_deposit": {"rate_pct": "7.1", "maturity_date": "2030-01-31"}}', fd),
        )
        account = world.conn.execute(
            "INSERT INTO accounts (kind, institution, external_id, owner_pan, created_at) "
            "VALUES ('fixed_income', 'Sample Bank', 'F1', ?, '2026-01-01')",
            (PAN_A,),
        ).lastrowid
    world.event(account, fd, "CONTRIBUTION", "2026-01-31", "0", "10000")
    client = world.client()
    row = _rows(client)[fd]
    assert row["group"] == "fixed_deposits"
    assert row["deposit"] == {
        "rate_pct": "7.1", "maturity_date": "2030-01-31", "principal": "10000.00", "interest": None,
    }
    world.event(account, fd, "INTEREST", "2026-06-30", "0", "355.50")
    row = _rows(client)[fd]
    assert row["deposit"]["interest"] == "355.50"
    assert row["people"][0]["deposit"] == row["deposit"]
    assert (row["units"], row["people"][0]["units"]) == ("1.00000000", None)


def test_rounding_is_shared_out_but_a_difference_is_not() -> None:
    third = Decimal("0.335")
    assert sum(round_to_total([third] * 3, third * 3)) == Decimal("1.01")
    assert round_to_total([Decimal("1"), Decimal("2")], Decimal("3.02")) is None
    assert round_to_total([], Decimal("1")) is None


def test_strangers_are_refused(world: World) -> None:
    client = world.client()
    assert client.get("/api/holdings-v2").json()["groups"] == []
    assert client.get("/api/holdings-v2", params={"pan_id": "nobody"}).status_code == 404
    client.cookies.clear()
    assert client.get("/api/holdings-v2").status_code == 401


def test_a_group_has_the_return_of_everything_that_was_in_it(world: World) -> None:
    kept = world.instrument("equity", "Sample Ltd", "INE000A01018")
    sold = world.instrument("equity", "Sample Two Ltd", "INE000A01026")
    fund = world.instrument("mutual_fund", "Sample Flexi Cap Fund", "INF000A01012")
    for held in (kept, sold, fund):
        world.buy(world.acc_a, held, "2024-05-02", "10", "500")
    world.sell(world.acc_a, sold, "2025-05-02", "10", "300")
    world.price(kept, "60")
    world.price(fund, "90", source="amfi_nav")
    client = world.client()

    def summary(bucket: str) -> str:
        return client.get("/api/overview", params={"bucket": bucket}).json()["xirr_pct"]

    body = client.get("/api/holdings-v2").json()
    groups = {g["id"]: g["xirr"] for g in body["groups"]}
    assert set(groups) == {"india_stocks", "mutual_funds"}
    for group, xirr in groups.items():
        assert xirr["pct"] == summary(group)
        assert xirr["left_out_count"] == 0
    assert body["xirr"]["pct"] == summary("all")
    assert Decimal(groups["india_stocks"]["pct"]) < 0 < Decimal(groups["mutual_funds"]["pct"])


def test_a_group_says_how_many_holdings_its_return_leaves_out(world: World) -> None:
    share = world.instrument()
    world.event(world.acc_a, share, "OPENING_LOT", "2024-05-02", "5", "0", detail={"cost_known": False})
    world.price(share, "60")
    (group,) = world.client().get("/api/holdings-v2").json()["groups"]
    assert (group["xirr"]["pct"], group["xirr"]["left_out_count"]) == (None, 1)
