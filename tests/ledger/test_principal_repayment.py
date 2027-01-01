"""A bond's issuer repaying part of the principal by cutting the face value of each unit."""

from __future__ import annotations

import io
import sqlite3
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.core import clock
from chavanni.core.analytics.returns import returns_left_out, twr_and_series
from chavanni.core.config import Config
from chavanni.core.extensions.corporate_action_proposer import run_corporate_action_proposer
from chavanni.core.ingest.models import IngestionError
from chavanni.core.ingest.pipeline import preview_import, reverse_import
from chavanni.core.ledger.engine import (
    compute_holdings,
    compute_reconcile,
    load_ledger,
    price_after,
    price_on,
    price_per_share_today,
    replay_lots,
)
from chavanni.core.ledger.quality import PRINCIPAL_REPAYMENT_UNMATCHED
from chavanni.core.ledger_export import export_ledger_archive
from chavanni.core.tax.gains import realized_gains
from tests.support.app import client_for, fresh_db, mcp_call
from tests.support.statement_import_helpers import CHAV_HEADER, demat_cas_model, import_file

D = Decimal
HDRS = {"Origin": "https://localhost"}
ME = "ABCDE1234F"
SPOUSE = "FGHIJ5678K"
BOND = "INE999A07012"
SHARE = "INE040A01034"


@pytest.fixture(autouse=True)
def _pin_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "now_utc", lambda: datetime(2026, 12, 20, 6, 0, tzinfo=UTC))


@dataclass
class Book:
    cfg: Config
    conn: sqlite3.Connection
    client: TestClient

    def post(self, event_type: str, on: str, **fields: object):
        body: dict[str, object] = {
            "pan": ME,
            "kind": "equity",
            "isin": BOND,
            "name": "Test NCD 2028",
            "account_institution": "Zerodha",
            "event_type": event_type,
            "trade_date": on,
            "quantity": "1",
            "price": "1",
            "fees": "0",
            **fields,
        }
        return self.client.post("/api/manual-events", json=body, headers=HDRS)

    def add(self, event_type: str, on: str, **fields: object) -> int:
        r = self.post(event_type, on, **fields)
        assert r.status_code == 200, r.text
        return int(r.json()["event_id"])

    def trade(self, event_type: str, on: str, units: str, price: str, **fields: object) -> int:
        amount = str(D(units) * D(price))
        return self.add(event_type, on, quantity=units, price=price, amount=amount, **fields)

    def buy(self, on: str, units: str, price: str, **fields: object) -> int:
        return self.trade("BUY", on, units, price, **fields)

    def repay(self, on: str, amount: str, before: str, after: str, **fields: object) -> int:
        return self.add("PRINCIPAL_REPAYMENT", on, **_repayment(amount, before, after), **fields)

    def refused(self, on: str, amount: str, before: str, after: str, **fields: object) -> str:
        r = self.post("PRINCIPAL_REPAYMENT", on, **{**_repayment(amount, before, after), **fields})
        assert r.status_code == 400, r.text
        return str(r.json()["detail"])

    def edit(self, event_id: int, **fields: object):
        return self.client.patch(f"/api/events/{event_id}", json=fields, headers=HDRS)

    def delete(self, event_id: int) -> None:
        r = self.client.delete(f"/api/events/{event_id}", headers=HDRS)
        assert r.status_code == 200, r.text

    def price(self, on: str, price: str, prev_close: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO prices (instrument_id, as_of, source, price, prev_close, currency) "
            "VALUES (?, ?, 'bse', ?, ?, 'INR')",
            (self.bond_id, on, price, prev_close),
        )
        self.conn.commit()

    def steady_share(self) -> None:
        """Another holding, worth 10,000 throughout."""
        self.buy("2023-05-10", "10", "1000", isin=SHARE, name="HDFC Bank")
        self.conn.execute(
            "INSERT INTO prices (instrument_id, as_of, source, price, currency) "
            "SELECT id, '2025-05-30', 'nse', '1000', 'INR' FROM instruments WHERE isin = ?",
            (SHARE,),
        )
        self.conn.commit()

    @property
    def bond_id(self) -> int:
        return int(
            self.conn.execute("SELECT id FROM instruments WHERE isin = ?", (BOND,)).fetchone()[0]
        )

    @property
    def ledger(self):
        return load_ledger(self.conn)

    def lots(self) -> list[tuple[str, Decimal, Decimal, Decimal]]:
        """Purchase date, units, cost and charges of every lot still held."""
        return sorted(
            (
                lot.acq_date.isoformat(),
                lot.remaining_units,
                lot.remaining_cost.quantize(D("0.01")),
                lot.remaining_fees.quantize(D("0.01")),
            )
            for lot in replay_lots(self.ledger).open_lots
            if lot.remaining_units > 0
        )

    def by_hand(self, fy: str, pan: str = ME) -> list[tuple[Decimal | None, ...]]:
        """Cost, money received and gain of each row the tax report leaves to the person."""
        report = realized_gains(self.ledger, fy, pan)
        assert not report.rows
        return [
            (row.actual_cost, row.sale_consideration, row.gain) for row in report.incomplete_rows
        ]

    def left_out(self, pan: str) -> tuple[str, ...]:
        return tuple(returns_left_out(self.ledger, pan=pan).reasons.get(self.bond_id, ()))


