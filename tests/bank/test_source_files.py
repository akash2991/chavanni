"""Source files: originals kept, and every row compared with the file it came from. All made up."""

from __future__ import annotations

import argparse
import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.cli import source_files as cli
from chavanni.core.bank.intake import read_file
from chavanni.core.bank.intake import save as save_file
from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.db.connect import write_tx
from chavanni.core.ingest.pipeline import reverse_import
from chavanni.core.ledger.mutations import delete_events
from chavanni.core.source_files.model import FileCheck, SourceReport
from chavanni.core.source_files.repair import repair
from chavanni.core.source_files.verify import last_report, verify
from chavanni.core.tax_docs.reader import read_tax_document
from chavanni.core.tax_docs.store import save_document
from tests.bank.test_routes import preview, save
from tests.bank.world import ASHA, World
from tests.support import tax_files
from tests.support.app import client_for
from tests.support.bank_files import Cells, funds_cells, hdfc_cells, sbi_cells, xlsx
from tests.support.statement_import_helpers import HDFC, INFY, chavanni_file, import_file

ROWS = [
    ("2025-04-03", "UPI-BLUE CAB-RIDE", "0000500000000042", "450", ""),
    ("2025-05-06", "UPI-GREEN GROCER-FOOD", "0000500000000043", "700", ""),
    ("2025-06-10", "SALARY FROM SAMPLE LTD", "0000500000000044", "", "9000"),
]
FUNDS = [("Added with reference number 500000000077", "2025-05-06", "Bank Receipts", "0", "5000")]


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        yield c


def keep(world: World, cells: Cells = hdfc_cells(ROWS), name: str = "asha.xlsx") -> bytes:  # noqa: B008
    raw = xlsx(cells)
    save_file(world.conn, read_file(raw), raw=raw, filename=name, owner_id=world.ids["Asha"], config=world.cfg)
    return raw


def original(world: World, raw: bytes) -> Path:
    return world.cfg.imports_dir / hashlib.sha256(raw).hexdigest()


def change(world: World, sql: str, *values: object) -> None:
    with write_tx(world.conn):
        assert world.conn.execute(sql, values).rowcount > 0


def check(world: World) -> FileCheck:
    found, = verify(world.conn, world.cfg).files
    return found


def test_the_web_import_keeps_the_original_privately(client: TestClient, world: World) -> None:
    cells = hdfc_cells(ROWS)
    save(client, preview(client, cells))
    saved, = world.cfg.imports_dir.iterdir()
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == saved.name
    assert saved.stat().st_mode & 0o777 == 0o600
    rows = world.conn.execute("SELECT source_row FROM bank_transactions ORDER BY id").fetchall()
    # Six lines come before the first row in this layout.
    assert [r[0] for r in rows] == [6, 7, 8]
    raw = saved.read_bytes()
    save_file(world.conn, read_file(raw), raw=raw, filename="again.xlsx", config=world.cfg)
    assert len(list(world.cfg.imports_dir.iterdir())) == 1
    assert check(world).status == "verified"


def test_no_copy_when_keeping_files_is_off(world: World) -> None:
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('keep_statements_enabled', 'false', '')"
        )
    raw = keep(world)
    assert not original(world, raw).exists()


def test_without_a_config_the_file_goes_beside_the_database(world: World) -> None:
    raw = xlsx(sbi_cells(ROWS))
    save_file(world.conn, read_file(raw), raw=raw, filename="ravi.xlsx")
    assert original(world, raw).read_bytes() == raw


def test_overlapping_statements_both_verify(world: World) -> None:
    keep(world, hdfc_cells(ROWS[:2], end="2025-05-31"))
    keep(world, hdfc_cells(ROWS), "longer.xlsx")
    assert [(f.status, f.rows_in_file, f.rows_saved) for f in verify(world.conn, world.cfg).files] == [
        ("verified", 2, 2), ("verified", 3, 3),
    ]


