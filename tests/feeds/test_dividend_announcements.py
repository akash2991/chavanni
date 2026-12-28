"""Dividends announced in NSE's daily file: the amount read, and how the rows are kept."""

from __future__ import annotations

import io
import itertools
import sqlite3
import zipfile
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.feeds.corporate_actions_nse import (
    COVERED_DAYS_KEY,
    backfill_nse_corporate_actions,
    ingest_nse_pr_zip_bytes,
    save_feed_date_set,
    sync_nse_corporate_actions,
)
from chavanni.core.feeds.dividend_announcements import dividend_per_share, is_dividend_purpose
from chavanni.core.feeds.nse_bhavcopy import BhavcopyRow

HEADER = "SERIES,SYMBOL,RECORD_DT,EX_DT,PURPOSE"


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    db_path = tmp_path / "test.db"
    migrate(db_path, backup=False)
    connection = connect_rw(db_path)
    yield connection
    connection.close()


def _pr_zip(*lines: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("bc01122026.csv", "\n".join((HEADER, *lines)) + "\n")
    return buf.getvalue()


def _read(conn: sqlite3.Connection, day: int, *lines: str, isins: tuple[str, ...] = ()) -> int:
    file_date = date(2026, 12, day)
    result = ingest_nse_pr_zip_bytes(
        conn,
        trade_date=file_date,
        pr_zip_bytes=_pr_zip(*lines),
        bhavcopy_rows=[
            BhavcopyRow(file_date, "ACME", series, isin, Decimal(100), Decimal(100))
            for series, isin in zip(("EQ", "BE"), isins, strict=False)
        ],
    )
    return int(result["dividends"])


def _saved(conn: sqlite3.Connection, columns: str) -> list[tuple[object, ...]]:
    return [
        tuple(row)
        for row in conn.execute(f"SELECT {columns} FROM dividend_announcements ORDER BY id")
    ]


@pytest.mark.parametrize(
    ("purpose", "amount"),
    [
        # As NSE wrote them in 2026.
        ("DIV - RS 10 PER SH", "10"),
        ("DIV - RE 0.4545 PER SH", "0.4545"),
        ("INT DIV - RE 1 PER SH", "1"),
        ("NTDIV - RE 1 PER SH", "1"),
        ("INTDIV -RS 5PERSH", "5"),
        ("DIV - RS2.20 PER SH", "2.20"),
        ("DIV - RS. 3 PER SH", "3"),
        ("DIV - RS 5/- PER SH", "5"),
        ("SPLDIV - RS 4 PER SH", "4"),
        ("INTERIM DIVIDEND - RS 20 PER SHARE", "20"),
        # Two dividends, each with its own amount in rupees.
        ("DIV - RS 4/SPLDIV - RS 8", "12"),
        ("DIV-RE 1/SPL DIV-RS 2.50", "3.50"),
        ("INTDIV- RS 9 SPLDV RS 18", "27"),
        ("DIV/SPDV RS 8.35/RS 3.35", "11.70"),
        ("INTDV/SPDV - RS 7 & RS 3", "10"),
        # Nothing says the second number, or either number, is in rupees.
        ("DIV/SPDV - RS 2 & 1", None),
        ("INTDVSPDVRS 7.50 & 86.50", None),
        ("SPLDIV-1.50/INTDIV-1.50", None),
        # One amount for two dividends, and dividends with something else.
        ("DIV/SPDV - RS 3 PER SH", None),
        ("DIV - RS 3 PER SH/BONUS 1:1", None),
        ("INTDIV - RS 3 PER SH CNSLDATNRE1 TO RS10", None),
        ("DIV - RS 0 PER SH", None),
        ("RECORD DATE FOR DIVIDEND", None),
    ],
)
def test_amount_is_read_only_when_every_part_is_clear(purpose: str, amount: str | None) -> None:
    assert is_dividend_purpose(purpose)
    assert dividend_per_share(purpose) == (None if amount is None else Decimal(amount))


@pytest.mark.parametrize(
    "purpose",
    [
        "BONUS 1:1",
        "FVSPLT FRM RS 10 TO RS 2",
        "SUB-DIVISION FRM RS 10 TO RS 2",
        "INTEREST PAYMENT",
        "RIGHTS 1:5 DVR @ PRM RS 9",
        "BUY BACK",
        "DIVIDEND 50%",
    ],
)
def test_other_rows_and_percentages_are_not_dividends(purpose: str) -> None:
    assert not is_dividend_purpose(purpose)


def test_a_dividend_is_kept_once_across_series_and_files(conn: sqlite3.Connection) -> None:
    lines = [f"{s},ACME,2026-12-04,2026-12-04,INTDIV - RS 3 PER SH" for s in ("BE", "EQ")]
    # The later file is read first, as when a missed day is filled in.
    assert _read(conn, 3, *lines, isins=("INE111A01011",)) == 1
    assert _read(conn, 1, *lines) == 1
    assert _saved(
        conn, "symbol, isin, ex_date, amount_per_share, first_file_date, last_file_date"
    ) == [("ACME", "INE111A01011", "2026-12-04", "3", "2026-12-01", "2026-12-03")]
    assert conn.execute("SELECT count(*) FROM corporate_action_feed").fetchone()[0] == 0


def test_two_dividends_on_one_day_stay_apart(conn: sqlite3.Connection) -> None:
    _read(
        conn, 1,
        "EQ,ACME,2026-12-04,2026-12-04,INTDIV - RE 0.80 PER SH",
        "EQ,ACME,2026-12-04,2026-12-04,INTDIV - RS 1.50 PER SH",
    )
    assert _saved(conn, "amount_per_share") == [("0.80",), ("1.50",)]


def test_isin_is_left_out_when_the_symbol_has_two(conn: sqlite3.Connection) -> None:
    line = "EQ,ACME,2026-12-04,2026-12-04,DIV - RS 3 PER SH"
    _read(conn, 1, line, isins=("INE111A01011", "INE111A01029"))
    assert _saved(conn, "isin") == [(None,)]


@pytest.mark.parametrize("days", [(1, 2), (2, 1)])
def test_row_with_only_a_record_date_gives_way_to_the_ex_date(
    conn: sqlite3.Connection, days: tuple[int, int]
) -> None:
    lines = {
        1: "EQ,ACME,2026-12-04,-,DIV - RS 3 PER SH",
        2: "EQ,ACME,2026-12-04,2026-12-04,DIV - RS 3 PER SH",
    }
    _read(conn, days[0], lines[days[0]])
    if days[0] == 1:
        assert _saved(conn, "ex_date, record_date") == [(None, "2026-12-04")]
    _read(conn, days[1], lines[days[1]])
    assert _saved(conn, "ex_date, record_date") == [("2026-12-04", "2026-12-04")]


CHANGED_SQL = """
    SELECT COALESCE(ex_date, record_date) FROM dividend_announcements a WHERE EXISTS (
        SELECT 1 FROM dividend_announcement_files f
        WHERE f.file_date > a.last_file_date
          AND f.file_date <= COALESCE(a.ex_date, a.record_date))
"""


@pytest.mark.parametrize("first_ex_date", ["2026-12-04", "-"])
def test_a_changed_dividend_can_be_told_from_a_current_one(
    conn: sqlite3.Connection, first_ex_date: str
) -> None:
    """NSE moved the date from the 4th to the 8th, so the 2 December file lists only the new one."""
    _read(conn, 1, f"EQ,ACME,2026-12-04,{first_ex_date},DIV - RS 60 PER SH")
    _read(conn, 2, "EQ,ACME,2026-12-08,2026-12-08,DIV - RS 60 PER SH")
    assert [row[0] for row in conn.execute(CHANGED_SQL)] == ["2026-12-04"]


@pytest.mark.parametrize("dated_first", [True, False])
def test_merging_the_undated_row_keeps_both_file_dates(
    conn: sqlite3.Connection, dated_first: bool
) -> None:
    ex_dates = ("2026-12-04", "-") if dated_first else ("-", "2026-12-04")
    for day, ex_date in enumerate(ex_dates, start=1):
        _read(conn, day, f"EQ,ACME,2026-12-04,{ex_date},DIV - RS 3 PER SH")
    assert _saved(conn, "ex_date, first_file_date, last_file_date") == [
        ("2026-12-04", "2026-12-01", "2026-12-02")
    ]
    assert conn.execute(CHANGED_SQL).fetchall() == []


def test_ex_date_given_for_one_series_only_is_kept(conn: sqlite3.Connection) -> None:
    listed = _read(
        conn, 1,
        "EQ,ACME,2026-12-04,2026-12-04,DIV - RS 3 PER SH",
        "BE,ACME,2026-12-04,-,DIV - RS 3 PER SH",
    )
    assert listed == 1
    assert _saved(conn, "ex_date") == [("2026-12-04",)]


@pytest.mark.parametrize("undated_days", [(), (1,), (2,), (1, 2)])
@pytest.mark.parametrize("order", list(itertools.permutations((1, 2, 4))))
def test_isin_is_the_one_held_before_the_ex_date(
    conn: sqlite3.Connection, order: tuple[int, ...], undated_days: tuple[int, ...]
) -> None:
    """The ISIN changed on 2 December and again on the ex-date, in whichever order files are read.

    The files of `undated_days` give only the record date, so their row is merged into the dated one.
    """
    isins = {1: "INE111A01011", 2: "INE111A01029", 4: "INE111A01037"}
    for day in order:
        ex_date = "-" if day in undated_days else "2026-12-04"
        _read(conn, day, f"EQ,ACME,2026-12-04,{ex_date},DIV - RS 3 PER SH", isins=(isins[day],))
    assert _saved(conn, "isin, isin_file_date") == [("INE111A01029", "2026-12-02")]


def test_unreadable_dividend_date_is_reported_and_holds_nothing_back(
    conn: sqlite3.Connection,
) -> None:
    _read(conn, 1, "EQ,ACME,2026-12-04,2026-12-04,DIV - RS 3 PER SH")
    result = ingest_nse_pr_zip_bytes(
        conn,
        trade_date=date(2026, 12, 2),
        pr_zip_bytes=_pr_zip(
            "EQ,ACME,04.12.2026,04.12.2026,DIV - RS 3 PER SH",
            "EQ,GAMMA,2026-12-05,2026-12-05,DIV - RS 1 PER SH",
            "EQ,BETA,2026-12-02,2026-12-02,FVSPLT FRM RS 10 TO RS 2",
        ),
    )
    assert "1 dividend row(s)" in result["dividend_error"] and "ACME" in result["dividend_error"]
    assert result["rows_upserted"] == 1
    assert _saved(conn, "symbol") == [("ACME",), ("GAMMA",)]
    # The file isn't noted as read, so ACME's dividend doesn't look withdrawn.
    assert conn.execute(CHANGED_SQL).fetchall() == []


def test_a_dividend_with_a_bonus_is_in_both_lists(conn: sqlite3.Connection) -> None:
    _read(conn, 1, "EQ,ACME,2026-12-04,2026-12-04,INTDIV - RS 3 PER SH/BONUS 1:1")
    assert _saved(conn, "symbol, amount_per_share") == [("ACME", None)]
    action = conn.execute("SELECT symbol, event_category FROM corporate_action_feed").fetchone()
    assert tuple(action) == ("ACME", "bonus")


def _price_zip(day: int, isin: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "BhavCopy_NSE_CM.csv",
            "TradDt,TckrSymb,SctySrs,ISIN,ClsPric,PrvsClsgPric\n"
            f"2026-12-{day:02d},ACME,EQ,{isin},100,100\n",
        )
    return buf.getvalue()


def _nse(files: dict[int, bytes], *, acme_isins: dict[int, str] | None = None) -> httpx.Client:
    """NSE with a daily file for these days of December 2026, and price files only for `acme_isins`."""

    def answer(request: httpx.Request) -> httpx.Response:
        for day, isin in (acme_isins or {}).items():
            if f"BhavCopy_NSE_CM_0_0_0_202612{day:02d}" in str(request.url):
                return httpx.Response(200, content=_price_zip(day, isin))
        for day, content in files.items():
            if f"/PR{day:02d}1226.zip" in str(request.url):
                return httpx.Response(200, content=content)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(answer))