def _repayment(amount: str, before: str, after: str) -> dict[str, str]:
    return {"amount": amount, "face_value_before": before, "face_value_after": after}


@pytest.fixture
def book(tmp_path: Path) -> Iterator[Book]:
    cfg, conn = fresh_db(tmp_path)
    yield Book(cfg, conn, client_for(cfg, conn))
    conn.close()


def test_cost_and_charges_fall_with_the_face_value_and_tax_is_left_to_the_person(
    book: Book,
) -> None:
    # Bought below its face value, so the cash alone would not say how much of the cost is repaid.
    book.buy("2023-05-10", "1", "950", fees="10")
    book.repay("2025-06-02", "500", "1000", "500")

    assert book.lots() == [("2023-05-10", D("1"), D("475.00"), D("5.00"))]
    assert book.by_hand("2025-26") == [(D("480.00"), D("500.00"), D("20.00"))]
    [row] = realized_gains(book.ledger, "2025-26", ME).incomplete_rows
    assert (row.sell_date, row.units, row.acq_date) == (date(2025, 6, 2), D("1"), None)
    assert row.unsupported and "work it out by hand" in str(row.unsupported_note)
    assert book.by_hand("2026-27") == []


def test_lots_partial_sales_and_repeated_repayments(book: Book) -> None:
    book.buy("2022-01-10", "10", "900")
    book.buy("2023-02-10", "10", "1000")
    book.repay("2023-06-01", "8000", "1000", "600")
    assert book.lots() == [
        ("2022-01-10", D("10"), D("5400.00"), D("0.00")),
        ("2023-02-10", D("10"), D("6000.00"), D("0.00")),
    ]
    book.trade("SELL", "2024-01-05", "5", "610")
    book.repay("2024-06-03", "4500", "600", "300")
    book.buy("2024-06-03", "1", "300")

    # The five units left of the first purchase cost 2,700 before the second cut.
    assert book.lots() == [
        ("2022-01-10", D("5"), D("1350.00"), D("0.00")),
        ("2023-02-10", D("10"), D("3000.00"), D("0.00")),
        ("2024-06-03", D("1"), D("300.00"), D("0.00")),
    ]
    # 2023-24 has the first repayment and the sale of five units of the first purchase.
    assert book.by_hand("2023-24") == [
        (D("7600.00"), D("8000.00"), D("400.00")),
        (D("2700.00"), D("3050.00"), D("350.00")),
    ]
    assert book.by_hand("2024-25") == [(D("4350.00"), D("4500.00"), D("150.00"))]


def test_returns_and_prices_do_not_take_the_repayment_for_a_loss(book: Book) -> None:
    book.buy("2023-05-10", "10", "1000")
    book.repay("2025-06-02", "5000", "1000", "500")
    for on, price in (("2023-05-10", "1000"), ("2025-05-30", "1000"), ("2025-06-02", "500")):
        book.price(on, price)
    book.price("2026-12-18", "500", prev_close="500")

    ledger, bond = book.ledger, book.bond_id
    [holding] = compute_holdings(ledger, replay_lots(ledger))
    assert (holding.cost_basis, holding.market_value) == (D("5000"), D("5000"))
    assert (holding.unrealized_gain, holding.xirr_pct) == (D("0"), D("0.0"))
    series = twr_and_series(ledger, date(2024, 1, 1), date(2026, 12, 18))
    assert {point.twr_pct for point in series.points} == {D("0.0")}
    values = {point.as_of: point.portfolio_value for point in series.points}
    assert (values[date(2025, 5, 31)], values[date(2025, 6, 30)]) == (D("10000.00"), D("5000.00"))

    # An older price is restated for units held after the cut, a later one for units held before it.
    old = next(p for p in ledger.prices_by_inst[bond] if p.as_of == date(2025, 5, 30))
    assert price_per_share_today(ledger, old) == D("500")
    assert price_on(ledger, bond, date(2025, 6, 1)).price == D("1000")
    assert price_after(ledger, bond, date(2025, 5, 31)).price == D("1000")


