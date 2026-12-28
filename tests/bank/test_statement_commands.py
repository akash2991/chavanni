"""`chavanni bank-statements import` and `chavanni export`: checks first, and the app's own answers."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from tests.bank.world import FUND_HOUSE, World
from tests.support.app import client_for
from tests.support.bank_files import funds_cells, hdfc_cells, sbi_cells, xlsx

ROWS = [("2025-05-06", FUND_HOUSE, "", "3000", ""), ("2025-05-09", "UPI-CORNER SHOP", "", "20", "")]
Command = Callable[..., tuple[int, str]]


@pytest.fixture
def run(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Command:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))

    def call(*args: object) -> tuple[int, str]:
        code = 0
        try:
            main([str(a) for a in args])
        except SystemExit as exc:
            code = int(exc.code or 0)
        said = capsys.readouterr()
        return code, said.out if "--json" in args else said.out + said.err

    return call


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    inside = tmp_path / "statements" / "asha"
    inside.mkdir(parents=True)
    # Named so that the later year comes first: it must still be read after the earlier one.
    (inside / "a.xlsx").write_bytes(
        xlsx(hdfc_cells([], opening="6980", start="2026-04-01", end="2026-06-30"))
    )
    (inside / "b ABCDE1234F.xlsx").write_bytes(xlsx(hdfc_cells(ROWS)))
    (inside / ".hidden.xlsx").write_bytes(b"no")
    (inside / "photo.png").write_bytes(b"no")
    return inside.parent


def saved(world: World) -> list[tuple[int, int]]:
    count = "SELECT (SELECT count(*) FROM bank_transactions), (SELECT count(*) FROM bank_statements)"
    return [tuple(r) for r in world.conn.execute(count)]


def test_a_folder_is_checked_then_saved_once(world: World, run: Command, folder: Path) -> None:
    code, text = run("bank-statements", "import", folder)
    assert code == 0
    assert "Nothing was saved" in text
    assert "Would save: 2" in text
    assert "ABCDE1234F" not in text
    assert "6980" not in text
    assert "50100000001111" not in text
    assert not world.conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'bank_accounts'").fetchone()
    assert not list(world.cfg.imports_dir.glob("**/*.xlsx"))

    code, text = run("bank-statements", "import", folder, "--apply", "--json")
    answer = json.loads(text)
    assert (code, answer["new"], answer["failed"]) == (0, 2, 0)
    first = answer["files"][0]
    assert (first["owner"], first["account"]) == ("Asha", "HDFC Bank ••1111")
    assert (first["opening"], first["money_out"], first["closing"]) == ("10000.00", "3020.00", "6980.00")
    assert saved(world) == [(2, 2)]
    assert json.loads(run("bank-statements", "import", folder, "--apply", "--json")[1])["new"] == 0


def test_a_bad_file_is_named_and_the_good_one_still_saved(world: World, run: Command, folder: Path) -> None:
    cells = sbi_cells(ROWS)
    cells[-1][-1] = 1.0
    (folder / "bad.xlsx").write_bytes(xlsx(cells))
    code, text = run("bank-statements", "import", folder, "--apply")
    assert code == 1
    assert "NOT READ    bad.xlsx" in text
    assert saved(world) == [(2, 2)]


def test_a_funds_statement_needs_its_owner(run: Command, tmp_path: Path) -> None:
    file = tmp_path / "funds.xlsx"
    file.write_bytes(xlsx(funds_cells([])))
    code, text = run("bank-statements", "import", file)
    assert code == 1
    assert "Add --owner" in text
    assert run("bank-statements", "import", file, "--owner", "Nobody")[0] == 1
    code, text = run("bank-statements", "import", file, "--owner", "asha")
    assert (code, "Would save " in text) == (0, True)


def test_a_misspelt_holder_is_found_by_the_names_file(run: Command, tmp_path: Path) -> None:
    file, names = tmp_path / "bank.xlsx", tmp_path / "names.json"
    file.write_bytes(xlsx(hdfc_cells(ROWS, holder="MR AHSA SHRMA")))
    names.write_text('{"MR AHSA SHRMA": "Asha"}')
    found = json.loads(run("bank-statements", "import", file, "--names", names, "--json")[1])
    assert found["files"][0]["owner"] == "Asha"
    names.write_text("[]")
    assert run("bank-statements", "import", file, "--names", names)[0] == 1


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    world.event("2025-05-06", "3000")
    with client_for(world.cfg, world.conn) as c:
        yield c


@pytest.mark.parametrize(
    ("what", "url", "yearly"),
    [
        ("transactions", "/api/export/ledger.csv", False),
        ("income", "/api/income.csv", True),
        ("schedule-112a", "/api/gains/schedule-112a.csv", True),
    ],
)
def test_an_export_is_the_apps_own_file(
    world: World, client: TestClient, run: Command, tmp_path: Path, what: str, url: str, yearly: bool,
) -> None:
    year = {"fy": "2025-26"} if yearly else {}
    answer = client.get(url, params={"pan_id": world.ids["Asha"], **year})
    assert answer.status_code == 200, answer.text
    args = ["export", what, tmp_path, "--person", "Asha", *(["--fy", "2025-26"] if yearly else [])]
    code, text = run(*args)
    assert code == 0, text
    [file] = [p for p in tmp_path.iterdir() if p.suffix == ".csv"]
    assert f'filename="{file.name}"' in answer.headers["Content-Disposition"]
    assert file.read_bytes() == answer.content
    assert file.stat().st_mode & 0o777 == 0o600
    file.write_text("mine")
    assert run(*args)[0] == 1
    assert file.read_text() == "mine"
    assert run(*args, "--overwrite")[0] == 0
    assert file.read_bytes() == answer.content


def test_zip_exports_and_what_they_ask_for(client: TestClient, run: Command, tmp_path: Path) -> None:
    code, text = run("export", "tax-pack", tmp_path / "pack.zip", "--person", "Asha", "--fy", "2025-26", "--json")
    assert (code, json.loads(text)["fy"]) == (0, "2025-26")
    assert (tmp_path / "pack.zip").read_bytes().startswith(b"PK")
    assert run("export", "archive", tmp_path / "all.zip")[0] == 0
    for wrong in (
        ("tax-pack", tmp_path / "x"), ("archive", tmp_path / "x", "--person", "Asha"),
        ("income", tmp_path / "x", "--fy", "2025"), ("transactions", tmp_path / "x", "--fy", "2025-26"),
    ):
        assert run("export", *wrong)[0] == 1
    assert not (tmp_path / "x").exists()
