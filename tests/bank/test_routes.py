"""The Bank page's API: checks before saving, masking, and sign-in."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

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
    body = client.get("/api/bank/overview?period=fy:2025-26").json()
    assert body["totals"]["money_out"] == "10000.00"
    assert body["accounts"][0]["loops"][0]["closes"] is True
    # The line ends at the closing balance, and every point on it is a balance the bank printed.
    account = str(body["accounts"][0]["id"])
    line = client.get("/api/bank/balance-trends?period=ALL").json()
    trend = [Decimal(p["value"]) for p in line["trends"][account]]
    assert line["range"]["data_from"] == body["accounts"][0]["loops"][0]["start"]
    assert trend[-1] == Decimal(body["accounts"][0]["loops"][0]["closing"])
    printed = {Decimal(t["balance"]) for t in client.get("/api/bank/transactions").json()["rows"]}
    assert 1 < len(trend) <= 60
    assert set(trend) <= printed | {Decimal(body["accounts"][0]["loops"][0]["opening"])}
    assert client.get("/api/bank/overview?period=month:2025-04").json()["totals"]["money_out"] == "5000.00"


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


def one(client: TestClient, **filters: str) -> dict:
    row, = client.get("/api/bank/transactions", params=filters).json()["rows"]
    return row


def test_a_category_for_one_or_for_everything_from_a_payee(client: TestClient) -> None:
    save(client, preview(client, hdfc_cells(ROWS)))
    ids = [one(client, min_amount="5000")["id"]]

    def decide(**body: object) -> dict:
        answer = client.post("/api/bank/decisions", json={"txn_ids": ids, **body})
        assert answer.status_code == 200, answer.text
        return answer.json()

    wrong = client.post("/api/bank/decisions", json={"txn_ids": ids, "category": "salary"})
    assert wrong.status_code == 400
    assert decide(category="medical")["changed"] == 1
    assert one(client, category="medical")["source"] == "user"
    rule = decide(category="gifts", always=True)
    assert one(client, category="gifts")["source"] == "rule"
    # Undoing brings the earlier answer back, once.
    assert client.post("/api/bank/undo", json={"token": rule["undo"]}).status_code == 200
    assert one(client, category="medical")["source"] == "user"
    assert client.post("/api/bank/undo", json={"token": rule["undo"]}).status_code == 409
    decide(category=None)
    loan = client.post("/api/bank/loans", json={"txn_id": ids[0], "is_loan": True}).json()
    friend = client.get("/api/bank/overview").json()["friends"][0]
    assert (friend["confirmed"], friend["open_balance"]) == (True, "5000.00")
    client.post("/api/bank/undo", json={"token": loan["undo"]})
    assert client.get("/api/bank/overview").json()["friends"] == []
    owner = client.get("/api/bank/overview").json()["owners"][1]["id"]
    member = decide(member=owner)
    assert one(client, category="family_transfer")["id"] == ids[0]
    client.post("/api/bank/undo", json={"token": member["undo"]})
    assert one(client, category="needs_review", min_amount="5000")["id"] == ids[0]
    assert client.post("/api/bank/settings", json={"small_amount_limit": "250"}).status_code == 200
    assert client.get("/api/bank/overview").json()["small_amount_limit"] == "250.00"


def test_a_rule_is_only_for_payments_with_one_payee(client: TestClient) -> None:
    save(client, preview(client, hdfc_cells(ROWS)))
    ids = [r["id"] for r in client.get("/api/bank/transactions").json()["rows"]]
    both = {"txn_ids": ids, "category": "gifts"}
    assert client.post("/api/bank/decisions", json={**both, "always": True}).status_code == 400
    assert client.post("/api/bank/decisions", json=both).json()["changed"] == 3


def test_the_groups_to_review_are_filed_in_one_go(client: TestClient) -> None:
    kiran = "UPI-KIRAN RAO-9000000001@YBL-UTIB0000001-50000000000{}-{}"
    save(client, preview(client, hdfc_cells([
        ("2025-04-03", kiran.format(1, "DINNER"), "", "5000", ""),
        ("2025-04-09", kiran.format(2, "UPI"), "", "2000", ""),
        ("2025-04-12", kiran.format(3, "UPI"), "", "90", ""),
        ("2025-05-09", "CHQ PAID-MICR CTS-SAMPLE SHOP", "", "6000", ""),
    ], opening="50000")))
    body = client.get("/api/bank/review?limit=1").json()
    assert (body["count"], body["amount"], body["group_count"]) == (3, "13000.00", 2)
    group, = body["groups"]
    assert (group["payee"], group["amount"], len(group["payments"])) == ("KIRAN RAO", "7000.00", 2)
    assert group["also"] == [{"category": "miscellaneous", "count": 1}]
    assert group["suggestion"]["category"] == "food"
    assert "dinner" in group["suggestion"]["why"]
    ids = [p["id"] for p in group["payments"]]
    client.post("/api/bank/decisions", json={"txn_ids": ids, "category": "food"})
    left = client.get("/api/bank/review").json()
    assert (left["count"], left["groups"][0]["payee"]) == (1, "SAMPLE SHOP")
    assert client.get("/api/bank/overview").json()["review_count"] == 1


def test_one_payment_says_why_and_names_its_file(client: TestClient, world: World) -> None:
    world.event("2025-05-07", "3000")
    save(client, preview(client, hdfc_cells(ROWS)))
    row = one(client, matched="true")
    detail = client.get(f"/api/bank/transactions/{row['id']}").json()
    assert detail["paid_for"][0]["name"] == "Sample Flexi Cap Fund"
    source = detail["source"]
    statement, = client.get("/api/bank/overview").json()["accounts"][0]["statements"]
    assert source["row"] == 7
    for opens in (source["file_id"], statement["file_id"]):
        assert client.get(f"/api/originals/{opens}").json()["file_name"] == statement["file_name"]
    assert client.get("/api/bank/transactions/999").status_code == 404


def test_the_period_and_what_it_is_compared_with(client: TestClient) -> None:
    save(client, preview(client, hdfc_cells(ROWS)))
    body = client.get("/api/bank/overview?period=month:2025-05").json()
    assert (body["totals"]["spending"], body["totals"]["invested"]) == ("2000.00", "3000.00")
    assert body["comparison"]["before_start"] == "2025-04-01"
    assert body["comparison"]["spending_change"] == "-3000.00"
    groups = {c["category"]: (c["group"], c["share"]) for c in body["by_category"]}
    assert groups["investments"] == ("investments", None)
    months = client.get("/api/bank/months?period=ALL").json()
    assert [m["spending"] for m in months["months"][:2]] == ["5000.00", "2000.00"]
    assert months["range"]["data_from"] == "2025-04-01"
    # Statements that end before the period give no months and no line, not zeros.
    assert client.get("/api/bank/months?period=1M").json()["months"] == []
    assert set(map(len, client.get("/api/bank/balance-trends?period=1M").json()["trends"].values())) == {0}
    first = client.get("/api/bank/overview?period=month:2025-04").json()
    assert first["comparison"] is None
    assert client.get("/api/bank/overview?period=2025-02-30..2025-03-01").status_code == 400
    assert client.get("/api/bank/overview?period=yesterday").status_code == 422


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


def test_what_to_look_at_comes_in_groups_and_their_items_in_pages(client: TestClient) -> None:
    save(client, preview(client, hdfc_cells(ROWS)))
    body = client.get("/api/bank/reconcile?limit=0").json()
    assert body["items"] == [] and body["item_count"] > 0
    group = body["groups"][0]
    assert body["total"]["to_look_at"] == sum(g["needs_attention"] for g in body["groups"])
    assert [p["owner_label"] for p in body["people"]] == group["owner_labels"] == ["Asha"]
    page = client.get("/api/bank/reconcile", params={"group": group["id"], "limit": 1}).json()
    assert (page["item_count"], len(page["items"])) == (group["count"], 1)
    past = client.get("/api/bank/reconcile", params={"group": group["id"], "offset": group["count"]}).json()
    assert past["items"] == []
    assert client.get("/api/bank/reconcile?group=x").status_code == 422
    assert client.get("/api/bank/reconcile?limit=501").status_code == 422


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
        for path in ("overview", "transactions", "transactions/1", "review", "reconcile", "other-owners"):
            assert stranger.get(f"/api/bank/{path}").status_code == 401
        for path in ("find", "huf-links", "huf-links/undo", "links", "loans", "decisions", "undo", "settings", "import/commit", "import/preview"):
            assert stranger.post(f"/api/bank/{path}", json={}).status_code == 401