def test_day_change_compares_the_price_with_the_face_value_left(book: Book) -> None:
    book.buy("2023-05-10", "10", "1000")
    book.repay("2026-12-18", "5000", "1000", "500")
    book.price("2026-12-17", "1000")
    # The exchange prints the close of the day before without adjusting it.
    book.price("2026-12-18", "505", prev_close="1000")
    ledger = book.ledger
    [holding] = compute_holdings(ledger, replay_lots(ledger))
    assert holding.day_change == D("50")


def test_a_price_that_halves_with_the_face_value_is_no_split(book: Book) -> None:
    book.buy("2023-05-10", "10", "1000")
    book.price("2025-05-30", "1000")
    book.price("2026-12-18", "500")
    book.conn.execute(
        """
        INSERT INTO corporate_action_feed (
            source, exchange, symbol, isin, trade_date, ex_date, raw_purpose, event_category, prev_close,
            close_price, scrip_code, detail_json, source_file, source_url, fetched_at
        ) VALUES ('bse_bhavcopy', 'BSE', 'TESTNCD', ?, '2025-06-02', '2025-06-02', 'BSE price ratio 2:1',
                  'price_ratio', '1000', '500', '900001',
                  '{"ratio_num": "2", "ratio_den": "1"}', 'bse.csv', 'https://example.com/bse.csv',
                  '2025-06-02T12:00:00+00:00')
        """,
        (BOND,),
    )
    book.conn.commit()
    assert [s.missing for s in book.ledger.listed_splits[book.bond_id]] == [2]

    book.repay("2025-06-02", "5000", "1000", "500")
    assert not book.ledger.listed_splits
    run = run_corporate_action_proposer(book.conn, as_of=date(2026, 12, 20))
    assert run["proposals_submitted"] == 0

    book.conn.execute(
        "UPDATE corporate_action_feed SET event_category = 'isin_change', new_isin = 'INE999A07020'"
    )
    book.conn.commit()
    run_corporate_action_proposer(book.conn, as_of=date(2026, 12, 20))
    [saved] = book.conn.execute("SELECT * FROM review_items").fetchall()
    assert "ISIN_CHANGE" in str(tuple(saved)) and "SPLIT" not in str(tuple(saved))


def test_units_between_two_own_accounts_when_the_face_value_falls(book: Book) -> None:
    book.buy("2023-05-10", "10", "950", account_institution="Broker A")
    book.trade("TRANSFER_OUT", "2025-06-01", "10", "0", account_institution="Broker A")
    book.trade("TRANSFER_IN", "2025-06-03", "10", "0", account_institution="Broker B")
    book.repay("2025-06-02", "5000", "1000", "500", account_institution="Broker B")
    book.price("2026-12-18", "500")

    assert book.lots() == [("2023-05-10", D("10"), D("4750.00"), D("0.00"))]
    assert book.by_hand("2025-26") == [(D("4750.00"), D("5000.00"), D("250.00"))]
    assert book.left_out(ME) == ()


