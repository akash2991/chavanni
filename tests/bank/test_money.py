"""Bank balances in net worth: which one counts on each day, for whom, and which is in doubt."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from chavanni.core.analytics.bank_worth import bank_in_net_worth
from chavanni.core.analytics.overview import OverviewData, compute_overview
from chavanni.core.bank.money import (
    bank_in_scope,
    bank_total,
    load_bank_money,
    unsure_balances,
    untold_transfers,
)
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import load_ledger
from chavanni.mcp.server import restrict_ledger
from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name
from tests.bank.test_huf_links import add_pan
from tests.bank.world import ASHA, RAVI, World
from tests.support.bank_files import axis_cells

D = Decimal
TODAY = today_ist()
RECENT = (TODAY - timedelta(days=3)).isoformat()


def overview(world: World, pan: str | None = None, bucket: str = "all") -> OverviewData:
    return compute_overview(
        load_ledger(world.conn), world.conn, world.cfg, pan=pan, bucket=bucket, period="ALL", today=TODAY
    )


def client(world: World) -> TestClient:
    app = create_app(world.cfg)
    found = TestClient(app, base_url="https://localhost")
    session = create_session(world.conn, scope="full")
    found.cookies.set(session_cookie_name(world.cfg), session.session_id)
    return found


@pytest.fixture
def family(world: World) -> World:
    """Asha's balance is recent, Ravi's and his HUF's end in March."""
    world.bank([("2025-05-01", "UPI-CAFE", "", "4000", "")], start="2025-04-01", end=RECENT)
    world.bank([("2025-06-01", "Salary", "", "", "500")], who="Ravi")
    world.save(axis_cells([("2025-05-01", "Interest", "", "", "700")]))
    return world


def test_the_printed_balance_of_each_day(world: World) -> None:
    world.bank(
        [("2025-05-01", "A", "", "100", ""), ("2025-05-01", "B", "", "200", ""), ("2025-05-09", "C", "", "", "50")],
        start="2025-04-01", end="2025-05-31",
    )
    world.bank([("2025-08-02", "D", "", "20", "")], opening="9000", start="2025-08-01", end="2025-08-31")
    (b,) = load_bank_money(world.conn, date(2026, 1, 1))
    on = {d: b.on(date.fromisoformat(d)) for d in (
        "2025-03-31", "2025-04-01", "2025-05-01", "2025-05-31", "2025-07-15", "2025-08-01", "2025-12-01",
    )}
    assert on == {
        # Nothing is made up before the first statement.
        "2025-03-31": None,
        "2025-04-01": D(10000), "2025-05-01": D(9700), "2025-05-31": D(9750),
        # No statement for June and July: the last printed balance stays.
        "2025-07-15": D(9750), "2025-08-01": D(9000), "2025-12-01": D(8980),
    }
    assert b.gaps == ((date(2025, 6, 1), date(2025, 7, 31)),)
    assert (b.balance, b.as_of) == (D(8980), date(2025, 8, 31))
    (then,) = load_bank_money(world.conn, date(2025, 5, 5))
    assert (then.balance, then.as_of, then.gaps) == (D(9700), date(2025, 5, 5), ())
    (before,) = load_bank_money(world.conn, date(2025, 1, 1))
    assert (before.balance, before.as_of) == (None, None)


def test_whose_money_it_is(family: World) -> None:
    ledger = load_ledger(family.conn)
    assert bank_total(bank_in_scope(ledger)) == 6000 + 10500 + 10700
    # The HUF's is the family's, never Ravi's.
    assert bank_total(bank_in_scope(ledger, pan=RAVI)) == 10500
    assert bank_in_scope(ledger, bucket="mutual_funds") == []
    # A token for one person sees only that person's; one for everybody sees the HUF's too.
    assert [b.account.owner_label for b in restrict_ledger(ledger, [RAVI]).bank_money] == ["Ravi"]
    assert len(restrict_ledger(ledger, [ASHA, RAVI]).bank_money) == 3


