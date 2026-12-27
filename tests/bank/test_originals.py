"""Looking at saved originals: who may, which file, and that nothing in one can run. All made up."""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import os
import zipfile
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.mutations import edit_event
from chavanni.core.source_files.deposit_files import deposit_groups, deposit_key
from chavanni.core.source_files.refs import find_original
from chavanni.core.source_files.repair import repair
from chavanni.core.source_files.verify import verify
from chavanni.web.routes.originals import attachment
from tests.bank.test_source_files import ROWS, keep, original
from tests.bank.world import NOW, World
from tests.support.app import client_for
from tests.support.bank_files import xls, xlsx
from tests.support.mfcentral_pdf_builder import build_positioned_pdf
from tests.support.statement_import_helpers import HDFC, chavanni_file, import_file

HOSTILE = "<img src=x onerror=alert(1)>"


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        yield c


def place(world: World, raw: bytes, name: str = "made-up.xlsx") -> str:
    """A committed import with its original kept; returns the id that opens it."""
    sha = hashlib.sha256(raw).hexdigest()
    (world.cfg.imports_dir / sha).write_bytes(raw)
    with write_tx(world.conn):
        number = world.conn.execute(
            "INSERT INTO import_files (sha256, filename, source_kind, parser_version, imported_at, "
            "status, summary) VALUES (?, ?, 'chavanni_csv', '1', ?, 'committed', '{}')",
            (sha, name, NOW),
        ).lastrowid
    return f"import-{number}"