def test_an_opening_balance_dated_back_before_the_repayment(book: Book) -> None:
    opening = book.trade("OPENING_LOT", "2026-01-31", "10", "950")
    refusal = book.refused("2025-06-02", "5000", "1000", "500")
    assert "No units of this bond were held before 2025-06-02" in refusal
    assert "enter the purchase date" in refusal

    assert book.edit(opening, acquired_on="2023-05-10").status_code == 200
    book.repay("2025-06-02", "5000", "1000", "500")
    # The cost entered is what was paid in 2023, so the repaid half comes out of it.
    assert book.lots() == [("2023-05-10", D("10"), D("4750.00"), D("0.00"))]
    assert book.by_hand("2025-26") == [(D("4750.00"), D("5000.00"), D("250.00"))]
    # The repayment came before the units show up in the account, which is no gain either.
    book.price("2025-06-02", "500")
    book.price("2026-12-18", "500")
    alone = twr_and_series(book.ledger, date(2023, 5, 1), date(2026, 12, 18))
    assert alone.twr_pct == D("0.0")
    assert alone.points[0].as_of == date(2026, 1, 31)
    # Nor beside another holding, also for a period that ends before the units show up.
    book.steady_share()
    for end in (date(2025, 12, 31), date(2026, 12, 18)):
        assert twr_and_series(book.ledger, date(2023, 5, 1), end).twr_pct == D("0.0")


def test_every_holder_needs_their_own_repayment_and_the_cost_falls_once(book: Book) -> None:
    book.buy("2023-05-10", "10", "1000")
    book.buy("2023-07-10", "4", "1000", pan=SPOUSE)
    book.repay("2025-06-02", "5000", "1000", "500")
    book.price("2026-12-18", "500")

    halved = [
        ("2023-05-10", D("10"), D("5000.00"), D("0.00")),
        ("2023-07-10", D("4"), D("2000.00"), D("0.00")),
    ]
    assert book.lots() == halved
    assert book.left_out(ME) == ()
    assert book.left_out(SPOUSE) == (PRINCIPAL_REPAYMENT_UNMATCHED,)
    pans = book.client.get("/api/meta").json()["pans"]
    [theirs] = [p["pan_id"] for p in pans if p["pan_id"] != pans[0]["pan_id"]]
    overview = book.client.get("/api/overview", params={"pan_id": theirs}).text
    assert "leave out 1 bond with a principal repayment that doesn't match" in overview
    assert "sale or transfer out whose price" not in overview
    # The cost fell for them too, so the money they had back is unknown rather than nil.
    assert book.by_hand("2025-26", SPOUSE) == [(D("2000.00"), None, None)]

    theirs = book.repay("2025-06-02", "2000", "1000", "500", pan=SPOUSE)
    assert book.lots() == halved
    assert book.left_out(SPOUSE) == ()
    assert book.by_hand("2025-26", SPOUSE) == [(D("2000.00"), D("2000.00"), D("0.00"))]

    book.delete(theirs)
    assert book.left_out(SPOUSE) == (PRINCIPAL_REPAYMENT_UNMATCHED,)


def test_a_replaced_accounts_repayment_does_not_count(book: Book) -> None:
    for broker in ("Old Broker", "New Broker"):
        book.buy("2023-05-10", "10", "1000", account_institution=broker)
    book.repay("2025-06-02", "10000", "1000", "500", account_institution="Old Broker")
    ids = dict(book.conn.execute("SELECT institution, id FROM accounts").fetchall())
    book.conn.execute(
        "UPDATE accounts SET status = 'superseded', superseded_by = ? WHERE id = ?",
        (ids["New Broker"], ids["Old Broker"]),
    )
    book.conn.commit()
    assert book.lots() == [("2023-05-10", D("10"), D("10000.00"), D("0.00"))]
    assert book.by_hand("2025-26") == []


def test_one_persons_accounts_make_one_tax_row(book: Book) -> None:
    book.buy("2023-05-10", "10", "1000", account_institution="Broker A")
    book.buy("2023-05-10", "4", "900", account_institution="Broker B")
    book.price("2026-12-18", "500")
    book.repay("2025-06-02", "5000", "1000", "500", account_institution="Broker A")
    # Broker B's four units had 2,000 back as well, so 5,000 is not all the money.
    assert book.by_hand("2025-26") == [(D("6800.00"), D("5000.00"), None)]
    assert book.left_out(ME) == (PRINCIPAL_REPAYMENT_UNMATCHED,)
    book.repay("2025-06-02", "2000", "1000", "500", account_institution="Broker B")
    assert book.left_out(ME) == ()
    assert book.by_hand("2025-26") == [(D("6800.00"), D("7000.00"), D("200.00"))]


def test_a_repayment_without_its_purchase_keeps_the_money_and_shows_no_cost(book: Book) -> None:
    purchase = book.buy("2023-05-10", "10", "1000")
    book.repay("2025-06-02", "5000", "1000", "500")
    book.delete(purchase)
    assert book.by_hand("2025-26") == [(None, D("5000.00"), None)]
    assert book.left_out(ME) == (PRINCIPAL_REPAYMENT_UNMATCHED,)


