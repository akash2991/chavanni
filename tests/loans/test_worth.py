"""Loans in net worth: the web app, MCP and the command line say the same, and nothing else changes."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.bank.store import set_payee_rules
from chavanni.core.clock import today_ist
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.loans.owed import LoanTerms
from chavanni.core.loans.schema import loan_schema_version
from chavanni.core.loans.store import save_loan, set_payee
from chavanni.mcp.server import restrict_ledger
from tests.bank.world import ASHA, RAVI, World
from tests.support.app import client_for, mcp_call

D = Decimal
ORIGIN = {"Origin": "https://localhost"}
BOUGHT = today_ist() - timedelta(days=60)
# Everything a loan may change in the overview.
_LOAN_FIELDS = {"net_worth", "loans", "net_worth_quality", "lead_sentence", "twr_series"}


def buy(client: TestClient, pan: str, quantity: str, amount: str, day: date = BOUGHT, fees: str = "0") -> None:
    """A part of the house at its whole price, with this person's part of the costs."""
    res = client.post(
        "/api/manual-events", headers=ORIGIN,
        json={
            "pan": pan, "kind": "custom", "asset_type": "property", "name": "Sample Flat",
            "event_type": "BUY", "trade_date": day.isoformat(), "quantity": quantity,
            "price": "1000000", "amount": amount, "fees": fees,
        },
    )
    assert res.status_code == 200, res.text


