"""How old the data is: the day each source runs up to. All people and files are made up."""

from __future__ import annotations

import argparse
import hashlib
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from chavanni.cli import source_files as cli
from chavanni.core.bank.broker_funds import parse_broker_funds, save_broker_funds
from chavanni.core.data_age import (
    CHECKED,
    FILE_NAME,
    GIVEN,
    STATED,
    TYPED,
    build_data_age,
    date_in_name,
    read_stated_dates,
    save_dates,
    shown_file_name,
    stated_end,
)
from chavanni.core.db.connect import write_tx
from chavanni.core.ingest.parsers.zerodha import parse_zerodha_tradebook
from chavanni.core.ledger.engine import compute_holdings, load_ledger, replay_lots
from chavanni.mcp.server import TokenScope, create_ext_read_service
from tests.bank.world import ASHA, RAVI, World, grid
from tests.support.app import client_for
from tests.support.bank_files import funds_cells

TODAY = date(2026, 12, 20)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    w = World(tmp_path)
    yield w
    w.conn.close()


def imported(
    world: World, name: str, end: str | None, *, who: str = "Asha", kind: str = "cas_cams",
    added: str = "2026-12-19T20:00:00+00:00", raw: bytes | None = None, instrument: int | None = None,
    amount: str = "5000",
) -> str:
    """A saved original with one purchase from it."""
    raw = raw or f"{name}{end}{who}".encode()
    sha = hashlib.sha256(raw).hexdigest()
    world.cfg.imports_dir.mkdir(exist_ok=True)
    (world.cfg.imports_dir / sha).write_bytes(raw)
    with write_tx(world.conn):
        file = world.conn.execute(
            "INSERT INTO import_files (sha256, filename, source_kind, parser_version, status, imported_at) "
            "VALUES (?, ?, ?, '1', 'committed', ?)", (sha, name, kind, added),
        ).lastrowid
        world.conn.execute(
            "INSERT INTO import_file_coverage (import_file_id, account_id, coverage_end) VALUES (?, ?, ?)",
            (file, world.accounts[who], end),
        )
        world.conn.execute(
            "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, price, "
            "amount, fees, currency, source_kind, dedup_key, occurrence_index, created_at, import_file_id) "
            "VALUES ('BUY', ?, ?, '2025-05-07', '10', '1', ?, '0', 'INR', ?, ?, 0, ?, ?)",
            (world.accounts[who], instrument or world.fund, amount, kind, sha, added, file),
        )
    return sha


def age(world: World, pan: str | None = None):
    ledger = load_ledger(world.conn)
    replay = replay_lots(ledger)
    held = compute_holdings(ledger, replay, pan=pan)
    return build_data_age(world.conn, ledger, replay, held, {}, pan=pan, everyone=True)


def test_a_later_import_that_covers_less_never_sets_the_day_back(world: World) -> None:
    imported(world, "new.pdf", "2026-12-10")
    imported(world, "old.pdf", "2026-03-31", added="2026-12-20T05:00:00+00:00")
    source, = age(world).sources
    assert (source.up_to, source.basis, source.file_name) == (date(2026, 12, 10), STATED, "new.pdf")
    # 01:30 the next day in India.
    assert source.added_on == TODAY


def test_a_day_after_the_download_is_not_believed(world: World) -> None:
    imported(world, "year.pdf", "2027-03-31")
    assert age(world).sources[0].up_to == TODAY


def test_a_combined_figure_is_as_old_as_its_oldest_part_and_names_the_unknown(world: World) -> None:
    imported(world, "asha.pdf", "2026-12-10")
    sha = imported(world, "ravi.csv", None, who="Ravi", kind="column_mapping")
    got = age(world).payload(TODAY)
    fund = got["holdings"][str(world.fund)]
    assert (fund["up_to"], fund["days"], fund["not_known"], fund["old"]) == ("2026-12-10", 10, 1, False)
    assert [got["sources"][at]["owner"] for at in fund["sources"]] == ["Ravi", "Asha"]
    assert got["people"][world.ids["Ravi"]]["up_to"] is None

    save_dates(world.conn, {sha: (date(2026, 11, 1), GIVEN)})
    got = age(world).payload(TODAY)
    fund = got["groups"]["mutual_funds"]
    assert (fund["up_to"], fund["not_known"], fund["old"]) == ("2026-11-01", 0, True)
    assert got["sources"][0]["basis"] == GIVEN
    assert [s.owner for s in age(world, ASHA).sources] == ["Asha"]