@pytest.mark.parametrize(
    ("amount", "before", "after", "fields", "message"),
    [
        ("5000", "1000", "500", {"isin": SHARE, "name": "HDFC Bank"}, "bond or debenture"),
        ("5000", "1000", "500", {"isin": None, "kind": "custom"}, "bond or debenture"),
        ("5000", "1000", "500", {"isin": "INE999A03011", "name": "Preference"}, "bond or debenture"),
        ("5000", "1000", "500", {"isin": "INE999A13010", "name": "Warrant"}, "bond or debenture"),
        ("5000", "1000", "500", {"isin": "INE999A0701X", "name": "Bad code"}, "bond or debenture"),
        ("5000", "1000", "0", {}, "record a sale of the units instead"),
        ("5000", "500", "500", {}, "must be lower than"),
        ("5000", "", "500", {}, "before and after"),
        ("0", "1000", "500", {}, "more than zero"),
        ("5000", "1000", "500", {"fees": "10"}, "no fees"),
        ("5000", "1000", "500", {"trade_date": "2023-05-10"}, "No units of this bond"),
    ],
)
def test_what_a_repayment_must_say(
    book: Book, amount: str, before: str, after: str, fields: dict[str, object], message: str
) -> None:
    book.buy("2023-05-10", "10", "1000")
    seen = book.conn.execute("SELECT count(*) FROM ledger_events").fetchone()[0]
    assert message in book.refused("2025-06-02", amount, before, after, **fields)
    assert book.conn.execute("SELECT count(*) FROM ledger_events").fetchone()[0] == seen


def test_the_holding_itself_needs_the_bonds_isin(book: Book) -> None:
    book.buy("2023-05-10", "10", "1000", isin=None, kind="custom", name="Loan to a friend")
    [loan] = book.ledger.instruments
    refusal = book.refused("2025-06-02", "5000", "1000", "500", kind="custom", existing_instrument_id=loan)
    assert "bond or debenture" in refusal
    assert book.lots() == [("2023-05-10", D("10"), D("10000.00"), D("0.00"))]


def test_repayments_and_the_last_sale_add_up_to_the_cost_paid(book: Book) -> None:
    book.buy("2023-05-10", "1", "950.01")
    book.repay("2025-06-02", "500", "1000", "500")
    book.trade("SELL", "2025-08-01", "1", "500")
    rows = book.by_hand("2025-26")
    assert sum((row[0] for row in rows), D("0")) == D("950.01")


def test_money_for_units_outside_the_accounts_that_day_is_no_gain(book: Book) -> None:
    book.steady_share()
    book.buy("2023-05-10", "10", "1000", account_institution="Broker A")
    book.trade("TRANSFER_OUT", "2025-06-01", "10", "0", account_institution="Broker A")
    book.trade("TRANSFER_IN", "2025-06-03", "10", "0", account_institution="Broker B")
    book.price("2025-05-30", "1000")
    book.price("2025-06-02", "500")
    book.repay("2025-06-02", "5000", "1000", "500", account_institution="Broker B")
    assert returns_left_out(book.ledger).reasons == {}
    assert twr_and_series(book.ledger, date(2023, 5, 1), date(2025, 6, 10)).twr_pct == D("0.0")


def test_face_values_belong_to_a_repayment_only(book: Book) -> None:
    r = book.post("INTEREST", "2025-06-02", amount="500", face_value_before="1000")
    assert r.status_code == 400 and "only to a principal repayment" in r.json()["detail"]


def test_repayments_of_one_bond_must_agree(book: Book) -> None:
    book.buy("2023-05-10", "10", "1000")
    book.buy("2023-05-10", "10", "1000", pan=SPOUSE)
    book.repay("2025-06-02", "4000", "1000", "600")
    assert "already has a principal repayment on 2025-06-02" in book.refused(
        "2025-06-02", "4000", "1000", "600"
    )
    # The same repayment a few days later, or with other face values, would cut the cost twice.
    for on, before, after in (
        ("2025-06-05", "1000", "600"),
        ("2025-06-02", "1000", "500"),
        ("2024-06-03", "1000", "500"),
    ):
        refusal = book.refused(on, "4000", before, after, pan=SPOUSE)
        assert "went from ₹1,000.00 to ₹600.00 on 2025-06-02" in refusal
    book.repay("2026-06-01", "3000", "600", "300", pan=SPOUSE)
    assert len(book.ledger.face_value_cuts[book.bond_id]) == 2


