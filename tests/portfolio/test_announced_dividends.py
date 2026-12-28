"""Dividends announced on shares that were held: which rows show, their units, and their status."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.announced_dividends import (
    LINK_FIELD,
    AnnouncedDividend,
    announced_dividends,
    dividend_coverage,
    may_be_same_payment,
)
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.ledger.mutations import delete_events, edit_event
from tests.support.corporate_action_world import PAN_A, PAN_B, World

AS_OF = date(2026, 12, 20)
EX = "2026-06-10"
ISIN = "INE000A01012"
OPENING = {"demat_opening_balance": True, "acquired_known": False, "cost_known": False}


class DividendWorld(World):
    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path)
        self.acme = self.instrument(name="Acme Ltd", isin=ISIN)
        # The demat that broker account `acc_a` settles into.
        self.demat = self.account(PAN_A, "1208160011111111", "CDSL")

    def insert(self, table: str, **values: object) -> int:
        marks = ",".join("?" for _ in values)
        with write_tx(self.conn):
            cur = self.conn.execute(
                f"INSERT INTO {table} ({','.join(values)}) VALUES ({marks})",
                tuple(values.values()),
            )
        return int(cur.lastrowid or 0)

    def announce(
        self,
        ex: str | None = EX,
        amount: str | None = "3",
        *,
        purpose: str = "INTDIV - RS 3 PER SH",
        isin: str | None = ISIN,
        symbol: str = "ACME",
        record: str | None = None,
        last_file: str | None = None,
    ) -> int:
        seen = last_file or ex or record
        return self.insert(
            "dividend_announcements",
            symbol=symbol,
            isin=isin,
            ex_date=ex,
            record_date=record,
            raw_purpose=purpose,
            amount_per_share=amount,
            first_file_date=seen,
            last_file_date=seen,
        )

    def files(self, *days: str) -> None:
        for day in days:
            self.insert(
                "dividend_announcement_files",
                file_date=day,
                source_file="PR.zip",
                source_url="https://example.com",
                fetched_at="2026-12-20",
            )

    def balance(self, on: str, units: str) -> int:
        return self.event(self.demat, self.acme, "OPENING_LOT", on, units, "0", detail=OPENING)

    def snapshot(self, acc: int, on: str, units: str) -> None:
        file_id = self.insert(
            "import_files",
            sha256=f"sha-{acc}-{on}",
            filename="cas.pdf",
            parser_version="1",
            source_kind="cas_cdsl",
            imported_at="2026-12-01",
            status="committed",
        )
        self.insert(
            "statement_snapshots",
            import_file_id=file_id,
            account_id=acc,
            instrument_id=self.acme,
            as_of=on,
            reported_units=units,
            source_kind="cas_cdsl",
        )

    def dividend(self, on: str, amount: str, acc: int | None = None, **detail: object) -> int:
        return self.event(acc or self.acc_a, self.acme, "DIVIDEND", on, "0", amount, detail=detail)

    def rows(self, pan: str | None = None) -> list[AnnouncedDividend]:
        return announced_dividends(self.conn, load_ledger(self.conn, AS_OF), pan=pan)

    def row(self) -> AnnouncedDividend:
        rows = self.rows()
        assert len(rows) == 1, rows
        return rows[0]


@pytest.fixture
def world(tmp_path: Path) -> DividendWorld:
    return DividendWorld(tmp_path)


@pytest.fixture
def held(world: DividendWorld) -> DividendWorld:
    """100 shares bought long before a dividend of ₹3 a share: ₹300."""
    world.buy(world.acc_a, world.acme, "2026-01-05", "100", "10000")
    world.announce()
    return world


def _link(**changes: object) -> dict[str, object]:
    return {
        "symbol": "ACME",
        "ex_date": EX,
        "record_date": None,
        "raw_purpose": "INTDIV - RS 3 PER SH",
        **changes,
    }


# Units held the day before the ex-date


def test_units_are_those_held_the_day_before_the_ex_date(held: DividendWorld) -> None:
    held.buy(held.acc_a, held.acme, "2026-06-09", "20", "2000")  # counts
    held.buy(held.acc_a, held.acme, EX, "50", "5000")  # too late
    held.sell(held.acc_a, held.acme, EX, "30", "3000")  # sold without the dividend
    row = held.row()
    assert (row.units, row.amount_per_share, row.gross_amount) == (120, 3, 360)
    assert (row.account_id, row.owner_pan, row.instrument_id) == (held.acc_a, PAN_A, held.acme)
    assert row.instrument_name == "Acme Ltd"
    assert row.account_label == "Example Broking · A1"
    assert (row.unknown_reason, row.status, row.dismissed) == (None, "not_recorded", False)


def test_no_row_when_bought_after_or_sold_before_the_ex_date(world: DividendWorld) -> None:
    world.announce()
    world.buy(world.acc_a, world.acme, EX, "10", "1000")
    world.buy(world.acc_b, world.acme, "2026-01-05", "10", "1000")
    world.sell(world.acc_b, world.acme, "2026-06-09", "10", "1000")
    assert world.rows() == []


def test_gross_is_rounded_half_up_to_paise(world: DividendWorld) -> None:
    world.buy(world.acc_a, world.acme, "2026-01-05", "10", "1000")
    world.announce(amount="0.4545")  # 4.545
    assert world.row().gross_amount == Decimal("4.55")


@pytest.mark.parametrize(("kind", "ratio"), [("SPLIT", ("5", "1")), ("BONUS", ("1", "1"))])
def test_a_split_or_bonus_on_the_ex_date_does_not_change_the_units(
    held: DividendWorld, kind: str, ratio: tuple[str, str]
) -> None:
    held.action(held.acme, kind, EX, *ratio, allotment=EX if kind == "BONUS" else None)
    assert (held.row().units, held.row().gross_amount) == (100, 300)


def test_a_split_before_the_ex_date_changes_the_units(held: DividendWorld) -> None:
    held.action(held.acme, "SPLIT", "2026-06-09", "5", "1")
    assert (held.row().units, held.row().gross_amount) == (500, 1500)


def test_an_old_isin_finds_the_share_after_a_split_changed_it(held: DividendWorld) -> None:
    new = held.instrument(name="Acme Ltd New", isin="INE000A01020")
    held.action(held.acme, "SPLIT", EX, "2", "1")
    held.insert(
        "instrument_links",
        old_instrument_id=held.acme,
        new_instrument_id=new,
        old_isin=ISIN,
        new_isin="INE000A01020",
        changed_on=EX,
        source="manual",
        created_at="2026-06-10",
        moved_rows="{}",
    )
    row = held.row()
    assert (row.instrument_id, row.instrument_name, row.units) == (new, "Acme Ltd New", 100)


def test_shares_in_a_broker_and_its_demat_are_listed_once(world: DividendWorld) -> None:
    world.buy(world.acc_a, world.acme, "2026-01-05", "100", "10000")
    world.balance("2026-03-31", "100")
    world.announce()
    row = world.row()
    assert (row.account_id, row.units) == (world.acc_a, 100)


# Units the ledger can't vouch for


@pytest.mark.parametrize(("credited", "units"), [("2026-06-10", None), ("2026-06-09", 200)])
def test_bonus_shares_due_but_not_credited_leave_the_units_unknown(
    held: DividendWorld, credited: str, units: int | None
) -> None:
    held.action(held.acme, "BONUS", "2026-06-08", "1", "1", allotment=credited)
    row = held.row()
    assert row.units == units
    assert row.unknown_reason == (
        None
        if units
        else "Bonus shares were due but not credited yet on 9 Jun 2026, "
        "so the units that count aren't known."
    )


def test_a_statement_balance_after_the_ex_date_leaves_the_units_unknown(
    world: DividendWorld,
) -> None:
    world.announce()
    world.balance("2026-06-30", "100")
    row = world.row()
    assert (row.units, row.gross_amount, row.amount_per_share) == (None, None, 3)
    assert row.unknown_reason == (
        "The balance of 30 Jun 2026 has units that no earlier record explains, "
        "so the units held before the ex-date aren't known."
    )


def test_a_statement_balance_from_the_day_before_is_enough(world: DividendWorld) -> None:
    world.announce()
    world.balance("2026-06-09", "100")
    assert (world.row().units, world.row().unknown_reason) == (100, None)


def test_a_later_balance_with_more_units_puts_the_earlier_ones_in_doubt(
    world: DividendWorld,
) -> None:
    world.balance("2026-03-31", "100")
    world.announce()
    world.balance("2026-08-31", "150")
    assert (world.row().account_id, world.row().units) == (world.demat, None)


def test_units_only_the_demat_shows_do_not_hide_what_the_broker_proves(
    held: DividendWorld,
) -> None:
    held.balance("2026-08-31", "150")
    assert {r.account_id: r.units for r in held.rows()} == {held.acc_a: 100, held.demat: None}


def test_a_balance_that_agrees_settles_the_units_before_it(held: DividendWorld) -> None:
    held.balance("2026-06-30", "100")
    held.balance("2026-08-31", "150")
    assert (held.row().units, held.row().unknown_reason) == (100, None)


@pytest.mark.parametrize(("bought", "shown"), [("2026-06-10", False), ("2026-06-09", True)])
def test_an_entered_purchase_date_says_if_a_balance_was_held(
    world: DividendWorld, bought: str, shown: bool
) -> None:
    world.announce()
    detail = {**OPENING, "acquired_known": True, "original_acq_date": bought}
    world.event(world.demat, world.acme, "OPENING_LOT", "2026-06-30", "100", "1", detail=detail)
    assert [row.units for row in world.rows()] == ([None] if shown else [])


def test_a_sale_with_no_purchase_from_the_ex_date_on_shows_unknown_units(
    world: DividendWorld,
) -> None:
    world.announce()
    world.sell(world.acc_a, world.acme, "2026-06-09", "10", "1000")
    assert world.rows() == []  # They were gone by the ex-date
    world.sell(world.acc_a, world.acme, EX, "10", "1000")
    assert world.row().units is None
    assert "10 Jun 2026 have no matching purchase" in (world.row().unknown_reason or "")


def test_a_statement_that_disagrees_leaves_the_units_unknown(held: DividendWorld) -> None:
    held.snapshot(held.demat, "2026-09-30", "60")
    assert held.row().units is None
    assert held.row().unknown_reason == (
        "Your records don't match the statement of 30 Sep 2026, "
        "so the units held before the ex-date aren't known."
    )


def test_a_statement_with_shares_missing_from_the_records_shows_a_row(
    world: DividendWorld,
) -> None:
    world.announce()
    world.snapshot(world.demat, "2026-09-30", "60")
    assert (world.row().account_id, world.row().units) == (world.demat, None)


def test_a_statement_that_agrees_keeps_the_units(held: DividendWorld) -> None:
    held.snapshot(held.demat, "2026-09-30", "100")
    assert held.row().units == 100


def test_an_unrecorded_split_before_the_ex_date_leaves_the_units_unknown(
    held: DividendWorld,
) -> None:
    held.insert(
        "corporate_action_feed",
        source="nse_pr_bc",
        isin=ISIN,
        symbol="ACME",
        ex_date="2026-05-04",
        event_category="split",
        raw_purpose="FVSPLT FRM RS 10 TO RS 2",
        exchange="NSE",
        trade_date="2026-05-04",
        source_file="PR.zip",
        source_url="https://example.com",
        fetched_at="2026-05-04",
    )
    assert held.row().units is None
    assert "split or bonus of 4 May 2026 isn't recorded" in (held.row().unknown_reason or "")


@pytest.mark.parametrize(
    ("narration", "units"), [("Market Purchase", None), ("Off Market Transfer", 100)]
)
def test_a_depository_trade_settling_on_the_ex_date_was_made_before_it(
    held: DividendWorld, narration: str, units: int | None
) -> None:
    detail = {"cdsl_depository_txn": True, "narration": narration}
    held.event(held.acc_a, held.acme, "TRANSFER_IN", EX, "20", "0", detail=detail)
    assert held.row().units == units


# Which announcements are listed


def test_no_ex_date_or_amount_is_said_in_the_row(held: DividendWorld) -> None:
    held.announce(None, "2", purpose="DIV - RS 2 PER SH", record="2026-07-10")
    held.announce("2026-08-10", None, purpose="DIV/SPDV - RS 2 & 1")
    unclear, undated, clear = held.rows()
    assert (unclear.units, unclear.amount_per_share, unclear.gross_amount) == (100, None, None)
    assert unclear.unknown_reason == "NSE's words don't give a clear amount per share."
    assert (undated.units, undated.amount_per_share, undated.gross_amount) == (None, 2, None)
    assert "no ex-date" in (undated.unknown_reason or "")
    assert (clear.gross_amount, clear.unknown_reason) == (300, None)


def test_an_undated_dividend_is_listed_only_when_held_before_the_record_date(
    world: DividendWorld,
) -> None:
    world.announce(None, record="2026-07-10")
    world.buy(world.acc_a, world.acme, "2026-07-09", "10", "1000")
    world.buy(world.acc_b, world.acme, "2026-07-10", "10", "1000")
    assert [row.account_id for row in world.rows()] == [world.acc_a]


def test_a_dividend_is_listed_from_its_ex_date(held: DividendWorld) -> None:
    held.announce(AS_OF.isoformat(), purpose="TODAY DIV")
    held.announce((AS_OF + timedelta(days=1)).isoformat(), purpose="TOMORROW DIV")
    assert [row.raw_purpose for row in held.rows()] == ["TODAY DIV", "INTDIV - RS 3 PER SH"]


def test_a_withdrawn_dividend_is_hidden_unless_one_was_added_from_it(world: DividendWorld) -> None:
    world.buy(world.acc_a, world.acme, "2026-01-05", "100", "10000")
    world.announce(last_file="2026-06-08")
    world.files("2026-06-08", "2026-06-11")
    assert len(world.rows()) == 1  # A file after the ex-date no longer lists it
    world.files(EX)
    assert world.rows() == []
    world.dividend("2026-07-01", "300", **{LINK_FIELD: _link()})
    assert world.row().status == "recorded"


@pytest.mark.parametrize(
    ("kind", "isin"),
    [
        ("etf", "INF000A01012"),
        ("equity", "INE000C25017"),  # A REIT unit
        ("equity", "US0378331005"),
    ],
)
def test_only_indian_company_shares_are_listed(
    world: DividendWorld, kind: str, isin: str
) -> None:
    other = world.insert("instruments", kind=kind, isin=isin, name="Other")
    world.buy(world.acc_a, other, "2026-01-05", "100", "10000")
    world.announce(isin=isin)
    assert world.rows() == []


def test_the_symbol_is_used_only_when_the_isin_is_missing_and_one_share_fits(
    held: DividendWorld,
) -> None:
    with write_tx(held.conn):
        held.conn.execute("UPDATE instruments SET ticker = 'ACME' WHERE id = ?", (held.acme,))
        held.conn.execute("DELETE FROM dividend_announcements")
    held.announce(isin="INE000B01010")
    assert held.rows() == []  # Another company's ISIN
    held.announce("2026-06-11", isin=None)
    assert held.row().ex_date == date(2026, 6, 11)
    held.insert("instruments", kind="equity", isin="INE000B01010", name="Other", ticker="ACME")
    assert held.rows() == []


def test_the_symbol_matches_a_ticker_with_a_suffix_or_from_before_a_new_isin(
    held: DividendWorld,
) -> None:
    new = held.insert(
        "instruments", kind="equity", isin="INE000A01020", name="Acme New", ticker="ACMENEW"
    )
    held.insert(
        "instrument_links",
        old_instrument_id=held.acme,
        new_instrument_id=new,
        old_isin=ISIN,
        new_isin="INE000A01020",
        changed_on="2026-08-03",
        source="manual",
        created_at="2026-08-03",
        moved_rows="{}",
    )
    with write_tx(held.conn):
        held.conn.execute("UPDATE instruments SET ticker = 'ACME.NS' WHERE id = ?", (held.acme,))
        held.conn.execute("UPDATE dividend_announcements SET isin = NULL")
    assert held.row().instrument_id == new


def test_rows_are_newest_first_and_can_be_limited_to_a_pan(held: DividendWorld) -> None:
    held.buy(held.acc_b, held.acme, "2026-01-05", "10", "1000")
    held.announce("2026-08-10", purpose="DIV - RS 1 PER SH", amount="1")
    assert [(r.ex_date, r.account_id) for r in held.rows()] == [
        (date(2026, 8, 10), held.acc_a),
        (date(2026, 8, 10), held.acc_b),
        (date(2026, 6, 10), held.acc_a),
        (date(2026, 6, 10), held.acc_b),
    ]
    assert [r.gross_amount for r in held.rows(PAN_B)] == [10, 30]


@pytest.mark.parametrize(
    ("purpose", "may_need"),
    [
        ("INTDIV - RS 3 PER SH", False),
        ("INTERIM DIVIDEND - RS 3 PER SHARE", False),
        ("NTDIV - RE 1 PER SH", False),
        ("DIV - RS 3 PER SH", True),
        ("FINAL DIV - RS 3 PER SH", True),
        ("INTDIV - RS 3/DIV - RS 2", True),
        ("INTDVSPDVRS 7.50 & 86.50", True),
        ("FIN/INT DIV - RS 5", True),
    ],
)
def test_only_an_interim_dividend_needs_no_approval(
    held: DividendWorld, purpose: str, may_need: bool
) -> None:
    held.announce("2026-07-10", purpose=purpose)
    assert held.rows()[0].may_need_approval is may_need


def test_a_dismissal_belongs_to_one_account(held: DividendWorld) -> None:
    held.buy(held.acc_b, held.acme, "2026-01-05", "10", "1000")
    held.insert(
        "dismissed_dividends",
        account_id=held.acc_b,
        symbol="ACME",
        raw_purpose="INTDIV - RS 3 PER SH",
        announced_for=EX,
        dismissed_at="2026-12-01",
    )
    assert {r.account_id: r.dismissed for r in held.rows()} == {
        held.acc_a: False,
        held.acc_b: True,
    }


def test_a_dismissal_by_record_date_holds_once_nse_gives_the_ex_date(
    world: DividendWorld,
) -> None:
    world.buy(world.acc_a, world.acme, "2026-01-05", "100", "10000")
    world.announce(record="2026-06-11")
    world.insert(
        "dismissed_dividends",
        account_id=world.acc_a,
        symbol="ACME",
        raw_purpose="INTDIV - RS 3 PER SH",
        announced_for="record 2026-06-11",
        dismissed_at="2026-06-01",
    )
    assert world.row().dismissed


# Whether it is recorded


@pytest.mark.parametrize(
    ("received", "status"),
    [
        ("2026-06-09", "not_recorded"),
        ("2026-06-10", "recorded"),
        ("2026-09-08", "recorded"),  # 90 days after
        ("2026-09-09", "not_recorded"),
    ],
)
def test_an_exact_amount_within_90_days_is_recorded(
    held: DividendWorld, received: str, status: str
) -> None:
    event_id = held.dividend(received, "300.00")
    row = held.row()
    assert row.status == status
    assert [m.event_id for m in row.matches] == ([event_id] if status == "recorded" else [])


def test_another_amount_is_possibly_recorded(held: DividendWorld) -> None:
    held.dividend("2026-07-01", "270")
    (match,) = held.row().matches
    assert held.row().status == "possibly_recorded"
    assert (match.received_on, match.amount, match.account_id) == (
        date(2026, 7, 1),
        270,
        held.acc_a,
    )


def test_any_dividend_is_only_possible_when_the_gross_is_unknown(world: DividendWorld) -> None:
    world.buy(world.acc_a, world.acme, "2026-01-05", "100", "10000")
    world.announce(amount=None)
    world.dividend("2026-07-01", "300")
    assert world.row().status == "possibly_recorded"


def test_two_exact_dividends_for_one_row_are_only_possible(held: DividendWorld) -> None:
    held.dividend("2026-07-01", "300")
    held.dividend("2026-07-02", "300")
    assert (held.row().status, len(held.row().matches)) == ("possibly_recorded", 2)


def test_one_dividend_that_fits_two_rows_records_neither(held: DividendWorld) -> None:
    held.announce("2026-06-20")
    held.dividend("2026-07-01", "300")
    assert [r.status for r in held.rows()] == ["possibly_recorded"] * 2


def test_a_dividend_that_records_one_row_is_not_a_match_for_another(held: DividendWorld) -> None:
    held.announce("2026-06-20", "8", purpose="SPLDIV - RS 8 PER SH")
    held.dividend("2026-07-01", "300")
    assert [(r.gross_amount, r.status) for r in held.rows()] == [
        (800, "not_recorded"),
        (300, "recorded"),
    ]


@pytest.mark.parametrize("brokers", [1, 2])  # With two, the demat of each isn't known
def test_a_dividend_in_the_linked_demat_is_only_possible(held: DividendWorld, brokers: int) -> None:
    if brokers == 2:
        held.account(PAN_A, "A2")
    held.dividend("2026-07-01", "300", acc=held.acc_b)  # Another person's
    assert held.row().status == "not_recorded"
    held.dividend("2026-07-01", "300", acc=held.demat)
    assert (held.row().account_id, held.row().status) == (held.acc_a, "possibly_recorded")
    assert [m.account_id for m in held.row().matches] == [held.demat]


def test_a_dividend_added_from_a_row_records_only_that_row(held: DividendWorld) -> None:
    held.announce("2026-06-20")
    # Neither the amount nor the date would match.
    held.dividend("2026-12-01", "270", **{LINK_FIELD: _link(ex_date="2026-06-20")})
    assert [r.status for r in held.rows()] == ["recorded", "not_recorded"]
    # Its amount and date fit the other row, but it belongs to this one.
    held.dividend("2026-07-01", "300", **{LINK_FIELD: _link(ex_date="2026-06-20")})
    assert [r.status for r in held.rows()] == ["recorded", "not_recorded"]


def test_a_link_by_record_date_holds_once_nse_gives_the_ex_date(world: DividendWorld) -> None:
    world.buy(world.acc_a, world.acme, "2026-01-05", "100", "10000")
    world.announce(record="2026-06-11")
    link = _link(ex_date=None, record_date="2026-06-11")
    world.dividend("2026-07-01", "250", **{LINK_FIELD: link})
    assert world.row().status == "recorded"


def test_an_edit_keeps_the_link_and_a_deletion_ends_it(held: DividendWorld) -> None:
    event_id = held.dividend("2026-07-01", "300", **{LINK_FIELD: _link()})
    edited = edit_event(held.conn, event_id, amount="250", trade_date="2026-12-01")
    assert held.row().status == "recorded"
    assert [m.event_id for m in held.row().matches] == [edited["id"]]
    delete_events(held.conn, [int(str(edited["id"]))])
    assert (held.row().status, held.row().matches) == ("not_recorded", ())


def test_changing_the_type_of_a_linked_dividend_ends_the_link(held: DividendWorld) -> None:
    event_id = held.dividend("2026-07-01", "300", **{LINK_FIELD: _link()})
    edit_event(held.conn, event_id, event_type="BUY", quantity="3", price="100")
    assert (held.row().status, held.row().matches) == ("not_recorded", ())


@pytest.mark.parametrize("old_row_kept", [True, False])
def test_a_dividend_added_before_nse_changed_the_row_may_record_the_new_one(
    world: DividendWorld, old_row_kept: bool
) -> None:
    world.buy(world.acc_a, world.acme, "2026-01-05", "100", "10000")
    if old_row_kept:
        world.announce(last_file="2026-06-08")
        world.files("2026-06-09")
    world.announce("2026-06-11")
    # The amount fits the new row exactly, which still isn't proof.
    event_id = world.dividend("2026-07-01", "300", **{LINK_FIELD: _link()})
    new, *old = world.rows()
    assert (new.ex_date, new.status) == (date(2026, 6, 11), "possibly_recorded")
    assert [m.event_id for m in new.matches] == [event_id]
    assert [r.status for r in old] == (["recorded"] if old_row_kept else [])


def test_a_changed_link_is_no_match_after_90_days_or_for_another_person(
    held: DividendWorld,
) -> None:
    gone = {LINK_FIELD: _link(ex_date="2026-06-08")}
    held.dividend("2026-09-09", "300", **gone)
    held.dividend("2026-09-09", "300", acc=held.demat, **gone)
    held.dividend("2026-07-01", "300", acc=held.acc_b, **gone)
    assert held.row().status == "not_recorded"


def test_a_changed_link_in_the_linked_demat_may_record_the_new_row(held: DividendWorld) -> None:
    gone = {LINK_FIELD: _link(ex_date="2026-06-08")}
    event_id = held.dividend("2026-09-08", "300", acc=held.demat, **gone)  # 90 days after
    assert held.row().status == "possibly_recorded"
    assert [m.event_id for m in held.row().matches] == [event_id]


@pytest.fixture
def split_holding(held: DividendWorld) -> DividendWorld:
    """The broker proves 100 shares (₹300), and its demat may have held more on the day."""
    held.balance("2026-08-31", "150")
    return held


def _status(world: DividendWorld) -> dict[int, tuple[str, list[int]]]:
    return {r.account_id: (r.status, [m.event_id for m in r.matches]) for r in world.rows()}


@pytest.mark.parametrize("linked", [True, False])
def test_a_dividend_on_the_demat_may_be_the_brokers_too(
    split_holding: DividendWorld, linked: bool
) -> None:
    world = split_holding
    detail = {LINK_FIELD: _link()} if linked else {}
    event_id = world.dividend("2026-07-01", "450", acc=world.demat, **detail)
    assert _status(world) == {
        world.acc_a: ("possibly_recorded", [event_id]),
        world.demat: ("recorded" if linked else "possibly_recorded", [event_id]),
    }


@pytest.mark.parametrize("linked", [True, False])
def test_a_dividend_on_the_broker_may_be_the_demats_too(
    split_holding: DividendWorld, linked: bool
) -> None:
    world = split_holding
    detail = {LINK_FIELD: _link()} if linked else {}
    event_id = world.dividend("2026-07-01", "300", **detail)
    assert _status(world) == {
        world.acc_a: ("recorded", [event_id]),
        world.demat: ("possibly_recorded", [event_id]),
    }


@pytest.mark.parametrize("linked", [True, False])
def test_the_linked_accounts_dividend_is_no_match_for_another_announcement(
    split_holding: DividendWorld, linked: bool
) -> None:
    world = split_holding
    world.announce("2026-06-20", "8", purpose="SPLDIV - RS 8 PER SH")
    world.dividend("2026-07-01", "300", **({LINK_FIELD: _link()} if linked else {}))
    assert [r.status for r in world.rows() if r.ex_date == date(2026, 6, 20)] == [
        "not_recorded",
        "not_recorded",
    ]


def test_a_linked_dividend_counts_in_the_other_account_whatever_its_date(
    split_holding: DividendWorld,
) -> None:
    world = split_holding
    event_id = world.dividend("2026-12-01", "300", **{LINK_FIELD: _link()})
    assert _status(world)[world.demat] == ("possibly_recorded", [event_id])


def test_rows_of_one_dividend_in_linked_accounts_may_be_the_same_payment(
    split_holding: DividendWorld,
) -> None:
    world = split_holding
    world.buy(world.acc_b, world.acme, "2026-01-05", "10", "1000")  # Another person's
    world.announce("2026-06-20")
    ledger = load_ledger(world.conn, AS_OF)
    rows = {(r.account_id, str(r.ex_date)): r for r in announced_dividends(world.conn, ledger)}
    broker, demat = rows[world.acc_a, EX], rows[world.demat, EX]
    assert may_be_same_payment(ledger, broker, demat)
    assert not may_be_same_payment(ledger, broker, broker)
    assert not may_be_same_payment(ledger, broker, rows[world.acc_b, EX])
    assert not may_be_same_payment(ledger, broker, rows[world.demat, "2026-06-20"])


# Coverage


def test_coverage_starts_with_the_first_file_and_names_the_gaps(world: DividendWorld) -> None:
    empty = dividend_coverage(world.conn)
    assert (empty.starts_on, empty.last_file_on, empty.gaps) == (None, None, ())
    world.files("2026-06-01", "2026-06-06", "2026-06-12", "2026-06-15")
    coverage = dividend_coverage(world.conn)
    assert (coverage.starts_on, coverage.last_file_on) == (date(2026, 6, 1), date(2026, 6, 15))
    # 5 days apart is a long weekend, 6 is a gap.
    assert coverage.gaps == ((date(2026, 6, 6), date(2026, 6, 12)),)