@pytest.fixture(autouse=True)
def _folders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Commands open the same made-up ledger."""
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))


@pytest.fixture
def client(world: World) -> TestClient:
    found = client_for(world.cfg, world.conn)
    buy(found, ASHA, "0.6", "600000", fees="42000")
    buy(found, RAVI, "0.4", "400000", fees="28000")
    return found


def loan(world: World, **more: Any) -> dict[str, Any]:
    return {
        "lender": "Sample Bank", "kind": "home", "amount": "500000", "start_date": BOUGHT.isoformat(),
        "borrowers": [
            {"pan_id": world.ids["Asha"], "share": "60"}, {"pan_id": world.ids["Ravi"], "share": "40"},
        ],
        **more,
    }


def save(client: TestClient, body: dict[str, Any]) -> int:
    res = client.post("/api/loans", headers=ORIGIN, json=body)
    assert res.status_code == 200, res.text
    return int(res.json()["id"])


def overview(client: TestClient, who: str | None = None, **more: str) -> dict[str, Any]:
    params = {"period": "ALL", **({"pan_id": who} if who else {}), **more}
    return client.get("/api/overview", params=params).json()


def test_a_house_bought_with_a_loan(world: World, client: TestClient) -> None:
    before = overview(client)
    assert (before["net_worth"], before["total_assets"], before["loans"]) == ("1000000.00", "1000000.00", None)
    save(client, loan(world, property_id=property_id(client)))
    after = overview(client)
    assert (after["net_worth"], after["total_assets"]) == ("500000.00", "1000000.00")
    assert after["loans"] == {"owed": "500000.00", "lent": "0.00"}
    assert "loan_estimated" in [r["code"] for r in after["net_worth_quality"]["reasons"]]
    # Invested, gain, XIRR, TWR, allocation and the rest stay as they were.
    changed = {k for k in after if after[k] != before[k]}
    assert changed <= _LOAN_FIELDS, changed
    for old, new in zip(before["twr_series"], after["twr_series"], strict=True):
        assert D(old["portfolio_value"]) - D(new["loans_value"] or 0) == D(new["portfolio_value"])
        assert {**old, "portfolio_value": 0, "loans_value": 0} == {**new, "portfolio_value": 0, "loans_value": 0}
    asha, ravi = (overview(client, world.ids[n]) for n in ("Asha", "Ravi"))
    assert (asha["net_worth"], ravi["net_worth"]) == ("300000.00", "200000.00")
    # An asset filter is about one kind of asset, so it has no loans.
    assert overview(client, bucket="property")["net_worth"] == "1000000.00"


def property_id(client: TestClient) -> int:
    return int(client.get("/api/loans").json()["properties"][0]["instrument_id"])


def test_the_page_mcp_and_command_line_agree(
    world: World, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    save(client, loan(world, property_id=property_id(client)))
    page = client.get("/api/loans", params={"pan_id": world.ids["Asha"]}).json()
    (one,), (flat,) = page["loans"], page["properties"]
    assert (one["owed"], one["owed_here"], one["estimated"]) == ("500000.00", "300000.00", True)
    assert (flat["value"], flat["owed"], flat["equity"]) == ("600000.00", "300000.00", "300000.00")
    assert flat["at_purchase_price"] and flat["value_date"] == BOUGHT.isoformat()
    shown = overview(client, world.ids["Asha"])
    told = mcp_call(world.cfg, "get_overview", {"pan": world.ids["Asha"]})
    main(["loans", "list", "--person", "Asha", "--json"])
    printed = json.loads(capsys.readouterr().out)
    for found in (page, shown, told, printed):
        assert (found["total_assets"], found["net_worth"]) == ("600000.00", "300000.00")
    assert told["loans_owed"] == printed["loans_owed"] == "300000.00"


def test_a_loan_inside_the_family_cancels_out(world: World, client: TestClient) -> None:
    save(client, loan(
        world, lender="Ravi", lender_id=world.ids["Ravi"], kind="family", amount="100000", rate="0",
        borrowers=[{"pan_id": world.ids["Asha"], "share": "100"}],
    ))
    family, asha, ravi = overview(client), overview(client, world.ids["Asha"]), overview(client, world.ids["Ravi"])
    assert (family["net_worth"], asha["net_worth"], ravi["net_worth"]) == ("1000000.00", "500000.00", "500000.00")
    assert ravi["loans"] == {"owed": "0.00", "lent": "100000.00"}
    # A loan without interest is exact.
    assert "loan_estimated" not in json.dumps(asha["net_worth_quality"])


def test_money_borrowed_and_returned_within_days_does_not_count(world: World, client: TestClient) -> None:
    before = overview(client)
    save(client, loan(world, kind="family", rate="0", closed_on=(BOUGHT + timedelta(days=4)).isoformat()))
    after = overview(client)
    assert {k for k in after if after[k] != before[k]} <= {"twr_series"}
    owed = {p["as_of"]: p["loans_value"] for p in after["twr_series"] if p["loans_value"]}
    assert owed
    assert max(owed) < (BOUGHT + timedelta(days=4)).isoformat()


def test_a_house_paid_in_parts_by_several_people(world: World) -> None:
    client = client_for(world.cfg, world.conn)
    buy(client, ASHA, "0.05", "50000", BOUGHT - timedelta(days=30))
    buy(client, ASHA, "0.55", "550000", fees="70000")
    buy(client, RAVI, "0.4", "400000")
    found = overview(client)
    assert (found["net_worth"], found["total_invested"]) == ("1000000.00", "1070000.00")
    assert len(client.get("/api/loans").json()["properties"]) == 1
    # The booking amount counts from its day, the rest from the day it was paid.
    first = found["twr_series"][0]
    assert (first["as_of"], first["portfolio_value"]) == ((BOUGHT - timedelta(days=30)).isoformat(), "50000.00")


def test_the_summary_shares_are_of_assets(world: World, client: TestClient) -> None:
    before = client.get("/api/summary-v2", params={"period": "ALL"})
    assert before.status_code == 200, before.text
    save(client, loan(world, borrowers=[{"pan_id": world.ids["Asha"], "share": "100"}], amount="700000"))
    people = {p["label"]: p for p in client.get("/api/summary-v2", params={"period": "ALL"}).json()["people"]}
    assert (people["Asha"]["net_worth"], people["Asha"]["share_pct"]) == ("-100000.00", "60.0")
    assert (people["Ravi"]["net_worth"], people["Ravi"]["share_pct"]) == ("400000.00", "40.0")


def test_a_saved_loan_reaches_a_cached_ledger(world: World) -> None:
    cache = LedgerCache(world.cfg.db_path)
    try:
        assert cache.get(today_ist()).loans == ()
        save_loan(world.conn, LoanTerms("B", None, "car", D(5), BOUGHT, ((world.ids["Asha"], D(100)),)))
        assert len(cache.get(today_ist()).loans) == 1
    finally:
        cache.close()


def test_payments_are_offered_then_linked(world: World, client: TestClient) -> None:
    day = (BOUGHT + timedelta(days=5)).isoformat()
    world.bank(
        [(day, "EMI 000000123 CHQ S1", "", "2000", ""), (day, "UPI-CAFE", "", "10", "")],
        start=BOUGHT.isoformat(), end=today_ist().isoformat(),
    )
    one = save(client, loan(world, emi="2000", rate="7.3"))
    url = f"/api/loans/{one}/payments"
    (emi,) = client.get(url).json()["found"]
    assert (emi["amount"], emi["can_always"]) == ("2000.00", True)
    assert [p["amount"] for p in client.get(url, params={"find": "cafe"}).json()["found"]] == ["10.00"]
    done = client.post(url, headers=ORIGIN, json={"txn_ids": [emi["txn_id"]], "linked": True, "always": True})
    assert done.status_code == 200
    listed = client.get(url).json()
    assert (len(listed["linked"]), listed["linked"][0]["by_payee"], listed["found"]) == (1, True, [])
    (shown,) = client.get("/api/loans").json()["loans"]
    assert (shown["paid"], shown["how"], shown["owed_as_of"]) == ("2000.00", "worked_out", today_ist().isoformat())
    assert client.post(url, headers=ORIGIN, json={"txn_ids": [99], "linked": True}).status_code == 404
    refused = client.put(f"/api/loans/{one}", headers=ORIGIN, json=loan(world, amount="0"))
    assert refused.status_code == 400
    assert client.delete(f"/api/loans/{one}", headers=ORIGIN).status_code == 200
    assert client.get("/api/loans").json()["loans"] == []


ENTRY = {
    "lender": "Sample Bank", "kind": "home", "amount": "500000", "start_date": BOUGHT.isoformat(),
    "borrowers": [{"person": "Asha", "share": "60"}, {"person": "Ravi", "share": "40"}],
    "property": "Sample Flat", "payees": ["EMI 000000123"],
    "balances": [{"as_of": today_ist().isoformat(), "balance": "490000"}],
    "payments": [{"date": BOUGHT.isoformat(), "amount": "10"}],
}


def test_a_file_is_tried_then_saved_and_can_be_repeated(
    world: World, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    file = world.cfg.data_dir.parent / "loans.json"
    file.write_text(json.dumps({"loans": [ENTRY]}))
    command = ["loans", "load", str(file)]

    def tables() -> list[str]:
        return [r[0] for r in world.conn.execute("SELECT name FROM sqlite_master ORDER BY name")]

    had = tables()
    with pytest.raises(SystemExit):
        main(command)
    # Trying it makes no tables, neither for loans nor for the bank.
    assert (loan_schema_version(world.conn), tables()) == (0, had)
    assert "the payment of" in capsys.readouterr().out
    file.write_text(json.dumps({"loans": [{**ENTRY, "payments": []}]}))
    main([*command, "--apply"])
    assert "saved 1" in capsys.readouterr().out
    main([*command, "--apply"])
    assert "saved 0, 1 already here" in capsys.readouterr().out
    assert overview(client)["loans"]["owed"] == "490000.00"


def test_the_choices_file_keeps_loans_and_older_files_still_load(world: World, client: TestClient) -> None:
    empty = export_choices(world.conn)
    assert empty["loans"] == []
    assert world.conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'bank_meta'").fetchone()[0] == 0
    one = save(client, loan(world, property_id=property_id(client), rate="8.5", note="Sample"))
    raw = json.dumps(export_choices(world.conn)).encode()
    client.delete(f"/api/loans/{one}", headers=ORIGIN)
    done = restore_choices(world.conn, read_choices(raw), apply=True)
    assert (done.saved["loans"], done.unmatched) == (1, [])
    assert json.loads(raw)["loans"] == export_choices(world.conn)["loans"]
    del empty["loans"]
    assert restore_choices(world.conn, read_choices(json.dumps(empty).encode()), apply=True).unmatched == []


def test_a_shared_view_hides_the_other_borrower(world: World, client: TestClient) -> None:
    save(client, loan(world, lender="Ravi", lender_id=world.ids["Ravi"], kind="family",
                      borrowers=[{"pan_id": world.ids["Asha"], "share": "100"}]))
    ledger = load_ledger(world.conn)
    (seen,) = restrict_ledger(ledger, [ASHA]).loans
    assert (seen.terms.lender, seen.terms.lender_id) == ("a family member", None)
    assert replace(seen.terms, lender="", lender_id=None).borrowers == ((world.ids["Asha"], D(100)),)


def test_someone_with_only_a_bank_account_and_a_loan(world: World) -> None:
    client = client_for(world.cfg, world.conn)
    day = (BOUGHT + timedelta(days=9)).isoformat()
    world.bank([(day, "Interest", "", "", "500")], who="Ravi", start=BOUGHT.isoformat(), end=today_ist().isoformat())
    began = BOUGHT + timedelta(days=20)
    ravi = [{"pan_id": world.ids["Ravi"], "share": "100"}]
    save(client, loan(world, amount="4000", start_date=began.isoformat(), borrowers=ravi))
    found = overview(client, world.ids["Ravi"])
    assert (found["total_assets"], found["net_worth"]) == ("10500.00", "6500.00")
    for p in found["twr_series"]:
        assert D(p["portfolio_value"]) == D(p["bank_value"]) - (4000 if p["as_of"] >= began.isoformat() else 0)
    assert found["twr_series"][-1]["portfolio_value"] == "6500.00"
    # Asha has nothing here but what she owes.
    save(client, loan(world, lender="Other Bank", amount="1000", borrowers=[{"pan_id": world.ids["Asha"], "share": "100"}]))
    asha = overview(client, world.ids["Asha"])
    assert (asha["total_assets"], asha["net_worth"], asha["loans"]["owed"]) == ("0.00", "-1000.00", "1000.00")


def test_editing_a_loan_keeps_the_numbers_the_page_hides(world: World, client: TestClient) -> None:
    body = loan(world, note="Account 123456789012")
    one = save(client, body)
    shown = client.get("/api/loans").json()["loans"][0]["note"]
    assert "123456789012" not in shown
    res = client.put(f"/api/loans/{one}", headers=ORIGIN, json={**body, "note": shown, "emi": "4500"})
    assert res.status_code == 200, res.text
    assert tuple(world.conn.execute("SELECT note, emi FROM loans").fetchone()) == ("Account 123456789012", "4500.00")


def test_a_loan_with_unknown_terms_changes_no_figure_until_its_statement_comes(
    world: World, client: TestClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = client.get("/api/overview").json()
    entry = {
        "lender": "Sample Motors", "kind": "car", "amount": None, "start_date": BOUGHT.isoformat(),
        "borrowers": [{"person": "Asha", "share": "100"}],
    }

    def load(one: dict[str, Any]) -> None:
        file = tmp_path / "loans.json"
        file.write_text(json.dumps({"loans": [one]}))
        assert not main(["loans", "load", str(file), "--apply"])

    load(entry)
    assert client.get("/api/overview").json()["net_worth"] == before["net_worth"]
    page = client.get("/api/loans").json()
    [card] = page["loans"]
    assert (card["amount"], card["owed"], card["owed_here"], card["how"], card["paid_pct"], page["loans_total"]) == (
        None, None, None, "unknown", None, None,
    )
    assert "doesn't count" in card["explanation"]
    told = mcp_call(world.cfg, "get_overview", {})
    assert [(one["owed"], one["how"]) for one in told["loans"]] == [(None, "unknown")]
    capsys.readouterr()
    assert not main(["loans", "list"])
    listed = capsys.readouterr().out
    assert "Car loan from Sample Motors: not known, so not counted" in listed
    assert "without 1 not known" in listed

    def not_counted(quality: dict[str, Any]) -> list[tuple[int, bool]]:
        return [(r["count"], "Car loan from Sample Motors" in r["note"]) for r in quality["reasons"] if r["code"] == "loan_unknown"]

    # So net worth isn't exact, for the family or for who owes it.
    for quality in (
        overview(client)["net_worth_quality"], overview(client, world.ids["Asha"])["net_worth_quality"],
        told["net_worth_quality"],
    ):
        assert (quality["state"], not_counted(quality)) == ("incomplete", [(1, True)])
    assert not_counted(overview(client, world.ids["Ravi"])["net_worth_quality"]) == []
    # Nor on a day before it was taken.
    earlier = (BOUGHT - timedelta(days=1)).isoformat()
    assert not_counted(mcp_call(world.cfg, "get_overview", {"as_of": earlier})["net_worth_quality"]) == []
    saved = export_choices(world.conn)
    assert saved["loans"][0]["amount"] is None

    # Its statement says another start date: the same card, now counted.
    load({**entry, "amount": "300000", "start_date": (BOUGHT + timedelta(days=2)).isoformat()})
    [card] = client.get("/api/loans").json()["loans"]
    assert (card["amount"], card["owed"]) == ("300000.00", "300000.00")
    assert not_counted(overview(client)["net_worth_quality"]) == []
    assert D(client.get("/api/overview").json()["net_worth"]) == D(before["net_worth"]) - 300000


def test_loans_that_only_the_bank_shows(world: World, client: TestClient) -> None:
    def paid(day: str, who: str, n: int, out: str = "", back: str = "") -> tuple[str, str, str, str, str]:
        return (day, f"UPI-{who}-SAMPLE{n}@YBL-UTIB0000001-{500000000000 + n}-UPI", "", out, back)

    world.bank([
        paid("2025-04-02", "SAMPLE LENDER", 1, back="50000"), paid("2025-04-09", "SAMPLE LENDER", 2, out="50000"),
        paid("2025-05-02", "OLD BANK", 3, out="4000"), paid("2025-06-02", "OLD BANK LOAN", 4, out="9000"),
    ])
    set_payee_rules(world.conn, "SAMPLE LENDER", {"in": "borrowed", "out": "loan_repayment"})
    for payee in "OLD BANK", "OLD BANK LOAN":
        set_payee_rules(world.conn, payee, {"out": "loan_repayment"})

    def seen(pan: str = "") -> list[tuple[object, ...]]:
        rows = client.get("/api/loans", params={"pan_id": world.ids[pan]} if pan else {}).json()["from_bank"]
        return [(r["name"], r["borrowed"], r["repaid"], r["settled"], r["paid_pct"], r["repaid_count"]) for r in rows]

    old, lender = ("OLD BANK", None, "13000.00", False, None, 2), ("SAMPLE LENDER", "50000.00", "50000.00", True, "100.0", 1)
    assert seen() == seen("Asha") == [old, lender]
    assert seen("Ravi") == []
    # A payment that a saved loan counts isn't listed again.
    saved = client.post(
        "/api/loans", headers=ORIGIN,
        json={
            "lender": "Old Bank", "kind": "other", "start_date": "2025-01-01",
            "borrowers": [{"pan_id": world.ids["Asha"], "share": "100"}],
        },
    ).json()["id"]
    for payee in "OLD BANK", "OLD BANK LOAN":
        set_payee(world.conn, saved, payee, True)
    assert seen() == [lender]


def test_borrowed_money_belongs_to_its_saved_loan(world: World, client: TestClient, tmp_path: Path) -> None:
    """One loan entered by hand, whose money came in as two payments."""
    def moved(day: str, n: int, out: str = "", back: str = "") -> tuple[str, str, str, str, str]:
        return (day, f"UPI-SAMPLE LENDER-SAMPLE{n}@YBL-UTIB0000001-{500000000000 + n}-UPI", "", out, back)

    # The first part came in before the day the loan is said to begin.
    rows = [moved("2025-04-02", 1, back="180000"), moved("2025-04-12", 2, back="70000"), moved("2025-05-12", 3, out="9000")]
    world.bank(rows)
    set_payee_rules(world.conn, "SAMPLE LENDER", {"in": "borrowed", "out": "loan_repayment"})
    body = {
        "lender": "Family Friend", "kind": "other", "amount": "250000", "start_date": "2025-04-10",
        "borrowers": [{"pan_id": world.ids["Asha"], "share": "100"}],
    }
    loan_id = save(client, body)

    def page() -> dict[str, Any]:
        return client.get("/api/loans").json()

    def link(txn_ids: list[int], status: int = 200, to: int = loan_id, **more: bool) -> None:
        res = client.post(
            f"/api/loans/{to}/payments", headers=ORIGIN, json={"txn_ids": txn_ids, "linked": True, **more}
        )
        assert res.status_code == status, res.text

    before = page()
    (seen,), (saved,) = before["from_bank"], before["loans"]
    assert (seen["borrowed"], seen["repaid_count"], saved["received"], saved["received_count"]) == ("250000.00", 1, None, 0)
    found = client.get(f"/api/loans/{loan_id}/payments").json()["found"]
    borrowed = [p for p in found if p["direction"] == "in"]
    assert [(p["amount"], p["can_always"]) for p in borrowed] == [("70000.00", False), ("180000.00", False)]
    link([p["txn_id"] for p in borrowed], 400, always=True)
    link([p["txn_id"] for p in borrowed])

    after = page()
    (seen,), (saved,) = after["from_bank"], after["loans"]
    assert (seen["borrowed"], seen["repaid"], saved["received"], saved["received_count"]) == (None, "9000.00", "250000.00", 2)
    # It proves the loan and changes nothing that is owed.
    assert (after["net_worth"], saved["owed"], saved["paid_count"]) == (before["net_worth"], "250000.00", 0)
    listed = client.get(f"/api/loans/{loan_id}/payments").json()
    assert [(p["direction"], p["by_payee"]) for p in listed["linked"]] == [("in", False), ("in", False)]
    other = save(client, {**body, "lender": "Somebody Else"})
    link([borrowed[0]["txn_id"]], 400, to=other)

    # A file says the same, and a rebuild keeps it.
    kept = read_choices(json.dumps(export_choices(world.conn)).encode())
    (entry,) = [e for e in kept["loans"] if e["lender"] == "Family Friend"]
    assert ([p["amount"] for p in entry["received"]], entry["payments"], entry["not_payments"]) == (["180000.00", "70000.00"], [], [])
    link([p["txn_id"] for p in borrowed], linked=False)
    assert page()["from_bank"] == before["from_bank"]
    assert world.conn.execute("SELECT COUNT(*) FROM loan_payments").fetchone()[0] == 0
    file = tmp_path / "loans.json"
    file.write_text(json.dumps({"loans": [{
        "lender": "Family Friend", "kind": "other", "amount": "250000", "start_date": "2025-04-10",
        "borrowers": [{"person": "Asha", "share": "100"}],
        "received": [{"date": "2025-04-02", "amount": "180000"}, {"date": "2025-04-12", "amount": "70000"}],
    }]}))
    assert not main(["loans", "load", str(file), "--apply"])
    assert page()["from_bank"] == after["from_bank"]
    (tmp_path / "again").mkdir()
    again = World(tmp_path / "again")
    again.bank(rows)
    assert restore_choices(again.conn, kept, apply=True).saved["loans"] == 2
    received = {one.terms.lender: len(one.received) for one in load_ledger(again.conn).loans}
    assert received == {"Family Friend": 2, "Somebody Else": 0}
    again.conn.close()


def test_finished_shopping_emis_from_a_file(world: World, client: TestClient, tmp_path: Path) -> None:
    who = {"kind": "other", "closed": True, "borrowers": [{"person": "Asha", "share": "100"}]}
    entries: list[dict[str, Any]] = [
        {**who, "for": "TV", "lender": "Sample Finance", "emi": "3000", "term_months": 6},
        {**who, "for": "Laptop", "lender": "Sample Finance", "emi": "2000", "term_months": 12},
        {**who, "for": "Sofa", "emi": "1500"},
        {**who, "for": "Phone", "lender": "Sample Bank", "start_date": "2025-04-10", "closed_on": "2025-10-10"},
    ]
    file = tmp_path / "loans.json"

    def load(*given: dict[str, Any]) -> bool:
        file.write_text(json.dumps({"loans": given}))
        return not main(["loans", "load", str(file), "--apply"])

    def rows() -> list[tuple[object, ...]]:
        return [tuple(r) for r in world.conn.execute("SELECT * FROM loans ORDER BY id")]

    before = client.get("/api/overview").json()
    assert load(*entries)
    saved = rows()
    assert len(saved) == 4
    assert (load(*entries), rows()) == (True, saved)

    page = client.get("/api/loans").json()
    assert (page["net_worth"], page["loans_total"]) == (before["net_worth"], None)
    assert client.get("/api/overview").json()["twr_series"] == before["twr_series"]
    shown = {
        one["purpose"]: tuple(one[n] for n in (
            "name", "lender", "how", "start_date", "closed_on", "owed_as_of", "ends_on", "amount", "paid_in_all",
            "paid_in_all_from",
        ))
        for one in page["loans"]
    }
    nothing = ("closed", None, None, None, None, None)
    assert shown == {
        "TV": ("TV: Loan from Sample Finance", "Sample Finance", *nothing, "18000.00", "emi"),
        "Laptop": ("Laptop: Loan from Sample Finance", "Sample Finance", *nothing, "24000.00", "emi"),
        "Sofa": ("Sofa: Loan, lender not known", None, *nothing, None, None),
        "Phone": (
            "Phone: Loan from Sample Bank", "Sample Bank", "closed", "2025-04-10", "2025-10-10", "2025-10-10",
            "2025-10-10", None, None, None,
        ),
    }

    # The page sends back what it was given, with one thing changed.
    tv = next(one for one in page["loans"] if one["purpose"] == "TV")
    body = {
        "purpose": "TV", "lender": tv["lender"], "kind": "other", "closed": True, "emi": "3000", "term_months": 5,
        "borrowers": [{"pan_id": world.ids["Asha"], "share": "100"}],
    }
    url = f"/api/loans/{tv['id']}"
    assert client.put(url, headers=ORIGIN, json=body).status_code == 200
    assert "Only a finished loan" in client.put(url, headers=ORIGIN, json={**body, "closed": False}).json()["detail"]
    paid = [one["paid_in_all"] for one in client.get("/api/loans").json()["loans"] if one["id"] == tv["id"]]
    assert paid == ["15000.00"]

    # A day learned later belongs to the same loan, and an open one still needs its start.
    assert load({**entries[0], "start_date": "2025-06-01"})
    assert (len(rows()), client.get("/api/loans").json()["loans"][1]["start_date"]) == (4, "2025-06-01")
    with pytest.raises(SystemExit):
        load({**entries[1], "for": "Oven", "closed": False})
    assert len(rows()) == 4

    kept = read_choices(json.dumps(export_choices(world.conn)).encode())
    (tmp_path / "again").mkdir()
    again = World(tmp_path / "again")
    assert restore_choices(again.conn, kept, apply=True).saved["loans"] == 4
    assert [one.terms for one in load_ledger(again.conn).loans] == [
        replace(one.terms, borrowers=((again.ids["Asha"], D(100)),)) for one in load_ledger(world.conn).loans
    ]
    again.conn.close()


def test_a_finished_personal_loan_and_a_purchase_as_far_as_they_are_known(
    world: World, client: TestClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [
        ("2025-04-05", "ACH D- SAMPLE FINANCE-1001", "", "7000", ""), ("2025-05-05", "ACH D- SAMPLE FINANCE-1002", "", "7000", ""),
        ("2025-08-05", "UPI-SAMPLE FINANCE-PAY@YBL-UTIB0000001-500000000001-UPI", "", "21000", ""),
        ("2025-09-10", "CHQ PAID-MICR CTS-SAMPLE FINANCE", "", "16500", ""),
    ]
    world.bank(rows)
    who = {"closed": True, "borrowers": [{"person": "Asha", "share": "100"}]}
    entries = [
        {
            **who, "lender": "Sample Finance", "kind": "personal", "amount": "45000", "emi": "7000",
            "closed_on": "2025-09-10", "all_payments": True,
            "payments": [{"date": day, "amount": out} for day, _, _, out, _ in rows],
        },
        {
            **who, "for": "Fridge", "store": "Sample Mart", "kind": "other", "price": "50000", "emi": "3500", "term_months": 12,
            "down_payment": "8000", "down_payment_certain": False, "start_about": "2024-10",
        },
    ]
    file = tmp_path / "loans.json"
    file.write_text(json.dumps({"loans": entries}))
    before = client.get("/api/overview").json()
    assert not main(["loans", "load", str(file), "--apply"])
    kept = export_choices(world.conn)
    assert not main(["loans", "load", str(file), "--apply"])
    assert export_choices(world.conn)["loans"] == kept["loans"]

    capsys.readouterr()
    main(["loans", "list"])
    assert capsys.readouterr().out.splitlines()[1:3] == [
        "Personal loan from Sample Finance: owed 0.00 on 2025-09-10", "Fridge: Loan, lender not known: owed 0.00 and closed",
    ]
    page = client.get("/api/loans").json()
    assert (page["net_worth"], page["loans_total"]) == (before["net_worth"], None)
    assert client.get("/api/overview").json()["twr_series"] == before["twr_series"]
    personal, fridge = page["loans"]
    assert {n: personal[n] for n in ("name", "start_date", "closed_on", "rate", "paid_count", "paid_in_all", "interest_paid")} == {
        "name": "Personal loan from Sample Finance", "start_date": None, "closed_on": "2025-09-10", "rate": None,
        "paid_count": 4, "paid_in_all": "51500.00", "interest_paid": "6500.00",
    }
    assert {n: fridge[n] for n in (
        "store", "price", "down_payment", "down_payment_certain", "start_date", "start_about", "amount", "paid_in_all",
        "interest_paid",
    )} == {
        "store": "Sample Mart", "price": "50000.00", "down_payment": "8000.00", "down_payment_certain": False,
        "start_date": None, "start_about": "2024-10", "amount": None, "paid_in_all": "42000.00", "interest_paid": None,
    }
    (tmp_path / "again").mkdir()
    again = World(tmp_path / "again")
    again.bank(rows)
    assert restore_choices(again.conn, read_choices(json.dumps(kept).encode()), apply=True).saved["loans"] == 2
    assert [one.interest_paid for one in load_ledger(again.conn).loans] == [D(6500), None]
    again.conn.close()


def test_a_payment_back_by_card_is_said_and_taken_away(world: World, client: TestClient) -> None:
    one = save(client, loan(world, amount="5000", rate="0"))
    url = f"/api/loans/{one}/said-payments"
    for wrong in {"amount": "0"}, {"amount": "1.005"}, {"amount": "1", "paid_on": "2999-01-01"}:
        assert client.post(url, headers=ORIGIN, json=wrong).status_code in (400, 422)
    day = today_ist().isoformat()
    for more in {"amount": "3000", "paid_on": day, "note": " By  card "}, {"amount": "1995"}:
        assert client.post(url, headers=ORIGIN, json=more).status_code == 200
    (shown,) = client.get("/api/loans").json()["loans"]
    assert (shown["paid"], shown["paid_count"], shown["said_count"]) == ("4995.00", 2, 2)
    assert (shown["how"], shown["owed"], shown["owed_as_of"]) == ("closed", "0.00", day)
    assert shown["last_paid_on"] is None
    said = client.get(f"/api/loans/{one}/payments").json()["said"]
    assert [(p["amount"], p["paid_on"], p["note"]) for p in said] == [("3000.00", day, "By card"), ("1995.00", None, "")]
    remove = f"{url}/{said[0]['id']}/remove"
    assert client.post(remove, headers=ORIGIN).status_code == 200
    assert client.post(remove, headers=ORIGIN).status_code == 400
    assert client.get("/api/loans").json()["loans"][0]["owed"] == "3005.00"
