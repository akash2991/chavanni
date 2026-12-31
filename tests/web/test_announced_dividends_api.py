"""The list of announced dividends over HTTP: read, add, dismiss, restore, export (issue #381)."""

from __future__ import annotations

import io
import json
import re
import sqlite3
import zipfile
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from chavanni.core.clock import now_utc, to_ist_date
from chavanni.core.config import Config
from chavanni.core.db.connect import SCHEMA_VERSION, connect_rw, write_tx
from chavanni.core.db.full_backup import create_full_backup_file, restore_full_backup
from chavanni.core.db.migrate import migrate
from chavanni.core.feeds.dividend_announcements import DividendRow, store_dividend_rows
from chavanni.core.ingest.models import IngestionError
from chavanni.core.ingest.pipeline import commit_import, preview_import
from chavanni.core.ledger.engine import indian_fy
from chavanni.core.ledger_export import export_ledger_archive, parse_ledger_export
from tests.support.app import client_with_own_connection, fresh_config, fresh_db

PAN, SPOUSE = "ABCDE1234F", "FGHIJ5678K"
NOW = now_utc()
TODAY = to_ist_date(NOW)
EX = TODAY - timedelta(days=30)
RECEIVED = EX + timedelta(days=10)
LIST = "/api/dividend-announcements"
ACME, BETA = "INE111A01011", "INE222B01012"
FINAL, INTERIM, SPECIAL = "DIV - RS 3 PER SH", "INTDIV - RS 2.50 PER SH", "SPLDIV - RS 3 PER SH"


class Book:
    """Two people with one demat account each: 1 has 100 ACME and 40 BETA, 2 has 10 ACME."""

    def __init__(self, cfg: Config, conn: sqlite3.Connection) -> None:
        self.cfg, self.conn = cfg, conn
        with write_tx(conn):
            for number, pan in enumerate((PAN, SPOUSE), start=1):
                conn.execute(
                    "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, ?, ?, '2026-01-01')",
                    (pan, f"Person {number}", int(number == 1)),
                )
                conn.execute(
                    "INSERT INTO accounts (id, kind, institution, external_id, owner_pan, created_at) "
                    "VALUES (?, 'demat', 'CDSL', ?, ?, '2026-01-01')",
                    (number, f"120816000000000{number}", pan),
                )
            for number, (symbol, isin) in enumerate((("ACME", ACME), ("BETA", BETA)), start=1):
                conn.execute(
                    "INSERT INTO instruments (id, kind, isin, ticker, exchange, name) "
                    "VALUES (?, 'equity', ?, ?, 'NSE', ?)",
                    (number, isin, symbol, f"{symbol.title()} Ltd"),
                )
            for account, instrument, units in ((1, 1, 100), (1, 2, 40), (2, 1, 10)):
                conn.execute(
                    "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, "
                    "quantity, price, amount, source_kind, dedup_key, created_at) "
                    "VALUES ('BUY', ?, ?, ?, ?, '10', ?, 'manual', ?, '2026-01-01')",
                    (
                        account, instrument, (EX - timedelta(days=200)).isoformat(),
                        str(units), str(units * 10), f"buy-{account}-{instrument}",
                    ),
                )
            for days in (1, 0):
                conn.execute(
                    "INSERT INTO dividend_announcement_files VALUES (?, 'bc.csv', 'https://example.com', '2026-01-01')",
                    ((EX - timedelta(days=days)).isoformat(),),
                )
        self.acme = self.announce("ACME", ACME, FINAL, "3")
        self.beta = self.announce("BETA", BETA, INTERIM, "2.50")
        self.client = client_with_own_connection(cfg)
        self.client.headers["Origin"] = "https://localhost"

    def announce(self, symbol: str, isin: str, purpose: str, per_share: str | None) -> int:
        with write_tx(self.conn):
            cur = self.conn.execute(
                "INSERT INTO dividend_announcements (symbol, isin, ex_date, record_date, raw_purpose, "
                "amount_per_share, first_file_date, last_file_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (symbol, isin, EX.isoformat(), EX.isoformat(), purpose, per_share, *[EX.isoformat()] * 2),
            )
        return int(cur.lastrowid or 0)

    def rows(self, **params: str) -> dict[tuple[int, int], dict[str, Any]]:
        res = self.client.get(LIST, params=params)
        assert res.status_code == 200, res.text
        return {(r["announcement_id"], r["account_id"]): r for r in res.json()["rows"]}

    def entry(self, announcement_id: int, account_id: int = 1, **changes: Any) -> dict[str, Any]:
        return {
            "announcement_id": announcement_id,
            "account_id": account_id,
            "instrument_id": 2 if announcement_id == self.beta else 1,
            "received_on": RECEIVED.isoformat(),
            "gross_amount": "300",
            **changes,
        }

    def record(self, *entries: dict[str, Any], key: str = "key-1") -> httpx.Response:
        return self.client.post(f"{LIST}/record", json={"save_key": key, "rows": list(entries)})

    def change(self, what: str, announcement_id: int, account_id: int = 1) -> httpx.Response:
        return self.client.post(
            f"{LIST}/{what}", json={"announcement_id": announcement_id, "account_id": account_id}
        )

    def add_by_hand(self, amount: str = "300") -> int:
        res = self.client.post(
            "/api/manual-events",
            json={
                "pan": PAN, "account_id": 1, "kind": "equity", "isin": ACME, "name": "Acme Ltd",
                "event_type": "DIVIDEND", "trade_date": RECEIVED.isoformat(), "amount": amount,
            },
        )
        assert res.status_code == 200, res.text
        return int(res.json()["event_id"])

    def dividends(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM ledger_events WHERE event_type = 'DIVIDEND' ORDER BY id"
        ).fetchall()


