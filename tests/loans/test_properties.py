"""A property from the loans file: whole, split by share, and never an investment loss."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.clock import today_ist
from chavanni.core.ledger.mutations import delete_events
from chavanni.mcp.server import TokenScope, create_ext_read_service
from tests.bank.world import ASHA, World
from tests.support.app import client_for, mcp_call

D = Decimal
ORIGIN = {"Origin": "https://localhost"}
START = today_ist() - timedelta(days=90)


def days(n: int) -> str:
    return (START + timedelta(days=n)).isoformat()


FLAT: dict[str, Any] = {
    "name": "Sample Flat", "price": "1000000",
    "owners": [{"person": "Asha", "share": "60"}, {"person": "Ravi", "share": "40"}],
    # Ravi's uncle isn't in the family here, and Asha pays for both.
    "parts": [
        {"date": days(0), "amount": "50000", "paid_by": "Sample Uncle"},
        {"date": days(20), "amount": "190000.55", "paid_by": "Asha"},
        {"date": days(30), "amount": "759999.45"},
    ],
    "costs": [
        {"kind": "Stamp duty", "amount": "60000", "date": days(25), "paid_by": "Ravi"},
        {"kind": "Registration", "amount": "10000.01"},
        {"kind": "Dealer", "amount": "5000", "date": days(0)},
    ],
}


@pytest.fixture(autouse=True)
def _folders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))


@pytest.fixture
def client(world: World) -> TestClient:
    return client_for(world.cfg, world.conn)


def load(world: World, data: dict[str, Any], *, apply: bool = True) -> int:
    file = world.cfg.data_dir.parent / "house.json"
    file.write_text(json.dumps(data))
    try:
        main(["loans", "load", str(file), *(["--apply"] if apply else [])])
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


def events(world: World) -> int:
    return int(world.conn.execute("SELECT COUNT(*) FROM ledger_events").fetchone()[0])


def overview(client: TestClient, who: str | None = None) -> dict[str, Any]:
    return client.get("/api/overview", params={"period": "ALL", **({"pan_id": who} if who else {})}).json()


def value(client: TestClient, amount: str, pan: str = ASHA, quantity: str = "1") -> None:
    res = client.post(
        "/api/manual-events", headers=ORIGIN,
        json={
            "pan": pan, "kind": "custom", "asset_type": "property", "name": "Sample Flat",
            "event_type": "VALUATION", "trade_date": days(60), "quantity": quantity, "price": "0", "amount": amount,
        },
    )
    assert res.status_code == 200, res.text


def test_a_house_paid_in_parts_is_whole_and_split_by_share(world: World, client: TestClient) -> None:
    assert load(world, {"properties": [FLAT]}, apply=False) == 0
    assert events(world) == 0
    assert load(world, {"properties": [FLAT]}) == 0
    family, asha, ravi = (overview(client, w) for w in (None, world.ids["Asha"], world.ids["Ravi"]))
    assert [o["net_worth"] for o in (family, asha, ravi)] == ["1000000.00", "600000.00", "400000.00"]
    assert family["total_invested"] == "1075000.01"
    assert D(asha["total_invested"]) + D(ravi["total_invested"]) == D("1075000.01")
    first = family["twr_series"][0]
    assert (first["as_of"], first["portfolio_value"]) == (days(0), "50000.00")
    # Again, and tried again: nothing is added twice.
    had = events(world)
    assert load(world, {"properties": [FLAT]}) == 0
    assert events(world) == had


def test_buying_costs_are_not_a_loss_until_the_owner_values_it(world: World, client: TestClient) -> None:
    client.post(
        "/api/manual-events", headers=ORIGIN,
        json={
            "pan": ASHA, "kind": "custom", "name": "Sample Note", "event_type": "BUY", "trade_date": days(0),
            "quantity": "1", "price": "1000", "amount": "1000", "fees": "0",
        },
    )
    client.post(
        "/api/manual-events", headers=ORIGIN,
        json={
            "pan": ASHA, "kind": "custom", "name": "Sample Note", "event_type": "VALUATION",
            "trade_date": days(60), "quantity": "1", "price": "0", "amount": "1100",
        },
    )
    before = overview(client)
    load(world, {"properties": [FLAT]})
    after = overview(client)
    same = ("total_gain", "total_gain_pct", "gain_cost", "xirr_pct", "twr_pct")
    assert {k: after[k] for k in same if k in after} == {k: before[k] for k in same if k in before}
    assert before["total_gain"] == "100.00"
    # The house was paid for, but the gain is on the rest.
    assert (after["total_invested"], after["gain_cost"]) == ("1076000.01", "1000.00")
    for figure in ("gain_quality", "xirr_quality", "twr_quality", "net_worth_quality"):
        reasons = [r for r in after[figure]["reasons"] if r["code"] == "property_not_valued"]
        assert len(reasons) == 1, figure
    (row,) = [r for r in after["allocation_rows"] if r["market_value"] == "1000000.00"]
    assert (row["cost_basis"], row["unrealized_gain"]) == ("1075000.01", None)
    told = mcp_call(world.cfg, "get_overview", {})
    assert told["unrealized_gain"] == "100.00"
    held = next(h for h in client.get("/api/holdings").json() if h["name"] == "Sample Flat")
    assert (held["unrealized_gain"], held["paid_unrealized_gain"], held["xirr_pct"]) == (None, None, None)
    assert held["cost_basis"] == "1075000.01"

    # One owner values the whole flat, and it is split by share.
    value(client, "1500000")
    family, asha, ravi = (overview(client, w) for w in (None, world.ids["Asha"], world.ids["Ravi"]))
    assert [o["net_worth"] for o in (family, asha, ravi)] == ["1501100.00", "901100.00", "600000.00"]
    assert family["total_gain"] == "425099.99"
    assert "property_not_valued" not in json.dumps(family)
    assert "property_not_valued" not in json.dumps(ravi)


def test_a_part_paid_after_the_value_keeps_the_value(world: World, client: TestClient) -> None:
    load(world, {"properties": [{**FLAT, "values": [{"date": days(25), "value": "1200000"}]}]})
    assert overview(client)["net_worth"] == "1200000.00"


def test_two_separate_plots_keep_their_own_values(world: World, client: TestClient) -> None:
    """Whole units are not shares of one property, so one person's value isn't the other's."""
    for who, amount in ((ASHA, "100"), ("FGHIJ5678K", "300")):
        res = client.post(
            "/api/manual-events", headers=ORIGIN,
            json={
                "pan": who, "kind": "custom", "asset_type": "property", "name": "Sample Flat",
                "event_type": "BUY", "trade_date": days(0), "quantity": "1", "price": amount, "amount": amount,
                "fees": "0",
            },
        )
        assert res.status_code == 200, res.text
    value(client, "150")
    assert overview(client)["net_worth"] == "450.00"
    assert "property_not_valued" in json.dumps(overview(client))


