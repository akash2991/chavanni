"""How sure each payment and each rupee of net worth is. All people and amounts are made up."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from chavanni.core.bank import store
from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.broker_deposits import save_broker_deposits
from chavanni.core.confidence.evidence import official_source
from chavanni.core.confidence.levels import ANSWER, DOCUMENT, NET_WORTH, Level, Rated
from chavanni.core.confidence.papers import rate_recurring
from chavanni.core.confidence.report import (
    day_totals,
    held_now,
    in_scope,
    money_moved,
    rate_now,
    worklist,
)
from chavanni.core.confidence.store import load_days, save_day
from chavanni.core.db.connect import write_tx
from chavanni.core.tax_docs.model import FORM_26AS, TaxDocument
from chavanni.core.tax_docs.store import save_document
from tests.bank.test_reconcile import us_deposit
from tests.bank.test_recurring import bank, found, out, upi
from tests.bank.world import ASHA, FUND_HOUSE, World
from tests.support.app import client_for

COMPANY = "NEFT CR-CITI0000001-SAMPLE SOFTWARE PVT LTD-ASHA SAMPLE-SALARY"
REGULAR = "NEFT CR-CITI0000001-SAMPLE SOFTWARE PVT LTD-ASHA SAMPLE-PAYOUT"
SHOP = "UPI-SWIGGY-SAMPLE1@YBL-UTIB0000001-500000000001-UPI"
STRANGER = "UPI-ROHAN VERMA-SAMPLE2@YBL-UTIB0000001-500000000002-UPI"


def rated(world: World) -> list[Rated]:
    return rate_now(world.conn, {})[0]


def moved(world: World, area: str | None = None) -> list[Rated]:
    return [r for r in rated(world) if r.area != NET_WORTH and r.area in (area or r.area)]


def one(world: World, area: str) -> Rated:
    (found,) = [r for r in rated(world) if r.area == area]
    return found


def source(world: World, kind: str) -> None:
    """As if every record had come from there."""
    with write_tx(world.conn):
        world.conn.execute("DROP TRIGGER IF EXISTS trg_ledger_events_no_update")
        world.conn.execute("UPDATE ledger_events SET source_kind = ?", (kind,))


# --- Investments against the bank --------------------------------------------------------------


def test_a_fund_statement_and_the_bank_that_agree_are_proof(world: World) -> None:
    world.event("2025-05-06", "5000")
    world.bank([("2025-05-05", FUND_HOUSE, "", "5000", "")])
    found = one(world, "investments")
    assert (found.level, found.amount) == (Level.PROVEN, 5000)
    assert len(found.part("Amount").sources) == 2


def test_a_brokers_own_statement_is_a_second_source() -> None:
    assert official_source("ibkr_activity_csv") == official_source("zerodha_tradebook") == "Broker's trade list"
    assert official_source("manual") is None


def test_your_own_copy_of_the_bank_is_not_a_second_source(world: World) -> None:
    world.event("2025-05-06", "5000")
    source(world, "manual")
    world.bank([("2025-05-05", FUND_HOUSE, "", "5000", "")])
    found = one(world, "investments")
    assert found.part("Amount").level == Level.DOCUMENTED
    assert found.part("Amount").sources == ("Bank statement",)
    assert found.level < Level.PROVEN
    assert found.part("Amount").step.who == DOCUMENT


def test_a_match_with_another_amount_is_a_conflict_until_a_tax_paper_explains_it(world: World) -> None:
    number = "50300001234567"
    world.deposit("2025-11-06", "31000", number, event_type="WITHDRAWAL")
    world.bank([("2025-11-06", f"MATURED RD. TRANSFER CR {number}", "", "", "30900")])
    paid, record = sorted(world.items("deposits"), key=lambda i: not i.payments)
    link = [(paid.payments[0].first.id, record.movements[0].key)]
    store.save_links(world.conn, link, group="made-up", linked=True)
    found = one(world, "investments")
    assert (found.level, found.difference) == (Level.UNKNOWN, 100)
    # Only the hundred rupees are in doubt, so it doesn't come before larger doubts.
    assert (found.amount, found.stake) == (30900, 100)
    paper = TaxDocument(FORM_26AS, ASHA, "Asha", "2026-27", printed_on=date(2026, 6, 1))
    paper.add("tax_deducted", "194A", Decimal(1000), 1, detail=True, source="HDFC BANK", tds=Decimal(100))
    save_document(world.conn, world.cfg, "26as.pdf", b"a", paper)
    found = one(world, "investments")
    assert (found.part("Amount").level, found.difference) == (Level.DOCUMENTED, None)
    assert "TDS" in found.part("Amount").reason


def test_tax_that_only_the_record_mentions_still_needs_a_paper(world: World) -> None:
    number = "50300001234567"
    world.deposit("2025-11-06", "31000", number, event_type="WITHDRAWAL", tds="100")
    world.bank([("2025-11-06", f"MATURED RD. TRANSFER CR {number}", "", "", "30900")])
    found = one(world, "investments")
    assert (found.part("Amount").level, found.lowest.step.who) == (Level.INFERRED, DOCUMENT)
    paper = TaxDocument(FORM_26AS, ASHA, "Asha", "2026-27", printed_on=date(2026, 6, 1))
    paper.add("tax_deducted", "194A", Decimal(1000), 1, detail=True, source="HDFC BANK", tds=Decimal(100))
    save_document(world.conn, world.cfg, "26as.pdf", b"a", paper)
    assert one(world, "investments").part("Amount").level == Level.DOCUMENTED


def test_a_payment_without_a_record_and_a_record_without_a_payment_are_unknown(world: World) -> None:
    world.event("2025-08-01", "7000")
    world.bank([("2025-05-05", FUND_HOUSE, "", "5000", "")])
    found = moved(world, "investments")
    assert [r.level for r in found] == [Level.UNKNOWN, Level.UNKNOWN]


def test_a_record_the_statements_do_not_reach_is_only_as_good_as_its_paper(world: World) -> None:
    world.event("2024-05-06", "5000")
    world.bank([("2025-05-05", SHOP, "", "300", "")])
    assert one(world, "investments").level == Level.DOCUMENTED
    source(world, "manual")
    assert one(world, "investments").level == Level.ESTIMATED


def test_several_payments_that_only_agree_as_a_sum_are_worked_out(world: World) -> None:
    for amount in ("1000", "2000", "3500"):
        world.event("2025-05-06", amount)
    world.bank([("2025-05-06", FUND_HOUSE, "", "6500", "")])
    assert one(world, "investments").level == Level.INFERRED


def test_two_funds_with_the_same_amount_are_not_told_apart_by_a_clearing_corporation(world: World) -> None:
    with write_tx(world.conn):
        other = world.conn.execute(
            "INSERT INTO instruments (kind, isin, name) VALUES ('mutual_fund', 'INF000A01020', 'Other Gold Fund')"
        ).lastrowid
    world.event("2025-05-08", "5000")
    world.bank([("2025-05-05", FUND_HOUSE, "", "5000", ""), ("2025-05-07", FUND_HOUSE, "", "5000", "")])
    world.event("2025-05-06", "5000", instrument=other)
    levels = {r.day: r for r in moved(world, "investments")}
    assert len(levels) == 2
    # The payment of 7 May is a day from both records, so nothing says which fund it was for.
    later = next(r for r in levels.values() if "Flexi" in r.name)
    assert later.part("Amount").level == Level.PROVEN
    assert (later.level, later.lowest.name) == (Level.INFERRED, "What it was for")


def test_rupees_that_the_bank_sets_are_not_confirmed_by_the_brokers_list(world: World) -> None:
    # The list has GST inside the rupees, so they are equal to all that HDFC Bank took.
    save_broker_deposits(world.conn, [us_deposit()])
    world.bank([
        ("2025-05-06", "RFX 060525BTT00001 USD100.00@90", "", "9000", ""),
        ("2025-05-06", "060525BTT00001 DPO0000000000001 CGST", "", "22.50", ""),
        ("2025-05-06", "060525BTT00001 DPO0000000000001 SGST", "", "22.50", ""),
    ])
    assert one(world, "us").part("Amount").level == Level.DOCUMENTED


def test_a_payment_to_the_brokers_own_bank_is_seen_by_both(world: World) -> None:
    save_broker_deposits(world.conn, [us_deposit(amount_inr="9045", bank="FEDERAL")])
    world.bank([("2025-05-06", "UPI-INDMONEY-X@SAMPLE-SAMP0000001-500000000001-PAY", "", "9045", "")])
    assert one(world, "us").level == Level.PROVEN


# --- Other bank payments -------------------------------------------------------------------------


def test_what_a_payment_was_for_is_rated_apart_from_its_amount(world: World) -> None:
    world.bank([
        ("2025-05-05", SHOP, "", "300", ""), ("2025-05-06", STRANGER, "", "48000", ""),
        ("2025-06-30", "INTEREST PAID TILL 30-JUN-2025", "", "", "900"),
    ])
    shop, stranger, interest = sorted(moved(world, "bank"), key=lambda r: r.day)
    assert (shop.part("Amount").level, shop.level) == (Level.DOCUMENTED, Level.INFERRED)
    assert (stranger.part("Amount").level, stranger.level) == (Level.DOCUMENTED, Level.UNKNOWN)
    assert stranger.lowest.step.who == ANSWER
    # Its purpose is certain; its amount has only the bank's word.
    assert (interest.part("What it was for").level, interest.level) == (Level.PROVEN, Level.DOCUMENTED)


def test_only_the_persons_own_word_proves_a_category(world: World) -> None:
    world.bank([("2025-05-06", STRANGER, "", "48000", "")])
    txn = one(world, "bank").txn_ids[0]
    store.set_choice(world.conn, txn, "rent")
    assert one(world, "bank").part("What it was for").level == Level.INFERRED
    store.set_confirmed(world.conn, {store.payment_said(txn): "rent"})
    assert one(world, "bank").part("What it was for").level == Level.PROVEN
    # They said rent, so it says nothing once somebody files it as something else.
    store.set_choice(world.conn, txn, "health")
    assert one(world, "bank").part("What it was for").level == Level.INFERRED


def test_regular_money_from_a_company_is_a_guess_until_the_tax_papers_name_it(world: World) -> None:
    world.bank([(f"2025-{m}-01", REGULAR, "", "", "90000") for m in ("05", "06", "07", "08")])
    before = moved(world, "bank")
    assert {r.level for r in before} == {Level.ESTIMATED}
    paper = TaxDocument(FORM_26AS, ASHA, "Asha", "2026-27", printed_on=date(2026, 6, 1))
    paper.add("tax_deducted", "Section 192", Decimal(400000), 1, detail=True, source="SAMPLE SOFTWARE PVT LTD", tds=Decimal(1))
    save_document(world.conn, world.cfg, "26as.pdf", b"b", paper)
    assert {r.level for r in moved(world, "bank")} == {Level.DOCUMENTED}


def test_a_family_transfer_needs_both_statements(world: World) -> None:
    world.bank([("2025-05-20", "NEFT DR-SBIN0000001-RAVI SAMPLE-NETBANK, MUM-HDFCN00000000001-HOME", "", "12000", "")])
    store.set_family_name(world.conn, "RAVI SAMPLE", world.ids["Ravi"])
    assert one(world, "family").level == Level.INFERRED
    world.bank([("2025-05-20", "DEP TFR NEFT*HDFC0099999*HDFCN00000000001*ASHA SAMPLE", "", "", "12000")], who="Ravi")
    both = one(world, "family")
    assert (both.level, both.amount, len(both.txn_ids)) == (Level.PROVEN, 12000, 2)


def test_statements_that_give_a_transfer_different_references_do_not_prove_each_other(world: World) -> None:
    world.bank([("2025-05-20", "NEFT DR-SBIN0000001-RAVI SAMPLE-NETBANK, MUM-HDFCN00000000001-HOME", "", "12000", "")])
    store.set_family_name(world.conn, "RAVI SAMPLE", world.ids["Ravi"])
    store.set_family_name(world.conn, "ASHA SAMPLE", world.ids["Asha"])
    world.bank([("2025-05-20", "DEP TFR NEFT*HDFC0099999*HDFCH00000000002*ASHA SAMPLE", "", "", "12000")], who="Ravi")
    both = one(world, "family")
    assert (both.level, len(both.txn_ids)) == (Level.INFERRED, 2)
    assert "different references" in both.lowest.reason


def test_a_regular_payment_that_nobody_recognises_is_unknown_there_too(world: World) -> None:
    days = [date(2026, m, 5).isoformat() for m in range(7, 13)]
    bank(world, [out(day, upi("RAVI STRANGER", n), "2800") for n, day in enumerate(days)])
    rows = list(rate_recurring(found(world), ()))
    assert rows and {r.level for r in rows} == {Level.UNKNOWN}


# --- Totals ------------------------------------------------------------------------------------


def everything(world: World) -> None:
    world.event("2025-05-06", "5000")
    world.event("2025-08-06", "7000", who="Ravi")
    world.bank([
        ("2025-05-05", FUND_HOUSE, "", "5000", ""), ("2025-05-05", SHOP, "", "300", ""),
        ("2025-05-06", STRANGER, "", "48000", ""),
        ("2025-05-20", "NEFT DR-SBIN0000001-RAVI SAMPLE-NETBANK, MUM-HDFCN00000000001-HOME", "", "12000", ""),
        ("2025-06-01", COMPANY, "", "", "90000"), ("2025-06-06", STRANGER, "", "2000", ""),
    ])
    world.bank([("2025-05-20", "DEP TFR NEFT*HDFC0099999*HDFCN00000000001*ASHA SAMPLE", "", "", "12000")], who="Ravi")
    store.set_family_name(world.conn, "RAVI SAMPLE", world.ids["Ravi"])


def test_every_payment_is_counted_once(world: World) -> None:
    everything(world)
    found = rated(world)
    ids = [i for r in found if r.area in ("bank", "family", "investments", "us") for i in r.txn_ids]
    assert sorted(ids) == sorted(t.id for t in world.book().txns)
    # Ravi's fund has no payment, and is money that moved too. The two sides of a transfer are one.
    assert money_moved(found).total == 5000 + 300 + 48000 + 2000 + 12000 + 90000 + 7000
    of_people = [money_moved(in_scope(found, i)).total for i in world.ids.values()]
    assert sum(of_people) == money_moved(found).total
    assert held_now(found).total == sum(abs(r.amount) for r in found if r.area == NET_WORTH and r.amount)


def test_dates_leave_out_payments_but_never_what_is_held(world: World) -> None:
    everything(world)
    found = rated(world)
    june = in_scope(found, None, date(2025, 6, 1), date(2025, 6, 30))
    assert {r.day for r in june if r.day} == {"2025-06-01", "2025-06-06"}
    assert held_now(june).counts == held_now(found).counts


def test_the_worklist_has_one_line_for_what_one_answer_settles(world: World) -> None:
    everything(world)
    lines = [w for w in worklist(rated(world), 3) if w.area == "bank"]
    (stranger,) = [w for w in lines if w.level is Level.UNKNOWN]
    assert (len(stranger.items), stranger.amount) == (2, 50000)
    amounts = [w.stake for w in worklist(rated(world), 3) if w.stake is not None]
    assert amounts == sorted(amounts, reverse=True)


def test_a_day_is_saved_once_and_only_when_something_changed(world: World) -> None:
    totals = day_totals(rated(world))
    assert save_day(world.conn, date(2026, 1, 1), totals) is False  # Without statements there are no tables.
    everything(world)
    totals = day_totals(rated(world))
    assert save_day(world.conn, date(2026, 1, 1), totals) is True
    assert save_day(world.conn, date(2026, 1, 1), totals) is False
    assert save_day(world.conn, date(2026, 1, 2), {}) is False
    days = load_days(world.conn, ("bank", "family", "investments", "us"), None)
    assert list(days) == ["2026-01-01"]
    assert sum(days["2026-01-01"].values()) == money_moved(rated(world)).total


# --- The API, the command and the choices file ----------------------------------------------------


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        yield c


def test_a_pick_on_the_screen_is_the_persons_word_until_undone(client: TestClient, world: World) -> None:
    everything(world)
    answer = client.get("/api/confidence").json()
    assert {a["area"] for a in answer["levels"]["areas"]} >= {"net_worth", "bank", "family", "investments"}
    (shop,) = [
        w for w in client.get("/api/confidence/work", params={"area": "bank", "level": 3}).json()["items"]
        if "SWIGGY" in w["name"]
    ]
    body = {"txn_ids": shop["confirm_txn_ids"], "category": shop["confirm_category"]}
    done = client.post("/api/bank/decisions", json=body).json()
    assert store.load_confirmed(world.conn) == {store.payment_said(shop["confirm_txn_ids"][0]): "food"}
    left = client.get("/api/confidence/work", params={"area": "bank", "level": 3}).json()["items"]
    assert "SWIGGY" not in " ".join(w["name"] for w in left)
    client.post("/api/bank/undo", json={"token": done["undo"]})
    assert store.load_confirmed(world.conn) == {}


def test_the_bank_page_marks_doubts_but_not_what_waits_for_a_category(client: TestClient, world: World) -> None:
    everything(world)
    world.event("2025-07-06", "9000")
    ids = [t.id for t in world.book().txns]
    found = client.get("/api/confidence/doubts", params={"payment": ids}).json()["payments"]
    waiting = {str(t.id) for t in world.book().txns if t.category == "needs_review"}
    assert waiting and not waiting & found.keys()
    assert all(d["level"] <= 2 for d in found.values())


def test_the_api_needs_a_session(world: World) -> None:
    with client_for(world.cfg, world.conn) as anonymous:
        anonymous.cookies.clear()
        for path in ("", "/work", "/doubts?payment=1"):
            assert anonymous.get(f"/api/confidence{path}").status_code == 401


def test_the_command_lists_saves_and_records_an_answer(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    everything(world)
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.data_dir))

    def run(*args: str) -> dict:
        monkeypatch.setattr("sys.argv", ["chavanni", "confidence", *args])
        main()
        out = capsys.readouterr().out
        return json.loads(out[out.index("{"):]) if "--json" in args else {"text": out}

    assert "to settle" in run("--below", "3")["text"]
    before = run("--json", "--area", "bank", "--below", "3")
    assert before["days"] == []
    (line,) = [w for w in before["work"] if "ROHAN" in w["name"]][:1]
    txns = [t.id for t in world.book().txns if t.narration == STRANGER]
    after = run("--json", "--save", "--area", "bank", "--below", "3", "--said", ",".join(map(str, txns)), "rent")
    assert line["key"] not in {w["key"] for w in after["work"]}
    assert len(after["days"]) == 1
    monkeypatch.setattr("sys.argv", ["chavanni", "confidence", "--said", "999999", "rent"])
    with pytest.raises(SystemExit):
        main()
    assert "No payment has the id" in capsys.readouterr().err


def test_a_rebuild_gets_what_the_person_said_back(world: World, tmp_path: Path) -> None:
    everything(world)
    txn = next(t.id for t in world.book().txns if t.narration == STRANGER)
    said = {store.payment_said(txn): "rent", store.payee_said("SWIGGY", "out"): "food"}
    store.set_confirmed(world.conn, said)
    raw = json.dumps(export_choices(world.conn)).encode()
    fresh = World(tmp_path / "fresh")
    everything(fresh)
    restore_choices(fresh.conn, read_choices(raw), apply=True)
    assert len(store.load_confirmed(fresh.conn)) == 2
    again = restore_choices(fresh.conn, read_choices(raw), apply=True)
    assert sum(again.saved.values()) == 0
    # A file from before this was kept has none.
    old = {k: v for k, v in json.loads(raw).items() if not k.startswith("confirmed_")}
    restore_choices(fresh.conn, read_choices(json.dumps(old).encode()), apply=True)
    fresh.conn.close()
