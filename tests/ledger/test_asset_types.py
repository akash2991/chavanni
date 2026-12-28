"""The asset filters for EPF, PPF, RSUs, ESOPs and property."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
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
    assert links["asset_type_filters"].items() >= {
        "EPF": "epf", "PPF": "ppf", "ESOPs": "esops", "Property": "property",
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