def test_editing_a_repayment(book: Book) -> None:
    book.buy("2023-05-10", "10", "1000")
    event = book.repay("2025-06-02", "5000", "1000", "500")
    rows = "SELECT count(*) FROM ledger_events"
    before = book.conn.execute(rows).fetchone()[0]
    same = book.edit(event, amount="5000.00", face_value_before="1000.0", face_value_after="500")
    assert same.status_code == 200 and same.json()["id"] == event
    assert book.conn.execute(rows).fetchone()[0] == before

    changed = book.edit(event, amount="6000", face_value_after="400")
    assert changed.status_code == 200, changed.text
    saved = changed.json()
    assert (saved["face_value_before"], saved["face_value_after"]) == ("1000.00", "400.00")
    assert book.lots()[0][2] == D("4000.00")
    refused = book.edit(saved["id"], trade_date="2023-05-01")
    assert refused.status_code == 400 and "No units of this bond" in refused.json()["detail"]
    assert book.lots()[0][2] == D("4000.00")

    interest = book.edit(saved["id"], event_type="INTEREST")
    assert interest.status_code == 200, interest.text
    assert interest.json()["face_value_before"] is None
    assert book.lots()[0][2] == D("10000.00")


def test_interest_and_repayments_are_offered_only_where_they_fit(book: Book) -> None:
    bond = book.add("DIVIDEND", "2025-01-10", amount="100")
    share = book.add("DIVIDEND", "2025-01-10", amount="100", isin=SHARE, name="HDFC Bank")
    custom = book.add("DIVIDEND", "2025-01-10", amount="100", isin=None, name="FD-like", kind="custom")
    assert book.edit(bond, event_type="INTEREST").json()["event_type"] == "INTEREST"
    assert book.edit(custom, event_type="INTEREST").json()["event_type"] == "INTEREST"
    refused = book.edit(share, event_type="INTEREST")
    assert refused.status_code == 400 and "not supported for equity" in refused.json()["detail"]


CSV = CHAV_HEADER.strip() + ",face_value_before,face_value_after\n"
CSV_ACCOUNT = f"Zerodha-1,{ME},equity,{BOND},,Test NCD 2028"
CSV_BUY = f"{CSV_ACCOUNT},BUY,2023-05-10,10,1000,10000,0,,\n"


def _csv_repayment(on: str, before: str, after: str) -> str:
    return f"{CSV_ACCOUNT},PRINCIPAL_REPAYMENT,{on},,,5000,0,{before},{after}\n"


def test_csv_and_archive_carry_the_face_values(book: Book, tmp_path: Path) -> None:
    raw = (CSV + CSV_BUY + _csv_repayment("2025-06-02", "1000", "500")).encode()
    import_file(book.conn, book.cfg, {"raw": raw, "name": "bond.csv"})
    lots = [("2023-05-10", D("10"), D("5000.00"), D("0.00"))]
    assert book.lots() == lots

    archive = export_ledger_archive(book.conn)
    cfg, conn = fresh_db(tmp_path / "restored")
    restored = Book(cfg, conn, client_for(cfg, conn))
    import_file(conn, cfg, {"raw": archive, "name": "ledger.zip"})
    assert restored.lots() == lots
    assert restored.by_hand("2025-26") == book.by_hand("2025-26")
    conn.close()

    # A corrected file doesn't change the saved row, and says so.
    again = (CSV + CSV_BUY + _csv_repayment("2025-06-02", "1000", "400")).encode()
    [_buy, repaid] = preview_import(book.conn, again, "bond-2.csv").diff_events
    assert repaid.status == "duplicate" and "face values in this file differ" in repaid.reason


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        (_csv_repayment("2025-06-02", "1000", ""), "before and after"),
        (
            _csv_repayment("2025-06-02", "1000", "500")
            + _csv_repayment("2025-06-05", "1000", "400"),
            "doesn't fit another repayment",
        ),
    ],
)
def test_csv_with_unusable_repayments_saves_nothing(book: Book, rows: str, message: str) -> None:
    with pytest.raises(IngestionError, match=message):
        import_file(book.conn, book.cfg, {"raw": (CSV + CSV_BUY + rows).encode(), "name": "b.csv"})
    assert book.conn.execute("SELECT count(*) FROM ledger_events").fetchone()[0] == 0