def test_a_day_in_the_name_is_used_only_when_the_file_states_none(world: World) -> None:
    imported(world, "asha 2026-12-19.pdf", "2026-12-10")
    imported(world, "ravi 2026-12-18.csv", None, who="Ravi", kind="column_mapping")
    found = {s.owner: (s.up_to, s.basis) for s in age(world).sources}
    assert found == {"Asha": (date(2026, 12, 10), STATED), "Ravi": (date(2026, 12, 18), FILE_NAME)}


def test_typed_by_hand_is_the_day_it_was_typed(world: World) -> None:
    world.event("2025-05-06", "5000")
    source, = age(world).sources
    assert (source.up_to, source.basis, source.file_id) == (TODAY, TYPED, None)


@pytest.mark.parametrize(("name", "day"), [
    ("trades - since inception to 2026-12-27.xlsx", date(2026, 12, 27)),
    ("fd as of 27-12-2026.xls", date(2026, 12, 27)),
    ("1_FDSummary_28Dec2026.xls", date(2026, 12, 28)),
    ("ledger 2016-04-01 to 2026-12-27.xlsx", date(2026, 12, 27)),
    ("deposits FY2026-27.xlsx", None), ("2026-13-45.csv", None), ("120261227.csv", None),
])
def test_days_in_names(name: str, day: date | None) -> None:
    assert date_in_name(name) == day
    if day:
        assert date_in_name(name, latest=date(2015, 1, 1)) is None


def test_stated_periods() -> None:
    assert stated_end([[None], ["Tradebook for Equity from 2026-04-01 to 2026-12-27"]]) == date(2026, 12, 27)
    assert stated_end([["Period From", "2016-04-01"], ["Period To", "2026-12-27"]]) == date(2026, 12, 27)
    assert stated_end([["As Of Date", "2026-12-27"]]) == date(2026, 12, 27)
    assert stated_end([["Symbol", "Trade date"], ["AAA", "2026-12-27"]]) is None


def test_file_names_hide_pans_and_member_ids() -> None:
    shown = shown_file_name(f"ABCDE00000000000001234_2026 {ASHA}.pdf", [ASHA])
    assert "0000000000000" not in shown and ASHA not in shown and "2026" in shown


TRADES = "symbol,isin,trade_date,trade_type,quantity,price,trade_id,exchange,segment,series\n" \
    "ALPHA,INE000A01011,2026-05-04,buy,10,100,T1,NSE,EQ,EQ\n"


def test_a_tradebook_ends_where_it_says_not_at_its_last_trade(world: World) -> None:
    raw = f"Tradebook for Equity from 2026-04-01 to 2026-12-10\n{TRADES}".encode()
    account, = parse_zerodha_tradebook(raw).accounts
    assert (account.coverage_start, account.coverage_end) == (date(2026, 4, 1), date(2026, 12, 10))
    account, = parse_zerodha_tradebook(TRADES.encode()).accounts
    assert account.coverage_end == date(2026, 5, 4)

    # One imported before that was read: the saved original still says it.
    sha = imported(world, "trades.csv", "2026-05-04", kind="zerodha_tradebook", raw=raw)
    found = read_stated_dates(world.conn, world.cfg)
    assert found == {sha: (date(2026, 12, 10), STATED)}
    save_dates(world.conn, found)
    assert age(world).sources[0].up_to == date(2026, 12, 10)
    assert read_stated_dates(world.conn, world.cfg) == {}


@pytest.mark.parametrize(("bought", "up_to"), [("2990", CHECKED), ("2000", STATED)])
def test_a_funds_statement_that_settles_the_same_trades_moves_a_tradebook_on(
    world: World, bought: str, up_to: str
) -> None:
    with write_tx(world.conn):
        share = world.conn.execute(
            "INSERT INTO instruments (kind, isin, name) VALUES ('equity', 'INE000A01011', 'Alpha Ltd')"
        ).lastrowid
        world.conn.execute("UPDATE accounts SET institution = 'Zerodha', kind = 'demat'")
    imported(world, "trades.csv", "2025-05-07", kind="zerodha_tradebook", instrument=share, amount=bought)
    funds = parse_broker_funds(grid(funds_cells([
        ("Added with reference number 500000000077", "2025-05-06", "Bank Receipts", "0", "5000"),
        ("Net settlement for Equity with settlement number: 1", "2025-05-08", "Book Voucher", "3000", "0"),
    ])))
    save_broker_funds(world.conn, world.ids["Asha"], funds, raw=b"1", filename="funds.xlsx")
    source, = age(world).sources
    assert source.basis == up_to
    assert source.up_to == (funds.period_to if up_to == CHECKED else date(2025, 5, 7))