def test_a_tampered_or_missing_original_is_never_a_pass(world: World) -> None:
    path = original(world, keep(world))
    path.write_bytes(path.read_bytes() + b" ")
    assert (check(world).status, check(world).original_kept) == ("original_changed", False)
    path.unlink()
    assert check(world).status == "original_missing"
    elsewhere = world.cfg.data_dir / "elsewhere"
    elsewhere.write_bytes(xlsx(hdfc_cells(ROWS)))
    os.symlink(elsewhere, path)
    assert check(world).status == "original_missing"


@pytest.mark.parametrize(
    ("column", "value", "field"),
    [
        ("narration", "UPI-OTHER", "Narration"), ("reference", "1", "Reference"),
        ("debit", "701.00", "Money out"), ("balance", "1.00", "Balance"),
        ("txn_date", "2025-05-07", "Date"), ("value_date", "2025-05-07", "Value date"),
        ("source_row", 99, "Row number"),
    ],
)
def test_a_changed_row_names_its_row_and_field(world: World, column: str, value: object, field: str) -> None:
    keep(world)
    change(world, f"UPDATE bank_transactions SET {column} = ? WHERE source_row = 7", value)
    found = check(world)
    assert found.status == "differs"
    row = found.differences[0]
    assert field in [v.field for v in row.values]
    if column != "source_row":
        assert (row.row, len(row.values)) == (7, 1)


def test_an_extra_and_a_lost_row(world: World) -> None:
    keep(world)
    change(world, "DELETE FROM bank_transactions WHERE source_row = 7")
    texts = [(d.row, d.text) for d in check(world).differences]
    assert (7, "This row of the file isn't in the database.") in texts
    assert any("isn't the closing balance" in t for _, t in texts)
    keep(world, sbi_cells(ROWS), "ravi.xlsx")
    change(
        world,
        "INSERT INTO bank_transactions (account_id, statement_id, txn_date, day_position, value_date, "
        "narration, reference, debit, credit, balance, occurrence) SELECT account_id, statement_id, "
        "'2025-05-09', 0, NULL, 'EXTRA', '', '5.00', '0.00', '5.00', 0 FROM bank_transactions "
        "WHERE narration LIKE 'SALARY%' AND statement_id = 2",
    )
    ravi = next(f for f in verify(world.conn, world.cfg).files if f.file_name == "ravi.xlsx")
    assert any(d.text == "This row is in the database but not in the file." for d in ravi.differences)


def test_a_brokers_statement(world: World) -> None:
    keep(world, funds_cells(FUNDS), "funds.xlsx")
    assert (check(world).status, check(world).owner) == ("verified", "Asha")
    change(world, "UPDATE bank_broker_transfers SET amount = '5001.00'")
    assert [d.row for d in check(world).differences] == [5, 5]


def _trades(world: World) -> None:
    rows = [
        ("D1", "ABCDE1234F", "equity", isin, "", name, "BUY", "2025-04-01", "10", "100", "1000", "0")
        for isin, name in ((HDFC, "Sample Bank"), (INFY, "Sample Software"))
    ]
    import_file(world.conn, world.cfg, {"raw": chavanni_file(rows), "name": "trades.csv"})


def test_a_deleted_ledger_row_is_explained_but_a_silent_change_is_not(world: World) -> None:
    _trades(world)
    assert (check(world).status, check(world).rows_in_file) == ("verified", 2)
    first, second = (r[0] for r in world.conn.execute("SELECT id FROM ledger_events ORDER BY id"))
    delete_events(world.conn, [first])
    found = check(world)
    assert (found.status, found.rows_saved) == ("verified", 1)
    assert "You deleted this row: BUY of Sample Bank" in found.explained[0].text
    # Only damage can do this: the ledger refuses updates.
    world.conn.execute("DROP TRIGGER trg_ledger_events_no_update")
    change(world, "UPDATE ledger_events SET amount = '1001' WHERE id = ?", second)
    changed = check(world)
    assert changed.status == "differs"
    assert [(v.field, v.file, v.database) for v in changed.differences[0].values] == [("Amount", "1000", "1001")]