def rows(client: TestClient, file_id: str, **body: object) -> dict:
    answer = client.post(f"/api/originals/{file_id}/rows", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


def pdf(*pages: str, password: str | None = None) -> bytes:
    return build_positioned_pdf(
        [[(36.0, 700.0 - 16 * i, line, 10.0) for i, line in enumerate(p.splitlines())] for p in pages],
        user_password=password,
    )


def test_signed_out_and_other_sites_get_nothing(client: TestClient, world: World) -> None:
    file_id = place(world, b"a,b\n1,2\n")
    paths = [("GET", ""), ("GET", "/download"), ("POST", "/rows"), ("POST", "/find"), ("POST", "/page")]
    cookies = dict(client.cookies)
    client.cookies.clear()
    for method, path in paths:
        body = {"text": "a"} if path == "/find" else {}
        answer = client.request(method, f"/api/originals/{file_id}{path}", json=body)
        assert answer.status_code == 401
    client.cookies.update(cookies)
    elsewhere = client.post(
        f"/api/originals/{file_id}/rows", json={}, headers={"Origin": "https://elsewhere.example"}
    )
    assert elsewhere.status_code == 403


@pytest.mark.parametrize(
    "file_id",
    ["import-999", "bank-1", "txn-1", "event-7", "import-0", "import-1 ", "import--1", "import-1/../2",
     "..%2f..%2fchavanni.db", "%2e%2e", "deposits-" + "0" * 32, "deposits-../../x", "a" * 64, "import-１"],
)
def test_only_ids_of_known_files_open(client: TestClient, file_id: str) -> None:
    for path in ("", "/download"):
        answer = client.get(f"/api/originals/{file_id}{path}")
        assert answer.status_code in (404, 405), (file_id, path)
        assert "chavanni.db" not in answer.text


def test_a_hash_or_a_path_is_not_an_id(client: TestClient, world: World) -> None:
    raw = b"a,b\n1,2\n"
    place(world, raw)
    assert client.get(f"/api/originals/{hashlib.sha256(raw).hexdigest()}").status_code == 404


def test_a_link_a_changed_and_a_lost_file_are_refused_with_the_way_back(
    client: TestClient, world: World
) -> None:
    raw = b"a,b\n1,2\n"
    file_id = place(world, raw)
    path = original(world, raw)
    path.write_bytes(b"a,b\n1,3\n")
    info = client.get(f"/api/originals/{file_id}").json()
    assert (info["format"], "has changed since it was imported" in info["problem"]) == (None, True)
    path.unlink()
    elsewhere = world.cfg.data_dir / "elsewhere"
    elsewhere.write_bytes(raw)
    os.symlink(elsewhere, path)
    assert "No copy of this file is kept" in client.get(f"/api/originals/{file_id}").json()["problem"]
    path.unlink()
    refused = client.get(f"/api/originals/{file_id}/download")
    assert refused.status_code == 409
    assert "source-files repair --from" in refused.json()["detail"]
    assert client.post(f"/api/originals/{file_id}/rows", json={}).status_code == 409


def test_the_download_is_the_same_bytes_and_can_do_nothing(client: TestClient, world: World) -> None:
    raw = xlsx([["Zürich", 1]])
    file_id = place(world, raw, 'a"; x=\r\n/../b₹ ABCDE1234F.xlsx')
    answer = client.get(f"/api/originals/{file_id}/download")
    assert answer.content == raw
    head = answer.headers
    assert head["content-type"] == "application/octet-stream"
    assert head["x-content-type-options"] == "nosniff"
    assert head["cache-control"] == "no-store"
    assert head["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'; sandbox"
    name = head["content-disposition"]
    assert name.startswith('attachment; filename="a__ x_') and "%E2%82%B9" in name
    assert "ABCDE1234F" not in name and name.count('"') == 2


def test_an_empty_name_still_downloads() -> None:
    assert attachment("") == "attachment; filename=\"original\"; filename*=UTF-8''"


def test_a_workbook_is_shown_as_text_and_nothing_runs(client: TestClient, world: World) -> None:
    book = openpyxl.Workbook()
    book.active.title = "First"
    book.active.append(["Name", "Date", "Amount", "Total"])
    book.active.append([HOSTILE, date(2025, 5, 6), 1234.5, "=HYPERLINK(\"https://example.test\",\"x\")"])
    book.active.append([True, datetime(2025, 5, 6, 9, 30), "007", None])
    book.create_sheet("Second").append(["only here"])
    out = io.BytesIO()
    book.save(out)
    file_id = place(world, out.getvalue())
    first = rows(client, file_id)
    assert first["sheets"] == ["First", "Second"]
    assert first["rows"][1] == [HOSTILE, "06/05/2025", "1234.5", '=HYPERLINK("https://example.test","x")']
    assert first["rows"][2] == ["TRUE", "06/05/2025 09:30:00", "007"]
    assert (first["heading_row"], first["column_count"], first["has_macros"]) == (1, 4, False)
    assert rows(client, file_id, sheet="Second")["rows"] == [["only here"]]
    missing = client.post(f"/api/originals/{file_id}/rows", json={"sheet": "Third"})
    assert missing.status_code == 422


def test_a_formula_shows_the_result_that_excel_saved(client: TestClient, world: World) -> None:
    raw = xlsx([[2, "=A1*2"]])
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            new.writestr(name, data.replace(b"<v></v>", b"<v>99</v>").replace(b"<v />", b"<v>99</v>"))
    # 99, not 4: it is read, never worked out.
    assert rows(client, place(world, out.getvalue()))["rows"] == [["2", "=A1*2 (saved result: 99)"]]


def test_macros_are_named_and_not_run(client: TestClient, world: World) -> None:
    out = io.BytesIO(xlsx([["a", "b"]]))
    with zipfile.ZipFile(out, "a") as archive:
        archive.writestr("xl/vbaProject.bin", b"made up")
    assert rows(client, place(world, out.getvalue(), "macros.xlsm"))["has_macros"] is True


def test_an_old_excel_file_and_a_damaged_one(client: TestClient, world: World) -> None:
    old = rows(client, place(world, xls([["Date", "Amount"], ["06/05/2025", 12.5]])))
    assert old["rows"] == [["Date", "Amount"], ["06/05/2025", "12.5"]]
    for raw in (bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 600, b"PK\x03\x04 not a workbook"):
        answer = client.post(f"/api/originals/{place(world, raw)}/rows", json={})
        assert answer.status_code == 422


def test_a_csv_keeps_its_text_blank_lines_and_row_numbers(client: TestClient, world: World) -> None:
    file_id = place(world, f'Name,Amount\n\n"{HOSTILE}","1,50,000.00"\n=1+1,007\n'.encode(), "a.csv")
    assert rows(client, file_id)["rows"] == [
        ["Name", "Amount"], [], [HOSTILE, "1,50,000.00"], ["=1+1", "007"],
    ]


def test_a_long_sheet_comes_in_pages_and_can_be_searched(client: TestClient, world: World) -> None:
    lines = "".join(f"line {n},{n}\n" for n in range(1, 30_001))
    file_id = place(world, ("Name,Amount\n" + lines + 'last,"1,50,000"\n').encode(), "long.csv")
    page = rows(client, file_id, start=20_050)
    assert (page["start"], len(page["rows"]), page["row_count"]) == (20_001, 200, 30_002)
    assert rows(client, file_id, start=10_000_000)["start"] == 30_001
    assert rows(client, file_id, row=777)["found"] == [777]
    assert rows(client, file_id, row=777)["start"] == 601
    found = client.post(f"/api/originals/{file_id}/find", json={"text": "150000"}).json()
    assert found == {"rows": [30_002], "total": 1}
    many = client.post(f"/api/originals/{file_id}/find", json={"text": "LINE"}).json()
    assert (len(many["rows"]), many["total"]) == (1000, 30_000)


def test_a_sheet_that_claims_too_much_is_refused(client: TestClient, world: World) -> None:
    raw = xlsx([["a"]])
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            new.writestr(name, old.read(name).replace(b'r="1"', b'r="900000"').replace(b'r="A1"', b'r="A900000"'))
    answer = client.post(f"/api/originals/{place(world, out.getvalue())}/rows", json={})
    assert (answer.status_code, "rows" in answer.json()["detail"]) == (422, True)


def test_a_bank_row_opens_at_its_row(client: TestClient, world: World) -> None:
    keep(world)
    number, row = world.conn.execute(
        "SELECT id, source_row FROM bank_transactions WHERE debit = '700.00'"
    ).fetchone()
    page = rows(client, f"txn-{number}")
    assert page["found"] == [row]
    assert ROWS[1][1] in page["rows"][row - page["start"]]
    found = client.post("/api/bank/find", json={"text": ROWS[1][2]}).json()["results"][0]
    assert found["source"]["file_id"] == f"txn-{number}"
    listed = client.post("/api/source-files/verify").json()["files"][0]
    assert client.get(f"/api/originals/{listed['file_id']}").json()["file_name"] == "asha.xlsx"


def test_a_ledger_row_is_found_by_its_figures_also_after_an_edit(client: TestClient, world: World) -> None:
    def trade(quantity: str, amount: str) -> tuple:
        return ("D1", "ABCDE1234F", "equity", HDFC, "", "Sample Bank", "BUY", "2025-04-01", quantity, "100", amount, "0")

    raw = chavanni_file([trade("10", "1000"), trade("20", "2000"), trade("20", "2000")])
    import_file(world.conn, world.cfg, {"raw": raw, "name": "trades.csv"})
    first, *same = [r[0] for r in world.conn.execute("SELECT id FROM ledger_events ORDER BY id")]
    assert rows(client, f"event-{first}")["found"] == [2]
    # Two equal rows: both are named, rather than one guessed.
    assert rows(client, f"event-{same[0]}")["found"] == [3, 4]
    edit_event(world.conn, first, amount="1500")
    edited = world.conn.execute("SELECT max(id) FROM ledger_events").fetchone()[0]
    assert rows(client, f"event-{edited}")["found"] == [2]


def test_a_row_typed_by_hand_has_no_file(client: TestClient, world: World) -> None:
    world.event("2025-05-05", "3000")
    number = world.conn.execute("SELECT id FROM ledger_events").fetchone()[0]
    info = client.get(f"/api/originals/event-{number}").json()
    assert (info["file_name"], "typed by hand" in info["problem"]) == (None, True)
    assert client.get(f"/api/originals/event-{number}/download").status_code == 404


def test_a_pdf_comes_as_pictures_and_opens_at_the_transaction(client: TestClient, world: World) -> None:
    raw = pdf("Statement", "06-May-2025 Purchase with a long name\nthat goes on 3,000.00 10.000", "The end")
    file_id = place(world, raw, "fund.pdf")
    assert client.get(f"/api/originals/{file_id}").json()["format"] == "pdf"
    page = client.post(f"/api/originals/{file_id}/page", json={}).json()
    assert (page["page"], page["pages"], page["found"]) == (1, 3, [])
    assert base64.b64decode(page["png_base64"]).startswith(b"\x89PNG\r\n\x1a\n")
    assert client.post(f"/api/originals/{file_id}/page", json={"page": 4}).status_code == 422
    world.event("2025-05-06", "3000")
    with write_tx(world.conn):
        number = world.conn.execute(
            "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, price, "
            "amount, fees, currency, source_kind, dedup_key, occurrence_index, detail, created_at, "
            "import_file_id) SELECT event_type, account_id, instrument_id, trade_date, quantity, price, "
            "amount, fees, currency, source_kind, 'k-pdf', 0, detail, created_at, ? FROM ledger_events",
            (int(file_id.split("-")[1]),),
        ).lastrowid
    at = client.post(f"/api/originals/event-{number}/page", json={}).json()
    assert (at["page"], at["found"]) == (2, [2])


def test_a_locked_pdf_asks_each_time_and_the_password_goes_nowhere(
    client: TestClient, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    raw = pdf("Secret page", password="made-up-word")
    file_id = place(world, raw, "Locked family file.pdf")
    before = list(world.conn.iterdump())

    def ask(**body: object) -> dict:
        return client.post(f"/api/originals/{file_id}/page", json=body).json()

    assert ask()["needs_password"] and ask(password="wrong")["needs_password"]
    assert ask(password="made-up-word")["pages"] == 1
    assert ask()["needs_password"]
    after = [line for line in world.conn.iterdump() if "sessions" not in line]
    assert after == [line for line in before if "sessions" not in line]
    written = caplog.text
    for private in ("made-up-word", "Locked family file", hashlib.sha256(raw).hexdigest()[:12]):
        assert private not in written


def deposits(world: World) -> None:
    row = {
        "date": "2025-09-09", "owner_label": "Ravi", "broker": "INDmoney", "bank": None, "amount_inr": "9100",
        "gst_inr": None, "tcs_inr": None, "bank_fee_inr": None, "usd": "100.25", "rate": None, "kind": None,
        "source_file": "deposits.xlsx",
    }
    save_broker_deposits(world.conn, [row, row, {**row, "date": "2025-10-10", "usd": "50"}])


def test_repair_keeps_a_deposit_file_only_when_its_rows_agree(
    client: TestClient, world: World, tmp_path: Path
) -> None:
    deposits(world)
    lines: list[list[object]] = [
        ["Transaction Date", "USD"], [date(2025, 9, 9), 100.25], ["2025-09-09", "100.25"], ["10-10-2025", 50],
    ]
    folder = tmp_path / "files"
    folder.mkdir()
    file = folder / "deposits.xlsx"
    # The right name, but one of two equal deposits is missing.
    file.write_bytes(xlsx([lines[0], lines[1], lines[3]]))
    refused = repair(world.conn, world.cfg, folder, save=True)
    assert (refused.saved, refused.not_found) == ([], ["deposits.xlsx"])
    assert "doesn't have the saved deposits" in refused.problems[0]
    raw = xlsx(lines)
    (folder / "other name.xlsx").write_bytes(raw)
    assert repair(world.conn, world.cfg, folder, save=True).saved == []
    file.write_bytes(raw)
    dry = repair(world.conn, world.cfg, folder, save=False)
    assert (dry.saved, list(world.cfg.imports_dir.iterdir())) == (["deposits.xlsx"], [])
    assert repair(world.conn, world.cfg, folder, save=True).saved == ["deposits.xlsx"]
    assert original(world, raw).read_bytes() == raw
    again = repair(world.conn, world.cfg, None, save=True)
    assert (again.already_kept, again.not_found) == (1, [])
    check, = verify(world.conn, world.cfg).files
    assert (check.status, check.original_kept) == ("not_rechecked", True)
    assert rows(client, check.file_id or "")["row_count"] == 4
    group, = deposit_groups(world.conn)
    assert find_original(world.conn, f"deposits-{deposit_key(world.conn, group)}").sha256 == (
        hashlib.sha256(raw).hexdigest()
    )
