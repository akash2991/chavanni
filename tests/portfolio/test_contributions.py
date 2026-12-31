"""SIP and lump sum split of fund purchases and US broker deposits."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.contributions import fund_contributions, is_marked_sip
from chavanni.core.broker_deposits import (
    BROKER_DEPOSITS_KEY,
    BrokerDepositsError,
    load_broker_deposits,
    save_broker_deposits,
)
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.ledger_export import export_ledger_archive, parse_ledger_export
from chavanni.core.settings import get_app_settings
from tests.support.app import client_for, fresh_db

ASHA = "ABCDE1234F"
RAVI = "FGHIJ5678K"
NOW = "2026-12-20T00:00:00+00:00"


def deposit(day: str = "2026-01-05", owner: str = "Asha", amount: object = "5000", **more: object):
    return {
        "date": day, "owner_label": owner, "broker": "INDmoney", "bank": "Sample Bank",
        "amount_inr": amount, "gst_inr": "22.50", "tcs_inr": None, "bank_fee_inr": None,
        "usd": "55.31", "rate": "90", "kind": None, "source_file": "a.xlsx", **more,
    }


class World:
    def __init__(self, path: Path) -> None:
        self.cfg, self.conn = fresh_db(path)
        self.seq = 0
        with write_tx(self.conn):
            for pan, label, primary in ((ASHA, "Asha", 1), (RAVI, "Ravi", 0)):
                self.conn.execute(
                    "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, ?, ?, ?)",
                    (pan, label, primary, NOW),
                )
            self.accounts = {pan: self._account(pan) for pan in (ASHA, RAVI)}
            self.fund = self._instrument("mutual_fund", "INF000A01012", "Sample Flexi Cap Fund")
            self.other_fund = self._instrument("mutual_fund", "INF000A01020", "Sample Index Fund")
            self.share = self._instrument("equity", "INE000A01018", "Sample Industries")

    def _account(self, pan: str) -> int:
        return self.conn.execute(
            "INSERT INTO accounts (kind, institution, external_id, owner_pan, status, created_at) "
            "VALUES ('mf_folio', 'Sample AMC', ?, ?, 'active', ?)",
            (f"F-{pan[-2:]}", pan, NOW),
        ).lastrowid

    def _instrument(self, kind: str, isin: str, name: str) -> int:
        return self.conn.execute(
            "INSERT INTO instruments (kind, isin, name) VALUES (?, ?, ?)", (kind, isin, name)
        ).lastrowid

    def buy(
        self,
        day: str,
        amount: str,
        *,
        fees: str = "0",
        words: str = "Purchase",
        pan: str = ASHA,
        fund: int | None = None,
        event_type: str = "BUY",
        related: int | None = None,
        **detail: object,
    ) -> int:
        self.seq += 1
        with write_tx(self.conn):
            return self.conn.execute(
                "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, "
                "quantity, price, amount, fees, currency, source_kind, dedup_key, occurrence_index, "
                "related_event_id, detail, created_at) "
                "VALUES (?, ?, ?, ?, '10', '1', ?, ?, "
                "(SELECT currency FROM instruments WHERE id = ?), 'cas_cams', ?, 0, ?, ?, ?)",
                (
                    event_type, self.accounts[pan], fund or self.fund, day, amount, fees,
                    fund or self.fund, f"k{self.seq}", related, json.dumps({"description": words, **detail}), NOW,
                ),
            ).lastrowid

    def split(self, pan: str = ASHA):
        return fund_contributions(load_ledger(self.conn)).get(pan)

    def rename(self, pan: str, label: str) -> None:
        with write_tx(self.conn):
            self.conn.execute("UPDATE pans SET label = ? WHERE pan = ?", (label, pan))

    def stored(self) -> str | None:
        row = self.conn.execute(
            "SELECT value FROM app_settings WHERE key = ?", (BROKER_DEPOSITS_KEY,)
        ).fetchone()
        return row[0] if row else None

    def store(self, value: str) -> None:
        with write_tx(self.conn):
            self.conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
                (BROKER_DEPOSITS_KEY, value, NOW),
            )


@pytest.fixture
def world(tmp_path: Path):
    w = World(tmp_path)
    yield w
    w.conn.close()


@pytest.mark.parametrize(
    ("words", "marked"),
    [
        ("Purchase - SIP", True),
        ("Systematic Investment Purchase", True),
        ("SYSTEMATIC PURCHASE (3/12)", True),
        ("Sys. Investment (1/60)", True),
        ("SIP Purchase - Rejected", False),
        ("SIP Cancelled", False),
        ("Systematic Transfer Plan - Purchase", False),
        ("Systematic Withdrawal", False),
        ("Purchase - gossip fund", False),
        ("Purchase", False),
        (None, False),
    ],
)
def test_words_that_mark_a_sip(words: str | None, marked: bool) -> None:
    assert is_marked_sip(words) is marked


def test_marked_pattern_and_lump_sum_add_up(world: World) -> None:
    world.buy("2026-01-05", "1999.90", fees="0.10", words="Purchase - SIP")
    # Stamp duty moves these a little; the marked one above is their first date.
    world.buy("2026-02-05", "1999.90", fees="0.10")
    world.buy("2026-03-06", "2000.00", fees="0.10")
    world.buy("2026-03-20", "75000.37", fees="3.75")
    s = world.split()
    assert (s.sip, s.sip_by_pattern, s.lump_sum) == (
        Decimal("6000.10"), Decimal("4000.10"), Decimal("75004.12"),
    )
    assert s.total == s.sip + s.lump_sum == Decimal("81004.22")
    assert (s.sip_count, s.sip_by_pattern_count, s.lump_sum_count) == (3, 2, 1)


def test_a_gap_breaks_the_run(world: World) -> None:
    for day in ("2026-01-01", "2026-02-08"):  # 38 days
        world.buy(day, "5000")
    world.buy("2026-03-19", "5000")  # 39 days
    assert world.split().sip_count == 0
    world.buy("2026-04-19", "5000")
    world.buy("2026-05-19", "5000")
    s = world.split()
    assert (s.sip_count, s.lump_sum_count) == (3, 2)


def test_a_run_needs_three_dates_of_one_person_fund_and_amount(world: World) -> None:
    world.buy("2026-01-05", "5000")
    world.buy("2026-01-05", "5000")
    world.buy("2026-02-05", "5000")
    world.buy("2026-03-05", "5000", pan=RAVI)
    world.buy("2026-03-05", "5000", fund=world.other_fund)
    world.buy("2026-03-05", "6000")
    assert world.split().sip_count == 0
    assert world.split(RAVI).sip_count == 0


def test_only_new_money_counts(world: World) -> None:
    gone = world.buy("2026-01-05", "9000")
    world.buy("2026-01-05", "0", event_type="REVERSAL", related=gone)
    for event_type in ("SWITCH_IN", "DIVIDEND_REINVEST", "TRANSFER_IN", "OPENING_LOT", "SWITCH_IN_MERGER"):
        world.buy("2026-01-06", "800", event_type=event_type)
    world.buy("2026-01-07", "0", words="Bonus units", bonus_credit=True)
    world.buy("2026-01-08", "700", words="Systematic Transfer In")
    world.buy("2026-01-09", "600", fund=world.share)
    assert world.split() is None
    world.buy("2026-01-10", "100")
    assert world.split().total == Decimal("100.00")


def test_a_reversed_instalment_does_not_hold_a_run_together(world: World) -> None:
    world.buy("2026-01-05", "5000")
    middle = world.buy("2026-02-05", "5000")
    world.buy("2026-03-05", "5000")
    assert world.split().sip_count == 3
    world.buy("2026-02-06", "0", event_type="REVERSAL", related=middle)
    s = world.split()
    assert (s.sip_count, s.lump_sum) == (0, Decimal("10000.00"))


def test_scope_and_superseded_accounts(world: World) -> None:
    world.buy("2026-01-05", "100")
    world.buy("2026-01-05", "200", pan=RAVI)
    ledger = load_ledger(world.conn)
    assert set(fund_contributions(ledger)) == {ASHA, RAVI}
    assert set(fund_contributions(ledger, pan=RAVI, bucket="mutual_funds")) == {RAVI}
    assert fund_contributions(ledger, bucket="stocks") == {}
    with write_tx(world.conn):
        world.conn.execute("UPDATE accounts SET status = 'superseded' WHERE owner_pan = ?", (RAVI,))
    assert set(fund_contributions(load_ledger(world.conn))) == {ASHA}


def test_unknown_amounts_are_counted_and_never_zero(world: World) -> None:
    world.buy("2026-01-05", "0", pan=RAVI)
    world.buy("2026-01-05", "300")
    world.buy("2026-01-06", "0")
    client = client_for(world.cfg, world.conn)
    asha, ravi = client.get("/api/contributions").json()["mutual_funds"]["rows"]
    assert (asha["split"]["sip"], asha["split"]["lump_sum"], asha["split"]["total"]) == (
        None, "300.00", "300.00",
    )
    assert asha["split"]["unknown_count"] == 1
    assert (ravi["split"]["total"], ravi["split"]["unknown_count"]) == (None, 1)


def test_deposits_round_trip_and_survive_a_new_name(world: World) -> None:
    assert load_broker_deposits(world.conn) == ()
    result = save_broker_deposits(
        world.conn,
        [deposit("2026-02-05", "ravi", "900.10", usd=None, rate=None), deposit(amount=Decimal("5000.50"))],
    )
    assert (result.added, result.already_saved, result.total) == (2, 0, 2)
    first, second = load_broker_deposits(world.conn)
    assert (first.amount_inr, first.tcs_inr, first.gst_inr) == (
        Decimal("5000.50"), None, Decimal("22.50"),
    )
    assert (second.usd, second.bank, second.source_file) == (None, "Sample Bank", "a.xlsx")
    stored = json.loads(world.stored())
    assert stored["version"] == 1 and stored["deposits"][0]["amount_inr"] == "5000.50"
    assert ASHA not in world.stored() and RAVI not in world.stored()

    # Even when the other person takes the old name.
    world.rename(ASHA, "Asha K")
    world.rename(RAVI, "Asha")
    assert load_broker_deposits(world.conn)[0].owner_id == first.owner_id


def test_saving_again_adds_nothing_and_same_day_transfers_stay(world: World) -> None:
    rows = [deposit(), deposit(), deposit("2026-01-12")]
    assert save_broker_deposits(world.conn, rows).added == 3
    before = world.stored()
    again = save_broker_deposits(world.conn, rows)
    assert (again.added, again.already_saved, again.total, again.differing) == (0, 3, 3, ())
    assert world.stored() == before

    # An overlapping file repeats them; written another way, a figure is still the same figure.
    other = [deposit(amount="5000.00", source_file="b.xlsx") for _ in range(3)]
    assert save_broker_deposits(world.conn, other).added == 1
    both = [deposit("2026-03-01"), deposit("2026-03-01", source_file="b.xlsx")]
    assert save_broker_deposits(world.conn, both).added == 1


def test_changed_details_are_reported_and_the_saved_ones_kept(world: World) -> None:
    save_broker_deposits(world.conn, [deposit()])
    result = save_broker_deposits(world.conn, [deposit(kind="sip")])
    assert (result.added, result.differing) == (0, ("2026-01-05, Asha, INDmoney",))
    assert load_broker_deposits(world.conn)[0].kind is None


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"date": "05/01/2026"}, "date"),
        ({"date": "2026-02-30"}, "date"),
        ({"date": "2099-01-05"}, "future"),
        ({"owner_label": "Meera"}, "Meera"),
        ({"owner_label": ""}, "owner_label"),
        ({"broker": None}, "broker"),
        ({"amount_inr": "5,000"}, "amount_inr"),
        ({"amount_inr": 5000.5}, "amount_inr"),
        ({"amount_inr": None}, "amount_inr"),
        ({"amount_inr": "-5000"}, "amount_inr"),
        ({"amount_inr": Decimal("NaN")}, "amount_inr"),
        ({"tcs_inr": "-"}, "tcs_inr"),
        ({"gst_inr": "5000"}, "gst_inr"),
        ({"usd": "0"}, "usd"),
        ({"rate": ""}, "rate"),
        ({"kind": "monthly"}, "kind"),
        ({"note": "x"}, "fields"),
    ],
)
def test_a_bad_deposit_is_named_and_nothing_is_saved(world: World, change: dict, says: str) -> None:
    with pytest.raises(BrokerDepositsError) as err:
        save_broker_deposits(world.conn, [deposit(), {**deposit(), **change}])
    assert len(err.value.problems) == 1
    assert "Deposit 2" in str(err.value) and says in str(err.value)
    assert world.stored() is None


def test_other_problems_with_deposits(world: World) -> None:
    row = deposit()
    del row["tcs_inr"]
    with pytest.raises(BrokerDepositsError, match="tcs_inr missing"):
        save_broker_deposits(world.conn, [row])
    with pytest.raises(BrokerDepositsError) as err:
        save_broker_deposits(world.conn, [deposit(owner=ASHA)])
    assert ASHA not in str(err.value)
    with pytest.raises(BrokerDepositsError) as err:
        save_broker_deposits(world.conn, [deposit("bad")] * 30)
    assert len(err.value.problems) == 21
    world.rename(RAVI, "asha")
    with pytest.raises(BrokerDepositsError, match="more than one"):
        save_broker_deposits(world.conn, [deposit()])
    # A damaged list is never written over.
    for value in ("{", "[]", '{"version": 1}', '{"version": 2, "deposits": []}'):
        world.store(value)
        with pytest.raises(BrokerDepositsError):
            load_broker_deposits(world.conn)
        with pytest.raises(BrokerDepositsError):
            save_broker_deposits(world.conn, [deposit(owner="Asha")])
        assert world.stored() == value


def test_deposits_are_not_a_setting_and_not_in_the_archive(world: World) -> None:
    save_broker_deposits(world.conn, [deposit()])
    assert BROKER_DEPOSITS_KEY not in get_app_settings(world.conn)
    client = client_for(world.cfg, world.conn)
    assert BROKER_DEPOSITS_KEY not in client.get("/api/settings/summary").text
    refused = client.patch("/api/settings/preferences", json={"preferences": {BROKER_DEPOSITS_KEY: "{}"}})
    assert refused.status_code >= 400
    assert len(load_broker_deposits(world.conn)) == 1
    archive = parse_ledger_export(export_ledger_archive(world.conn))
    assert BROKER_DEPOSITS_KEY not in {row["key"] for row in archive.tables["app_settings"]}


def test_route_splits_deposits_by_kind_and_pattern(world: World) -> None:
    save_broker_deposits(
        world.conn,
        [
            *(deposit(f"2026-01-{day}") for day in ("05", "12", "19")),
            deposit("2026-01-26", kind="lump_sum"),
            deposit("2026-02-01", "Ravi", "100000", gst_inr=None, usd=None),
            deposit("2026-02-02", "Ravi", "700", kind="sip", usd="7.77", gst_inr="0"),
        ],
    )
    got = client_for(world.cfg, world.conn).get("/api/contributions").json()
    assert got["mutual_funds"] is None
    dep = got["us_deposits"]
    asha, ravi = dep["rows"]
    assert (asha["label"], asha["inr"]["sip"], asha["inr"]["sip_by_pattern"]) == (
        "Asha", "15000.00", "15000.00",
    )
    assert (asha["inr"]["lump_sum"], asha["usd"]["sip"], asha["usd"]["total"]) == (
        "5000.00", "165.93", "221.24",
    )
    assert (ravi["inr"]["sip"], ravi["inr"]["sip_by_pattern"], ravi["inr"]["lump_sum"]) == (
        "700.00", "0.00", "100000.00",
    )
    assert (ravi["usd"]["lump_sum"], ravi["usd"]["unknown_count"]) == (None, 1)
    assert (dep["total_inr"]["total"], dep["gst_inr"], dep["gst_unknown_count"]) == (
        "120700.00", "90.00", 1,
    )


def test_route_scope_privacy_and_changed_deposits(world: World) -> None:
    world.buy("2026-01-05", "100")
    world.buy("2026-01-05", "200", pan=RAVI)
    client = client_for(world.cfg, world.conn)
    first = client.get("/api/contributions").json()
    assert first["us_deposits"] is None and first["us_deposits_errors"] == []

    save_broker_deposits(world.conn, [deposit(), deposit(owner="Ravi", amount="900")])
    both = client.get("/api/contributions")
    assert both.json()["us_deposits"]["total_inr"]["total"] == "5900.00"
    assert ASHA not in both.text and RAVI not in both.text
    # Never added into the fund figures.
    assert both.json()["mutual_funds"]["total"]["total"] == "300.00"

    ravi_id = both.json()["mutual_funds"]["rows"][1]["pan_id"]
    ravi = client.get("/api/contributions", params={"pan_id": ravi_id}).json()
    assert [r["label"] for r in ravi["mutual_funds"]["rows"]] == ["Ravi"]
    assert ravi["us_deposits"]["total_inr"]["total"] == "900.00"

    funds_only = client.get("/api/contributions", params={"bucket": "mutual_funds"}).json()
    assert funds_only["us_deposits"] is None and funds_only["mutual_funds"] is not None
    assert client.get("/api/contributions", params={"bucket": "stocks"}).json()["mutual_funds"] is None

    world.store(json.dumps({"version": 1, "deposits": [deposit(amount="oops")]}))
    broken = client.get("/api/contributions").json()
    assert broken["us_deposits"] is None and "amount_inr" in broken["us_deposits_errors"][0]
    assert broken["mutual_funds"]["total"]["total"] == "300.00"


def test_gold_funds_are_named_apart(world: World) -> None:
    with write_tx(world.conn):
        gold = world.conn.execute(
            "INSERT INTO instruments (kind, isin, name) VALUES ('mutual_fund', 'INF000A01099', 'Sample Gold Fund')"
        ).lastrowid
    world.buy("2026-01-05", "100")
    client = client_for(world.cfg, world.conn)

    def funds(bucket: str) -> tuple[str, str | None]:
        got = client.get("/api/contributions", params={"bucket": bucket}).json()["mutual_funds"]
        return got["total"]["total"], got["metal_total"]

    assert funds("all") == ("100.00", None)
    world.buy("2026-01-06", "40", fund=gold)
    assert funds("all") == ("140.00", "40.00")
    # Each type's page has only its own.
    assert (funds("funds"), funds("metals")) == (("100.00", None), ("40.00", None))


def test_combined_new_money(world: World) -> None:
    client = client_for(world.cfg, world.conn)

    def total(**params: str) -> dict:
        return client.get("/api/contributions", params=params).json()["total"]

    assert total() == {
        "split": None, "sip_pct": None, "lump_sum_pct": None, "us_purchases_without_deposits": [],
    }
    world.buy("2026-01-05", "2000")
    with write_tx(world.conn):
        us = world.conn.execute(
            "INSERT INTO instruments (kind, ticker, name, currency) "
            "VALUES ('equity', 'SMPL', 'Sample US ETF', 'USD')"
        ).lastrowid
    for pan in (ASHA, RAVI):
        world.buy("2026-01-05", "10", pan=pan, fund=us)
    assert total()["us_purchases_without_deposits"] == ["Asha", "Ravi"]

    save_broker_deposits(world.conn, [deposit(amount="1000", kind="sip")])
    both = total()
    assert (both["split"]["sip"], both["split"]["lump_sum"], both["split"]["total"]) == (
        "1000.00", "2000.00", "3000.00",
    )
    assert (both["sip_pct"], both["lump_sum_pct"]) == ("33.3", "66.7")
    # US purchases are never added: deposits stand for them, and Ravi has none saved.
    assert both["us_purchases_without_deposits"] == ["Ravi"]

    us_only = total(bucket="us_stocks")
    assert (us_only["split"]["total"], us_only["sip_pct"]) == ("1000.00", "100.0")
    assert us_only["us_purchases_without_deposits"] == ["Ravi"]
    funds = total(bucket="mutual_funds")
    assert (funds["split"]["total"], funds["us_purchases_without_deposits"]) == ("2000.00", [])
    assert total(bucket="india_stocks")["split"] is None

    # A purchase with no known amount: "no SIP found" isn't 0%.
    world.buy("2026-01-06", "0")
    funds = total(bucket="mutual_funds")
    assert (funds["split"]["sip"], funds["sip_pct"], funds["split"]["unknown_count"]) == (None, None, 1)

    world.store(json.dumps({"version": 1, "deposits": [deposit(amount="oops")]}))
    assert total()["split"] is None and total(bucket="us_stocks")["split"] is None
    assert total(bucket="mutual_funds")["split"]["total"] == "2000.00"


def test_route_needs_a_session_and_a_known_person(world: World) -> None:
    client = client_for(world.cfg, world.conn)
    assert client.get("/api/contributions", params={"pan_id": "nobody"}).status_code == 404
    client.cookies.clear()
    assert client.get("/api/contributions").status_code == 401