def test_it_is_in_net_worth_and_in_no_return(family: World) -> None:
    family.event("2025-06-02", "1000")
    ov, funds = overview(family), overview(family, bucket="mutual_funds")
    assert D(ov.net_worth or 0) == D(funds.net_worth or 0) + 27200
    for name in ("total_invested", "total_gain", "xirr_pct", "twr_pct"):
        assert getattr(ov, name) == getattr(funds, name)
    rows = {r.label: r for r in ov.allocation_rows}
    assert rows["Bank"].market_value == "27200.00"
    assert sum(D(r.market_value or 0) for r in ov.allocation_rows) == D(ov.net_worth or 0)
    assert "Bank" not in {r.label for r in funds.allocation_rows}
    assert not funds.bank.accounts


def test_old_balances_count_and_are_named(family: World) -> None:
    ov = overview(family)
    assert ov.bank.old_value == 21200
    (reason,) = [r for r in ov.net_worth_quality.reasons if r.code == "bank_balance_old"]
    assert (reason.count, reason.value) == (2, D(21200))
    assert "31 Mar 2026" in (reason.detail or "")
    assert "is from old bank statements." in ov.lead_sentence
    assert ov.gain_quality.reasons == ()
    fresh = overview(family, ASHA)
    assert fresh.bank.old_value is None and fresh.net_worth == "6000.00"
    assert "all of it in bank accounts" in fresh.lead_sentence


def test_an_unknown_balance_is_named_not_zero(family: World) -> None:
    then = date(2024, 1, 1)
    bank = bank_in_net_worth(load_ledger(family.conn, as_of=then), today=then, staleness={})
    assert bank.value is None and [b.balance for b in bank.accounts] == [None] * 3


def test_the_chart_ends_at_net_worth_and_marks_where_accounts_begin(family: World) -> None:
    family.event("2024-06-02", "1000")
    with write_tx(family.conn):
        family.conn.execute(
            "INSERT INTO prices (instrument_id, as_of, source, price) VALUES (?, ?, 'amfi', '120')",
            (family.fund, RECENT),
        )
    ov = overview(family)
    first, last = ov.twr_series[0], ov.twr_series[-1]
    assert first.bank_value is None and last.bank_value == "27200.00"
    assert last.portfolio_value == ov.net_worth == "28400.00"
    got = client(family).get("/api/overview?period=ALL").json()
    assert [(s["day"], len(s["accounts"])) for s in got["bank"]["starts"]] == [("2025-04-01", 3)]
    assert (got["bank"]["value"], got["bank"]["old_value"]) == ("27200.00", "21200.00")


def test_an_overdrawn_account_lowers_net_worth(world: World) -> None:
    world.bank([("2025-05-01", "A", "", "15000", "")], end=RECENT)
    ov = overview(world)
    assert ov.net_worth == "-5000.00"
    assert ov.asset_mix == [] or "Bank" not in {s.label for s in ov.asset_mix}


def test_the_familys_rows_add_up_with_the_huf_on_its_own(family: World) -> None:
    family.event("2025-06-02", "1000")
    api = client(family)
    got = api.get("/api/summary-v2").json()
    assert [(h["label"], h["net_worth"]) for h in got["bank_holders"]] == [("Ravi Sharma HUF", "10700.00")]
    rows = [D(r["net_worth"]) for r in (*got["people"], *got["bank_holders"])]
    assert sum(rows) == D(api.get("/api/overview").json()["net_worth"])
    assert got["no_owner_net_worth"] is None
    # Ravi has no holdings, only a bank account.
    assert {p["label"] for p in got["people"]} == {"Asha", "Ravi"}


def test_a_new_statement_reaches_the_cached_ledger(world: World) -> None:
    cache = LedgerCache(world.cfg.db_path)
    try:
        assert cache.get().bank_money == ()
        world.bank([("2025-05-01", "A", "", "100", "")])
        assert [b.balance for b in cache.get().bank_money] == [D(9900)]
        with write_tx(world.conn):
            world.conn.execute("INSERT INTO bank_dismissed_loans VALUES ('X', '2026-01-01')")
        assert cache.get() is cache.get()
    finally:
        cache.close()