@pytest.fixture
def book(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Book]:
    # The app's day is the one these dates were made from, even when midnight passes in between.
    monkeypatch.setattr("chavanni.core.clock.now_utc", lambda: NOW)
    cfg, conn = fresh_db(tmp_path)
    yield Book(cfg, conn)
    conn.close()


# --- Read --------------------------------------------------------------------------------------


def test_list_gives_every_row_with_its_coverage(book: Book) -> None:
    body = book.client.get(LIST).json()
    assert body["coverage"] == {
        "starts_on": (EX - timedelta(days=1)).isoformat(),
        "last_file_on": EX.isoformat(),
        "gaps": [],
    }
    rows = book.rows()
    assert set(rows) == {(book.acme, 1), (book.acme, 2), (book.beta, 1)}
    row = rows[book.beta, 1]
    assert re.fullmatch(r"p\d{12}", row.pop("pan_id"))
    assert row.pop("account_label")
    assert row == {
        "announcement_id": book.beta, "account_id": 1, "instrument_id": 2,
        "instrument_name": "Beta Ltd", "symbol": "BETA", "ex_date": EX.isoformat(),
        "record_date": EX.isoformat(), "raw_purpose": INTERIM, "units": "40",
        "amount_per_share": "2.5", "gross_amount": "100.00", "unknown_reason": None,
        "may_need_approval": False, "status": "not_recorded", "dismissed": False, "matches": [],
    }
    assert rows[book.acme, 1]["may_need_approval"] is True


def test_list_can_be_limited_to_one_person_and_never_shows_a_pan(book: Book) -> None:
    ids = {p["pan"]: p["pan_id"] for p in book.client.get("/api/meta").json()["pans"]}
    assert set(book.rows(pan_id=ids[SPOUSE])) == {(book.acme, 2)}
    assert book.client.get(LIST, params={"pan_id": "p000000000000"}).status_code == 404
    text = book.client.get(LIST).text + book.record(book.entry(book.acme, 9)).text
    assert PAN not in text and SPOUSE not in text


def test_an_empty_database_has_no_coverage(tmp_path: Path) -> None:
    client = client_with_own_connection(fresh_config(tmp_path))
    assert client.get(LIST).json() == {
        "coverage": {"starts_on": None, "last_file_on": None, "gaps": []}, "rows": [],
    }


