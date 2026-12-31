"""EPFO member passbook PDFs: reading them, and what several of them add up to (issue #4)."""

from __future__ import annotations

import itertools
import json
from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.ingest.models import IngestionError
from chavanni.core.ingest.parsers import detect, parse
from chavanni.core.ingest.pipeline import commit_import, preview_import, reverse_import
from chavanni.core.ledger.engine import load_ledger, replay_lots
from chavanni.core.ledger.epf_passbook import PASSBOOK_KEY
from chavanni.core.source_files.model import VERIFIED
from chavanni.core.source_files.pdf_pages import draw_page
from chavanni.core.source_files.refs import _event
from chavanni.core.source_files.verify import verify
from tests.support.app import fresh_db
from tests.support.epfo_pdf_builder import (
    HOLDER,
    NEW_JOB,
    OLD_JOB,
    UAN,
    Entry,
    build_passbook,
    contribution,
    debit,
    transfer_in,
    transferred_interest,
)

PAN = "ABCDE1234F"
OTHER_PAN = "FGHIJ5678K"
D = Decimal

OLD_23 = build_passbook(
    2023,
    [contribution("Apr-2023", "01-05-2023", 1800, 550), contribution("May-2023", "01-06-2023", 1800, 550)],
    opening=(10000, 5000, 900),
    interest=(1000, 500, 0),
)
OLD_24 = build_passbook(
    2024,
    [debit("Jun-2024", "10-07-2024", 14900, 6700, "Claim Against - PARA 57(1)")],
    opening=(14600, 6600, 3400),
    interest=(300, 100, 0),
)
NEW_24 = build_passbook(
    2024,
    [
        contribution("Apr-2024", "01-05-2024", 1800, 550),
        transfer_in("Jun-2024", "01-08-2024", 14600, 6600),
        transfer_in("Feb-2025", "01-03-2025", 300, 100),
    ],
    member=NEW_JOB,
    interest=(900, 400, 0),
)
NEW_25 = build_passbook(
    2025,
    [
        contribution("Apr-2025", "01-05-2025", 1800, 550),
        debit("May-2025", "04-06-2025", 5000, 2000, "Partial Withdrawal"),
    ],
    member=NEW_JOB,
    opening=(17600, 7650, 1250),
)
NEW_25_CLOSING = D(14400 + 6200)
FILES = {"old23": OLD_23, "old24": OLD_24, "new24": NEW_24, "new25": NEW_25}


def read(raw: bytes):
    return parse(detect(raw, "anything.pdf"), raw, "anything.pdf")


def add(conn, cfg, raw: bytes, *, pan: str = PAN, answers: dict[int, str] | None = None):
    prev = preview_import(conn, raw, "passbook.pdf")
    account = prev.unconfirmed_accounts[0]
    chosen = {account.account_key: pan} if account.needs_confirmation or account.owner_choice_required else None
    if chosen:
        prev = preview_import(conn, raw, "passbook.pdf", pan_confirmations=chosen)
    commit_import(conn, cfg, prev, raw_bytes=raw, pan_confirmations=chosen, conflict_resolutions=answers)
    return prev


def epf_state(conn):
    ledger = load_ledger(conn, as_of=date(2026, 6, 30))
    (state,) = [
        s for (_, i), s in replay_lots(ledger).cash_balances.items() if ledger.instruments[i].kind == "epf"
    ]
    return ledger, state


def test_reads_rows_and_leaves_pension_out() -> None:
    stmt = read(NEW_24)
    assert stmt.source_kind == "epfo_passbook"
    assert [(e.event_type, e.trade_date.isoformat(), e.amount) for e in stmt.events] == [
        ("CONTRIBUTION", "2024-05-01", D(2350)),
        ("TRANSFER_IN", "2024-08-01", D(21200)),
        ("TRANSFER_IN", "2025-03-01", D(400)),
        ("INTEREST", "2025-03-31", D(1300)),
    ]
    account, = stmt.accounts
    assert (account.coverage_start, account.coverage_end) == (date(2024, 4, 1), date(2025, 3, 31))
    detail = stmt.events[0].detail
    assert (detail["employee_amount"], detail["employer_amount"]) == ("1800", "550")
    assert detail[PASSBOOK_KEY]["wage_month"] == "Apr-2024"
    assert stmt.warnings == stmt.info_notes
    assert "pension (EPS) column" in stmt.info_notes[-1] and HOLDER in stmt.info_notes[-1]


