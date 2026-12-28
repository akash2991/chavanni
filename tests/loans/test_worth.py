"""Loans in net worth: the web app, MCP and the command line say the same, and nothing else changes."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main
from chavanni.core.bank.choices_file import export_choices, read_choices, restore_choices
from chavanni.core.clock import today_ist
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.loans.owed import LoanTerms
from chavanni.core.loans.schema import loan_schema_version
from chavanni.core.loans.store import save_loan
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