def test_list_follows_new_files_announcements_and_dismissals(book: Book) -> None:
    assert len(book.rows()) == 3
    book.announce("BETA", BETA, FINAL, "3")
    assert len(book.rows()) == 4
    with write_tx(book.conn):
        book.conn.execute(
            "UPDATE dividend_announcements SET amount_per_share = NULL WHERE id = ?", (book.beta,)
        )
        book.conn.execute(
            "INSERT INTO dividend_announcement_files VALUES (?, 'bc.csv', 'https://example.com', '2026-01-01')",
            (TODAY.isoformat(),),
        )
    row = book.rows()[book.beta, 1]
    assert (row["gross_amount"], bool(row["unknown_reason"])) == (None, True)
    coverage = book.client.get(LIST).json()["coverage"]
    assert coverage["last_file_on"] == TODAY.isoformat()
    assert coverage["gaps"] == [{"after": EX.isoformat(), "before": TODAY.isoformat()}]


def test_list_follows_the_symbols_that_a_dividend_without_an_isin_is_found_by(book: Book) -> None:
    with write_tx(book.conn):
        book.conn.execute("UPDATE dividend_announcements SET isin = NULL WHERE id = ?", (book.acme,))
    assert (book.acme, 1) in book.rows()
    with write_tx(book.conn):
        book.conn.execute(
            "INSERT INTO nse_bhavcopy_isins (isin, symbol, trade_date) VALUES ('INE999Z01019', 'ACME', ?)",
            (TODAY.isoformat(),),
        )
    assert set(book.rows()) == {(book.beta, 1)}


@pytest.mark.parametrize("ticker", ["ACME", "acme.ns", "ACME.BO", "ACME-EQ", "ACME-BE"])
def test_list_follows_a_share_that_is_not_held_but_has_the_symbol(book: Book, ticker: str) -> None:
    with write_tx(book.conn):
        book.conn.execute("UPDATE dividend_announcements SET isin = NULL WHERE id = ?", (book.acme,))
    assert (book.acme, 1) in book.rows()
    with write_tx(book.conn):
        book.conn.execute(
            "INSERT INTO instruments (kind, isin, ticker, exchange, name) "
            "VALUES ('equity', 'INE333C01013', ?, 'NSE', 'Acme Other Ltd')",
            (ticker,),
        )
    assert set(book.rows()) == {(book.beta, 1)}  # Two shares have the symbol now


def test_every_route_needs_a_session(book: Book) -> None:
    book.client.cookies.clear()
    ref = {"announcement_id": book.acme, "account_id": 1}
    assert book.client.get(LIST).status_code == 401
    assert book.record(book.entry(book.acme)).status_code == 401
    for what in ("dismiss", "restore"):
        assert book.client.post(f"{LIST}/{what}", json=ref).status_code == 401
    assert book.dividends() == []


# --- Record ------------------------------------------------------------------------------------


def test_recorded_dividends_are_the_same_as_ones_added_by_hand(book: Book) -> None:
    res = book.record(
        book.entry(book.beta, gross_amount="100.00"), book.entry(book.acme, gross_amount="299.50")
    )
    assert res.status_code == 200, res.text
    book.add_by_hand("299.50")
    beta, acme, by_hand = book.dividends()
    assert res.json() == {"event_ids": [beta["id"], acme["id"]]}
    same = (
        "event_type", "account_id", "instrument_id", "trade_date", "settle_date", "quantity",
        "price", "amount", "fees", "currency", "source_kind",
    )
    assert [acme[c] for c in same] == [by_hand[c] for c in same]
    assert (beta["instrument_id"], beta["amount"]) == (2, "100.00")
    assert json.loads(acme["detail"])["announced_dividend"] == {
        "symbol": "ACME", "ex_date": EX.isoformat(), "record_date": EX.isoformat(), "raw_purpose": FINAL,
    }

    income = book.client.get("/api/income", params={"fy": indian_fy(RECEIVED)}).json()
    assert {e["event_id"]: e["amount"] for e in income["events"]} == {
        beta["id"]: "100.00", acme["id"]: "299.50", by_hand["id"]: "299.50",
    }
    rows = book.rows()
    assert rows[book.acme, 1]["status"] == rows[book.beta, 1]["status"] == "recorded"
    assert rows[book.acme, 2]["status"] == "not_recorded"
    assert rows[book.beta, 1]["matches"] == [{
        "event_id": beta["id"], "received_on": RECEIVED.isoformat(), "amount": "100.00", "account_id": 1,
    }]