def connected(world: World, people: tuple[str, ...] | None) -> dict:
    """What a connected app is told."""
    reads = create_ext_read_service(lambda: world.cfg, lambda: TokenScope(allowed_pan_ids=people))
    return reads.get_data_health()["data_age"]


def test_an_app_limited_to_one_person_learns_nothing_about_the_others(world: World) -> None:
    imported(world, "asha.pdf", "2026-12-10")
    imported(world, "ravi.pdf", "2026-12-11", who="Ravi")
    world.bank([("2026-03-01", "UPI-BLUE CAB-RIDE", "0000500000000042", "450", "")])
    seen = connected(world, (world.ids["Ravi"],))
    assert [s["owner"] for s in seen["sources"]] == ["Ravi"]
    assert (list(seen["people"]), seen["bank_accounts"]) == ([world.ids["Ravi"]], {})
    assert len(connected(world, None)["bank_accounts"]) == 1


def test_web_and_command_line_agree_and_nothing_is_written_by_looking(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world.bank([("2026-03-01", "UPI-BLUE CAB-RIDE", "0000500000000042", "450", "")])
    imported(world, "deposits.csv", None, kind="column_mapping", raw=b"rows")
    figures = repr(compute_holdings(load_ledger(world.conn)))
    with client_for(world.cfg, world.conn) as client:
        before = world.conn.total_changes
        got = client.get("/api/data-age").json()
        assert world.conn.total_changes == before
        assert got["sources"][0]["up_to"] is None
        bank = got["bank_accounts"]["1"]
        assert bank["up_to"] == "2026-03-31"
        file = tmp_path / "again.csv"
        file.write_bytes(b"rows")

        def run(command: str, **more: object) -> int:
            return cli.run(argparse.Namespace(source_cmd=command, **more), world.cfg, world.conn)

        assert run("set-date", file=file, day=date(2026, 12, 1)) == 0
        got = client.get("/api/data-age").json()
        assert got["groups"]["mutual_funds"]["up_to"] == "2026-12-01"
        ravi = client.get("/api/data-age", params={"pan_id": world.ids["Ravi"]}).json()
        assert ravi["sources"] == []
        file.write_bytes(b"another")
        assert run("set-date", file=file, day=date(2026, 12, 1)) == 1
        capsys.readouterr()
        assert run("dates", apply=False) == 0
        assert "2026-12-01" in capsys.readouterr().out
    seen = connected(world, None)
    assert seen["groups"] == got["groups"] and seen["bank_accounts"] == got["bank_accounts"]
    assert not any(k.startswith("file_") for s in seen["sources"] for k in s)
    assert repr(compute_holdings(load_ledger(world.conn))) == figures
    assert ASHA not in str(got) and RAVI not in str(got)
    with pytest.raises(argparse.ArgumentTypeError):
        cli._day("2999-01-01")


def test_a_pms_from_your_own_csv_is_as_old_as_its_last_value(world: World) -> None:
    pms = world.conn.execute(
        "INSERT INTO instruments (kind, name, metadata) VALUES ('custom', 'Sample PMS', '{}')"
    ).lastrowid
    imported(world, "sample pms.csv", None, kind="chavanni_csv", instrument=pms)
    world.conn.execute(
        "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, price, amount, "
        "fees, currency, source_kind, dedup_key, occurrence_index, created_at, import_file_id) "
        "SELECT 'VALUATION', account_id, instrument_id, '2026-03-31', '10', '600', '6000', '0', 'INR', source_kind, "
        "'sample-value', 0, created_at, import_file_id FROM ledger_events WHERE instrument_id = ?", (pms,),
    )
    # Any other holding keeps its unknown day.
    before = age(world)
    assert before.sources[before.holdings[pms][0]].up_to is None
    world.conn.execute("UPDATE instruments SET metadata = ? WHERE id = ?", ('{"asset_type": "pms"}', pms))
    found = age(world)
    source = found.sources[found.holdings[pms][0]]
    assert (source.up_to, source.basis) == (date(2026, 3, 31), STATED)