def test_a_restored_ledger_with_two_answers_for_one_day_cuts_the_cost_once(book: Book) -> None:
    book.buy("2023-05-10", "10", "1000")
    book.buy("2023-05-10", "10", "1000", pan=SPOUSE)
    book.repay("2025-06-02", "5000", "1000", "500")
    # Saving refuses this, so write the second row as a restore would.
    book.conn.execute(
        """
        INSERT INTO ledger_events (account_id, instrument_id, event_type, trade_date, quantity,
            price, amount, fees, source_kind, dedup_key, detail, created_at)
        SELECT (SELECT id FROM accounts WHERE owner_pan = ?), instrument_id, event_type,
            trade_date, quantity, price, '4000', fees, source_kind, 'second', ?, created_at
        FROM ledger_events WHERE event_type = 'PRINCIPAL_REPAYMENT'
        """,
        (SPOUSE, '{"face_value_before": "1000", "face_value_after": "600"}'),
    )
    book.conn.commit()
    assert [cost for _on, _units, cost, _fees in book.lots()] == [D("6000.00"), D("6000.00")]


def test_undoing_an_import_keeps_a_corrected_repayment(book: Book) -> None:
    raw = (CSV + CSV_BUY).encode()
    _prev, purchases = import_file(book.conn, book.cfg, {"raw": raw, "name": "bond.csv"})
    account = book.conn.execute("SELECT id FROM accounts").fetchone()[0]
    event = book.repay("2025-06-02", "5000", "1000", "500", account_id=account)
    assert book.edit(event, amount="6000", face_value_after="400").status_code == 200

    reverse_import(book.conn, purchases.import_file_id)
    [cut] = book.ledger.face_value_cuts[book.bond_id]
    assert (cut.before, cut.after) == (D("1000"), D("400"))
    assert book.by_hand("2025-26") == [(None, D("6000.00"), None)]
    import_file(book.conn, book.cfg, {"raw": raw, "name": "bond.csv"})
    assert book.lots() == [("2023-05-10", D("10"), D("4000.00"), D("0.00"))]


def test_a_statement_after_the_repayment_still_matches_the_units(book: Book) -> None:
    book.buy("2023-05-10", "10", "950")
    book.repay("2025-06-02", "5000", "1000", "500")
    cas = demat_cas_model("2025-07-31", [{"bonds": [(BOND, "Test NCD 2028", 10, 500)]}])
    import_file(book.conn, book.cfg, {"raw": b"%PDF-bond", "name": "cas.pdf", "cas": cas})
    [row] = compute_reconcile(book.ledger)
    assert (row.status, row.reported_units, row.computed_units) == ("match", D("10"), D("10"))
    assert [(on, units, cost) for on, units, cost, _fees in book.lots()] == [
        ("2023-05-10", D("10"), D("4750.00"))
    ]


def test_agents_and_the_tax_page_see_the_same_repayment(book: Book) -> None:
    book.buy("2023-05-10", "1", "950", fees="10")
    book.repay("2025-06-02", "500", "1000", "500")
    listed = mcp_call(book.cfg, "list_events", {"event_type": "PRINCIPAL_REPAYMENT"})
    [row] = listed["rows"]
    assert (row["face_value_before"], row["face_value_after"]) == ("1000", "500")
    pan_id = book.client.get("/api/meta").json()["pans"][0]["pan_id"]
    page = book.client.get("/api/gains", params={"fy": "2025-26", "pan_id": pan_id})
    assert page.status_code == 200, page.text
    [left] = page.json()["incomplete_rows"]
    assert (left["actual_cost"], left["sale_consideration"], left["gain"]) == (
        "480.00", "500.00", "20.00",
    )
    assert left["principal_repayment"] is True
    pack = book.client.get("/api/tax-pack.zip", params={"fy": "2025-26", "pan_id": pan_id})
    with zipfile.ZipFile(io.BytesIO(pack.content)) as zf:
        in_pack = zf.read("sales_left_out.csv").decode()
    assert "480.00,20.00" in in_pack
    assert "no units were sold" in in_pack
