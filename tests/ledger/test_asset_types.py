"""The asset filters for EPF, PPF, RSUs, ESOPs, PMS accounts and property."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.ingest.pipeline import commit_import, preview_import
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.ledger_export import export_ledger_archive
from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name

PAN = "ABCDE1234F"
HDRS = {"Origin": "https://localhost", "X-Requested-With": "XMLHttpRequest"}
NEW_FILTERS = ("rsus", "esops", "epf", "ppf", "property")


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    sess = create_session(conn, scope="full")
    conn.close()
    client = TestClient(create_app(cfg), base_url="https://localhost")
    client.cookies.set(session_cookie_name(cfg), sess.session_id)
    return client


def _add(client: TestClient, kind: str, name: str, **more: object):
    body = {
        "pan": PAN, "kind": kind, "name": name, "event_type": "BUY", "trade_date": "2025-04-01",
        "quantity": "1", "price": "100000", "amount": "100000", **more,
    }
    return client.post("/api/manual-events", json=body, headers=HDRS)


def _under(client: TestClient, bucket: str) -> set[str]:
    return {h["name"] for h in client.get(f"/api/holdings?bucket={bucket}").json()}


def test_each_new_filter_shows_only_its_own_and_fixed_keeps_the_rest(client: TestClient) -> None:
    contribution = {"event_type": "CONTRIBUTION", "price": "1"}
    vest = {"event_type": "RSU_VEST", "quantity": "10", "price": "50", "amount": "500", "currency": "USD"}
    for r in (
        _add(client, "custom", "Sample Gold Towers flat", asset_type="property"),
        _add(client, "custom", "Sample Ltd options", asset_type="esop"),
        _add(client, "custom", "Sample painting"),
        _add(client, "epf", "Sample EPF", **contribution),
        _add(client, "ppf", "Sample PPF", **contribution),
        _add(client, "equity", "Sample Employer Inc", ticker="SMPL", **vest),
        _add(client, "equity", "Sample Bought Inc", ticker="SBGT", currency="USD"),
    ):
        assert r.status_code == 200, r.text
    assert {b: _under(client, b) for b in NEW_FILTERS} == {
        "rsus": {"Sample Employer Inc"},
        "esops": {"Sample Ltd options"},
        "epf": {"Sample EPF"},
        "ppf": {"Sample PPF"},
        "property": {"Sample Gold Towers flat"},
    }
    assert _under(client, "fixed") == {"Sample painting"}
    assert _under(client, "metals") == set()
    assert _under(client, "us_stocks") == {"Sample Employer Inc", "Sample Bought Inc"}

    labels = {r["label"] for r in client.get("/api/overview").json()["allocation_rows"]}
    assert {"EPF", "PPF", "ESOPs", "Property", "Other Assets", "US Stocks & ETFs"} <= labels
    links = client.get(f"/api/summary-v2?filters=all,fixed,{','.join(NEW_FILTERS)}").json()
    assert {label: t["filter"] for label, t in links["investment_types"].items()}.items() >= {
        "EPF": "epf", "PPF": "ppf", "ESOPs": "esops", "Property": "property", "RSUs": "rsus",
    }.items()


def test_a_saved_asset_can_be_given_a_type_once(client: TestClient) -> None:
    assert _add(client, "custom", "Sample plot").status_code == 200
    assert _under(client, "fixed") == {"Sample plot"}
    later = {"trade_date": "2025-05-01"}
    assert _add(client, "custom", "Sample plot", asset_type="property", **later).status_code == 200
    assert _under(client, "property") == {"Sample plot"} and not _under(client, "fixed")

    r = _add(client, "custom", "Sample plot", asset_type="esop", trade_date="2025-06-01")
    assert r.status_code == 400 and "already saved under Property" in r.text
    assert _under(client, "esops") == set()


@pytest.mark.parametrize(("kind", "asset_type"), [("equity", "property"), ("custom", "boat")])
def test_a_type_that_does_not_fit_is_refused(client: TestClient, kind: str, asset_type: str) -> None:
    assert _add(client, kind, "Sample", asset_type=asset_type).status_code == 400


def _type(client: TestClient, instrument_id: int, **body: object):
    return client.patch(f"/api/instruments/{instrument_id}/asset-type", json=body, headers=HDRS)


def _sample_pms(client: TestClient) -> int:
    """Two payments in and a later value, saved before anyone said it is a PMS."""
    for day, amount in (("2025-04-01", "3000000"), ("2025-10-01", "2000000")):
        assert _add(client, "custom", "Sample PMS", trade_date=day, price=amount, amount=amount).status_code == 200
    r = _add(
        client, "custom", "Sample PMS", event_type="VALUATION", trade_date="2026-03-31",
        quantity="2", price="2750000", amount="5500000",
    )
    assert r.status_code == 200, r.text
    (h,) = client.get("/api/holdings").json()
    return int(h["instrument_id"])


def test_a_saved_asset_can_be_marked_as_a_pms_without_a_new_entry(client: TestClient) -> None:
    saved = _sample_pms(client)
    (before,) = client.get("/api/holdings").json()
    assert _under(client, "fixed") == {"Sample PMS"}

    r = _type(client, saved, asset_type="pms", manager="  Sample   Managers ")
    assert r.json() == {"asset_type": "pms", "manager": "Sample Managers"}
    assert _under(client, "pms") == {"Sample PMS"} and not _under(client, "fixed") | _under(client, "metals")
    (after,) = client.get("/api/holdings?bucket=pms").json()
    assert after == before  # Only where it is listed changes, no figure.
    assert (after["cost_basis"], after["market_value"], after["unrealized_gain"], after["price_date"]) == (
        "5000000.00", "5500000.00", "500000.00", "2026-03-31"
    )
    assert float(after["xirr_pct"]) > 0

    (group,) = client.get("/api/holdings-v2").json()["groups"]
    assert (group["id"], group["label"], group["rows"][0]["manager"]) == ("pms", "PMS", "Sample Managers")
    assert "PMS" in {r["label"] for r in client.get("/api/overview").json()["allocation_rows"]}
    links = client.get("/api/summary-v2?filters=all,fixed,pms").json()
    assert {label: t["filter"] for label, t in links["investment_types"].items()} == {"PMS": "pms"}
    # As old as its last value, however lately that was typed.
    ages = client.get("/api/data-age").json()
    assert ages["holdings"][str(saved)]["up_to"] == ages["asset_types"]["PMS"]["up_to"] == ages["investment_types"]["PMS"]["up_to"] == "2026-03-31"
    # It is never cash, whatever it may hold.
    assert [r["label"] for r in client.get("/api/overview").json()["asset_rows"]] == ["Mix not known"]


def test_an_asset_type_can_be_corrected_and_taken_away(client: TestClient) -> None:
    saved = _sample_pms(client)
    assert _type(client, saved, asset_type="property").json()["asset_type"] == "property"
    assert _type(client, saved, asset_type="property", manager="Sample Managers").status_code == 400
    assert _type(client, saved, asset_type="pms", manager="Sample Managers").status_code == 200
    # The manager goes with the PMS.
    assert _type(client, saved, asset_type="esop").json() == {"asset_type": "esop", "manager": None}
    assert _type(client, saved, asset_type=None).json() == {"asset_type": None, "manager": None}
    assert _under(client, "fixed") == {"Sample PMS"}
    assert _type(client, saved, asset_type="boat").status_code == 400
    assert _type(client, saved + 99, asset_type="pms").status_code == 404
    assert _add(client, "ppf", "Sample PPF", event_type="CONTRIBUTION", price="1").status_code == 200
    ppf = next(h["instrument_id"] for h in client.get("/api/holdings?bucket=ppf").json())
    assert _type(client, ppf, asset_type="pms").status_code == 400


def test_a_pms_survives_an_export_and_import(client: TestClient, tmp_path: Path) -> None:
    saved = _sample_pms(client)
    assert _type(client, saved, asset_type="pms", manager="Sample Managers").status_code == 200
    first = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    second = Config.load(data_dir=tmp_path / "data2", config_dir=tmp_path / "cfg2")
    second.ensure_dirs()
    migrate(second.db_path)
    source, target = connect_rw(first.db_path), connect_rw(second.db_path)
    try:
        archive = export_ledger_archive(source)
        commit_import(target, second, preview_import(target, archive, "ledger.zip"), archive)
        (inst,) = load_ledger(target).instruments.values()
    finally:
        source.close()
        target.close()
    assert (inst.asset_type, inst.metadata["pms_manager"]) == ("pms", "Sample Managers")


def test_dollar_cash_is_not_a_fixed_deposit(client: TestClient) -> None:
    deposit = {"event_type": "CONTRIBUTION", "price": "1"}
    assert _add(client, "custom", "Sample USD cash", currency="USD").status_code == 200
    assert _add(client, "fixed_deposit", "Sample Bank FD", **deposit).status_code == 200
    assert _under(client, "fixed") == {"Sample Bank FD"}
    # A US filter with idle cash in it would show the shares' return too low.
    assert _under(client, "us_stocks") == set()
    assert _under(client, "all") == {"Sample USD cash", "Sample Bank FD"}


def test_a_deposit_can_be_marked_as_a_property_and_keeps_its_figures(client: TestClient) -> None:
    entry = {"price": "1", "institution": "Sample Builders"}
    _add(client, "fixed_deposit", "Sample Assured Return", event_type="CONTRIBUTION", **entry)
    (held,) = client.get("/api/holdings").json()
    summary = client.get("/api/overview").json()
    assert _under(client, "fixed") == {"Sample Assured Return"}

    assert _type(client, held["instrument_id"], asset_type="property").json()["asset_type"] == "property"
    assert (_under(client, "property"), _under(client, "fixed")) == ({"Sample Assured Return"}, set())
    (after,) = client.get("/api/holdings").json()
    for field in ("market_value", "cost_basis", "unrealized_gain", "xirr_pct", "units"):
        assert after[field] == held[field]
    now = client.get("/api/overview").json()
    assert now["net_worth"] == summary["net_worth"]
    assert [r["label"] for r in now["investment_rows"]] == ["Property"]
    assert [r["label"] for r in now["asset_rows"]] == ["Property"]

    # Nothing else fits a deposit, and it can go back.
    assert _type(client, held["instrument_id"], asset_type="pms").status_code == 400
    assert _type(client, held["instrument_id"], asset_type=None).status_code == 200
    assert _under(client, "fixed") == {"Sample Assured Return"}


def test_a_closed_deposit_marked_as_a_property_is_closed_under_property(client: TestClient) -> None:
    for kind, day, amount in (
        ("CONTRIBUTION", "2025-04-01", "100000"), ("INTEREST", "2025-10-01", "6000"), ("WITHDRAWAL", "2025-10-01", "106000"),
    ):
        r = _add(
            client, "fixed_deposit", "Sample Assured Return", event_type=kind, trade_date=day, price="1",
            amount=amount, institution="Sample Builders",
        )
        assert r.status_code == 200, r.text
    (row,) = client.get("/api/closed-investments").json()["rows"]
    _type(client, row["instrument_id"], asset_type="property")
    (moved,) = client.get("/api/closed-investments?bucket=property").json()["rows"]
    assert (moved["group"], moved["profit"]) == ("property", row["profit"]) == ("property", "6000.00")
    assert client.get("/api/closed-investments?bucket=fixed").json()["rows"] == []
