"""Find a transaction: what can be pasted, and what each result says. Everything is made up."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from chavanni.core.bank.search import matched_text, read_terms, squeeze
from chavanni.core.bank.shares import shares
from chavanni.core.bank.store import save_links
from chavanni.core.broker_deposits import save_broker_deposits
from tests.bank.test_routes import preview, save
from tests.bank.world import FUND_HOUSE, World
from tests.support.app import client_for
from tests.support.bank_files import funds_cells, hdfc_cells, sbi_cells

CAB = "UPI-BLUE CAB-9000000001@YBL-UTIB0000001-500000000042-RIDE"
CHEQUE = "CHQ PAID-SAMPLE SCHOOL"
TRANSFER = "NEFT DR-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN52025110200001"
ASHA_ROWS = [
    ("2025-04-03", CAB, "0000500000000042", "450", ""),
    ("2025-05-06", FUND_HOUSE, "", "3000", ""),
    ("2025-06-10", CHEQUE, "000789", "1500.50", ""),
    ("2025-07-12", "UPI-UNKNOWN PERSON-9000000002@YBL-UTIB0000001-500000000043-PAY ABCDE1234F", "0000500000000043", "2000", ""),
    ("2025-11-02", TRANSFER, "HDFCN52025110200001", "2500", ""),
]
RAVI_ROWS = [
    ("2025-09-19", "UPI/DR/500000000044/BLUE CAB/UTIB/bluecab/RIDE", "", "2000", ""),
    ("2025-11-02", "NEFT*HDFC0099999*HDFCN52025110200001*ASHA SHARMA", "", "", "2500"),
]


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    world.event("2025-05-05", "3000")
    world.event("2025-08-08", "777", who="Ravi")
    world.event("2024-02-02", "888", who="Ravi")
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        save(c, preview(c, hdfc_cells(ASHA_ROWS, opening="100000"), "asha.xlsx"))
        save(c, preview(c, sbi_cells(RAVI_ROWS), "ravi.xlsx"))
        yield c


def find(client: TestClient, text: str, owner: str | None = None) -> dict:
    answer = client.post("/api/bank/find", json={"text": text, "owner": owner})
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.mark.parametrize(
    ("typed", "narration", "how"),
    [
        ("500000000042", CAB, "exact"),
        ("0000 5000 0000 0042", CAB, "exact"),
        ("hdfcn52025110200001", TRANSFER, "exact"),
        (CAB.lower(), CAB, "exact"),
        (f"03/04/25 {CAB} 0000500000000042 450.00", CAB, "exact"),
        ("0000000042", CAB, "part"),
        ("00000042 blue", CAB, "part"),
        ("789", CHEQUE, "all"),
        ("sample school", CHEQUE, "all"),
        ("₹1,500.50", CHEQUE, "all"),
        ("1500", CHEQUE, "all"),
        ("10/06/25", CHEQUE, "all"),
        ("10-06-2025", CHEQUE, "all"),
        ("10 Jun 2025", CHEQUE, "all"),
        ("why was 1500.50 paid on 10 june", CHEQUE, "all"),
        ("blue cab 450 3 apr", CAB, "all"),
        ("blue cab 450 9 aug", CAB, "closest"),
        ("Sample Flexi 3000", FUND_HOUSE, "all"),
    ],
)
def test_each_way_to_search(client: TestClient, typed: str, narration: str, how: str) -> None:
    results = find(client, typed)["results"]
    # Two rows of one day are equally new.
    assert (narration, how) in [(r["narration"], r["how"]) for r in results if r["day"] == results[0]["day"]]


def test_a_mix_finds_the_row_of_that_day_among_everyone(client: TestClient, world: World) -> None:
    first = find(client, "blue cab 2000 19 sep")["results"][0]
    assert (first["owner_label"], first["day"]) == ("Ravi", "2025-09-19")
    mine = find(client, "blue cab 2000 19 sep", world.ids["Asha"])
    assert (mine["total"], mine["elsewhere"]) == (0, 1)


def test_nothing_found(client: TestClient) -> None:
    for typed in ("", "  - ", "999999999999", "nobody 31/02/25"):
        body = find(client, typed)
        assert (body["results"], body["total"], body["elsewhere"]) == ([], 0, 0)


def test_an_investment_is_named_with_its_units_and_source_row(client: TestClient, world: World) -> None:
    r = find(client, "3000 6 may 2025")["results"][0]
    assert (r["explained"], r["title"]) == (True, "Paid for this investment")
    assert r["paid_for"] == [
        {"name": "Sample Flexi Cap Fund", "day": "2025-05-05", "amount": "3000.00", "units": "10",
         "usd": None, "instrument_id": world.fund}
    ]
    source = r["source"]
    assert len(source.pop("file_id")) == 64
    assert source == {
        "file_name": "asha.xlsx", "period_from": "2025-04-01", "period_to": "2026-03-31", "row": 7,
    }
    assert r["transaction"]["category"] == "investments"


def test_both_sides_of_a_family_transfer_name_each_other(client: TestClient) -> None:
    out, into = sorted(find(client, "HDFCN52025110200001")["results"], key=lambda r: r["direction"], reverse=True)
    assert out["title"] == "Moved to Ravi"
    assert "It reached Ravi's SBI" in out["detail"]
    assert into["title"] == "Moved from Asha"


def test_no_reason_says_what_to_do_and_never_shows_a_pan(client: TestClient) -> None:
    r = find(client, "unknown person")["results"][0]
    assert (r["explained"], r["title"]) == (False, "No reason found yet")
    assert [t["action"] for t in r["todo"]] == ["category", "link", "statement"]
    assert "ABCDE1234F" not in str(r)
    assert "500000000043" in r["narration"]


def test_an_investment_without_a_payment_says_which_statement_is_missing(client: TestClient) -> None:
    covered = find(client, "777 8 aug 2025")["results"][0]
    assert (covered["transaction"], covered["narration"]) == (None, None)
    assert covered["todo"][0]["action"] == "link"
    missing = find(client, "sample flexi 888")["results"][0]
    assert missing["todo"][0]["action"] == "statement"
    assert "Ravi's bank statement" in missing["todo"][0]["text"]


def test_saved_us_deposits_and_broker_transfers_are_found(client: TestClient, world: World) -> None:
    save_broker_deposits(
        world.conn,
        [{
            "date": "2025-09-09", "owner_id": world.ids["Ravi"], "owner_label": "Ravi",
            "broker": "INDmoney", "bank": None, "amount_inr": "9100", "gst_inr": None,
            "tcs_inr": None, "bank_fee_inr": None, "usd": "100", "rate": None, "kind": None,
            "source_file": "deposits.xlsx",
        }],
    )
    cells = funds_cells([("Added with reference number 500000000077", "2025-09-10", "Bank Receipts", "0", "5000")])
    save(client, preview(client, cells, "funds.xlsx"), owner_id=world.ids["Asha"])
    us = find(client, "indmoney 9,100")["results"][0]
    assert (us["paid_for"][0]["usd"], us["source"]["file_name"]) == ("100.00", "deposits.xlsx")
    broker = find(client, "500000000077")["results"][0]
    assert (broker["how"], broker["source"]["file_name"], broker["source"]["row"]) == ("exact", "funds.xlsx", 5)


def test_the_search_text_is_not_logged(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        find(client, "500000000042")
    assert "500000000042" not in caplog.text
    assert client.post("/api/bank/find", json={"text": "x" * 1001}).status_code == 422


def test_amounts_in_words_and_grouping() -> None:
    for typed in ("1.5 lakh", "₹1.5 lakh", "1,50,000", "150000.00", "Rs. 1,50,000/-"):
        term, = read_terms(typed)
        assert term.amount == Decimal(150000), typed
    assert squeeze("00 12-ab") == "12AB"


EQUAL = ("2025-06-02", FUND_HOUSE, "", "4000", "")


@pytest.fixture
def three(world: World) -> Iterator[TestClient]:
    """Three equal payments for three funds, one with an amount of its own, and others."""
    funds = [
        world.conn.execute(
            "INSERT INTO instruments (kind, name) VALUES ('mutual_fund', ?)", (f"Sample Fund {n}",)
        ).lastrowid
        for n in ("A", "B", "C")
    ]
    for fund in funds:
        world.event("2025-06-03", "4000", instrument=fund)
    world.event("2025-06-03", "2600")
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        rows = [EQUAL, EQUAL, EQUAL, ("2025-06-02", FUND_HOUSE, "", "2600", ""), ("2025-07-01", CHEQUE, "", "90", "")]
        rows += [(d, "UPI-KIRAN RAO-9000000003@YBL-UTIB0000001-50000000005", "", "1200", "") for d in ("2025-07-02", "2025-08-02")]
        save(c, preview(c, hdfc_cells(rows, opening="100000")))
        yield c


def test_equal_payments_are_one_line_each_and_share_their_investments(three: TestClient) -> None:
    body = find(three, "indian clearing corp")
    assert (body["total"], body["bank_rows"], body["amount_out"], body["amount_in"]) == (4, 4, "14600.00", "0.00")
    equal = [r for r in body["results"] if r["amount"] == "4000.00"]
    assert len({r["share"]["id"] for r in equal}) == 1
    assert equal[0]["share"] == {
        "id": equal[0]["share"]["id"], "payments": 3, "amount": "12000.00", "investments": 3, "one_of": True,
    }
    assert equal[0]["title"] == "Paid for one of these 3 investments"
    assert sorted(p["name"] for p in equal[0]["paid_for"]) == ["Sample Fund A", "Sample Fund B", "Sample Fund C"]
    own, = (r for r in body["results"] if r["amount"] == "2600.00")
    assert (own["share"], [p["name"] for p in own["paid_for"]]) == (None, ["Sample Flexi Cap Fund"])
    # A choice would hide the investments they are matched with.
    assert body["same_payee"] is None


def test_a_link_by_hand_shows_each_payment_only_its_own(world: World) -> None:
    world.bank([("2025-06-02", FUND_HOUSE, "", a, "") for a in ("4000", "2600", "700")])
    for amount in ("4000", "2600", "300", "400"):
        world.event("2025-06-03", amount)
    ids = [t.id for t in world.book().txns]
    keys = [m.key for i in world.items() for m in i.movements]
    save_links(world.conn, [(t, k) for t in ids for k in keys], group="g", linked=True)
    item, = world.items()
    assert [([int(p.amount) for p in s.payments], [int(m.amount) for m in s.movements]) for s in shares(item)] == [
        ([4000], [4000]), ([2600], [2600]), ([700], [300, 400]),
    ]


def test_results_are_newest_first_and_longer_numbers_come_last(client: TestClient) -> None:
    days = [r["day"] for r in find(client, "sharma")["results"]]
    assert days == sorted(days, reverse=True)
    how = [r["how"] for r in find(client, "2000")["results"]]
    assert how == sorted(how, key=lambda h: h == "part")


def test_the_typed_part_of_the_banks_text_is_pointed_out(client: TestClient) -> None:
    pieces = find(client, "500000000042")["results"][0]["matched_text"]
    assert [p["text"] for p in pieces if p["hit"]] == ["500000000042"]
    assert "".join(p["text"] for p in pieces).startswith("…")
    assert matched_text("NEFT-0000 500 042-SAMPLE", "000500042") == [
        ("NEFT-0000 ", False), ("500 042", True), ("-SAMPLE", False),
    ]
    assert find(client, "10 Jun 2025")["results"][0]["matched_text"] == []


def test_rows_with_one_payee_can_be_filed_together(three: TestClient) -> None:
    body = find(three, "kiran rao")
    assert (len(body["same_payee"]["txn_ids"]), body["same_payee"]["direction"]) == (2, "out")
    assert find(three, "sample")["same_payee"] is None