def test_a_changed_entry_replaces_its_purchases(world: World, client: TestClient, capsys: pytest.CaptureFixture[str]) -> None:
    load(world, {"properties": [FLAT]})
    value(client, "1100000")
    half = [{"person": "Asha", "share": "50"}, {"person": "Ravi", "share": "50"}]
    assert load(world, {"properties": [{**FLAT, "owners": half, "parts": FLAT["parts"][:2]}]}) == 0
    assert "NOTE" in capsys.readouterr().out
    # 240,000.55 of 1,000,000 is paid, and the value the owner entered stays.
    assert overview(client)["net_worth"] == "264000.61"
    assert abs(D(overview(client, world.ids["Ravi"])["net_worth"]) - D("132000.30")) <= D("0.01")
    assert world.conn.execute("SELECT COUNT(*) FROM ledger_events WHERE event_type = 'REVERSAL'").fetchone()[0] == 6


def test_a_loan_can_name_the_property_of_the_same_file(world: World, client: TestClient) -> None:
    owed = {
        "lender": "Sample Bank", "kind": "home", "amount": "500000", "start_date": days(30),
        "borrowers": [{"person": "Asha", "share": "100"}], "property": "Sample Flat",
    }
    assert load(world, {"properties": [FLAT], "loans": [owed]}, apply=False) == 0
    assert load(world, {"properties": [FLAT], "loans": [owed]}) == 0
    assert overview(client)["net_worth"] == "500000.00"
    (flat,) = client.get("/api/loans").json()["properties"]
    assert (flat["equity"], flat["at_purchase_price"]) == ("500000.00", True)