def test_two_equal_dividends_on_one_day_can_be_added_together(book: Book) -> None:
    special = book.announce("ACME", ACME, SPECIAL, "3")
    res = book.record(book.entry(book.acme), book.entry(special))
    assert res.status_code == 200, res.text
    assert len(set(res.json()["event_ids"])) == 2
    rows = book.rows()
    assert rows[book.acme, 1]["status"] == rows[special, 1]["status"] == "recorded"


def test_a_retry_with_the_same_key_writes_nothing(book: Book) -> None:
    entries = [book.entry(book.beta), book.entry(book.acme)]
    first = book.record(*entries)
    assert first.status_code == 200, first.text
    again = book.record(*entries)
    confirmed = book.record(*[{**e, "confirmed_event_ids": [1]} for e in entries])
    assert again.json() == confirmed.json() == first.json()
    for change in ({"gross_amount": "301"}, {"instrument_id": 2}):
        changed = book.record(entries[0], {**entries[1], **change})
        assert changed.status_code == 400 and "different entry" in changed.json()["detail"]
    assert len(book.dividends()) == 2

    # Once one of them is deleted, the old key can't claim that it is saved.
    assert book.client.delete(f"/api/events/{first.json()['event_ids'][0]}").status_code == 200
    assert book.record(*entries).status_code == 409
    assert len(book.dividends()) == 2
    # The deleted one can be added again with a new key.
    assert book.rows()[book.beta, 1]["status"] == "not_recorded"
    assert book.record(entries[0], key="key-2").status_code == 200


def test_a_recorded_row_is_refused_and_nothing_in_the_batch_is_added(book: Book) -> None:
    event_id = book.add_by_hand("300")
    assert book.rows()[book.acme, 1]["status"] == "recorded"
    res = book.record(book.entry(book.beta), book.entry(book.acme, confirmed_event_ids=[event_id]))
    assert res.status_code == 409
    assert "Acme Ltd" in res.json()["detail"] and EX.isoformat() in res.json()["detail"]
    assert len(book.dividends()) == 1


def test_every_possible_match_must_be_confirmed(book: Book) -> None:
    first, second = book.add_by_hand("270"), book.add_by_hand("280")
    assert book.rows()[book.acme, 1]["status"] == "possibly_recorded"
    for seen in ([], [first], [second, 999]):  # The other one was added after the list was read
        res = book.record(book.entry(book.acme, confirmed_event_ids=seen))
        assert res.status_code == 409, res.text
        assert "Acme Ltd" in res.json()["detail"] and "confirm" in res.json()["detail"]
    assert len(book.dividends()) == 2
    res = book.record(book.entry(book.acme, confirmed_event_ids=[first, second, 999]))
    assert res.status_code == 200, res.text
    assert book.rows()[book.acme, 1]["status"] == "recorded"


@pytest.fixture
def pair(book: Book) -> Book:
    """Person 2 also has a broker account, which may settle into their demat account."""
    with write_tx(book.conn):
        book.conn.execute(
            "INSERT INTO accounts (id, kind, institution, external_id, owner_pan, created_at) "
            "VALUES (3, 'demat', 'Example Broking', 'A1', ?, '2026-01-01')",
            (SPOUSE,),
        )
        for account, kind, day, detail in (
            (3, "BUY", EX - timedelta(days=100), "{}"),
            (2, "OPENING_LOT", EX + timedelta(days=5),
             '{"demat_opening_balance": true, "acquired_known": false, "cost_known": false}'),
        ):
            book.conn.execute(
                "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, "
                "price, amount, source_kind, dedup_key, detail, created_at) "
                "VALUES (?, ?, 1, ?, '50', '10', '500', 'manual', ?, ?, '2026-01-01')",
                (kind, account, day.isoformat(), f"pair-{account}", detail),
            )
    assert {account for announcement, account in book.rows() if announcement == book.acme} == {1, 2, 3}
    return book


def test_two_rows_that_may_be_one_payment_are_not_added_together(pair: Book) -> None:
    res = pair.record(pair.entry(pair.beta), pair.entry(pair.acme, 2), pair.entry(pair.acme, 3))
    assert res.status_code == 409, res.text
    assert "same payment" in res.json()["detail"] and "Acme Ltd" in res.json()["detail"]
    assert pair.dividends() == []
    # Another person's row is not the same payment.
    assert pair.record(pair.entry(pair.acme, 1), pair.entry(pair.acme, 3)).status_code == 200