def test_uan_and_member_id_are_never_in_what_is_read() -> None:
    for raw in FILES.values():
        text = repr(read(raw))
        assert UAN not in text and OLD_JOB not in text and NEW_JOB not in text
        assert "******4321" in text


def test_wrapped_employer_and_second_page() -> None:
    months = ["Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb"]
    rows = [
        contribution(f"{m}-{2024 + (m in ('Jan', 'Feb'))}", f"02-{(i + 3) % 12 + 1:02d}-{2024 + (i > 8)}", 100 + i, 50)
        for i, m in enumerate(months)
    ]
    stmt = read(build_passbook(2024, rows, employer=("A VERY LONG MADE UP COMPANY NAME", "PRIVATE LIMITED"), rows_on_first_page=7))
    assert [e.amount for e in stmt.events] == [D(150 + i) for i in range(12)]
    assert stmt.events[0].detail[PASSBOOK_KEY]["employer"] == "A VERY LONG MADE UP COMPANY NAME PRIVATE LIMITED"


def test_a_long_description_stays_with_its_own_row() -> None:
    """Its first line is nearer to the figures of the one-line row above than to its own."""
    one_line = Entry("Jan-2025", "01-02-2025", "CR", ("Cont. for Due-Month 022025",), 1800, 550, 1250, 15000)
    stmt = read(build_passbook(
        2024,
        [one_line, transferred_interest("Feb-2025", "01-03-2025", 189, 58), one_line,
         transfer_in("Feb-2025", "01-03-2025", 3000, 900)],
        member=NEW_JOB,
    ))
    assert [(e.event_type, e.amount) for e in stmt.events] == [
        ("CONTRIBUTION", D(2350)), ("TRANSFER_IN", D(247)), ("CONTRIBUTION", D(2350)), ("TRANSFER_IN", D(3900)),
    ]
    assert {e.detail[PASSBOOK_KEY].get("source_label") for e in stmt.events} == {None, "AAAAA…0011"}


@pytest.mark.parametrize("order", list(itertools.permutations(FILES)))
def test_any_order_gives_the_newest_closing_balance(tmp_path, order) -> None:
    cfg, conn = fresh_db(tmp_path)
    for name in order:
        add(conn, cfg, FILES[name])
    ledger, state = epf_state(conn)
    assert state.balance == NEW_25_CLOSING
    # The first opening balance and the contributions; transfers are neither money in nor out.
    assert state.total_contributions == D(15000 + 2 * 2350 + 2350 + 2350)
    assert state.total_withdrawals == D(7000)
    assert state.fy_employee_contrib == {"2023-24": D(3600), "2024-25": D(1800), "2025-26": D(1800)}
    assert not state.over_withdrawn_event_ids
    # The transfers are still listed, as the passbooks print them.
    listed = [e for e in ledger.listed_events if e.event_type.startswith("TRANSFER")]
    assert sorted(e.amount for e in listed) == [D(400), D(21200), D(21600)]
    assert not [e for e in ledger.events if e.event_type.startswith("TRANSFER")]