def test_the_choices_file_brings_a_property_back(world: World, client: TestClient) -> None:
    load(world, {"properties": [FLAT]})
    kept = export_choices(world.conn)
    assert kept["properties"][0]["parts"][0]["paid_by"] == "Sample Uncle"
    assert kept["properties"][0]["parts"][1]["paid_by"]["label"] == "Asha"
    raw = json.dumps(kept).encode()
    assert restore_choices(world.conn, read_choices(raw), apply=True).already["properties"] == 1
    ids = [r["id"] for r in world.conn.execute("SELECT id FROM ledger_events")]
    delete_events(world.conn, ids)
    assert export_choices(world.conn)["properties"] == []
    assert restore_choices(world.conn, read_choices(raw), apply=True).saved["properties"] == 1
    assert overview(client)["net_worth"] == "1000000.00"


@pytest.mark.parametrize(
    ("wrong", "why"),
    [
        ({"parts": [{"date": days(0), "amount": "1000000.01"}]}, "more than the price"),
        ({"parts": []}, "parts"),
        ({"owners": [{"person": "Asha", "share": "60"}]}, "100%"),
        ({"owners": [{"person": "Nobody", "share": "100"}]}, "owner"),
        ({"price": "0"}, "price"),
        ({"parts": [{"date": "2999-01-01", "amount": "1"}]}, "future"),
        ({"values": [{"date": "2001-01-01", "value": "1"}]}, "before the first part"),
        ({"costs": [{"kind": "Stamp duty", "amount": "-1"}]}, "cost"),
    ],
)
def test_what_cannot_be_true_is_refused(
    world: World, capsys: pytest.CaptureFixture[str], wrong: dict[str, Any], why: str
) -> None:
    assert load(world, {"properties": [{**FLAT, **wrong}]}) == 1
    assert why in capsys.readouterr().out
    assert events(world) == 0