@pytest.mark.parametrize(("first", "second"), [(2, 3), (3, 2)])
def test_the_other_account_of_a_pair_must_be_confirmed(pair: Book, first: int, second: int) -> None:
    (event_id,) = pair.record(pair.entry(pair.acme, first)).json()["event_ids"]
    row = pair.rows()[pair.acme, second]
    assert (row["status"], [m["event_id"] for m in row["matches"]]) == ("possibly_recorded", [event_id])
    assert pair.record(pair.entry(pair.acme, second), key="key-2").status_code == 409
    assert len(pair.dividends()) == 1
    entry = pair.entry(pair.acme, second, confirmed_event_ids=[event_id])
    res = pair.record(entry, key="key-2")
    assert res.status_code == 200, res.text
    assert {pair.rows()[pair.acme, account]["status"] for account in (2, 3)} == {"recorded"}


def test_a_row_whose_share_changed_since_the_list_was_read_is_refused(book: Book) -> None:
    with write_tx(book.conn):
        book.conn.execute("UPDATE dividend_announcements SET isin = NULL WHERE id = ?", (book.acme,))
    assert book.rows()[book.acme, 1]["instrument_id"] == 1  # Found by its symbol
    stale = book.entry(book.acme)
    # A sync fills in the ISIN, which is of the other share that the account holds.
    store_dividend_rows(
        book.conn,
        [DividendRow("ACME", EX, EX, FINAL)],
        file_date=EX,
        isins={"ACME": frozenset({BETA})},
        source_file="bc.csv",
        source_url="https://example.com",
        read_in_full=True,
    )
    assert book.rows()[book.acme, 1]["instrument_id"] == 2
    res = book.record(book.entry(book.beta), stale)
    assert res.status_code == 409, res.text
    assert "Acme Ltd" in res.json()["detail"] and "Beta Ltd" in res.json()["detail"]
    assert book.dividends() == []

    res = book.record({**stale, "instrument_id": 2}, key="key-2")
    assert res.status_code == 200, res.text
    assert [d["instrument_id"] for d in book.dividends()] == [2]


def test_a_row_that_is_gone_is_not_found(book: Book) -> None:
    for announcement_id, account_id in ((999, 1), (book.acme, 999), (book.beta, 2)):
        res = book.record(book.entry(book.beta), book.entry(announcement_id, account_id))
        assert res.status_code == 404, res.text
    assert book.dividends() == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"received_on": (TODAY + timedelta(days=1)).isoformat()}, "after today"),
        ({"received_on": (EX - timedelta(days=1)).isoformat()}, "before the ex-date"),
        ({"received_on": ""}, "YYYY-MM-DD"),
        ({"received_on": "20261210"}, "YYYY-MM-DD"),
        ({"gross_amount": "0"}, "greater than zero"),
        ({"gross_amount": "-5"}, "negative"),
        ({"gross_amount": "1,000"}, "commas"),
        ({"gross_amount": "NaN"}, "finite"),
        ({"gross_amount": ""}, "gross amount"),
        ({"gross_amount": "0.001"}, "2 decimal places"),
        ({"gross_amount": "300.005"}, "2 decimal places"),
    ],
)
def test_a_wrong_date_or_amount_names_the_row_and_adds_nothing(
    book: Book, changes: dict[str, str], message: str
) -> None:
    res = book.record(book.entry(book.beta), book.entry(book.acme, **changes))
    assert res.status_code == 400, res.text
    detail = res.json()["detail"]
    assert message in detail and "Acme Ltd" in detail and EX.isoformat() in detail
    assert book.dividends() == []


def test_the_ex_date_and_today_are_allowed(book: Book) -> None:
    res = book.record(
        book.entry(book.beta, received_on=EX.isoformat()),
        book.entry(book.acme, received_on=TODAY.isoformat()),
    )
    assert res.status_code == 200, res.text


def test_empty_repeated_and_malformed_requests_are_refused(book: Book) -> None:
    assert book.record().status_code == 400
    assert book.record(book.entry(book.acme), book.entry(book.acme, gross_amount="1")).status_code == 400
    assert book.record(book.entry(book.acme), key=" ").status_code == 400
    assert book.record(book.entry(book.acme, gross_amount=300.0)).status_code == 422
    assert book.dividends() == []


