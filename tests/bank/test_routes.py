"""The Bank page's API: checks before saving, masking, and sign-in."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from chavanni.core.bank.display import masked
from chavanni.web.app import create_app
from tests.bank.world import FUND_HOUSE, World
from tests.support.app import client_for
from tests.support.bank_files import axis_cells, funds_cells, hdfc_cells, xlsx

ROWS = [
    ("2025-04-03", "UPI-KIRAN RAO-9000000001@YBL-UTIB0000001-500000000001-UPI", "", "5000", ""),
    ("2025-05-06", FUND_HOUSE, "", "3000", ""),
    ("2025-05-09", "NEFT DR-UTIB0000001-SAMPLE PERSON-NETBANK, MUM-50100000009999-ABCDE1234F", "", "2000", ""),
]


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        yield c


def preview(client: TestClient, cells: list[list[object]], name: str = "bank.xlsx") -> dict:
    answer = client.post("/api/bank/import/preview", files=[("files", (name, xlsx(cells)))])
    assert answer.status_code == 200, answer.text
    return answer.json()["files"][0]


def save(client: TestClient, file: dict, **more: str) -> dict:
    answer = client.post("/api/bank/import/commit", json={"files": [{"token": file["token"], **more}]})
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_an_empty_page_has_people_but_no_accounts(client: TestClient) -> None:
    body = client.get("/api/bank/overview").json()
    assert [o["label"] for o in body["owners"]] == ["Asha", "Ravi"]
    assert body["accounts"] == []
    assert client.get("/api/bank/transactions").json()["total"] == 0
    assert client.get("/api/bank/reconcile").json()["items"] == []


def test_preview_saves_nothing_and_confirming_does(client: TestClient) -> None:
    file = preview(client, hdfc_cells(ROWS))
    assert (file["owner_label"], file["last4"], file["new_count"]) == ("Asha", "1111", 3)
    assert client.get("/api/bank/overview").json()["accounts"] == []
    assert save(client, file) == {"added": 3, "already_saved": 0, "problems": []}
    assert save(client, preview(client, hdfc_cells(ROWS)))["added"] == 0
    body = client.get("/api/bank/overview?fy=2025-26").json()
    assert body["totals"]["money_out"] == "10000.00"
    assert body["loops"][0]["closes"] is True
    assert client.get("/api/bank/overview?month=2025-04").json()["totals"]["money_out"] == "5000.00"


def test_extra_columns_are_mentioned_and_a_bad_file_has_no_token(client: TestClient) -> None:
    cells = hdfc_cells(ROWS)
    cells[5] += [None, "my note"]
    assert any("ignored" in n for n in preview(client, cells)["notes"])
    cells[6][4] = 1.0
    bad = preview(client, cells)
    assert bad["token"] is None
    assert "Row 7" in bad["problems"][0]


def test_an_unknown_token_is_refused(client: TestClient) -> None:
    answer = client.post("/api/bank/import/commit", json={"files": [{"token": "nope"}]})
    assert answer.status_code == 409


def test_numbers_and_pans_are_masked(client: TestClient) -> None:
    save(client, preview(client, hdfc_cells(ROWS)))
    text = client.get("/api/bank/transactions").text + client.get("/api/bank/reconcile").text
    for private in ("9000000001", "50100000009999", "ABCDE1234F", "500000000001"):
        assert private not in text
    assert masked("A/C 50100000009999") == "A/C ••9999"


def test_a_category_for_one_or_for_everything_from_a_payee(client: TestClient) -> None:
    save(client, preview(client, hdfc_cells(ROWS)))
    row = client.get("/api/bank/transactions?search=kiran").json()["rows"][0]
    url = f"/api/bank/transactions/{row['id']}/category"
    assert client.post(url, json={"category": "salary"}).status_code == 400
    assert client.post(url, json={"category": "medical"}).json() == {"changed": 1}
    assert client.get("/api/bank/transactions?category=medical").json()["total"] == 1
    client.post(url, json={"category": "gifts", "apply_to_payee": True})
    changed = client.get("/api/bank/transactions?category=gifts").json()["rows"][0]
    assert changed["source"] == "rule"
    client.post("/api/bank/loans", json={"txn_id": row["id"], "is_loan": True})
    friend = client.get("/api/bank/overview").json()["friends"][0]
    assert (friend["confirmed"], friend["open_balance"]) == (True, "5000.00")
    client.post("/api/bank/loans", json={"txn_id": row["id"], "is_loan": False})
    assert client.get("/api/bank/overview").json()["friends"] == []
    owner = client.get("/api/bank/overview").json()["owners"][1]["id"]
    client.post("/api/bank/family-names", json={"txn_id": row["id"], "owner_id": owner})
    assert client.get("/api/bank/transactions?category=family_transfer").json()["total"] == 1
    assert client.post("/api/bank/settings", json={"small_amount_limit": "250"}).status_code == 200
    assert client.get("/api/bank/overview").json()["small_amount_limit"] == "250.00"


def test_linking_by_hand(client: TestClient, world: World) -> None:
    world.event("2025-07-06", "3000")
    save(client, preview(client, hdfc_cells(ROWS)))
    items = client.get("/api/bank/reconcile?provider=Mutual+funds").json()["items"]
    key = next(i["movements"][0]["key"] for i in items if i["movements"])
    txn = next(i["payments"][0]["txn_id"] for i in items if i["payments"])
    link = {"txn_ids": [txn], "movements": [key], "linked": True}
    assert client.post("/api/bank/links", json=link).status_code == 200
    body = client.get("/api/bank/reconcile?provider=Mutual+funds&show=matched").json()
    assert body["items"][0]["source"] == "user"
    assert body["loops"][0]["state"] == "closed"
    unknown = {**link, "movements": ["ev:" + "0" * 24]}
    assert client.post("/api/bank/links", json=unknown).status_code == 404


def test_a_brokers_file_needs_an_owner(client: TestClient, world: World) -> None:
    cells = funds_cells([("Added with reference number 500000000077", "2025-05-06", "Bank Receipts", "0", "5000")])
    file = preview(client, cells)
    assert (file["kind"], file["needs_owner"]) == ("broker", True)
    refused = client.post("/api/bank/import/commit", json={"files": [{"token": file["token"]}]})
    assert refused.status_code == 400
    assert save(client, file, owner_id=world.ids["Asha"])["added"] == 1
    assert client.get("/api/bank/reconcile").json()["broker_funds"][0]["closes"] is True


def test_a_huf_is_an_owner_of_its_own_in_the_header_list(client: TestClient) -> None:
    save(client, preview(client, hdfc_cells(ROWS)))
    assert client.get("/api/bank/other-owners").json() == {"others": [], "linked": []}
    save(client, preview(client, axis_cells([("2025-05-01", "INTEREST PAID", "", "", "40")])))
    huf, = client.get("/api/bank/other-owners").json()["others"]
    assert (huf["label"], huf["is_huf"], huf["matches"]) == ("Ravi Sharma HUF", True, [])
    rows = client.get("/api/bank/transactions", params={"owner": huf["id"]}).json()
    assert (rows["total"], rows["amount_in"]) == (1, "40.00")
    everyone = client.post("/api/bank/find", json={"text": "interest paid", "owner": huf["id"]}).json()
    assert everyone["total"] == 1


def test_every_route_needs_a_session(world: World) -> None:
    with TestClient(create_app(world.cfg), base_url="https://localhost") as stranger:
        stranger.headers["Origin"] = "https://localhost"
        for path in ("overview", "transactions", "reconcile", "other-owners"):
            assert stranger.get(f"/api/bank/{path}").status_code == 401
        for path in ("find", "huf-links", "huf-links/undo", "links", "loans", "family-names", "settings", "import/commit", "import/preview",
                     "transactions/1/category"):
            assert stranger.post(f"/api/bank/{path}", json={}).status_code == 401
