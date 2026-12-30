"""Dollar cash at a US broker: what moves it, when it can't be relied on, and where it counts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.analytics.contributions import deposit_contributions
from chavanni.core.analytics.overview import compute_overview
from chavanni.core.analytics.returns import portfolio_totals
from chavanni.core.broker_deposits import (
    BROKER_DEPOSITS_KEY,
    BrokerDepositsError,
    load_broker_deposits,
    save_broker_deposits,
)
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.fx import _transfer_rates
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import compute_holdings, load_ledger, replay_lots
from chavanni.core.ledger.mutations import delete_events
from chavanni.core.ledger.quality import US_WALLET_INCOMPLETE, holding_quality
from chavanni.core.ledger.us_wallet import UsWallet
from chavanni.core.rsu import STOCK_PLAN_KEY
from chavanni.mcp.server import restrict_ledger
from tests.support.corporate_action_world import PAN_A, PAN_B, World

TODAY = date(2026, 12, 20)
BROKER = "Sample US Broker"
KNOWN = {"cost_known": True, "acquired_known": True}


def transfer(day: str, usd: str | None, owner: str = "A", **extra: object) -> dict[str, object]:
    return {
        "date": day, "owner_label": owner, "broker": BROKER, "bank": None,
        "amount_inr": "9000", "gst_inr": None, "tcs_inr": None, "bank_fee_inr": None,
        "usd": usd, "rate": None if usd is None else "90", "kind": None, "source_file": "a.xlsx",
        **extra,
    }


class UsWorld(World):
    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path)
        # Written differently from the broker in the deposits.
        self.us_a = self.account(PAN_A, "U1", "sample us  BROKER")
        self.us_b = self.account(PAN_B, "U2", BROKER)
        self.share = self.us_holding("Sample US Co", "equity")
        for day in {"2026-06-01", TODAY.isoformat(), today_ist().isoformat()}:
            self.dollar_rate(day, "90")
        self.price(self.share, "130", "2026-12-18", "yahoo_us")

    def ledger(self, basis: str = "book"):
        return load_ledger(self.conn, as_of=TODAY, basis=basis)

    def wallets(self) -> dict[str, UsWallet]:
        return {w.owner_pan: w for w in self.ledger().us_wallets}

    def wallet(self) -> UsWallet:
        (only,) = self.ledger().us_wallets
        return only

    def totals(self, pan: str | None = None):
        ledger = self.ledger()
        rep = replay_lots(ledger)
        return portfolio_totals(
            ledger, compute_holdings(ledger, rep, pan=pan), pan=pan, replay=rep
        )

    def overview(self, pan: str | None = None, bucket: str = "all"):
        return compute_overview(
            self.ledger(), self.conn, self.cfg, pan=pan, bucket=bucket, period="ALL", today=TODAY
        )


@pytest.fixture
def world(tmp_path: Path):
    w = UsWorld(tmp_path)
    yield w
    w.conn.close()


def _trade(w: UsWorld, acc: int) -> None:
    w.event(acc, w.share, "BUY", "2026-06-02", "3", "300", fees="1.50")
    w.event(acc, w.share, "SELL", "2026-06-03", "1", "120", fees="0.25")
    w.event(acc, w.share, "DIVIDEND", "2026-06-04", "2", "10", detail={"foreign_tax_withheld": "2.50"})


def test_every_part_of_the_balance(world: UsWorld) -> None:
    _trade(world, world.us_a)
    save_broker_deposits(
        world.conn,
        [transfer("2026-06-01", "500"), transfer("2026-07-01", "50", direction="out")],
    )
    w = world.wallet()
    t = w.totals
    assert (t.deposited, t.sold, t.dividends, t.tax_withheld, t.bought, t.fees, t.withdrawn) == tuple(
        Decimal(x) for x in ("500", "120", "7.50", "2.50", "300", "1.75", "50")
    )
    assert w.balance == Decimal("275.75") == (
        t.deposited + t.sold + t.dividends + t.interest - t.bought - t.fees - t.withdrawn
    )
    assert [(e.kind, e.amount, e.balance) for e in w.entries] == [
        ("deposit", Decimal("500"), Decimal("500")),
        ("buy", Decimal("-301.50"), Decimal("198.50")),
        ("sell", Decimal("119.75"), Decimal("318.25")),
        ("dividend", Decimal("7.50"), Decimal("325.75")),
        ("withdrawal", Decimal("-50"), Decimal("275.75")),
    ]
    assert w.counted and w.last_day == date(2026, 7, 1)


def test_rows_that_move_no_cash_are_left_out(world: UsWorld) -> None:
    save_broker_deposits(world.conn, [transfer("2026-06-01", "500")])
    acc, share = world.us_a, world.share
    for kind in ("RSU_VEST", "TRANSFER_IN", "OPENING_LOT", "DIVIDEND_REINVEST"):
        world.event(acc, share, kind, "2026-06-02", "1", "100", detail=KNOWN)
    # Paid from salary, not from the wallet.
    world.event(acc, share, "BUY", "2026-06-02", "1", "85", detail={**KNOWN, STOCK_PLAN_KEY: "ESPP"})
    world.event(world.acc_a, share, "BUY", "2026-06-02", "1", "100")
    world.event(acc, world.instrument(), "BUY", "2026-06-02", "1", "100")
    assert [e.kind for e in world.wallet().entries] == ["deposit"]


def test_reversed_rows_dont_count(world: UsWorld) -> None:
    bought = world.event(world.us_a, world.share, "BUY", "2026-06-02", "1", "100")
    save_broker_deposits(world.conn, [transfer("2026-06-01", "500")])
    assert world.wallet().balance == Decimal("400")
    delete_events(world.conn, [bought])
    assert world.wallet().balance == Decimal("500")


def test_money_in_comes_first_on_the_same_day(world: UsWorld) -> None:
    world.event(world.us_a, world.share, "BUY", "2026-06-01", "1", "100")
    world.event(world.us_a, world.share, "SELL", "2026-06-01", "1", "110")
    save_broker_deposits(world.conn, [transfer("2026-06-01", "50")])
    w = world.wallet()
    assert [e.kind for e in w.entries] == ["deposit", "sell", "buy"] and w.counted


@pytest.mark.parametrize(("spent", "counted"), [("100.04", True), ("101", False)])
def test_a_balance_below_zero_is_shown_not_hidden(world: UsWorld, spent: str, counted: bool) -> None:
    world.event(world.us_a, world.share, "BUY", "2026-06-02", "1", spent)
    save_broker_deposits(world.conn, [transfer("2026-06-01", "100")])
    w = world.wallet()
    assert w.balance == Decimal("100") - Decimal(spent) and w.counted is counted
    if not counted:
        assert "below zero on 2026-06-02" in w.problems[0] and spent not in w.problems[0]
    # Neither shows as a holding: cents of rounding aren't money owed.
    assert not any(h.us_wallet for h in compute_holdings(world.ledger()))


def test_unknown_amounts_and_accounts_are_named(world: UsWorld) -> None:
    world.event(world.us_a, world.share, "BUY", "2026-06-03", "1", "0", detail={"cost_known": False})
    save_broker_deposits(
        world.conn,
        [
            transfer("2026-06-01", "500"),
            transfer("2026-06-02", None),
            transfer("2026-06-01", "70", owner="B", broker="Another Broker"),
        ],
    )
    got = world.wallets()
    assert got[PAN_A].problems == (
        "2 entries have no known dollar amount and are left out, the first on 2026-06-02.",
    )
    assert "No account of this person is at “Another Broker”" in got[PAN_B].problems[0]


def test_only_people_with_deposits_have_a_wallet(world: UsWorld) -> None:
    for acc in (world.us_a, world.us_b):
        world.event(acc, world.share, "BUY", "2026-06-02", "1", "100")
    assert world.ledger().us_wallets == ()
    save_broker_deposits(world.conn, [transfer("2026-06-01", "500"), transfer("2026-12-20", "9")])
    assert world.wallet().owner_pan == PAN_A
    assert world.wallet().balance == Decimal("409")
    # On an earlier date, a later deposit isn't in yet.
    (then,) = load_ledger(world.conn, as_of=date(2026, 12, 1)).us_wallets
    assert then.balance == Decimal("400")
    save_broker_deposits(world.conn, [transfer("2026-06-01", "150", owner="B")])
    assert {p: w.balance for p, w in world.wallets().items()} == {
        PAN_A: Decimal("409"), PAN_B: Decimal("50"),
    }
    (both,) = [h for h in compute_holdings(world.ledger()) if h.us_wallet]
    assert (both.market_value, both.owner_pans) == (Decimal("41310"), (PAN_B, PAN_A))


def test_net_worth_and_returns_count_it(world: UsWorld) -> None:
    _trade(world, world.us_a)
    for day in ("2026-06-02", "2026-06-03", "2026-06-04"):
        world.dollar_rate(day, "90")
    before = world.totals()
    save_broker_deposits(world.conn, [transfer("2026-06-01", "500")])
    after = world.totals()
    assert after.us_wallet_value == Decimal("29317.50")
    assert after.net_worth == before.net_worth + Decimal("29317.50")
    # $325.75 at an average of ₹18.36: ₹9,000 sent for $500, and sales and dividends at ₹90.
    left = Decimal("9000") * Decimal("198.50") / 500 + Decimal("127.25") * 90
    assert after.invested == before.invested + left
    assert after.gain == before.gain + Decimal("29317.50") - left
    assert after.fd_snapshot_value is None
    ov = world.overview()
    assert ov.us_wallet_value == "29317.50"
    assert {a.label: a.market_value for a in ov.allocation_rows}["Cash"] == "29317.50"
    # What was paid for it is known, unlike a deposit saved only as a balance.
    rows = (*ov.allocation_rows, *ov.asset_rows, *ov.investment_rows)
    assert "fd_snapshot_only" not in {r.code for row in rows for r in row.quality.reasons}
    assert "Cash at US brokers counts in rupees" in ov.lead_sentence
    assert ov.net_worth_quality.state == "exact"
    (native,) = [h for h in compute_holdings(world.ledger("native")) if h.us_wallet]
    assert native.market_value == Decimal("325.75") and native.unrealized_gain is None


def test_an_incomplete_wallet_stays_out_and_says_so(world: UsWorld) -> None:
    world.event(world.us_a, world.share, "BUY", "2026-06-02", "1", "400")
    world.event(world.us_a, world.share, "SELL", "2026-06-03", "1", "500")
    save_broker_deposits(world.conn, [transfer("2026-06-01", "100")])
    assert world.wallet().balance == Decimal("200") and not world.wallet().counted
    assert world.totals().us_wallet_value is None
    codes = [r.code for r in world.overview().net_worth_quality.reasons]
    assert codes == [US_WALLET_INCOMPLETE]
    assert world.overview(PAN_B).net_worth_quality.reasons == ()


def test_cash_entered_by_hand_isnt_counted_twice(world: UsWorld) -> None:
    cash = world.us_holding("Broker USD cash", "custom")
    note = world.us_holding("Sample US note", "custom")
    for inst in (cash, note):
        world.event(world.us_a, inst, "BUY", "2026-12-01", "1", "80", detail=KNOWN)
    world.event(world.us_b, cash, "BUY", "2026-12-01", "1", "80", detail=KNOWN)
    save_broker_deposits(world.conn, [transfer("2026-06-01", "500")])
    held = {h.instrument_id: h for h in compute_holdings(world.ledger(), pan=PAN_A)}
    assert cash not in held and note in held
    (wallet,) = [h for h in held.values() if h.us_wallet]
    assert wallet.market_value == Decimal("45000")
    assert [r.name for r in world.wallet().replaced] == ["Broker USD cash"]
    # B has no wallet, so what B typed still counts, and A can still open the old entry.
    assert cash in {h.instrument_id for h in compute_holdings(world.ledger(), pan=PAN_B)}
    detail = world.client().get(f"/api/holdings/{cash}?pan_id={world.pan_id(PAN_A)}")
    assert detail.status_code == 200 and len(detail.json()["events"]) == 1

    # A wallet that can't be relied on replaces nothing.
    world.event(world.us_a, world.share, "BUY", "2026-06-02", "1", "900")
    assert world.wallet().replaced == ()
    assert cash in {h.instrument_id for h in compute_holdings(world.ledger(), pan=PAN_A)}


def test_no_exchange_rate_leaves_the_rupee_value_unknown(world: UsWorld) -> None:
    save_broker_deposits(world.conn, [transfer("2026-06-01", "500")])
    later = date(2030, 1, 1)
    ledger = load_ledger(world.conn, as_of=later)
    (h,) = compute_holdings(ledger)
    assert h.market_value is None and h.fx_missing_date == later
    assert [r.code for r in holding_quality(ledger, h).reasons] == ["fx_rate_missing"]


def test_the_cache_notices_saved_transfers(world: UsWorld) -> None:
    cache = LedgerCache(world.cfg.db_path)
    try:
        assert cache.get(TODAY).us_wallets == ()
        save_broker_deposits(world.conn, [transfer("2026-06-01", "500")])
        assert cache.get(TODAY).us_wallets[0].balance == Decimal("500")
        assert cache.get(TODAY) is cache.get(TODAY)
    finally:
        cache.close()


def test_a_token_for_one_person_sees_only_their_wallet(world: UsWorld) -> None:
    save_broker_deposits(
        world.conn, [transfer("2026-06-01", "500"), transfer("2026-06-01", "70", owner="B")]
    )
    assert [w.owner_pan for w in restrict_ledger(world.ledger(), [PAN_B]).us_wallets] == [PAN_B]


def test_a_damaged_list_doesnt_stop_the_ledger(world: UsWorld) -> None:
    _trade(world, world.us_a)
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, '{', '2026-12-01')",
            (BROKER_DEPOSITS_KEY,),
        )
    got = world.client().get("/api/us-wallet").json()
    assert got["wallets"] == [] and got["total"] is None and got["errors"]
    codes = [r.code for r in world.overview().net_worth_quality.reasons]
    assert US_WALLET_INCOMPLETE in codes


def test_routes_show_balances_and_the_statement(world: UsWorld) -> None:
    _trade(world, world.us_a)
    save_broker_deposits(
        world.conn, [transfer("2026-06-01", "500"), transfer("2026-06-01", "70", owner="B")]
    )
    client = world.client()
    got = client.get("/api/us-wallet").json()
    assert [(w["label"], w["balance"], w["balance_inr"]) for w in got["wallets"]] == [
        ("A", "325.75", "29317.50"), ("B", "70.00", "6300.00"),
    ]
    assert (got["total"], got["total_inr"]) == ("395.75", "35617.50")
    one, pan_id = got["wallets"][0]["instrument_id"], world.pan_id(PAN_A)
    page = client.get(
        "/api/us-wallet/statement",
        params={"pan_id": pan_id, "instrument_id": one, "limit": 2, "offset": 1},
    ).json()
    assert page["total_count"] == 4
    assert [(e["kind"], e["money_in"], e["money_out"], e["balance"]) for e in page["entries"]] == [
        ("sell", "119.75", None, "318.25"), ("buy", None, "301.50", "198.50"),
    ]
    assert PAN_A not in client.get("/api/us-wallet").text
    assert client.get("/api/us-wallet?bucket=mutual_funds").json()["wallets"] == []
    assert client.get("/api/us-wallet?bucket=india_stocks").json()["wallets"] == []
    assert client.get("/api/us-wallet?bucket=us_stocks").json() == client.get("/api/us-wallet").json()
    missing = client.get("/api/us-wallet/statement", params={"pan_id": pan_id, "instrument_id": 1})
    assert missing.status_code == 404

    # It opens like any holding, and nothing about it needs fixing.
    detail = client.get(f"/api/holdings/{one}").json()
    assert detail["holding"]["us_wallet"] is True and detail["events"] == detail["lots"] == []
    assert detail["holding"]["native_market_value"] == "395.75"
    assert detail["holding"]["quality"]["state"] == "exact"
    health = client.get("/api/data-health")
    assert health.status_code == 200 and str(one) not in health.text


def test_a_withdrawal_is_money_out_and_never_a_deposit(world: UsWorld) -> None:
    rows = [
        transfer("2026-06-01", "500", kind="lump_sum"),
        transfer("2026-06-10", "100", direction="out", amount_inr="9500", rate="95"),
    ]
    assert save_broker_deposits(world.conn, rows).added == 2
    again = save_broker_deposits(world.conn, rows)
    assert (again.added, again.already_saved) == (0, 2)
    assert world.wallet().balance == Decimal("400")
    saved = load_broker_deposits(world.conn)
    (given,) = deposit_contributions(saved).values()
    assert (given.inr.lump_sum, given.usd.lump_sum) == (Decimal("9000"), Decimal("500"))
    months = {m.month_key: (m.inflow, m.outflow) for m in world.overview().monthly_cashflows}
    assert months["2026-06"] == ("9000.00", "9500.00")
    # The rate got back isn't what any purchase cost.
    assert {d for _owner, d in _transfer_days(world)} == {date(2026, 6, 1)}


def _transfer_days(world: UsWorld) -> set[tuple[str, date]]:
    return {
        (owner, day)
        for owner, days in _transfer_rates(world.conn).items()
        for day in days
    }


def test_rows_saved_before_withdrawals_stay_as_they_were(world: UsWorld) -> None:
    save_broker_deposits(world.conn, [transfer("2026-06-01", "500")])

    def stored() -> str:
        sql = "SELECT value FROM app_settings WHERE key = ?"
        return str(world.conn.execute(sql, (BROKER_DEPOSITS_KEY,)).fetchone()[0])

    before = stored()
    assert "direction" not in before
    save_broker_deposits(world.conn, [transfer("2026-06-01", "500", direction="in")])
    assert stored() == before


@pytest.mark.parametrize("extra", [{"direction": "back"}, {"direction": "out", "kind": "sip"}])
def test_a_wrong_direction_is_refused(world: UsWorld, extra: dict[str, object]) -> None:
    with pytest.raises(BrokerDepositsError):
        save_broker_deposits(world.conn, [transfer("2026-06-01", "500", **extra)])