def _files_read(conn: sqlite3.Connection) -> list[int]:
    rows = conn.execute("SELECT file_date FROM dividend_announcement_files ORDER BY 1")
    return [int(row["file_date"][-2:]) for row in rows]


def test_sync_reads_dividends_of_days_a_backfill_covered(conn: sqlite3.Connection) -> None:
    other = _pr_zip("EQ,BETA,2026-12-01,2026-12-01,BONUS 1:1")
    dividend = _pr_zip("EQ,ACME,2026-12-02,2026-12-02,DIV - RS 3 PER SH")
    client = _nse({1: other, 2: dividend, 3: other, 4: other})
    sync_nse_corporate_actions(conn, client, as_of=date(2026, 12, 1), gap_fill_days=0)

    backfill = backfill_nse_corporate_actions(
        conn, date(2026, 12, 2), date(2026, 12, 3), http=client
    )
    assert backfill["days_fetched"] == 2
    assert _saved(conn, "symbol") == []
    assert _files_read(conn) == [1]

    sync_nse_corporate_actions(conn, client, as_of=date(2026, 12, 4), gap_fill_days=3)
    assert _saved(conn, "symbol, first_file_date") == [("ACME", "2026-12-02")]
    assert _files_read(conn) == [1, 2, 3, 4]