def test_a_later_file_replaces_the_opening_balance_and_undo_brings_it_back(tmp_path) -> None:
    cfg, conn = fresh_db(tmp_path)
    prev = add(conn, cfg, NEW_25)
    assert any("has no passbook yet" in w for w in prev.blocking_warnings)
    ledger, state = epf_state(conn)
    assert state.balance == NEW_25_CLOSING
    assert [e.amount for e in ledger.events if e.event_type == "OPENING_LOT"] == [D(25250)]

    prev = add(conn, cfg, NEW_24)
    assert any("came from AAAAA…0011" in w for w in prev.blocking_warnings)
    assert any("₹0 instead of ₹25,250" in n for n in prev.info_notes)
    ledger, state = epf_state(conn)
    assert state.balance == NEW_25_CLOSING
    assert [e.amount for e in ledger.events if e.event_type == "OPENING_LOT"] == [D(21200), D(400)]

    file_id = conn.execute("SELECT MAX(id) FROM import_files").fetchone()[0]
    reverse_import(conn, file_id)
    ledger, state = epf_state(conn)
    assert state.balance == NEW_25_CLOSING
    assert [e.amount for e in ledger.events if e.event_type == "OPENING_LOT"] == [D(25250)]


def test_missing_year_counts_only_the_unexplained_difference(tmp_path) -> None:
    """The new job's first year is missing: the transfer explains part of its next opening balance."""
    cfg, conn = fresh_db(tmp_path)
    add(conn, cfg, OLD_23)
    add(conn, cfg, OLD_24)
    _, state = epf_state(conn)
    assert state.balance == D(21600)  # Transferred, not withdrawn.
    prev = add(conn, cfg, NEW_25)
    assert any("₹21,600 of it is explained" in w and "The other ₹3,650" in w for w in prev.blocking_warnings)
    ledger, state = epf_state(conn)
    assert state.balance == NEW_25_CLOSING
    assert D(3650) in [e.amount for e in ledger.events if e.event_type == "OPENING_LOT"]
    assert state.invested_known


def test_reimport_adds_only_new_rows(tmp_path) -> None:
    cfg, conn = fresh_db(tmp_path)
    first = [contribution("Apr-2026", "02-05-2026", 1800, 550)]
    more = [*first, contribution("May-2026", "02-06-2026", 1800, 550), contribution("May-2026", "02-06-2026", 1800, 550)]
    add(conn, cfg, build_passbook(2026, first))
    prev = add(conn, cfg, build_passbook(2026, more, interest=(50, 20, 0), printed="05-04-2027"))
    assert [d.status for d in prev.diff_events] == ["duplicate", "new", "new", "new"]
    ledger = load_ledger(conn, as_of=date(2027, 4, 30))
    assert sum(e.amount for e in ledger.events) == D(3 * 2350 + 70)


def test_changed_interest_is_a_question_not_a_second_credit(tmp_path) -> None:
    cfg, conn = fresh_db(tmp_path)
    add(conn, cfg, build_passbook(2024, opening=(1000, 500, 0), interest=(80, 40, 0)))
    prev = preview_import(conn, build_passbook(2024, opening=(1000, 500, 0), interest=(82, 41, 0)), "again.pdf")
    assert [d.status for d in prev.diff_events] == ["duplicate", "conflict"]
    assert any("not in this passbook any more: ₹120" in w for w in prev.blocking_warnings)


def test_two_jobs_interest_on_one_day_is_not_a_conflict(tmp_path) -> None:
    cfg, conn = fresh_db(tmp_path)
    add(conn, cfg, OLD_24)
    prev = add(conn, cfg, NEW_24)
    assert {d.status for d in prev.diff_events} == {"new"}


def test_balance_below_zero_is_explained_as_unprinted_interest(tmp_path) -> None:
    cfg, conn = fresh_db(tmp_path)
    raw = build_passbook(
        2024, [debit("Jun-2024", "10-07-2024", 1100, 560, "Claim Against - PARA 57(1)")], opening=(1000, 500, 0)
    )
    prev = add(conn, cfg, raw)
    assert any("You don't owe this" in w and "−₹160" in w for w in prev.blocking_warnings)
    ledger, state = epf_state(conn)
    assert [(e.event_type, e.amount) for e in ledger.events] == [("OPENING_LOT", D(1500)), ("INTEREST", D(160))]
    assert state.balance == D(1660)
    # The next year carries the minus forward and adds nothing.
    prev = add(conn, cfg, build_passbook(2025, opening=(-100, -60, 0)))
    assert prev.diff_events == []
    assert epf_state(conn)[1].balance == D(1660)