def test_the_tax_held_back_on_a_deposit_is_compared(world: World) -> None:
    account = "Sample Bank,ABCDE1234F,fixed_deposit,Sample FD"
    raw = (
        "account,pan,kind,name,event_type,trade_date,amount,tds\n"
        f"{account},CONTRIBUTION,2025-04-10,1000,\n{account},WITHDRAWAL,2026-04-10,1000,70.50\n"
    ).encode()
    import_file(world.conn, world.cfg, {"raw": raw, "name": "deposit.csv"})
    assert check(world).status == "verified"
    world.conn.execute("DROP TRIGGER trg_ledger_events_no_update")
    change(
        world, "UPDATE ledger_events SET detail = json_set(detail, '$.tds', '7.50') WHERE event_type = 'WITHDRAWAL'"
    )
    (difference,) = check(world).differences
    assert [(v.field, v.file, v.database) for v in difference.values] == [("Tax held back", "70.5", "7.5")]


def test_deposits_are_not_a_pass_and_typed_entries_are_apart(world: World) -> None:
    deposit = {
        "date": "2025-09-09", "owner_id": world.ids["Ravi"], "owner_label": "Ravi", "broker": "INDmoney",
        "bank": None, "amount_inr": "9100", "gst_inr": None, "tcs_inr": None, "bank_fee_inr": None,
        "usd": "100", "rate": None, "kind": None, "source_file": "deposits.xlsx",
    }
    save_broker_deposits(world.conn, [deposit, {**deposit, "date": "2025-10-10", "source_file": None}])
    world.event("2025-05-05", "3000")
    report: SourceReport = verify(world.conn, world.cfg)
    assert [f.status for f in report.files] == ["not_rechecked"]
    assert [t.day for t in report.typed_by_hand] == ["2025-05-05", "2025-10-10"]


def test_checking_changes_nothing_and_leaves_the_connection_writable(world: World) -> None:
    keep(world)
    before = list(world.conn.iterdump())
    verify(world.conn, world.cfg)
    assert list(world.conn.iterdump()) == before
    change(world, "UPDATE bank_transactions SET source_row = source_row")


def test_repair_only_saves_what_was_imported_and_only_when_told(world: World, tmp_path: Path) -> None:
    raw = keep(world)
    funds = keep(world, funds_cells(FUNDS), "funds.xlsx")
    for each in (raw, funds):
        original(world, each).unlink()
    for table in ("bank_transactions", "bank_broker_transfers"):
        change(world, f"UPDATE {table} SET source_row = NULL")
    change(world, "UPDATE bank_transactions SET narration = 'CHANGED' WHERE debit = '450.00'")
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "renamed.xlsx").write_bytes(raw)
    (folder / "never imported.xlsx").write_bytes(b"other")
    before = list(world.conn.iterdump())
    dry = repair(world.conn, world.cfg, folder, save=False)
    assert (dry.saved, dry.not_found, dry.rows_numbered, dry.rows_left) == (["asha.xlsx"], ["funds.xlsx"], 2, 2)
    assert list(world.conn.iterdump()) == before
    assert list(world.cfg.imports_dir.iterdir()) == []
    done = repair(world.conn, world.cfg, folder, save=True)
    assert (done.saved, done.rows_numbered, done.rows_left) == (dry.saved, 2, 2)
    assert original(world, raw).read_bytes() == raw
    # The changed row got no number, and is still reported.
    assert verify(world.conn, world.cfg).files[0].status == "differs"
    # Importing the broker's file again gives its rows their numbers.
    save_file(world.conn, read_file(funds), raw=funds, filename="funds.xlsx", owner_id=world.ids["Asha"])
    assert world.conn.execute("SELECT source_row FROM bank_broker_transfers").fetchone()[0] == 5