def test_family_money_that_only_one_side_knows_about(world: World) -> None:
    """Ravi's statement ends in March. Asha's shows what he sent and got after that."""
    said = "NEFT {}-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN5202604{}"
    world.bank(
        [
            ("2026-03-20", said.format("CR", "2000001"), "", "", "300"),
            ("2026-04-10", said.format("CR", "2100002"), "", "", "5000"),
            ("2026-04-12", said.format("DR", "2200003"), "", "2000", ""),
            ("2026-04-13", said.format("CR", "2200004"), "", "", "1"),
        ],
        start="2026-03-01", end=RECENT,
    )
    world.bank([("2025-06-01", "Salary", "", "", "500")], who="Ravi")
    found = untold_transfers(world.book(), load_ledger(world.conn).bank_money)
    # March's is in a month Ravi's statement covers, so it isn't about the old balance.
    assert [(t.owner_label, t.day.isoformat(), t.amount) for t in found] == [
        ("Ravi", "2026-04-10", D(5000)), ("Ravi", "2026-04-12", D(-2000)),
    ]
    got = client(world).get("/api/net-worth-notes").json()
    (unsure,) = got["unsure_balances"]
    assert (unsure["owner"], unsure["as_of"], unsure["balance"]) == ("Ravi", "2026-03-31", "10500.00")
    assert (unsure["left"], unsure["reached"]) == ("5000.00", "2000.00")
    assert [t["left"] for t in unsure["transfers"]] == [True, False]
    asha = client(world).get(f"/api/net-worth-notes?pan_id={world.ids['Asha']}").json()
    assert asha["unsure_balances"] == [] and asha["us_account"] is None


def test_an_old_balance_is_never_wrong_by_more_than_itself(world: World) -> None:
    """Far more left the account than it held, as other money reached it that nobody here can see."""
    said = "NEFT CR-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN5202604{}"
    world.bank(
        [("2026-04-10", said.format("2100002"), "", "", "90000"), ("2026-05-10", said.format("2100003"), "", "", "80000")],
        start="2026-03-01", end=RECENT,
    )
    world.bank([("2025-06-01", "Salary", "", "", "500")], who="Ravi")
    (found,) = unsure_balances(untold_transfers(world.book(), load_ledger(world.conn).bank_money))
    assert (found.left, found.reached) == (170000, 0)
    assert found.balance == found.too_high_by_at_most == 10500


def test_an_overdrawn_old_balance_has_no_such_limit(world: World) -> None:
    said = "NEFT CR-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN52026042100002"
    world.bank([("2026-04-10", said, "", "", "90000")], start="2026-03-01", end=RECENT)
    world.bank([("2025-06-01", "Rent", "", "15000", "")], who="Ravi")
    (found,) = unsure_balances(untold_transfers(world.book(), load_ledger(world.conn).bank_money))
    assert (found.balance, found.too_high_by_at_most) == (D(-5000), None)


def test_a_linked_huf_is_a_person_of_its_own(family: World) -> None:
    from chavanni.core.bank.huf_links import link_huf

    link_huf(family.conn, "huf:ravi sharma", add_pan(family))
    got = client(family).get("/api/summary-v2").json()
    assert got["bank_holders"] == []
    assert D("10700.00") in {D(p["net_worth"]) for p in got["people"]}


def test_someone_with_only_a_bank_account_has_a_net_worth_line(world: World) -> None:
    world.bank([("2025-06-01", "Salary", "", "", "500")], who="Ravi", start="2025-05-01", end=RECENT)
    data = overview(world, RAVI)
    first, last = data.twr_series[0], data.twr_series[-1]
    assert (first.as_of, last.as_of) == ("2025-05-01", TODAY.isoformat())
    assert last.portfolio_value == last.bank_value == data.net_worth
    assert D(last.portfolio_value) - D(first.portfolio_value) == 500
    # Nothing was invested, so there is no growth to show.
    assert {(p.invested, p.twr_pct) for p in data.twr_series} == {("0.00", None)}
    assert len(data.twr_series) <= 400
    # Bank money is no asset type.
    assert overview(world, RAVI, bucket="epf").twr_series == []