def test_unlisted_money_in_the_closing_balance_is_named(tmp_path) -> None:
    cfg, conn = fresh_db(tmp_path)
    prev = add(conn, cfg, build_passbook(2021, opening=(1000, 500, 0), interest=(80, 40, 0), closing=(1200, 600, 0)))
    assert any("₹180 more than the passbook's own rows" in w for w in prev.blocking_warnings)
    ledger, state = epf_state(conn)
    assert state.balance == D(1800)
    row = next(e for e in ledger.events if e.event_type == "CONTRIBUTION")
    assert (row.detail["employee_amount"], row.detail["employer_amount"]) == ("120", "60")


def test_settlement_during_the_year_includes_its_interest(tmp_path) -> None:
    cfg, conn = fresh_db(tmp_path)
    raw = build_passbook(
        2024, [debit("Sep-2024", "10-10-2024", 1040, 520, "Claim Against PARA 69(2)")],
        opening=(1000, 500, 0), interest=(40, 20, 0),
    )
    add(conn, cfg, raw)
    _, state = epf_state(conn)
    assert state.balance == 0 and not state.over_withdrawn_event_ids


def test_unknown_debit_is_a_withdrawal_with_a_warning() -> None:
    stmt = read(build_passbook(2024, [debit("Jun-2024", "10-07-2024", 10, 5, "Claim Against PARA 99(1)")], opening=(100, 50, 0)))
    assert "WITHDRAWAL" in [e.event_type for e in stmt.events]
    assert any("para 99(1)" in w for w in stmt.warnings)


def test_rows_that_miss_the_printed_total_are_refused() -> None:
    raw = build_passbook(2024, [contribution("Apr-2024", "01-05-2024", 1800, 550)], contributions=(3600, 1100, 0))
    with pytest.raises(IngestionError, match="don't add up to the total it prints for contributions"):
        read(raw)


def test_two_people_with_the_same_last_digits_stay_apart(tmp_path) -> None:
    cfg, conn = fresh_db(tmp_path)
    add(conn, cfg, OLD_23)
    add(conn, cfg, build_passbook(2023, opening=(700, 300, 0), uan="900000004321"), pan=OTHER_PAN)
    owners = conn.execute("SELECT COUNT(DISTINCT account_id) FROM ledger_events").fetchone()[0]
    assert owners == 2
    # A later file of the first UAN needs no second answer.
    prev = preview_import(conn, OLD_24, "x.pdf")
    account = prev.unconfirmed_accounts[0]
    assert account.existing_pan == PAN and not account.owner_choice_required


def test_original_opens_at_the_row_and_verifies(tmp_path) -> None:
    cfg, conn = fresh_db(tmp_path)
    add(conn, cfg, OLD_23)
    rows = conn.execute("SELECT id FROM ledger_events").fetchall()
    assert len(rows) == 4
    for row in rows:
        ref = _event(conn, row["id"])
        assert draw_page(OLD_23, None, None, ref.clues).found == [1]
    (check,) = verify(conn, cfg).files
    assert check.status == VERIFIED, check


def test_a_transfer_can_be_changed_to_a_withdrawal(tmp_path) -> None:
    from chavanni.core.ledger.mutations import edit_event

    cfg, conn = fresh_db(tmp_path)
    add(conn, cfg, OLD_23)
    add(conn, cfg, OLD_24)
    row = conn.execute("SELECT id, amount FROM ledger_events WHERE event_type = 'TRANSFER_OUT'").fetchone()
    edit_event(conn, row["id"], event_type="WITHDRAWAL")
    assert epf_state(conn)[1].balance == 0
    saved = conn.execute("SELECT detail FROM ledger_events ORDER BY id DESC LIMIT 1").fetchone()
    assert json.loads(saved["detail"])
