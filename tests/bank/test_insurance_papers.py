"""What policy papers say, with the bank payments of the same policy. All of it is made up."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.cli import main as cli
from chavanni.core.bank import insurance as work
from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.bank.insurance_import import Imported, import_policy, read_policy_file
from chavanni.core.bank.insurance_papers import PaperError, file_name, load_papers, read_paper
from chavanni.core.bank.recurring import work_out_floor
from chavanni.core.bank.store import PAYING, RecurringAnswer, set_recurring
from chavanni.core.confidence.levels import BANK, Level
from chavanni.core.confidence.report import rate_now
from tests.bank.test_insurance import hand, into, page
from tests.bank.test_recurring import TODAY, bank, out, upi
from tests.bank.world import World
from tests.support.app import client_for
from tests.support.tax_files import pdf

MONEY = "NEFT CR-SCBL0000001-LIFE INSURANCE-ASHA SAMPLE-SCBLN00000000003"


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        c.headers["Origin"] = "https://localhost"
        yield c


def policy(**more: object) -> dict:
    return {
        "format": "chavanni-insurance-policy", "version": 1, "person": "Ravi", "type": "lic", "insurer": "LIC",
        "name": "Sample Plan", "last4": "1234", "source": "policy",
        "premium": {"amount": "12000.00", "every": "yearly", "first_due": "2020-01-15", "last_due": "2025-01-15"},
        "covers": [], "payments": [],
        "facts": [{"key": "maturity_date", "value": "2026-01-15", "document": "schedule.pdf", "page": 2}],
        "documents": [{"file": "papers/schedule.pdf", "kind": "schedule"}],
        "review": {"date": "2026-12-01", "by": "Sample Reader", "covers": [], "alternatives": [],
                   "watch": [{"text": "Loans on it cost 9.5% a year since 2024-01-01.", "document": "schedule.pdf", "page": 1}]},
        **more,
    }


def write(folder: Path, entry: dict, name: str = "one.json") -> Path:
    (folder / "papers").mkdir(exist_ok=True)
    (folder / "papers" / "schedule.pdf").write_bytes(pdf([[[(20, "Sample schedule")]], [[(20, "Matures 2026")]]]))
    file = folder / name
    file.write_text(json.dumps(entry))
    return file


def load(world: World, folder: Path, entry: dict, *, apply: bool = True) -> Imported:
    return import_policy(world.conn, world.cfg, *read_policy_file(write(folder, entry)), apply=apply)


def paid(day: str, amount: str, direction: str = "out") -> dict:
    return {"date": day, "amount": amount, "direction": direction}


def only(world: World, today: date = TODAY) -> tuple[work.Policy, work.PaperFigures]:
    found = next(p for p in page(world, today).policies if p.paper)
    assert found.paper
    return found, found.paper


def test_maturity_money_is_set_against_the_premiums_the_papers_tell(world: World, tmp_path: Path) -> None:
    # Asha pays for Ravi's policy, and the bank shows two of the six premiums.
    bank(world, [
        out("2025-01-10", upi("LIC BILLDESK", 1), "12000"), into("2026-01-20", MONEY, "90000"),
        out("2025-03-01", upi("LIC BILLDESK", 2), "5000"),
    ])
    done = load(world, tmp_path, policy(payments=[paid("2025-01-10", "12000"), paid("2026-01-20", "90000", "in")]))
    assert (done.state, done.payments, done.missed) == ("new", 2, [])
    found, figures = only(world)
    assert (found.owner_id, figures.paper.owner_id) == (world.ids["Asha"], world.ids["Ravi"])
    assert (figures.due_count, figures.due_total, figures.seen_count, figures.seen_total) == (6, 72000, 1, 12000)
    assert (figures.received, figures.gain, figures.due_unseen) == (90000, 18000, None)
    # The money is maturity money now, and no longer needs a type.
    row = next(r for r in page(world).rows if r.txn.credit)
    assert (row.what, row.sure, row.type) == ("maturity", True, "lic")
    # Shown to both, with every payment. A finished policy costs nothing.
    everything = page(world)
    assert len([p for p in work.of_owner(everything, world.ids["Ravi"]).policies if p.paper]) == 1
    ravi = work.of_owner(everything, world.ids["Ravi"])
    assert ravi.yearly() == {}
    assert sorted(r.txn.amount for r in ravi.rows) == [12000, 90000]


def test_a_policy_counts_for_the_person_insured_whoever_pays(world: World, tmp_path: Path) -> None:
    bank(world, [out("2025-01-10", upi("LIC BILLDESK", 1), "12000"), out("2026-01-12", upi("LIC BILLDESK", 2), "12000")])
    load(world, tmp_path, policy(
        premium={"amount": "12000.00", "every": "yearly", "first_due": "2020-01-15", "last_due": "2035-01-15"},
        facts=[], payments=[paid("2025-01-10", "12000"), paid("2026-01-12", "12000")],
    ))
    everything = page(world)
    assert {o: c.yearly for o, c in everything.yearly_by_owner().items()} == {world.ids["Ravi"]: 12000}
    ravi, asha = (work.of_owner(everything, world.ids[n]) for n in ("Ravi", "Asha"))
    assert (ravi.yearly()["lic"].yearly, len(ravi.rows)) == (12000, 2)
    # The payer still sees the policy and the payments, without the cost as their own.
    assert (asha.yearly(), len(asha.policies), len(asha.rows)) == ({}, 1, 2)


def test_a_policy_that_covers_a_parent_too_is_shown_to_both_and_counted_once(
    world: World, tmp_path: Path
) -> None:
    bank(world, [out("2026-01-12", upi("LIC BILLDESK", 2), "12000")])
    load(world, tmp_path, policy(
        premium={"amount": "12000.00", "every": "yearly", "first_due": "2020-01-15", "last_due": "2035-01-15"},
        facts=[], person="Asha", also_covers=["Ravi", "Asha"], payments=[paid("2026-01-12", "12000")],
    ))
    assert load_papers(world.conn)[0].also_covers == (world.ids["Ravi"],)
    everything = page(world)
    ravi = work.of_owner(everything, world.ids["Ravi"])
    assert (len(ravi.policies), len(ravi.rows), ravi.yearly()) == (1, 1, {})
    assert {o: c.yearly for o, c in everything.yearly_by_owner().items()} == {world.ids["Asha"]: 12000}
    # The choices file names the person, so it fits another ledger.
    saved = export_choices(world.conn)["insurance_policies"][0]["policy"]["also_covers"]
    assert saved and all(isinstance(who, dict) for who in saved)
    with pytest.raises(ValueError, match="Nobody has that name"):
        load(world, tmp_path, policy(also_covers=["Nobody Here"]))


def test_only_a_premium_the_papers_have_is_proven(world: World, tmp_path: Path) -> None:
    bank(world, [out("2025-01-10", upi("LIC BILLDESK", 1), "12000"), out("2025-02-10", upi("LIC BILLDESK", 2), "12600")])
    load(world, tmp_path, policy(payments=[paid("2025-01-10", "12000"), paid("2025-02-10", "12600")]))
    found = {r.amount: r.level for r in rate_now(world.conn, {})[0] if r.area == BANK}
    assert found == {12000: Level.PROVEN, 12600: Level.INFERRED}


def test_a_gain_needs_every_premium(world: World, tmp_path: Path) -> None:
    bank(world, [out("2025-01-10", upi("LIC BILLDESK", 1), "12000"), into("2026-01-20", MONEY, "90000")])
    payments = [paid("2025-01-10", "12000"), paid("2026-01-20", "90000", "in")]
    premium = {"amount": None, "every": "yearly", "first_due": "2023-01-15", "last_due": "2025-01-15"}
    load(world, tmp_path, policy(premium=premium, payments=payments))
    _, figures = only(world)
    assert (figures.due_total, figures.gain, figures.missing_years) == (None, None, [2023, 2024])
    load(world, tmp_path, policy(premium={**premium, "first_due": "2025-01-15"}, payments=payments))
    _, figures = only(world)
    assert (figures.gain, figures.missing_years) == (78000, [])


def test_a_premium_due_by_the_papers_is_told_and_never_called_unpaid_without_payments(world: World, tmp_path: Path) -> None:
    premium = {"amount": "12000", "every": "yearly", "first_due": "2024-10-08", "last_due": "2032-10-08"}
    bank(world, [out("2025-01-14", upi("LIC BILLDESK", 1), "12200"), out("2025-12-05", upi("LIC BILLDESK", 2), "12100")])
    load(world, tmp_path, policy(premium=premium, facts=[]))
    found, figures = only(world)
    assert (found.state, found.due_unseen(TODAY)) == ("paper", None)
    load(world, tmp_path, policy(premium=premium, facts=[], payments=[paid("2025-01-14", "12200"), paid("2025-12-05", "12100")]))
    found, figures = only(world)
    assert (found.due_unseen(TODAY), figures.next_due) == (date(2026, 10, 8), date(2027, 10, 8))
    # Before that day nothing was missing: each was only late.
    assert only(world, date(2026, 10, 7))[0].due_unseen(date(2026, 10, 7)) is None


def ends(last_due: str | None, every: str = "yearly", first_due: str = "2021-04-09", matures: str = "", **more: object) -> dict:
    facts = [{"key": "maturity_date", "value": matures}] if matures else []
    return policy(premium={"amount": "9000", "every": every, "first_due": first_due, "last_due": last_due}, facts=facts, **more)


TWICE = [paid("2025-04-09", "9000"), paid("2026-04-11", "9000")]


@pytest.mark.parametrize(("entry", "why", "unseen"), [
    (ends("2026-04-09"), "all_paid", None),
    # Cover for life goes on after the last premium.
    (ends("2026-04-09", matures="2060-04-09"), "all_paid", None),
    (ends("2032-04-09", matures="2026-12-19"), "matured", None),
    (ends("2026-11-09", first_due="2021-11-09"), "last_unseen", date(2026, 11, 9)),
])
def test_a_policy_with_nothing_more_to_pay_is_counted_nowhere(
    world: World, tmp_path: Path, entry: dict, why: str, unseen: date | None
) -> None:
    bank(world, [out("2025-04-09", upi("LIC BILLDESK", 1), "9000"), out("2026-04-11", upi("LIC BILLDESK", 2), "9000")])
    load(world, tmp_path, {**entry, "payments": TWICE})
    found, figures = only(world)
    assert (found.state, figures.finished, figures.next_due, found.due_unseen(TODAY)) == ("ended", why, None, unseen)
    assert page(world).yearly() == {}
    repeats = work.find_payments(world.conn, world.book(), TODAY)
    item, = repeats.stopped
    assert (repeats.items, repeats.maybe, repeats.by_card) == ([], [], [])
    assert (item.finished, item.standing, item.next, item.amount) == (why, "stopped", None, 9000)


@pytest.mark.parametrize("entry", [
    ends("2026-04-09", source="proposal"), ends("2032-04-09", matures="2026-01-09", source="proposal"),
    ends("2027-04-09"), ends(None, matures="2030-04-09"),
])
def test_a_proposal_or_a_later_end_leaves_a_policy_counted(world: World, tmp_path: Path, entry: dict) -> None:
    bank(world, [out("2025-04-09", upi("LIC BILLDESK", 1), "9000"), out("2026-04-11", upi("LIC BILLDESK", 2), "9000")])
    load(world, tmp_path, {**entry, "payments": TWICE, "facts": entry["facts"]})
    found, figures = only(world)
    assert (found.state, figures.finished, figures.matured) == ("current", "", False)
    assert page(world).yearly()["lic"].yearly == 9000
    # The bank saw the last one two days late, but nothing is due after the last day.
    assert found.item and found.item.next == (date(2027, 4, 9) if entry["premium"]["last_due"] == "2027-04-09" else date(2027, 4, 11))


def test_a_monthly_policy_is_expected_up_to_its_last_day(world: World, tmp_path: Path) -> None:
    days = [f"2026-{m:02d}-09" for m in range(5, 13)]
    bank(world, [out(d, upi("LIC BILLDESK", n), "900") for n, d in enumerate(days)])
    entry = {**ends("2026-12-09", "monthly", "2026-05-09"), "payments": [paid(d, "900") for d in days]}
    load(world, tmp_path, entry)
    assert only(world)[1].finished == "all_paid"
    # Well after it nothing is missed.
    assert only(world, date(2027, 1, 30))[0].state == "ended"
    entry["premium"] = {**entry["premium"], "last_due": "2027-02-09"}
    load(world, tmp_path, entry)
    items = work.find_payments(world.conn, world.book(), TODAY).items
    assert [m.total for m in work_out_floor(world.book(), items, None, TODAY).months] == [900] * 3 + [0] * 9


def test_a_last_premium_that_someone_said_was_paid_isnt_missing(world: World, tmp_path: Path) -> None:
    bank(world, [out("2024-11-09", upi("LIC BILLDESK", 1), "9000"), out("2025-11-09", upi("LIC BILLDESK", 2), "9000")], start="2024-01-01")
    payments = [paid("2024-11-09", "9000"), paid("2025-11-09", "9000")]
    load(world, tmp_path, {**ends("2026-11-09", first_due="2021-11-09"), "payments": payments})
    last = max(world.book().txns, key=lambda t: t.posted).id
    for month, why in ("2026-11", "all_paid"), ("2025-11", "last_unseen"), ("", "all_paid"):
        set_recurring(world.conn, last, RecurringAnswer("insurance", "yearly", PAYING, None, month))
        assert only(world)[1].finished == why


def test_premiums_entered_by_hand_end_with_their_papers_too(world: World, tmp_path: Path) -> None:
    bank(world, [])
    hand(world, "9000", date(2026, 4, 11), last4="5678")
    entry = policy(person="Asha", type="car", insurer="Sample Motor", last4="5678", facts=[], premium=ends("2026-04-09")["premium"])
    load(world, tmp_path, entry)
    assert (only(world)[0].state, only(world)[1].finished) == ("ended", "all_paid")
    load(world, tmp_path, {**entry, "premium": ends("2032-04-09")["premium"]})
    found, figures = only(world, date(2027, 5, 1))
    assert (found.state, figures.finished, found.due_unseen(date(2027, 5, 1))) == ("current", "", date(2027, 4, 9))


def test_a_premium_entered_by_hand_takes_its_papers_by_the_last_four(world: World, tmp_path: Path) -> None:
    bank(world, [])
    hand(world, day=date(2022, 3, 9), every="once", last4="5678")
    covers = [
        {"name": "Own damage", "start": "2022-03-09", "end": "2023-03-08", "sum_insured": "500000"},
        {"name": "Third party", "start": "2022-03-09", "end": "2025-03-08"},
    ]
    car = policy(person="Asha", type="car", insurer="Sample Motor", last4="5678", premium=None, facts=[], covers=covers)
    load(world, tmp_path, car)
    found, figures = only(world)
    assert (found.state, len(page(world).policies)) == ("once", 1)
    assert (figures.cover_ended, figures.later_policy) == (date(2025, 3, 8), False)
    later = [{"name": "Third party", "start": "2026-06-12", "end": "2027-06-11"}]
    load(world, tmp_path, {**car, "last4": "6789", "covers": later})
    assert only(world)[1].later_policy is True


def test_nothing_is_saved_without_apply_and_the_same_file_changes_nothing(world: World, tmp_path: Path) -> None:
    bank(world, [out("2025-01-10", upi("LIC BILLDESK", 1), "12000")])
    entry = policy(payments=[paid("2025-01-10", "12000"), paid("2025-01-11", "12000")])
    done = load(world, tmp_path, entry, apply=False)
    assert (done.state, done.payments, len(done.missed), load_papers(world.conn)) == ("new", 1, 1, [])
    assert not any(world.cfg.imports_dir.glob("[0-9a-f]*"))
    load(world, tmp_path, entry)
    paper, = load_papers(world.conn)
    assert (world.cfg.imports_dir / paper.files[0].sha256).is_file()
    assert load(world, tmp_path, entry).state == "same"
    assert load(world, tmp_path, {**entry, "review": None}).state == "changed"
    assert [p.id for p in load_papers(world.conn)] == [paper.id]
    with pytest.raises(PaperError, match="another policy"):
        load(world, tmp_path, {**entry, "name": "Other Plan"})


@pytest.mark.parametrize(("change", "words"), [
    ({"name": "Plan 123456789"}, "policy, PAN or Aadhaar"), ({"insurer": "LIC ABCDE1234F"}, "policy, PAN or Aadhaar"),
    ({"facts": [{"key": "note", "value": "Aadhaar 1234 5678 9012"}]}, "Fact 1 has"),
    ({"facts": [{"key": "note", "value": "Policy P/123456/01/0099"}]}, "Fact 1 has"),
    ({"facts": [{"key": "colour", "value": "blue"}]}, "must be one of"), ({"last4": "12345"}, "last4"),
    ({"facts": [{"key": "bonus", "value": 1.5}]}, "in quotes"), ({"facts": [{"key": "note", "value": "x", "page": 1}]}, "no document"),
    ({"facts": [{"key": "note", "value": "x", "document": "other.pdf"}]}, "isn't in"),
    ({"version": 2}, "Another version"), ({"covers": [{"name": "A", "start": "2022-01-02", "end": "2022-01-01"}]}, "before it starts"),
    ({"documents": [{"file": "/etc/hosts"}]}, "own folder"), ({"documents": [{"file": "gone.pdf"}]}, "isn't there"), ({"documents": [{"file": "one.json"}], "facts": [], "review": None}, "isn't a PDF"),
])
def test_what_a_file_cant_say(world: World, tmp_path: Path, change: dict, words: str) -> None:
    with pytest.raises(ValueError, match=words):
        load(world, tmp_path, policy(**change))
    assert load_papers(world.conn) == []


def test_dates_and_product_codes_arent_policy_numbers(world: World) -> None:
    text = "From 2007-03-14 to 2023, UIN ABCDEF12345V012020, ₹2,00,000"
    entry = policy(facts=[{"key": "note", "value": text}], review=None)
    assert read_paper(entry, "x", []).facts[0].value.text == text
    assert file_name("a/Policy 123456789.pdf") == "Policy ••6789.pdf"


def test_the_choices_file_keeps_papers(world: World, tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    rows = [out("2025-01-10", upi("LIC BILLDESK", 1), "12000")]
    bank(world, rows)
    load(world, tmp_path, policy(also_covers=["Asha"], payments=[paid("2025-01-10", "12000")]))
    data = read_choices(json.dumps(export_choices(world.conn)).encode())
    again = World(tmp_path_factory.mktemp("again"))
    bank(again, rows)
    assert restore_choices(again.conn, data, apply=True).unmatched == []
    one, two = load_papers(world.conn)[0], load_papers(again.conn)[0]
    assert (two.facts, two.review, len(two.payments), two.files[0].sha256) == (one.facts, one.review, 1, one.files[0].sha256)
    assert two.also_covers == (again.ids["Asha"],)
    assert not restore_choices(again.conn, data, apply=True).saved
    data["insurance_policies"][0]["policy"]["name"] = "Plan 123456789"
    assert len(restore_choices(again.conn, data, apply=False).unmatched) == 1


def test_the_page_shows_papers_and_opens_the_document(client: TestClient, world: World, tmp_path: Path) -> None:
    bank(world, [out("2025-01-10", upi("LIC BILLDESK", 1), "12000")])
    entry = policy(payments=[paid("2025-01-10", "12000")])
    load(world, tmp_path, entry)
    url = "/api/bank/insurance"
    found, = client.get(f"{url}?owner={world.ids['Ravi']}").json()["policies"]
    paper = found["paper"]
    assert (found["owner_label"], paper["insured_label"], paper["due_total"], paper["gain"]) == ("Asha", "Ravi", "72000.00", None)
    watch, = paper["review"]["watch"]
    assert client.get(f"/api/originals/{watch['file_id']}").json()["format"] == "pdf"
    assert client.post(f"/api/originals/{watch['file_id']}/page", json={"page": 2}).json()["pages"] == 2
    # The papers say what it is and which premiums are its own.
    assert client.post(url, json={"txn_id": found["id"], "type": "term"}).status_code == 400
    assert client.post(f"{url}/separate", json={"txn_ids": [found["id"]]}).status_code == 400
    # A new review by the API keeps the documents, and can name only those.
    review = {**entry["review"], "watch": [{"text": "Something new.", "document": "schedule.pdf", "page": 2}]}
    body = {"policy": {**entry, "review": review}}
    assert client.post(f"{url}/policies", json=body).json()["state"] == "changed"
    assert load_papers(world.conn)[0].review.watch[0].page == 1
    assert client.post(f"{url}/policies", json={**body, "apply": True}).status_code == 200
    assert load_papers(world.conn)[0].review.watch[0].page == 2
    assert client.post(f"{url}/policies", json={"policy": {**entry, "name": "New Plan"}}).status_code == 400
    assert client.post(f"{url}/policies/remove", json={"id": paper["id"]}).status_code == 200
    assert client.post(f"{url}/policies/remove", json={"id": paper["id"]}).status_code == 404
    assert client.get(url).json()["policies"][0]["paper"] is None


def test_the_command_saves_only_when_asked(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))
    write(tmp_path, policy(name="Plan 123456789"), "bad.json")
    write(tmp_path, policy())
    for more, count in ([], 0), (["--apply"], 1):
        with pytest.raises(SystemExit) as stopped:
            cli.main(["insurance", "import", str(tmp_path), *more])
        assert (stopped.value.code, len(load_papers(world.conn))) == (1, count)
    said = capsys.readouterr().out
    assert "Would save     one.json" in said and "NOT READ       bad.json" in said
    assert "123456789" not in said


def test_the_familys_notes_say_how_often_and_how_much(world: World, tmp_path: Path) -> None:
    # Paid late, with interest, once for two half years, and by two people: dates alone look yearly.
    days = [("2024-01-10", "7100"), ("2024-10-08", "14600"), ("2025-08-20", "7200"), ("2026-09-03", "7350")]
    bank(world, [out(day, upi("LIC BILLDESK", n), amount) for n, (day, amount) in enumerate(days, 1)], start="2024-01-01")
    notes = policy(
        source="notes", facts=[], payments=[paid(*d) for d in days],
        premium={"amount": "7000", "every": "half_yearly", "first_due": None, "last_due": None},
    )
    load(world, tmp_path, notes)
    found, _ = only(world)
    assert found.item is not None
    assert (found.item.every.key, found.item.yearly, len(found.payments)) == ("half_yearly", 14000, 4)
    # A proposal says what was offered, not what is paid.
    load(world, tmp_path, {**notes, "source": "proposal"})
    found, _ = only(world)
    assert found.item is None or found.item.yearly != 14000