def test_the_page_remembers_the_last_check(client: TestClient, world: World) -> None:
    empty = client.get("/api/source-files").json()
    assert (empty["checked_at"], empty["files"]) == (None, [])
    pan_row = ("2025-07-01", "UPI-KIRAN-ABCDE1234F", "", "10", "")
    save(client, preview(client, hdfc_cells([*ROWS, pan_row])))
    change(world, "UPDATE bank_transactions SET narration = 'X' WHERE debit = '10.00'")
    ran = client.post("/api/source-files/verify").json()
    assert ran["files"][0]["status"] == "differs"
    assert "ABCDE1234F" not in str(ran)
    again = client.get("/api/source-files").json()
    assert (again, last_report(world.conn) is not None) == (ran, True)
    keep(world, sbi_cells(ROWS), "ravi.xlsx")
    assert client.get("/api/source-files").json()["changed_since"] is True


def test_every_file_is_listed_without_a_check_and_after_an_undo(client: TestClient, world: World) -> None:
    _trades(world)
    keep(world)
    keep(world, funds_cells(FUNDS), "funds.xlsx")
    deposit = {
        "date": "2025-09-09", "owner_id": world.ids["Ravi"], "owner_label": "Ravi", "broker": "INDmoney",
        "bank": None, "amount_inr": "9100", "gst_inr": None, "tcs_inr": None, "bank_fee_inr": None,
        "usd": "100", "rate": None, "kind": None, "source_file": "deposits.xlsx",
    }
    save_broker_deposits(world.conn, [deposit])
    paper = tax_files.computation(ASHA, "ASHA SAMPLE")
    save_document(world.conn, world.cfg, "paper ABCDE1234F.pdf", paper, read_tax_document(paper))
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO bank_policies (owner_id, details, imported_at) VALUES (?, '{}', '2026-01-02')",
            (world.ids["Ravi"],),
        )
        world.conn.execute(
            "INSERT INTO bank_policy_files (policy_id, file_name, kind, sha256) VALUES (1, 'policy.pdf', 'schedule', 'x')"
        )
    listed = client.get("/api/source-files").json()
    saved = {f["kind"]: f for f in listed["saved"]}
    assert (listed["checked_at"], len(listed["saved"])) == (None, 6)
    assert {kind: f["owner"] for kind, f in saved.items()} == {
        "ledger": "Asha", "bank": "Asha", "broker": "Asha", "deposits": "Ravi", "tax": "Asha", "insurance": "Ravi",
    }
    assert (saved["ledger"]["file_id"], saved["ledger"]["period_from"]) == ("import-1", "2025-04-01")
    assert (saved["deposits"]["imported_at"], saved["insurance"]["period_from"]) == (None, None)
    assert "ABCDE1234F" not in str(listed)
    for f in listed["saved"]:
        assert client.get(f"/api/originals/{f['file_id']}").status_code == 200
    # A check names its files by the same ids.
    ran = client.post("/api/source-files/verify").json()
    assert {f["file_id"] for f in ran["files"]} == {
        f["file_id"] for f in ran["saved"] if f["kind"] not in ("tax", "insurance")
    }
    reverse_import(world.conn, 1)
    after = client.get("/api/source-files").json()["saved"]
    assert next(f for f in after if f["kind"] == "ledger") == saved["ledger"]


def test_the_command_prints_no_figures_and_fails_on_a_difference(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    keep(world)
    args = argparse.Namespace(source_cmd="verify")
    assert cli.run(args, world.cfg, world.conn) == 0
    change(world, "UPDATE bank_transactions SET debit = '701.00' WHERE source_row = 7")
    assert cli.run(args, world.cfg, world.conn) == 1
    out = capsys.readouterr().out
    assert "row 7" in out
    assert "701" not in out
    dry = argparse.Namespace(source_cmd="repair", folder=None, apply=False)
    assert cli.run(dry, world.cfg, world.conn) == 0
    assert "Nothing was saved" in capsys.readouterr().out