def test_a_property_added_by_hand_is_not_added_again(
    world: World, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    client.post(
        "/api/manual-events", headers=ORIGIN,
        json={
            "pan": ASHA, "kind": "custom", "asset_type": "property", "name": "Sample flat", "event_type": "BUY",
            "trade_date": days(0), "quantity": "1", "price": "1000000", "amount": "1000000", "fees": "0",
        },
    )
    assert load(world, {"properties": [FLAT]}) == 1
    assert "added in another way" in capsys.readouterr().out
    assert overview(client)["net_worth"] == "1000000.00"


def house(client: TestClient, who: str | None = None) -> dict[str, Any]:
    (flat,) = client.get("/api/loans", params={"pan_id": who} if who else {}).json()["properties"]
    return flat


def test_owners_and_value_can_be_changed_on_the_page(world: World, client: TestClient) -> None:
    load(world, {"properties": [FLAT]})
    flat = house(client)
    told = flat["details"]
    assert (told["price"], told["paid"], told["costs_total"]) == ("1000000.00", "1000000.00", "75000.01")
    assert [(p["paid_by"], p["in_family"]) for p in told["parts"]] == [
        ("Sample Uncle", False), ("Asha", True), (None, False),
    ]
    assert [c["kind"] for c in told["costs"]] == ["Stamp duty", "Registration", "Dealer"]
    url = f"/api/loans/properties/{flat['instrument_id']}"
    for amount in ("1200000", "1500000"):
        res = client.post(f"{url}/value", headers=ORIGIN, json={"as_of": days(60), "value": amount})
        assert res.status_code == 200, res.text
    assert (house(client)["value"], house(client)["at_purchase_price"]) == ("1500000.00", False)

    ravi = world.ids["Ravi"]
    res = client.put(f"{url}/owners", headers=ORIGIN, json={"owners": [{"pan_id": ravi, "share": "100"}]})
    assert res.status_code == 200, res.text
    # The value stays, though it was entered while Asha was an owner.
    assert (house(client, ravi)["value"], house(client)["value"]) == ("1500000.00", "1500000.00")
    assert client.get("/api/loans", params={"pan_id": world.ids["Asha"]}).json()["properties"] == []
    assert house(client)["details"]["parts"] == told["parts"]

    for body in ({"owners": [{"pan_id": ravi, "share": "60"}]}, {"owners": [{"pan_id": "nobody", "share": "100"}]}):
        assert client.put(f"{url}/owners", headers=ORIGIN, json=body).status_code == 400
    early = client.post(f"{url}/value", headers=ORIGIN, json={"as_of": "2001-01-01", "value": "5"})
    assert (early.status_code, house(client)["value"]) == (400, "1500000.00")


def test_a_property_renamed_in_the_app_is_still_known(world: World, client: TestClient) -> None:
    load(world, {"properties": [FLAT]})
    world.conn.execute("UPDATE instruments SET name = 'Our Flat' WHERE name = 'Sample Flat'")
    world.conn.commit()
    had = events(world)
    assert load(world, {"properties": [FLAT]}) == 0
    assert events(world) == had


def test_the_same_file_puts_owners_changed_on_the_page_back(world: World, client: TestClient) -> None:
    load(world, {"properties": [FLAT]})
    url = f"/api/loans/properties/{house(client)['instrument_id']}"
    ravi = world.ids["Ravi"]
    client.post(f"{url}/value", headers=ORIGIN, json={"as_of": days(60), "value": "1500000"})
    assert client.put(f"{url}/owners", headers=ORIGIN, json={"owners": [{"pan_id": ravi, "share": "100"}]}).status_code == 200
    assert load(world, {"properties": [FLAT]}) == 0
    # The file's answer replaces a different one. The property is there once, at the value entered.
    assert {o["label"]: o["share"] for o in house(client)["details"]["owners"]} == {"Asha": "60", "Ravi": "40"}
    figures = [overview(client, w)["net_worth"] for w in (None, world.ids["Asha"], ravi)]
    assert figures == ["1500000.00", "900000.00", "600000.00"]
    had = events(world)
    assert load(world, {"properties": [FLAT]}) == 0
    assert events(world) == had


def test_a_token_for_one_person_never_shows_a_gain_it_cannot_know(world: World, client: TestClient) -> None:
    """The value is on one owner's account, which the other's token can't read."""
    load(world, {"properties": [FLAT]})
    url = f"/api/loans/properties/{house(client)['instrument_id']}/value"
    assert client.post(url, headers=ORIGIN, json={"as_of": days(60), "value": "1500000"}).status_code == 200
    seen = []
    for who, other, valued, unvalued in (
        ("Asha", "Ravi", ("900000.00", "254999.99"), "600000.00"),
        ("Ravi", "Asha", ("600000.00", "170000.00"), "400000.00"),
    ):
        scope = TokenScope(allowed_pan_ids=frozenset({world.ids[who]}))
        told = create_ext_read_service(lambda: world.cfg, lambda scope=scope: scope).get_overview()
        assert other not in json.dumps(told)
        seen.append((told["net_worth"], told["unrealized_gain"]) == valued)
        if not seen[-1]:
            assert (told["net_worth"], told["unrealized_gain"]) == (unvalued, None)
            assert "property_not_valued" in json.dumps(told)
    assert any(seen)