def test_a_dividend_without_an_ex_date_can_be_added_from_its_record_date(book: Book) -> None:
    with write_tx(book.conn):
        book.conn.execute("UPDATE dividend_announcements SET ex_date = NULL WHERE id = ?", (book.acme,))
    row = book.rows()[book.acme, 1]
    assert (row["ex_date"], row["units"], bool(row["unknown_reason"])) == (None, None, True)
    early = book.record(book.entry(book.acme, received_on=(EX - timedelta(days=1)).isoformat()))
    assert early.status_code == 400 and "record date" in early.json()["detail"]
    assert book.record(book.entry(book.acme)).status_code == 200
    assert book.rows()[book.acme, 1]["status"] == "recorded"
    assert book.change("dismiss", book.acme).status_code == 204
    assert book.rows()[book.acme, 1]["dismissed"] is True


# --- Dismiss and restore -----------------------------------------------------------------------


def test_dismiss_and_restore_change_one_row_and_can_be_repeated(book: Book) -> None:
    for what, dismissed in (("dismiss", True), ("restore", False)):
        for _ in range(2):
            res = book.change(what, book.acme)
            assert (res.status_code, res.content) == (204, b"")
        assert {k: r["dismissed"] for k, r in book.rows().items()} == {
            (book.acme, 1): dismissed, (book.acme, 2): False, (book.beta, 1): False,
        }
        if dismissed:
            refused = book.record(book.entry(book.acme))
            assert refused.status_code == 409 and "dismissed" in refused.json()["detail"]
    assert book.record(book.entry(book.acme)).status_code == 200


@pytest.mark.parametrize("what", ["dismiss", "restore"])
def test_dismiss_and_restore_need_a_known_dividend_and_account(book: Book, what: str) -> None:
    assert book.change(what, 999).status_code == 404
    assert book.change(what, book.acme, 999).status_code == 404


def test_a_dismissal_stays_when_the_feed_is_read_again(book: Book) -> None:
    assert book.change("dismiss", book.acme).status_code == 204
    with write_tx(book.conn):
        book.conn.execute("DELETE FROM dividend_announcements")
    again = book.announce("ACME", ACME, FINAL, "3")
    assert again != book.acme
    assert book.rows()[again, 1]["dismissed"] is True


def test_a_row_dismissed_by_its_record_date_can_be_restored_once_it_has_an_ex_date(
    book: Book,
) -> None:
    with write_tx(book.conn):
        book.conn.execute("UPDATE dividend_announcements SET ex_date = NULL WHERE id = ?", (book.acme,))
    assert book.change("dismiss", book.acme).status_code == 204
    store_dividend_rows(
        book.conn,
        [DividendRow("ACME", EX, EX, FINAL)],
        file_date=EX,
        isins={"ACME": frozenset({ACME})},
        source_file="bc.csv",
        source_url="https://example.com",
        read_in_full=True,
    )
    (dated,) = [r for (_, account), r in book.rows().items() if r["symbol"] == "ACME" and account == 1]
    assert (dated["ex_date"], dated["dismissed"]) == (EX.isoformat(), True)
    # Dismissing the dated row as well leaves two saved dismissals; one restore clears both.
    assert book.change("dismiss", dated["announcement_id"]).status_code == 204
    assert book.change("restore", dated["announcement_id"]).status_code == 204
    assert book.rows()[dated["announcement_id"], 1]["dismissed"] is False
    assert book.conn.execute("SELECT count(*) FROM dismissed_dividends").fetchone()[0] == 0


# --- Storage -----------------------------------------------------------------------------------