def test_sync_fills_in_the_isin_once_the_price_file_can_be_read(conn: sqlite3.Connection) -> None:
    dividend = _pr_zip("EQ,ACME,2026-12-02,2026-12-02,DIV - RS 3 PER SH")
    other = _pr_zip("EQ,BETA,2026-12-02,2026-12-02,AGM")
    sync_nse_corporate_actions(conn, _nse({1: dividend}), as_of=date(2026, 12, 1), gap_fill_days=0)
    assert _saved(conn, "isin") == [(None,)]
    assert _files_read(conn) == [1]

    isin = "INE111A01011"
    client = _nse({1: dividend, 2: other}, acme_isins={1: isin, 2: isin})
    sync_nse_corporate_actions(conn, client, as_of=date(2026, 12, 2), gap_fill_days=1)
    assert _saved(conn, "isin, isin_file_date") == [(isin, "2026-12-01")]


def test_coverage_starts_after_days_read_without_dividends(conn: sqlite3.Connection) -> None:
    """After an upgrade, a missed old day is read for actions but doesn't stretch coverage back."""
    same = _pr_zip("EQ,ACME,2026-12-11,2026-12-11,DIV - RS 3 PER SH")
    client = _nse(dict.fromkeys((7, 8, 9, 10, 11), same))
    save_feed_date_set(conn, COVERED_DAYS_KEY, {"2026-12-07", "2026-12-09"})
    result = sync_nse_corporate_actions(conn, client, as_of=date(2026, 12, 11), gap_fill_days=4)
    assert result["gaps_filled"] == ["2026-12-08", "2026-12-10"]
    assert _files_read(conn) == [10, 11]


def test_new_install_reads_dividends_of_the_whole_window(conn: sqlite3.Connection) -> None:
    same = _pr_zip("EQ,ACME,2026-12-11,2026-12-11,DIV - RS 3 PER SH")
    client = _nse(dict.fromkeys((9, 10, 11), same))
    sync_nse_corporate_actions(conn, client, as_of=date(2026, 12, 11), gap_fill_days=2)
    assert _files_read(conn) == [9, 10, 11]