def _with_files(archive: bytes, changes: dict[str, bytes | None]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = changes.get(name, src.read(name))
            if data is not None:
                dst.writestr(name, data)
    return out.getvalue()


def _import(tmp_path: Path, archive: bytes) -> tuple[Config, sqlite3.Connection]:
    cfg, conn = fresh_db(tmp_path)
    commit_import(conn, cfg, preview_import(conn, archive, "ledger.zip"), archive)
    return cfg, conn


def test_dismissals_and_links_survive_the_ledger_archive(book: Book, tmp_path: Path) -> None:
    assert book.record(book.entry(book.acme, gross_amount="250")).status_code == 200
    assert book.change("dismiss", book.beta).status_code == 204
    archive = export_ledger_archive(book.conn)
    cfg, conn = _import(tmp_path / "copy", archive)
    query = "SELECT * FROM dismissed_dividends"
    assert [tuple(r) for r in conn.execute(query)] == [tuple(r) for r in book.conn.execute(query)]
    # The announcements are public data and come back with the next sync.
    with write_tx(conn):
        for row in book.conn.execute("SELECT * FROM dividend_announcements").fetchall():
            conn.execute(f"INSERT INTO dividend_announcements VALUES ({','.join('?' * len(row))})", tuple(row))
    conn.close()
    rows = client_with_own_connection(cfg).get(LIST).json()["rows"]
    state = {(r["announcement_id"], r["account_id"]): (r["status"], r["dismissed"]) for r in rows}
    assert state == {
        (book.acme, 1): ("recorded", False),
        (book.acme, 2): ("not_recorded", False),
        (book.beta, 1): ("not_recorded", True),
    }


def test_older_archives_import_and_damaged_dismissals_are_refused(book: Book, tmp_path: Path) -> None:
    name = "dismissed_dividends.csv"
    book.change("dismiss", book.beta)
    archive = export_ledger_archive(book.conn)
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        manifest, text = zf.read("manifest.csv").decode(), zf.read(name).decode()
    without = _with_files(archive, {name: None})
    with pytest.raises(IngestionError, match=name):
        parse_ledger_export(without)
    head, values = manifest.splitlines()
    cells = values.split(",")
    cells[head.split(",").index("schema_version")] = "17"
    old = _with_files(without, {"manifest.csv": f"{head}\n{','.join(cells)}\n".encode()})
    _cfg, conn = _import(tmp_path / "old", old)
    assert conn.execute("SELECT count(*) FROM dismissed_dividends").fetchone()[0] == 0
    conn.close()

    header, line = text.splitlines()
    for bad, message in (
        ([line, line], "repeated"),
        ([line.replace("1,", "77,", 1)], "unknown account"),
        ([line.replace(EX.isoformat(), "soon")], "announced_for"),
    ):
        data = "\n".join([header, *bad, ""]).encode()
        with pytest.raises(IngestionError, match=message):
            parse_ledger_export(_with_files(archive, {name: data}))


def test_dismissals_survive_a_full_backup(book: Book, tmp_path: Path) -> None:
    assert book.change("dismiss", book.acme).status_code == 204
    backup, passphrase = tmp_path / "all.chavanni-backup", "made-up passphrase 381"
    create_full_backup_file(book.cfg, book.conn, passphrase, backup)
    fresh = Config.load(data_dir=tmp_path / "new" / "data", config_dir=tmp_path / "new" / "cfg")
    restore_full_backup(fresh, backup, passphrase)
    rows = client_with_own_connection(fresh).get(LIST).json()["rows"]
    assert {(r["announcement_id"], r["account_id"]) for r in rows if r["dismissed"]} == {(book.acme, 1)}


def test_upgrade_adds_the_table_and_keeps_the_announcements(book: Book) -> None:
    book.conn.execute("DROP TABLE dismissed_dividends")
    book.conn.execute("PRAGMA user_version = 17")
    migrate(book.cfg.db_path)
    conn = connect_rw(book.cfg.db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert conn.execute("SELECT count(*) FROM dividend_announcements").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM dismissed_dividends").fetchone()[0] == 0
    finally:
        conn.close()
    assert book.change("dismiss", book.acme).status_code == 204


def test_the_routes_use_the_sample_data_while_it_is_open(book: Book) -> None:
    res = book.client.post("/api/sample-data/enter")
    assert res.status_code == 200, res.text
    book.client.headers["X-Chavanni-Data-Mode"] = "sample"
    assert book.rows() == {}
    assert book.change("dismiss", book.acme).status_code == 404
    assert book.record(book.entry(book.acme)).status_code == 404
    assert book.conn.execute("SELECT count(*) FROM dismissed_dividends").fetchone()[0] == 0
    assert book.dividends() == []
