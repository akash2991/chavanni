"""Price history from Yahoo: failures are shown, and a split never gives a wrong price."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from fractions import Fraction
from pathlib import Path

import httpx
import pytest
from tests.support.corporate_action_world import PAN_A, PAN_B, World

from chavanni.core.analytics.returns import returns_left_out, twr_and_series
from chavanni.core.db.connect import connect_rw, write_tx
from chavanni.core.db.migrate import migrate
from chavanni.core.feeds.historical_equity import (
    HistoryUnavailableError,
    sync_historical_equity_prices,
)
from chavanni.core.feeds.lookups import PER_HOLDING_LOOKUPS_KEY
from chavanni.core.feeds.nse_bhavcopy import BhavcopyRow, _upsert_latest
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.corporate_actions import (
    create_action,
    delete_action,
    edit_action,
    parse_draft,
)
from chavanni.core.ledger.engine import compute_holdings, load_ledger
from chavanni.core.ledger.models import HoldingSummary
from chavanni.core.ledger.quality import holding_quality
from chavanni.core.ledger_export import (
    build_export_preview,
    commit_ledger_export,
    export_ledger_archive,
    parse_ledger_export,
)
from chavanni.core.settings import set_app_settings

TODAY = date(2026, 12, 10)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    w = World(tmp_path)
    yield w
    w.conn.close()


def _share(world: World, ticker: str = "ALPHA", isin: str | None = "INE000A01011") -> int:
    iid = world.instrument("equity", f"{ticker} Ltd", isin)
    with write_tx(world.conn):
        world.conn.execute("UPDATE instruments SET ticker = ? WHERE id = ?", (ticker, iid))
    return iid


def _ts(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, 5, tzinfo=UTC).timestamp())


def _yahoo(
    start: date, closes_until: Mapping[date, float | None], splits: Mapping[date, float]
) -> httpx.Response:
    """Weekly closes, given as Yahoo does: per unit of today."""
    days, closes, day = [], [], start
    while day <= TODAY:
        days.append(_ts(day))
        closes.append(next(px for until, px in sorted(closes_until.items()) if day <= until))
        day += timedelta(days=7)
    events = {str(_ts(d)): {"date": _ts(d), "numerator": n, "denominator": 1} for d, n in splits.items()}
    result = {
        "timestamp": days,
        "indicators": {"quote": [{"close": closes}]},
        "events": {"splits": events},
    }
    return httpx.Response(200, json={"chart": {"result": [result]}})


def _sync(world: World, answer: httpx.Response, **kwargs) -> tuple[dict, int]:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return answer

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        return sync_historical_equity_prices(world.conn, http, as_of=TODAY, **kwargs), len(asked)


def _history(world: World, iid: int) -> dict[date, D]:
    return {
        date.fromisoformat(r[0]): D(r[1])
        for r in world.conn.execute(
            "SELECT as_of, price FROM prices WHERE instrument_id = ? AND source = 'yahoo_historical'",
            (iid,),
        )
    }


def _price_file(world: World, day: date, isin: str, price: str, ticker: str = "ALPHA") -> None:
    _upsert_latest(world.conn, [BhavcopyRow(day, ticker, "EQ", isin, D(price), D(price))])


@pytest.mark.parametrize("refused", [429, 403])
def test_nothing_loaded_is_a_failure(world: World, refused: int) -> None:
    world.buy(world.acc_a, _share(world), "2025-01-06", "10", "1000")
    with pytest.raises(HistoryUnavailableError):
        _sync(world, httpx.Response(refused))
    # Yahoo not knowing a ticker is an answer.
    assert _sync(world, httpx.Response(404))[0]["failed_tickers"] == ["ALPHA"]


def test_history_is_still_loaded_after_a_week_of_daily_prices(world: World) -> None:
    """The daily price file filled in a few days before the history could be loaded."""
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-06", "10", "1000")
    for n in range(8):
        _price_file(world, TODAY - timedelta(days=n), "INE000A01011", "150")
    answer = _yahoo(date(2025, 1, 1), {date.max: 120.0}, {})
    assert _sync(world, answer, only_gaps=True)[0]["synced_instruments"] == 1
    assert min(_history(world, iid)) == date(2025, 1, 1)
    assert _sync(world, answer, only_gaps=True)[1] == 0


SPLIT_DAY = date(2025, 6, 16)
# A 2:1 split and a 4:1 bonus on one day: 10 units for 1. Yahoo's closes count both, its event one.
SAME_DAY = _yahoo(date(2025, 1, 1), {date.max: 930.0}, {SPLIT_DAY: 2})


def _draft(iid: int, kind: str, ratio_num: str, ex_date: date):
    return parse_draft(
        instrument_id=iid,
        action_kind=kind,
        ex_date=ex_date.isoformat(),
        ratio_num=ratio_num,
        ratio_den="1",
    )


def _record(world: World, iid: int, kind: str, ratio_num: str, ex_date: date = SPLIT_DAY) -> None:
    create_action(world.conn, _draft(iid, kind, ratio_num, ex_date))


def test_split_and_bonus_on_one_day(world: World) -> None:
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-08", "10", "93000")
    _price_file(world, TODAY, "INE000A01011", "930")
    _sync(world, SAME_DAY)
    # Bought at 9,300, so 1,860 can't have been the price: no price is better than that one.
    assert min(_history(world, iid)) >= SPLIT_DAY

    _record(world, iid, "SPLIT", "2")
    _record(world, iid, "BONUS", "4")
    # The time without prices is asked for again, now with the recorded actions.
    _sync(world, SAME_DAY, only_gaps=True)
    history = _history(world, iid)
    assert min(history) == date(2025, 1, 1)
    assert {px for day, px in history.items() if day < SPLIT_DAY} == {D("9300")}
    assert {px for day, px in history.items() if day >= SPLIT_DAY} == {D("930")}


@pytest.mark.parametrize("isin", ["INE000A01011", "INE000A01029"])
def test_recording_both_actions_corrects_saved_prices(world: World, isin: str) -> None:
    """An old, low cost can't show that the saved prices are too low, but the recorded actions can.

    With the ISIN from before the split, the history stops at the split until it is recorded.
    """
    iid = _share(world, isin=isin)
    world.event(world.acc_a, iid, "OPENING_LOT", "2025-01-08", "10", "9000")
    _price_file(world, TODAY, "INE000A01011", "930")
    _sync(world, SAME_DAY)
    assert _history(world, iid)[date(2025, 1, 1)] == D("1860")

    _record(world, iid, "SPLIT", "2")
    _record(world, iid, "BONUS", "4")
    assert _sync(world, SAME_DAY, only_gaps=True)[1] == 1
    assert {px for day, px in _history(world, iid).items() if day < SPLIT_DAY} == {D("9300")}
    # They are right now, so Yahoo isn't asked again.
    assert _sync(world, SAME_DAY, only_gaps=True)[1] == 0


def test_saved_prices_wait_until_yahoo_lists_a_recorded_bonus(world: World) -> None:
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-08", "10", "2200")
    _price_file(world, TODAY, "INE000A01011", "110")
    # Yahoo's closes count the bonus from its first day, but its list of events doesn't have it yet.
    early = _yahoo(date(2025, 1, 1), {date.max: 110.0}, {})
    _sync(world, early)
    _record(world, iid, "BONUS", "1")
    _sync(world, early, only_gaps=True)
    assert _history(world, iid)[date(2025, 1, 1)] == D("110")
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 110.0}, {SPLIT_DAY: 2}), only_gaps=True)
    assert _history(world, iid)[date(2025, 1, 1)] == D("220")


@pytest.mark.parametrize("cost", ["300", "2500"])
def test_a_repair_spoils_no_right_price(world: World, cost: str) -> None:
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2025-01-08", "10", cost)
    _price_file(world, TODAY, "INE000A01011", "50")
    # Saved while Yahoo listed both actions. It then lists only the first, but adjusts for both.
    both = {SPLIT_DAY: 2, date(2026, 6, 15): 2}
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 50.0}, both))
    saved = _history(world, iid)
    _record(world, iid, "SPLIT", "2")
    _record(world, iid, "BONUS", "4")  # shows the prices before it too low, so Yahoo is asked
    answer = _yahoo(date(2025, 1, 1), {date.max: 50.0}, {SPLIT_DAY: 2})
    assert _sync(world, answer, only_gaps=True)[1] == 1
    history = _history(world, iid)
    assert history.keys() == saved.keys()
    for day, px in saved.items():
        assert history[day] == px if day >= SPLIT_DAY else history[day] >= px


def _forget(world: World, iid: int, since: date, until: date, source: str = "%") -> None:
    """Leave a gap in the saved history."""
    with write_tx(world.conn):
        world.conn.execute(
            "DELETE FROM prices WHERE instrument_id = ? AND as_of BETWEEN ? AND ? AND source LIKE ?",
            (iid, since.isoformat(), until.isoformat(), source),
        )


@pytest.mark.parametrize("gap", [False, True])
@pytest.mark.parametrize("recorded", [False, True])
def test_saved_prices_wait_while_yahoo_misses_a_later_consolidation(
    world: World, recorded: bool, gap: bool
) -> None:
    # Recorded: the share has its ISIN from before the split, so its history stops there.
    iid = _share(world, isin="INE000A01029" if recorded else "INE000A01011")
    world.event(world.acc_a, iid, "OPENING_LOT", "2025-01-08", "10", "300")
    _price_file(world, TODAY, "INE000A01011", "50")
    later = date(2026, 6, 15)
    both = _yahoo(date(2025, 1, 1), {date.max: 50.0}, {SPLIT_DAY: 2, later: 0.5})
    _sync(world, both)
    if gap:
        _forget(world, iid, date(2025, 3, 1), date(2025, 4, 15))
    saved = _history(world, iid)
    assert {px for day, px in saved.items() if day < SPLIT_DAY} == {D("50")}
    assert (max(saved) < SPLIT_DAY) == recorded

    _record(world, iid, "SPLIT", "2")
    if recorded:
        _record(world, iid, "SPLIT", "0.5", later)
    else:
        _record(world, iid, "BONUS", "4")
    incomplete = _yahoo(date(2025, 1, 1), {date.max: 50.0}, {SPLIT_DAY: 2})
    for _ in range(2):  # it asks again each time
        assert _sync(world, incomplete, only_gaps=True)[1] == 1
        assert _history(world, iid) == saved

    _sync(world, both, only_gaps=True)
    history = _history(world, iid)
    before = D("50") if recorded else D("250")
    assert {px for day, px in history.items() if day < SPLIT_DAY} == {before}
    assert {px for day, px in history.items() if SPLIT_DAY <= day < later} == {D("25")}
    assert {px for day, px in history.items() if day >= later} == {D("50")}
    assert _sync(world, both, only_gaps=True)[1] == 0


@pytest.mark.parametrize("ratio", ["2", "0.5", "0.8"])
def test_a_gap_is_filled_when_yahoo_misses_no_consolidation(world: World, ratio: str) -> None:
    """A bonus that Yahoo didn't list at first, or a consolidation that it doesn't adjust for."""
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2025-01-08", "10", "300")
    _price_file(world, TODAY, "INE000A01011", "50")
    # Yahoo's closes. A share can also fall on the day of its consolidation, here from 50 to 41.
    # From 125 to 110 is too close to call, so there the exchange's close decides.
    before, after = {"2": (50.0, 50.0), "0.5": (25.0, 41.0), "0.8": (100.0, 110.0)}[ratio]
    if ratio == "0.8":
        _price_file(world, SPLIT_DAY - timedelta(days=5), "INE000A01011", "100")
    closes = {SPLIT_DAY - timedelta(days=1): before, date.max: after}
    _sync(world, _yahoo(date(2025, 1, 1), closes, {}))
    _forget(world, iid, date(2025, 3, 1), date(2025, 4, 15))
    if ratio != "2":
        _record(world, iid, "SPLIT", ratio)
    answer = _yahoo(date(2025, 1, 1), closes, {SPLIT_DAY: 2} if ratio == "2" else {})
    _sync(world, answer, only_gaps=True)
    history = _history(world, iid)
    assert date(2025, 3, 5) in history
    assert {px for day, px in history.items() if day < SPLIT_DAY} == {D("25") if ratio == "0.5" else D("100")}


@pytest.mark.parametrize(
    ("ratio", "recorded", "listed", "before"),
    [("0.5", 19, 18, "25"), ("2", 18, 19, "100"), ("2", None, 19, "100")],
)
def test_a_gap_is_filled_when_yahoos_split_date_is_a_day_off(
    world: World, ratio: str, recorded: int | None, listed: int, before: str
) -> None:
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2025-01-08", "10", "250")
    _price_file(world, TODAY, "INE000A01011", "50")
    # The exchange's close on the day that Yahoo counts on the wrong side of the split.
    _price_file(world, date(2025, 6, 18), "INE000A01011", "25" if ratio == "0.5" else "50")
    if recorded:
        _record(world, iid, "SPLIT", ratio, date(2025, 6, recorded))
    answer = _yahoo(date(2025, 1, 1), {date.max: 50.0}, {date(2025, 6, listed): float(ratio)})
    _sync(world, answer, only_gaps=True)
    history = _history(world, iid)
    assert history[date(2025, 1, 1)] == D(before)
    assert date(2025, 6, 18) not in history  # the exchange's close is kept
    assert _sync(world, answer, only_gaps=True)[1] == 0


def test_an_exchange_close_shows_that_yahoo_misses_a_consolidation(world: World) -> None:
    """Without it, the saved prices could also be too low because of the bonus in the gap."""
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2025-01-08", "10", "300")
    _price_file(world, TODAY, "INE000A01011", "50")
    later = date(2025, 9, 1)
    start = date(2025, 1, 1)
    both = _yahoo(start, {date.max: 50.0}, {SPLIT_DAY: 2, later: 0.5})
    _sync(world, both)
    _price_file(world, start + timedelta(days=28), "INE000A01011", "50")
    _forget(world, iid, date(2025, 5, 1), date(2025, 10, 1))
    saved = _history(world, iid)
    _sync(world, _yahoo(start, {date.max: 50.0}, {SPLIT_DAY: 2}), only_gaps=True)
    assert _history(world, iid) == saved
    _sync(world, both, only_gaps=True)
    history = _history(world, iid)
    assert (history[start], history[date(2025, 7, 2)]) == (D("50"), D("25"))


def test_an_old_isin_gets_no_price_from_after_its_split(world: World) -> None:
    """10 shares from before a 10:1 split aren't worth 10 of today's: the units are still the old ones."""
    old = _share(world)
    world.buy(world.acc_a, old, "2025-01-08", "10", "11000")
    _price_file(world, TODAY, "INE000A01029", "120")
    answer = _yahoo(date(2025, 1, 1), {date.max: 110.0}, {SPLIT_DAY: 10})
    _sync(world, answer)
    history = _history(world, old)
    assert max(history) < SPLIT_DAY
    assert set(history.values()) == {D("1100")}


def test_current_isin_keeps_prices_from_after_a_bonus(world: World) -> None:
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-08", "10", "2200")
    _price_file(world, TODAY, "INE000A01011", "120")
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 110.0}, {SPLIT_DAY: 2}))
    history = _history(world, iid)
    assert history[date(2025, 1, 1)] == D("220")
    assert max(history) > TODAY - timedelta(days=7)


@pytest.mark.parametrize("listed", [True, False])
@pytest.mark.parametrize(("bonus", "paid"), [("1", "220"), ("0.5", "165")])
def test_a_recorded_bonus(world: World, listed: bool, bonus: str, paid: str) -> None:
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-08", "10", str(D(paid) * 10))
    splits = {SPLIT_DAY: 1 + float(bonus)} if listed else {}
    answer = _yahoo(date(2025, 1, 1), {date.max: 110.0}, splits)
    _sync(world, answer)
    _record(world, iid, "BONUS", bonus)
    _sync(world, answer)
    history = _history(world, iid)
    # Prices after the bonus are for the units after it, so they are right without any price file.
    assert max(history) > TODAY - timedelta(days=7)
    if listed:
        assert history[date(2025, 1, 1)] == D(paid)
    else:
        # The closes count the bonus. 110 can't have been the price on a day when 220 was paid.
        assert min(history) >= SPLIT_DAY


def test_a_better_price_replaces_a_stored_one(world: World) -> None:
    """Prices of before the actions were recorded, or from an older version, can be wrong."""
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-08", "10", "93000")
    _record(world, iid, "SPLIT", "2")
    _record(world, iid, "BONUS", "4")
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO prices (instrument_id, as_of, source, price, currency) "
            "VALUES (?, '2025-01-01', 'yahoo_historical', '1860', 'INR')",
            (iid,),
        )
    _sync(world, SAME_DAY)
    assert _history(world, iid)[date(2025, 1, 1)] == D("9300")


# --- A split or bonus a source lists that isn't recorded ------------------------------------

_SPLIT_PURPOSE = "FV SPLT FRM RS 10 TO RS 5"


def _listed(
    world: World,
    purpose: str = _SPLIT_PURPOSE,
    category: str = "split",
    day: date = SPLIT_DAY,
    source: str = "nse_pr_bc",
    detail: str = "{}",
    isin: str = "INE000A01011",
) -> None:
    """A row of an exchange's corporate action file."""
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO corporate_action_feed (source, exchange, trade_date, ex_date, symbol, "
            "isin, raw_purpose, event_category, source_file, source_url, fetched_at, detail_json) "
            "VALUES (?, ?, ?, ?, 'ALPHA', ?, ?, ?, 'f', 'u', '2026-01-01', ?)",
            (
                source,
                "BSE" if source.startswith("bse") else "NSE",
                day.isoformat(),
                day.isoformat(),
                isin,
                purpose,
                category,
                detail,
            ),
        )


def _split_share(world: World, *, bought_after: int = 0, now: str = "100") -> int:
    """10 shares bought at 200 before a 2:1 split, and some at 100 after it."""
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-08", "10", "2000")
    if bought_after:
        world.buy(world.acc_a, iid, "2025-09-01", str(bought_after), str(100 * bought_after))
    _price_file(world, SPLIT_DAY - timedelta(days=3), "INE000A01011", "200")
    _price_file(world, TODAY, "INE000A01011", now)
    return iid


def _shown(world: World, iid: int, as_of: date = TODAY) -> tuple[HoldingSummary, dict]:
    ledger = load_ledger(world.conn, as_of=as_of)
    holding = next(h for h in compute_holdings(ledger) if h.instrument_id == iid)
    return holding, {r.code: r for r in holding_quality(ledger, holding).reasons}


def _assert_old_price_kept(world: World, iid: int, noun: str = "split") -> None:
    holding, reasons = _shown(world, iid)
    assert (holding.units, holding.market_value) == (10, 2000)
    assert reasons["unrecorded_us_split"].detail.startswith(
        f"A {noun} on 2025-06-16 isn't recorded, so later prices aren't used"
    )


def _assert_current_price(world: World, iid: int, units: int) -> None:
    holding, reasons = _shown(world, iid)
    assert (holding.units, holding.market_value) == (units, 100 * units)
    assert "unrecorded_us_split" not in reasons


@pytest.mark.parametrize("source", ["exchange file", "yahoo"])
def test_shares_held_before_an_unrecorded_split_keep_the_old_price(
    world: World, source: str
) -> None:
    iid = _split_share(world)
    _assert_current_price(world, iid, 10)  # nothing lists a split yet
    if source == "yahoo":
        _sync(world, _yahoo(date(2025, 1, 1), {date.max: 100.0}, {SPLIT_DAY: 2}))
    else:
        _listed(world)
    _assert_old_price_kept(world, iid, "split or bonus" if source == "yahoo" else "split")

    _record(world, iid, "SPLIT", "2")
    _assert_current_price(world, iid, 20)


def test_shares_from_both_sides_of_an_unrecorded_split_have_no_value(world: World) -> None:
    iid = _split_share(world, bought_after=100)
    _listed(world)
    holding, reasons = _shown(world, iid)
    assert (holding.units, holding.market_value, holding.latest_price) == (110, None, None)
    assert "until the split on 2025-06-16 is recorded" in reasons["price_missing"].detail

    _record(world, iid, "SPLIT", "2")
    _assert_current_price(world, iid, 120)


def test_another_persons_shares_bought_after_the_split_keep_their_price(world: World) -> None:
    iid = _split_share(world)
    world.buy(world.acc_b, iid, "2025-09-01", "4", "400")
    _listed(world)
    ledger = load_ledger(world.conn, as_of=TODAY)
    values = {
        pan: compute_holdings(ledger, pan=pan)[0].market_value for pan in (PAN_A, PAN_B)
    }
    assert values == {PAN_A: D("2000"), PAN_B: D("400")}
    # Together there is no one price for all 14.
    assert compute_holdings(ledger)[0].market_value == 2400


@pytest.mark.parametrize(
    "recorded_on", [SPLIT_DAY, SPLIT_DAY - timedelta(days=1), SPLIT_DAY + timedelta(days=45)]
)
def test_a_split_recorded_near_the_listed_day_is_recorded(world: World, recorded_on: date) -> None:
    iid = _split_share(world)
    _listed(world)
    _record(world, iid, "SPLIT", "2", recorded_on)
    _assert_current_price(world, iid, 20)


def test_a_split_and_bonus_on_one_day_are_one_action(world: World) -> None:
    iid = _split_share(world, now="50")
    _listed(world, f"{_SPLIT_PURPOSE}/BONUS 1:1", "split_and_bonus")
    _record(world, iid, "SPLIT", "2")
    # The split alone leaves the bonus, so the old price is still used, halved for the split.
    holding, reasons = _shown(world, iid)
    assert (holding.units, holding.latest_price) == (20, 100)
    assert reasons["unrecorded_us_split"].detail.startswith("A split or bonus on 2025-06-16")

    _record(world, iid, "BONUS", "1")
    holding, reasons = _shown(world, iid)
    assert (holding.units, holding.latest_price) == (40, 50)
    assert "unrecorded_us_split" not in reasons


def test_one_recorded_action_can_stand_for_a_split_and_bonus(world: World) -> None:
    iid = _split_share(world, now="50")
    _listed(world, f"{_SPLIT_PURPOSE}/BONUS 1:1", "split_and_bonus")
    _record(world, iid, "SPLIT", "4")
    holding, reasons = _shown(world, iid)
    assert (holding.units, holding.latest_price) == (40, 50)
    assert "unrecorded_us_split" not in reasons


@pytest.mark.parametrize(
    "purpose,category,source,detail",
    [
        ("Dividend - Rs 2 Per Share", "other_unparsed", "nse_pr_bc", "{}"),
        (_SPLIT_PURPOSE, "split", "nse_pr_bc", '{"ex_date_from_record_date": true}'),
        # A price jump alone: a third off is as likely a fall as a split.
        ("", "price_ratio", "bse_bhavcopy", '{"ratio_num": 3, "ratio_den": 2}'),
    ],
)
def test_rows_that_show_no_split_change_nothing(
    world: World, purpose: str, category: str, source: str, detail: str
) -> None:
    iid = _split_share(world)
    _listed(world, purpose, category, source=source, detail=detail)
    _assert_current_price(world, iid, 10)


def test_a_halving_only_bse_shows_is_taken_for_a_split(world: World) -> None:
    iid = _split_share(world)
    _listed(world, "", "price_ratio", source="bse_bhavcopy", detail='{"ratio_num": 2, "ratio_den": 1}')
    _assert_old_price_kept(world, iid, "split or bonus")


@pytest.mark.parametrize(
    "purpose,category", [("DEMERGER", "demerger"), ("RIGHTS 1:15 @ PRM RS 1247", "rights")]
)
def test_another_action_explains_a_fall_yahoo_calls_a_split(
    world: World, purpose: str, category: str
) -> None:
    iid = _split_share(world)
    _listed(world, purpose, category)
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 100.0}, {SPLIT_DAY: 2}))
    _assert_current_price(world, iid, 10)


@pytest.mark.parametrize(
    "error,current", [(None, True), ("Replaced by a newer item", False)]
)
def test_only_a_suggestion_the_user_rejected_drops_the_split(
    world: World, error: str | None, current: bool
) -> None:
    iid = _split_share(world)
    _listed(world)
    operation = {
        "op": "create_corporate_action",
        "isin": "INE000A01011",
        "action_kind": "SPLIT",
        "ex_date": SPLIT_DAY.isoformat(),
        "ratio_num": "2",
        "ratio_den": "1",
    }
    cache = LedgerCache(world.cfg.db_path)
    before = cache.get(TODAY)
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO review_items (kind, state, producer, producer_label, title, "
            "content_sha256, payload_json, error, created_at, updated_at) VALUES ('change_set', "
            "'rejected', 't', 't', 't', 't', ?, ?, '2026-01-01', '2026-01-01')",
            (json.dumps({"options": [{"operations": [operation]}]}), error),
        )
    # Cached figures are rebuilt after a rejection.
    assert (cache.get(TODAY) is not before) == current
    if current:
        _assert_current_price(world, iid, 10)
    else:
        _assert_old_price_kept(world, iid)


def test_cached_figures_notice_a_new_exchange_row(world: World) -> None:
    _split_share(world)
    cache = LedgerCache(world.cfg.db_path)
    assert compute_holdings(cache.get(TODAY))[0].market_value == 1000
    _listed(world)
    assert compute_holdings(cache.get(TODAY))[0].market_value == 2000


@pytest.mark.parametrize("source", ["exchange file", "yahoo"])
def test_a_split_listed_under_the_isin_before_a_change_counts(world: World, source: str) -> None:
    iid = _split_share(world)
    if source == "yahoo":
        _sync(world, _yahoo(date(2025, 1, 1), {date.max: 100.0}, {SPLIT_DAY: 2}))
    else:
        _listed(world)
    new = _share(world, isin="INE000A01029")
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO instrument_links (old_instrument_id, new_instrument_id, old_isin, "
            "new_isin, changed_on, source, created_at, moved_rows) VALUES (?, ?, 'INE000A01011', "
            "'INE000A01029', '2025-10-01', 'manual', '2026-01-01', '{}')",
            (iid, new),
        )
    _assert_old_price_kept(world, new, "split or bonus" if source == "yahoo" else "split")


def test_an_etf_imported_as_a_fund_is_covered(world: World) -> None:
    iid = _split_share(world)
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE instruments SET kind = 'mutual_fund', category = 'ETF' WHERE id = ?", (iid,)
        )
    _listed(world)
    _assert_old_price_kept(world, iid)


@pytest.mark.parametrize(
    "listed,recorded",
    [
        (4, [("SPLIT", "2", 0), ("BONUS", "1", 15)]),
        # Yahoo can give one ratio for a split and bonus on the same day.
        (2, [("SPLIT", "4", 0)]),
    ],
)
def test_yahoos_one_event_for_a_split_and_bonus_is_recorded(
    world: World, listed: int, recorded: list[tuple[str, str, int]]
) -> None:
    iid = _split_share(world, now="50")
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 50.0}, {SPLIT_DAY: listed}))
    for kind, ratio, days_on in recorded:
        _record(world, iid, kind, ratio, SPLIT_DAY + timedelta(days=days_on))
    holding, reasons = _shown(world, iid)
    assert (holding.units, holding.market_value) == (40, 2000)
    assert "unrecorded_us_split" not in reasons


def test_a_huge_consolidation_yahoo_lists_keeps_its_ratio(world: World) -> None:
    iid = _split_share(world, now="500000")
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 500000.0}, {SPLIT_DAY: 1 / 2500}))
    ledger = load_ledger(world.conn, as_of=TODAY)
    assert [s.factor for s in ledger.listed_splits[iid]] == [Fraction(1, 2500)]


def test_a_missing_price_blames_only_a_split_over_units_held(world: World) -> None:
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-10", "10", "2000")
    _listed(world, day=date(2021, 6, 1))
    _holding, reasons = _shown(world, iid)
    assert "price_missing" in reasons and "unrecorded_us_split" not in reasons
    assert "2021-06-01" not in (reasons["price_missing"].detail or "")
    left_out = returns_left_out(load_ledger(world.conn, as_of=TODAY)).reasons[iid]
    assert left_out == ("price_missing",)

    # Someone who bought only after the split has nothing to record either.
    _price_file(world, SPLIT_DAY - timedelta(days=3), "INE000A01011", "200")
    world.buy(world.acc_b, iid, "2025-09-01", "4", "400")
    _listed(world)
    ledger = load_ledger(world.conn, as_of=TODAY)
    (theirs,) = compute_holdings(ledger, pan=PAN_B)
    detail = {r.code: r.detail for r in holding_quality(ledger, theirs, pan=PAN_B).reasons}
    assert "price_missing" in detail and "recorded" not in (detail["price_missing"] or "")


def test_a_later_yahoo_answer_without_the_split_keeps_it(world: World) -> None:
    iid = _split_share(world)
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 100.0}, {SPLIT_DAY: 2}))
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 100.0}, {}))
    _assert_old_price_kept(world, iid, "split or bonus")


def test_closes_between_conflicting_split_dates_are_not_used(world: World) -> None:
    iid = _split_share(world)
    # The exchange file dates the split on the 16th, Yahoo three days later: a close in between
    # may still be per old share.
    between = SPLIT_DAY + timedelta(days=1)
    _price_file(world, between, "INE000A01011", "200")
    _record(world, iid, "SPLIT", "2")
    after_both = SPLIT_DAY + timedelta(days=4)
    assert _shown(world, iid, after_both)[0].market_value == 4000
    _listed(world)
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 100.0}, {SPLIT_DAY + timedelta(days=3): 2}))
    holding, _reasons = _shown(world, iid, after_both)
    assert (holding.units, holding.market_value) == (20, 2000)


def test_returns_and_price_history_around_an_unrecorded_split(world: World) -> None:
    iid = _split_share(world)
    _listed(world)
    ledger = load_ledger(world.conn, as_of=TODAY)
    series = twr_and_series(ledger, start=date(2025, 1, 8), end=TODAY)
    after = {p.as_of: p.portfolio_value for p in series.points if p.as_of >= SPLIT_DAY}
    assert after and set(after.values()) == {D("2000")}

    with world.client() as client:
        history = client.get(f"/api/holdings/{iid}").json()["price_history"]
    # Both closes are per share of today, so the chart draws no fall.
    assert [D(p["price"]) for p in history] == [D("100"), D("100")]


def test_day_change_does_not_compare_across_an_unrecorded_split(world: World) -> None:
    iid = _share(world)
    world.buy(world.acc_a, iid, SPLIT_DAY.isoformat(), "5", "500")
    # The exchange's file gives the previous close as it was, per share before the split.
    row = BhavcopyRow(SPLIT_DAY, "ALPHA", "EQ", "INE000A01011", D("100"), D("200"))
    _upsert_latest(world.conn, [row])
    assert _shown(world, iid, SPLIT_DAY)[0].day_change == -500
    _listed(world)
    holding, _reasons = _shown(world, iid, SPLIT_DAY)
    assert (holding.market_value, holding.day_change) == (500, None)


# 200 a share before a 2:1 split and 100 after it: Yahoo gives 100 throughout, per unit of today.
TWO_FOR_ONE = _yahoo(date(2025, 1, 1), {date.max: 100.0}, {SPLIT_DAY: 2})
EARLIER = date(2025, 3, 3)


def _action_id(world: World, kind: str = "SPLIT", ex_date: date = SPLIT_DAY) -> int:
    return world.conn.execute(
        "SELECT id FROM corporate_actions "
        "WHERE retired_at IS NULL AND action_kind = ? AND ex_date = ?",
        (kind, ex_date.isoformat()),
    ).fetchone()[0]


def _correct(
    world: World,
    iid: int,
    ratio_num: str,
    ex_date: date = SPLIT_DAY,
    kind: str = "SPLIT",
) -> None:
    edit_action(world.conn, _action_id(world, kind, ex_date), _draft(iid, kind, ratio_num, ex_date))


def _closes(
    world: World, iid: int, since: date = date.min, until: date = date.max
) -> set[D]:
    return {px for day, px in _history(world, iid).items() if since <= day < until}


def _bought_before(world: World, cost: str = "2000", now: str = "100", units: str = "10") -> int:
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-08", units, cost)
    _price_file(world, TODAY, "INE000A01011", now)
    return iid


def _synced_with(
    world: World,
    iid: int,
    ratio_num: str,
    kind: str = "SPLIT",
    answer: httpx.Response = TWO_FOR_ONE,
) -> None:
    """History is loaded, then an action is recorded and the daily sync runs."""
    _sync(world, answer, only_gaps=True)
    _record(world, iid, kind, ratio_num)
    _sync(world, answer, only_gaps=True)


def _asked_once(world: World, answer: httpx.Response = TWO_FOR_ONE) -> None:
    assert _sync(world, answer, only_gaps=True)[1] == 1
    assert _sync(world, answer, only_gaps=True)[1] == 0


@pytest.mark.parametrize(
    "kind,wrong,right",
    [("SPLIT", "10", "2"), ("SPLIT", "10", None), ("BONUS", "9", "1"), ("BONUS", "9", None)],
)
def test_a_corrected_or_removed_ratio_lowers_the_closes_it_raised(
    world: World, kind: str, wrong: str, right: str | None
) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, wrong, kind)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("1000")}

    if right:
        _correct(world, iid, right, kind=kind)
    else:
        delete_action(world.conn, _action_id(world, kind))
    _asked_once(world)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("200")}
    assert _closes(world, iid, since=SPLIT_DAY) == {D("100")}


def test_paise_rounding_of_a_tiny_price_is_allowed_for(world: World) -> None:
    answer = _yahoo(date(2025, 1, 1), {date.max: 0.098}, {SPLIT_DAY: 2})
    iid = _bought_before(world, cost="2", now="0.1")
    _synced_with(world, iid, "10", answer=answer)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("0.98")}

    _correct(world, iid, "2")
    _asked_once(world, answer)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("0.2")}


def test_a_small_ratio_correction_is_applied(world: World) -> None:
    answer = _yahoo(date(2025, 1, 1), {date.max: 100.0}, {SPLIT_DAY: 20})
    iid = _bought_before(world, cost="20000")
    _record(world, iid, "SPLIT", "21")
    _sync(world, answer, only_gaps=True)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("2100")}

    _correct(world, iid, "20")
    _asked_once(world, answer)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("2000")}


@pytest.mark.parametrize("sync_between", [False, True])
def test_a_ratio_corrected_twice(world: World, sync_between: bool) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _correct(world, iid, "4")
    if sync_between:
        _asked_once(world)
        assert _closes(world, iid, until=SPLIT_DAY) == {D("400")}
    _correct(world, iid, "2")
    _asked_once(world)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("200")}


def test_a_corrected_split_beside_a_bonus_on_one_day(world: World) -> None:
    iid = _bought_before(world, cost="93000", now="930")
    _record(world, iid, "SPLIT", "5")
    _record(world, iid, "BONUS", "4")
    _sync(world, SAME_DAY, only_gaps=True)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("23250")}

    _correct(world, iid, "2")
    _asked_once(world, SAME_DAY)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("9300")}


def test_a_corrected_consolidation(world: World) -> None:
    answer = _yahoo(date(2025, 1, 1), {date.max: 100.0}, {SPLIT_DAY: 0.1})
    iid = _bought_before(world, cost="1000", units="100")
    _record(world, iid, "SPLIT", "0.5")
    _sync(world, answer, only_gaps=True)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("50")}

    _correct(world, iid, "0.1")
    _asked_once(world, answer)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("10")}
    assert _closes(world, iid, since=SPLIT_DAY) == {D("100")}


@pytest.mark.parametrize("between", ["yahoo closes", "exchange closes", "no close"])
def test_a_split_yahoo_drops_is_not_taken_for_a_mistake_never_synced(
    world: World, between: str
) -> None:
    # A 5:1 split that nobody recorded, then a 2:1: 200, then 40, then 20 a share.
    first = SPLIT_DAY - timedelta(days=4) if between == "no close" else EARLIER
    # A low cost, so that no trade price of its own speaks against a lower close.
    iid = _bought_before(world, cost="300", now="20")
    _record(world, iid, "SPLIT", "2")
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 20.0}, {first: 5, SPLIT_DAY: 2}), only_gaps=True)
    if between == "exchange closes":
        for day in [d for d in _history(world, iid) if first <= d < SPLIT_DAY]:
            _price_file(world, day, "INE000A01011", "40")
            _forget(world, iid, day, day, source="yahoo_historical")
    saved = _history(world, iid)
    assert {px for day, px in saved.items() if day < first} == {D("200")}

    # Recorded as 10:1 and put right again: the factor between the two is the dropped split's.
    _correct(world, iid, "10")
    _correct(world, iid, "2")
    dropped = _yahoo(date(2025, 1, 1), {date.max: 20.0}, {SPLIT_DAY: 2})
    _asked_once(world, dropped)
    assert _history(world, iid) == saved


@pytest.mark.parametrize("synced", [EARLIER, SPLIT_DAY])
def test_of_two_mistakes_only_the_synced_one_lowers_closes(world: World, synced: date) -> None:
    never = SPLIT_DAY if synced == EARLIER else EARLIER
    answer = _yahoo(date(2025, 1, 1), {date.max: 100.0}, {EARLIER: 2, SPLIT_DAY: 2})
    iid = _bought_before(world, cost="4000")
    _record(world, iid, "SPLIT", "2", EARLIER)
    _record(world, iid, "SPLIT", "2")
    _sync(world, answer, only_gaps=True)
    right = _history(world, iid)
    _correct(world, iid, "4", synced)
    _sync(world, answer, only_gaps=True)
    assert max(_closes(world, iid)) == D("800")

    _correct(world, iid, "4", never)
    _correct(world, iid, "2", never)
    _correct(world, iid, "2", synced)
    _asked_once(world, answer)
    assert _history(world, iid) == right
    assert _closes(world, iid, until=EARLIER) == {D("400")}
    assert _closes(world, iid, since=EARLIER, until=SPLIT_DAY) == {D("200")}


@pytest.mark.parametrize("exchange_close", [False, True])
def test_two_synced_mistakes_are_both_undone(world: World, exchange_close: bool) -> None:
    answer = _yahoo(date(2025, 1, 1), {date.max: 50.0}, {EARLIER: 2, SPLIT_DAY: 2})
    iid = _bought_before(world, now="50")
    if exchange_close:  # right after the earlier split, where nothing makes a close too high
        _price_file(world, date(2025, 3, 5), "INE000A01011", "100")
    _record(world, iid, "SPLIT", "4", EARLIER)
    _record(world, iid, "SPLIT", "4")
    _sync(world, answer, only_gaps=True)
    spans = [(date.min, EARLIER), (EARLIER, SPLIT_DAY), (SPLIT_DAY, date.max)]
    assert [_closes(world, iid, *span) for span in spans] == [{D("800")}, {D("200")}, {D("50")}]

    _correct(world, iid, "2", EARLIER)
    _correct(world, iid, "2")
    _asked_once(world, answer)
    assert [_closes(world, iid, *span) for span in spans] == [{D("200")}, {D("100")}, {D("50")}]


@pytest.mark.parametrize("settled_before", [False, True])
def test_a_share_first_traded_after_the_split_is_asked_about_once(
    world: World, settled_before: bool
) -> None:
    """An ISIN change copies the old share's metadata, with what was already checked for it."""
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _correct(world, iid, "2")
    if settled_before:
        _asked_once(world)
    new = _change_isin(world, iid, "2025-09-01")
    world.buy(world.acc_a, new, "2025-10-01", "5", "500")

    assert _sync(world, TWO_FOR_ONE, only_gaps=True)[1] == (1 if settled_before else 2)
    assert _sync(world, TWO_FOR_ONE, only_gaps=True)[1] == 0
    assert _closes(world, iid, until=SPLIT_DAY) == {D("200")}


def test_what_was_checked_for_another_share_does_not_stop_a_check(world: World) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _correct(world, iid, "2")
    ids = [r[0] for r in world.conn.execute("SELECT id FROM corporate_actions")]
    copied = {"yahoo_split_corrections_checked": {"instrument_id": iid + 1, "action_ids": ids}}
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE instruments SET metadata = json_patch(metadata, ?) WHERE id = ?",
            (json.dumps(copied), iid),
        )
    _asked_once(world)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("200")}


@pytest.mark.parametrize("checked_before", [False, True])
def test_a_restored_export_checks_only_what_was_not_checked(
    world: World, tmp_path: Path, checked_before: bool
) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _correct(world, iid, "2")
    if checked_before:
        _asked_once(world)
    archive = export_ledger_archive(world.conn)

    world.conn.close()
    migrate(tmp_path / "restored.db")
    world.conn = connect_rw(tmp_path / "restored.db")
    parsed = parse_ledger_export(archive)
    preview = build_export_preview(world.conn, parsed, archive, "export.zip")
    commit_ledger_export(world.conn, preview, parsed)

    assert _sync(world, TWO_FOR_ONE, only_gaps=True)[1] == (0 if checked_before else 1)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("200")}


@pytest.mark.parametrize(
    "trouble",
    [
        "request fails",
        "lookups off",
        "split not listed",
        "consolidation missed",
        "no bars before the split",
        "no bars from the split on",
    ],
)
def test_a_correction_is_checked_again_until_yahoo_answers_for_it(
    world: World, trouble: str
) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _correct(world, iid, "2")
    later = date(2026, 1, 5)
    if trouble == "consolidation missed":
        _record(world, iid, "SPLIT", "0.1", later)
    saved = _history(world, iid)

    for _ in range(2):
        if trouble == "request fails":
            with pytest.raises(HistoryUnavailableError):
                _sync(world, httpx.Response(429), only_gaps=True)
        elif trouble == "lookups off":
            set_app_settings(world.conn, {PER_HOLDING_LOOKUPS_KEY: "false"})
            assert _sync(world, TWO_FOR_ONE, only_gaps=True)[1] == 0
        elif trouble == "split not listed":
            unlisted = _yahoo(date(2025, 1, 1), {date.max: 100.0}, {})
            assert _sync(world, unlisted, only_gaps=True)[1] == 1
        elif trouble.startswith("no bars"):
            before = trouble == "no bars before the split"
            closes = (None, 100.0) if before else (100.0, None)
            holed = _yahoo(
                date(2025, 1, 1),
                {SPLIT_DAY - timedelta(days=1): closes[0], date.max: closes[1]},
                {SPLIT_DAY: 2},
            )
            assert _sync(world, holed, only_gaps=True)[1] == 1
        else:
            assert _sync(world, TWO_FOR_ONE, only_gaps=True)[1] == 1
        assert _history(world, iid) == saved

    set_app_settings(world.conn, {PER_HOLDING_LOOKUPS_KEY: "true"})
    if trouble == "consolidation missed":
        delete_action(world.conn, _action_id(world, ex_date=later))
    _asked_once(world)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("200")}


def test_an_answer_that_does_not_fit_across_the_split_lowers_nothing(world: World) -> None:
    iid = _bought_before(world, cost="300")
    _synced_with(world, iid, "2")
    _correct(world, iid, "10")
    _correct(world, iid, "2")
    saved = _history(world, iid)
    # Closes before the split a fifth of the real ones: by size, the 10:1 mistake being undone.
    misfit = _yahoo(date(2025, 1, 1), {SPLIT_DAY - timedelta(days=1): 20.0, date.max: 100.0}, {SPLIT_DAY: 2})
    _asked_once(world, misfit)
    assert _history(world, iid) == saved


def _change_isin(world: World, iid: int, ex_date: str) -> int:
    """The share under its ISIN from `ex_date` on."""
    create_action(
        world.conn,
        parse_draft(
            instrument_id=iid,
            action_kind="ISIN_CHANGE",
            ex_date=ex_date,
            new_isin="INE000A01029",
        ),
    )
    return world.conn.execute(
        "SELECT id FROM instruments WHERE isin = 'INE000A01029'"
    ).fetchone()[0]


@pytest.mark.parametrize("under", ["its own ISIN", "a linked share's ISIN"])
def test_lowering_leaves_exchange_closes_alone(world: World, under: str) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    isin = "INE000A01011"
    if under == "a linked share's ISIN":
        _change_isin(world, iid, "2025-03-03")
        isin = "INE000A01029"
    early = date(2025, 5, 7)
    _price_file(world, early, isin, "201")
    exchange_sql = "SELECT as_of, price FROM prices WHERE source = 'nse_bhavcopy' ORDER BY as_of"
    exchange = [tuple(r) for r in world.conn.execute(exchange_sql)]

    _correct(world, iid, "2")
    _asked_once(world)
    assert [tuple(r) for r in world.conn.execute(exchange_sql)] == exchange
    history = _history(world, iid)
    assert history.pop(early) == D("1000")  # never read, as the exchange's close wins
    assert {px for day, px in history.items() if day < SPLIT_DAY} == {D("200")}


# 200 a share before a 5:1 split in March, 40 before a 2:1 split in June, 20 after it.
MARCH_AND_JUNE = _yahoo(date(2025, 1, 1), {date.max: 20.0}, {EARLIER: 5, SPLIT_DAY: 2})
JUNE_ONLY = _yahoo(date(2025, 1, 1), {date.max: 20.0}, {SPLIT_DAY: 2})


def _by_split(world: World, iid: int, first: date = EARLIER, second: date = SPLIT_DAY) -> list[set[D]]:
    spans = [(date.min, first), (first, second), (second, date.max)]
    return [_closes(world, iid, *span) for span in spans]


@pytest.mark.parametrize("known", ["recorded", "listed before", "listed under a linked ISIN"])
def test_a_close_before_a_split_the_answer_leaves_out_is_not_lowered(
    world: World, known: str
) -> None:
    # A low cost, so that no trade price of its own speaks against a lower close.
    iid = _bought_before(world, cost="300", now="20")
    _record(world, iid, "SPLIT", "2")
    if known == "recorded":
        _record(world, iid, "SPLIT", "5", EARLIER)
    _sync(world, MARCH_AND_JUNE, only_gaps=True)
    if known == "listed under a linked ISIN":
        new = _change_isin(world, iid, "2025-09-01")
        with write_tx(world.conn):
            world.conn.execute(
                "UPDATE instruments SET metadata = json_remove(metadata, "
                "'$.yahoo_listed_splits.\"2025-03-03\"') WHERE id = ?",
                (iid,),
            )
        listed = world.conn.execute("SELECT metadata FROM instruments WHERE id = ?", (new,))
        assert "2025-03-03" in listed.fetchone()[0]
    _correct(world, iid, "10")
    _sync(world, JUNE_ONLY, only_gaps=True)
    assert _by_split(world, iid) == [{D("200")}, {D("200")}, {D("20")}]

    _correct(world, iid, "2")
    _asked_once(world, JUNE_ONLY)
    assert _by_split(world, iid) == [{D("200")}, {D("40")}, {D("20")}]


@pytest.mark.parametrize("known", ["recorded", "listed before"])
@pytest.mark.parametrize("apart", [2, 7])
def test_a_split_the_answer_leaves_out_is_not_hidden_by_one_days_away(
    world: World, known: str, apart: int
) -> None:
    next_split = EARLIER + timedelta(days=apart)
    kept = {next_split: 2, SPLIT_DAY: 2}
    both = _yahoo(date(2025, 1, 1), {date.max: 20.0}, {EARLIER: 5, **kept})
    without = _yahoo(date(2025, 1, 1), {date.max: 20.0}, kept)
    iid = _bought_before(world, cost="600", now="20")
    _record(world, iid, "SPLIT", "2")
    if known == "recorded":
        _record(world, iid, "SPLIT", "5", EARLIER)
        _record(world, iid, "SPLIT", "2", next_split)
    _sync(world, both, only_gaps=True)
    _correct(world, iid, "10")
    _sync(world, without, only_gaps=True)
    assert _closes(world, iid, until=EARLIER) == {D("400")}

    _correct(world, iid, "2")
    _asked_once(world, without)
    assert _closes(world, iid, until=EARLIER) == {D("400")}
    assert _closes(world, iid, next_split, SPLIT_DAY) == {D("40")}


def test_a_split_recorded_a_few_days_off_yahoos_date_does_not_block(world: World) -> None:
    iid = _bought_before(world, now="20")
    _record(world, iid, "SPLIT", "2")
    _record(world, iid, "SPLIT", "5", EARLIER + timedelta(days=1))
    _sync(world, MARCH_AND_JUNE, only_gaps=True)
    _correct(world, iid, "10")
    _sync(world, MARCH_AND_JUNE, only_gaps=True)
    assert _by_split(world, iid) == [{D("1000")}, {D("200")}, {D("20")}]

    _correct(world, iid, "2")
    _asked_once(world, MARCH_AND_JUNE)
    assert _by_split(world, iid) == [{D("200")}, {D("40")}, {D("20")}]


def test_a_recorded_split_yahoo_does_not_list_blocks_the_closes_before_it(world: World) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _record(world, iid, "BONUS", "1", EARLIER)
    _correct(world, iid, "2")
    _asked_once(world)
    assert _by_split(world, iid) == [{D("1000")}, {D("200")}, {D("100")}]


def test_a_correction_waits_for_a_later_split_the_answer_leaves_out(world: World) -> None:
    later = date(2026, 6, 15)
    both = _yahoo(date(2025, 1, 1), {date.max: 20.0}, {SPLIT_DAY: 2, later: 5})
    iid = _bought_before(world, now="20")
    _synced_with(world, iid, "10", answer=both)
    assert _by_split(world, iid, SPLIT_DAY, later) == [{D("1000")}, {D("100")}, {D("20")}]

    _correct(world, iid, "2")
    saved = _history(world, iid)
    for _ in range(2):
        assert _sync(world, JUNE_ONLY, only_gaps=True)[1] == 1
        assert _history(world, iid) == saved
    _asked_once(world, both)
    assert _by_split(world, iid, SPLIT_DAY, later) == [{D("200")}, {D("100")}, {D("20")}]


@pytest.mark.parametrize(
    "listed",
    [["2025-06-16"], "2025-06-16", {"not-a-date": "2"}, {"2025-03-03": "1e309"}, 7],
    ids=str,
)
def test_a_damaged_list_of_splits_does_not_stop_the_sync(world: World, listed: object) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _correct(world, iid, "2")
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE instruments SET metadata = json_set(metadata, '$.yahoo_listed_splits', json(?))",
            (json.dumps(listed),),
        )
    _asked_once(world)
    assert _closes(world, iid, until=SPLIT_DAY) == {D("200")}


def test_a_day_whose_own_ratio_differs_is_left_alone(world: World) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _correct(world, iid, "2")
    until = date(2025, 2, 28)
    # Yahoo now gives the oldest closes a fifth lower: not what the mistake explains.
    other = _yahoo(date(2025, 1, 1), {until: 80.0, date.max: 100.0}, {SPLIT_DAY: 2})
    _asked_once(world, other)
    assert _closes(world, iid, until=until) == {D("1000")}
    assert _closes(world, iid, since=until, until=SPLIT_DAY) == {D("200")}


def test_nothing_is_lowered_when_the_jump_across_the_split_is_another_size(world: World) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _correct(world, iid, "2")
    saved = _history(world, iid)
    # Yahoo now gives the closes from the split on a tenth lower.
    moved = _yahoo(date(2025, 1, 1), {SPLIT_DAY - timedelta(days=1): 100.0, date.max: 90.0}, {SPLIT_DAY: 2})
    _asked_once(world, moved)
    assert _history(world, iid) == saved


@pytest.mark.parametrize("side", ["before", "after"])
def test_nothing_is_lowered_without_closes_near_the_split(world: World, side: str) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    _correct(world, iid, "2")
    saved = _history(world, iid)
    hole = (SPLIT_DAY - timedelta(days=30), SPLIT_DAY - timedelta(days=1))
    if side == "after":
        hole = (SPLIT_DAY - timedelta(days=1), SPLIT_DAY + timedelta(days=30))
    holed = _yahoo(date(2025, 1, 1), {hole[0]: 100.0, hole[1]: None, date.max: 100.0}, {SPLIT_DAY: 2})
    _asked_once(world, holed)
    assert _history(world, iid) == saved


def test_a_removed_split_just_before_keeps_the_closes(world: World) -> None:
    iid = _bought_before(world)
    _synced_with(world, iid, "10")
    near = SPLIT_DAY - timedelta(days=4)
    _record(world, iid, "SPLIT", "3", near)
    delete_action(world.conn, _action_id(world, ex_date=near))
    _correct(world, iid, "2")
    saved = _history(world, iid)
    _asked_once(world)
    assert _history(world, iid) == saved


def _daily_yahoo(
    start: date,
    adj_closes: Mapping[date, float],
    splits: Mapping[date, float],
    *,
    omit_days: Collection[date] = (),
) -> httpx.Response:
    omit = set(omit_days)
    days = sorted(d for d in adj_closes if start <= d <= TODAY and d not in omit)
    events = {
        str(_ts(d)): {"date": _ts(d), "numerator": n, "denominator": 1}
        for d, n in splits.items()
    }
    result = {
        "timestamp": [_ts(d) for d in days],
        "indicators": {"quote": [{"close": [adj_closes[d] for d in days]}]},
        "events": {"splits": events},
    }
    return httpx.Response(200, json={"chart": {"result": [result]}})


def _business_days(start: date, end: date) -> list[date]:
    days: list[date] = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def test_wrong_bonus_with_omitted_earlier_consolidation_keeps_saved_closes(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    cons_day = date(2026, 6, 15)
    iid = _share(world)
    world.buy(world.acc_a, iid, "2026-03-10", "10", "100.00")
    _price_file(world, TODAY, "INE000A01011", "100.00")
    _sync(world, _daily_yahoo(start, adj, {cons_day: 0.1}))
    saved = _history(world, iid)
    assert saved[date(2026, 6, 12)] == D("10")

    _price_file(world, date(2026, 7, 6), "INE000A01011", "100.00")
    _record(world, iid, "BONUS", "1", date(2026, 6, 17))
    _sync(world, _daily_yahoo(start, adj, {date(2026, 6, 16): 0.1}), only_gaps=True)
    _sync(world, _daily_yahoo(start, adj, {}), only_gaps=True)
    assert _history(world, iid) == saved


def test_wrong_split_with_omitted_split_and_consolidation_keeps_saved_closes(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    first = date(2026, 6, 15)
    second = date(2026, 8, 17)
    iid = _share(world)
    world.buy(world.acc_a, iid, "2026-03-10", "10", "300.00")
    _price_file(world, TODAY, "INE000A01011", "100.00")
    _sync(world, _daily_yahoo(start, adj, {first: 3, second: 0.1}))
    saved = _history(world, iid)
    assert saved[date(2026, 3, 2)] == D("30")
    assert saved[date(2026, 8, 14)] == D("10")

    _record(world, iid, "SPLIT", "10", date(2026, 8, 24))
    _price_file(world, date(2026, 8, 10), "INE000A01011", "10.00")
    _sync(world, _daily_yahoo(start, adj, {}), only_gaps=True)
    assert _history(world, iid) == saved


@pytest.mark.parametrize("shift_days,wrong_day", [(1, date(2026, 8, 24)), (3, date(2026, 6, 22))])
def test_wrong_action_with_shifted_split_date_keeps_saved_closes(
    world: World, shift_days: int, wrong_day: date
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    if shift_days == 1:
        truth = {date(2026, 6, 15): 1.05, date(2026, 8, 17): 20.0}
        shifted = {date(2026, 6, 15): 1.05, date(2026, 8, 18): 20.0}
        adj = {d: 2500.0 for d in days}
        check_day = date(2026, 8, 17)
        now_px = "2500.00"
        buy_cost = "500.00"
    else:
        truth = {date(2026, 6, 15): 2.0}
        shifted = {date(2026, 6, 18): 2.0}
        adj = {d: 3.07 for d in days}
        check_day = date(2026, 6, 15)
        now_px = "3.07"
        buy_cost = "61.40"
    iid = _share(world)
    world.buy(world.acc_a, iid, "2026-03-10", "10", buy_cost)
    _price_file(world, TODAY, "INE000A01011", now_px)
    _sync(world, _daily_yahoo(start, adj, truth))
    saved = _history(world, iid)
    assert check_day in saved
    if shift_days == 1:
        _record(world, iid, "BONUS", "0.05", date(2026, 8, 17))
        _price_file(world, date(2026, 10, 30), "INE000A01011", "2500.00")
        _record(world, iid, "SPLIT", "4", wrong_day)
    else:
        _record(world, iid, "SPLIT", "5", date(2026, 6, 14))
        _record(world, iid, "BONUS", "4", wrong_day)

    _sync(world, _daily_yahoo(start, adj, shifted), only_gaps=True)
    assert _history(world, iid)[check_day] == saved[check_day]
    assert _history(world, iid) == saved


def test_wrong_action_with_earlier_shifted_consolidation_keeps_saved_closes(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    truth = {date(2026, 6, 15): 3.0, date(2026, 8, 17): 0.2}
    shifted = {date(2026, 6, 13): 3.0, date(2026, 8, 14): 0.2}
    iid = _share(world)
    world.buy(world.acc_a, iid, "2026-03-10", "10", "600.00")
    _price_file(world, TODAY, "INE000A01011", "100.00")
    _sync(world, _daily_yahoo(start, adj, truth))
    saved = _history(world, iid)
    _record(world, iid, "BONUS", "4", date(2026, 8, 18))
    _sync(world, _daily_yahoo(start, adj, shifted), only_gaps=True)
    assert _history(world, iid) == saved


def test_conflicting_recorded_split_on_listed_consolidation_keeps_saved_closes(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    cons_day = date(2026, 6, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {cons_day: 0.5}))
    saved = _history(world, iid)
    assert saved[date(2026, 6, 12)] == D("50")

    _record(world, iid, "SPLIT", "2", cons_day)
    _sync(world, _daily_yahoo(start, adj, {cons_day: 0.5}), only_gaps=True)
    assert _history(world, iid) == saved


@pytest.mark.parametrize("problem", ["omitted_consolidation", "shifted_split"])
def test_split_and_bonus_repair_waits_then_repairs_once_earlier_event_matches(
    world: World, problem: str
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    earlier = date(2026, 6, 15)
    later = date(2026, 9, 15)
    earlier_ratio = 0.1 if problem == "omitted_consolidation" else 20.0
    consistent = {earlier: earlier_ratio, later: 2.0}
    bad = {later: 2.0} if problem == "omitted_consolidation" else {date(2026, 6, 18): 20.0, later: 2.0}
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, consistent))
    saved = _history(world, iid)

    _record(world, iid, "SPLIT", "2", later)
    _record(world, iid, "BONUS", "4", later)
    _sync(world, _daily_yahoo(start, adj, bad), only_gaps=True)
    assert _history(world, iid) == saved

    _sync(world, _daily_yahoo(start, adj, consistent), only_gaps=True)
    repaired = _history(world, iid)
    assert repaired[date(2026, 7, 1)] == D("1000")
    assert repaired[date(2026, 3, 2)] == D("1000") * D(str(earlier_ratio))


@pytest.mark.parametrize("clear_metadata", [False, True])
def test_gap_fill_protects_existing_closes_in_shifted_split_window(
    world: World, clear_metadata: bool
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {date(2026, 6, 15): 2.0}))
    _forget(world, iid, date(2026, 3, 15), date(2026, 4, 30), source="yahoo_historical")
    if clear_metadata:
        with write_tx(world.conn):
            world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    _sync(world, _daily_yahoo(start, adj, {date(2026, 6, 16): 2.0}), only_gaps=True)
    history = _history(world, iid)
    assert history[date(2026, 6, 15)] == D("100")
    assert history[date(2026, 4, 1)] == D("200")


def test_repair_does_not_insert_inflated_missing_bar_in_shifted_split_window(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    split_day = date(2026, 6, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {split_day: 2.0}, omit_days=(split_day,)))
    _record(world, iid, "BONUS", "1", date(2026, 8, 17))

    _sync(world, _daily_yahoo(start, adj, {date(2026, 6, 16): 2.0}), only_gaps=True)
    assert split_day not in _history(world, iid)


def test_opposite_direction_edits_on_two_splits_resolve_in_one_sync(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 50.0 for d in days}
    first = date(2026, 6, 15)
    second = date(2026, 8, 17)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "50")
    _record(world, iid, "SPLIT", "10", first)
    answer = _daily_yahoo(start, adj, {first: 2.0, second: 2.0})
    _sync(world, answer)
    assert _closes(world, iid, until=first) == {D("1000")}
    assert _closes(world, iid, since=first, until=second) == {D("100")}

    _correct(world, iid, "2", first)
    _record(world, iid, "SPLIT", "2", second)
    _record(world, iid, "BONUS", "1", second)
    _asked_once(world, answer)
    assert _closes(world, iid, until=first) == {D("400")}
    assert _closes(world, iid, since=first, until=second) == {D("200")}
    assert _closes(world, iid, since=second) == {D("50")}


def test_consolidation_before_isin_change_history_window_does_not_block_repair(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    old = _share(world, isin="INE000A01011")
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE instruments SET metadata = ? WHERE id = ?",
            (json.dumps({"yahoo_listed_splits": {"2024-06-15": "1/10"}}), old),
        )
    new = _change_isin(world, old, "2025-06-01")
    world.event(world.acc_a, new, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01029", "100")
    answer = _daily_yahoo(start, adj, {date(2026, 6, 15): 2.0})
    _sync(world, answer)
    _record(world, new, "SPLIT", "2", date(2026, 6, 15))
    _record(world, new, "BONUS", "4", date(2026, 6, 15))
    _sync(world, answer, only_gaps=True)
    assert _history(world, new)[date(2026, 6, 12)] == D("1000")


def test_second_action_added_on_same_day_repairs_without_retiring_first(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    action_day = date(2026, 6, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    answer = _daily_yahoo(start, adj, {action_day: 1.5})
    _sync(world, answer)
    _record(world, iid, "BONUS", "1", action_day)
    _sync(world, answer, only_gaps=True)
    assert _history(world, iid)[date(2026, 3, 2)] == D("200")

    _record(world, iid, "SPLIT", "2", action_day)
    _sync(world, answer, only_gaps=True)
    assert _history(world, iid)[date(2026, 3, 2)] == D("400")


def test_gap_fill_with_split_shifted_onto_wrong_recorded_split_keeps_prefix(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    orig = date(2026, 6, 15)
    shifted = date(2026, 6, 16)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {orig: 2.0}))
    assert _closes(world, iid, until=orig) == {D("200")}

    _record(world, iid, "SPLIT", "10", shifted)
    _forget(world, iid, date(2026, 3, 15), date(2026, 4, 30), source="yahoo_historical")
    _sync(world, _daily_yahoo(start, adj, {shifted: 2.0}), only_gaps=True)
    assert _closes(world, iid, until=orig) == {D("200")}


def test_repair_with_split_shifted_earlier_and_bar_omitted_keeps_prefix(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    orig = date(2026, 6, 15)
    shifted = date(2026, 6, 12)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {orig: 2.0}))
    saved = _history(world, iid)
    assert _closes(world, iid, until=orig) == {D("200")}

    _record(world, iid, "SPLIT", "10", shifted)
    _sync(world, _daily_yahoo(start, adj, {shifted: 2.0}, omit_days=(shifted,)), only_gaps=True)
    assert _history(world, iid) == saved


@pytest.mark.parametrize("opening_cost", ["500", "2000"])
@pytest.mark.parametrize("clear_metadata", [False, True])
def test_gap_fill_with_omitted_known_split_keeps_saved_prefix(
    world: World, opening_cost: str, clear_metadata: bool
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    split_day = date(2026, 6, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", opening_cost)
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {split_day: 2.0}))
    _record(world, iid, "SPLIT", "2", split_day)
    _forget(world, iid, date(2026, 3, 15), date(2026, 4, 30), source="yahoo_historical")
    if clear_metadata:
        with write_tx(world.conn):
            world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    saved = _history(world, iid)
    assert {px for d, px in saved.items() if d < split_day} == {D("200")}
    _sync(world, _daily_yahoo(start, adj, {}), only_gaps=True)
    after = _history(world, iid)
    for day, px in saved.items():
        if day < split_day:
            assert after.get(day) == px


def test_repair_does_not_insert_understated_missing_bar_before_omitted_split(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    split_day = date(2026, 6, 15)
    missing_day = date(2026, 6, 10)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {split_day: 2.0}, omit_days=(missing_day,)))
    _record(world, iid, "SPLIT", "2", split_day)
    _record(world, iid, "BONUS", "1", date(2026, 8, 17))

    _sync(world, _daily_yahoo(start, adj, {}), only_gaps=True)
    assert missing_day not in _history(world, iid)


@pytest.mark.parametrize("all_after_exchange", [False, True])
def test_repair_succeeds_with_small_exchange_close_spread_on_ex_date(
    world: World, all_after_exchange: bool
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    action_day = date(2026, 6, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    if all_after_exchange:
        for d in days:
            if d >= action_day:
                _price_file(world, d, "INE000A01011", "102.00")
    else:
        _price_file(world, action_day, "INE000A01011", "102.00")
        _price_file(world, TODAY, "INE000A01011", "100.00")
    answer = _daily_yahoo(start, adj, {action_day: 2.0})
    _sync(world, answer)
    _record(world, iid, "SPLIT", "2", action_day)
    _record(world, iid, "BONUS", "4", action_day)
    _asked_once(world, answer)
    assert _closes(world, iid, until=action_day) == {D("1000")}


def test_gap_fill_with_omitted_earlier_split_keeps_closes_before_later_split(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 500.0 for d in days}
    first = date(2026, 6, 15)
    second = date(2026, 8, 17)
    iid = _share(world)
    world.buy(world.acc_a, iid, "2026-03-10", "10", "10500.00")
    _price_file(world, TODAY, "INE000A01011", "500.00")
    _sync(world, _daily_yahoo(start, adj, {first: 2.0, second: 1.05}))
    assert _closes(world, iid, until=first) == {D("1050")}
    assert _closes(world, iid, since=first, until=second) == {D("525")}

    _forget(world, iid, date(2026, 3, 15), date(2026, 4, 30), source="yahoo_historical")
    saved = _history(world, iid)
    _sync(world, _daily_yahoo(start, adj, {second: 1.05}), only_gaps=True)
    after = _history(world, iid)
    for day, px in saved.items():
        if day < second:
            assert after.get(day) == px


@pytest.mark.parametrize("case", ["clear_metadata", "recorded_on_both_dates"])
def test_gap_fill_with_shifted_split_keeps_prefix_without_metadata_or_with_dual_recording(
    world: World, case: str
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    orig = date(2026, 6, 15)
    shifted = date(2026, 6, 16)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {orig: 2.0}))
    assert _closes(world, iid, until=orig) == {D("200")}

    if case == "recorded_on_both_dates":
        _record(world, iid, "SPLIT", "10", orig)
    _record(world, iid, "SPLIT", "10", shifted)
    _forget(world, iid, date(2026, 3, 15), date(2026, 4, 30), source="yahoo_historical")
    if case == "clear_metadata":
        with write_tx(world.conn):
            world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    _sync(world, _daily_yahoo(start, adj, {shifted: 2.0}), only_gaps=True)
    assert _closes(world, iid, until=orig) == {D("200")}


def test_repair_after_temporary_omitted_earlier_split_finishes_on_clean_sync(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    consistent = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, consistent)
    assert _closes(world, iid, until=june) == {D("400")}
    assert _closes(world, iid, since=june, until=sept) == {D("200")}

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _sync(world, _daily_yahoo(start, adj, {sept: 2.0}), only_gaps=True)
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}

    _asked_once(world, consistent)
    assert _closes(world, iid, until=june) == {D("2000")}
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}


def test_repair_defers_when_earlier_split_is_shifted_earlier_then_repairs_all(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    consistent = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, consistent)
    saved = _history(world, iid)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _sync(world, _daily_yahoo(start, adj, {date(2026, 6, 12): 2.0, sept: 2.0}), only_gaps=True)
    assert _history(world, iid) == saved

    _asked_once(world, consistent)
    assert _closes(world, iid, until=june) == {D("2000")}
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}


def test_repair_succeeds_with_exchange_closes_covering_weeks_before_split(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    action_day = date(2026, 6, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    for d in days:
        if action_day - timedelta(days=25) <= d < action_day:
            _price_file(world, d, "INE000A01011", "1000.00")
    _price_file(world, TODAY, "INE000A01011", "100.00")
    answer = _daily_yahoo(start, adj, {action_day: 2.0})
    _sync(world, answer)
    _record(world, iid, "SPLIT", "2", action_day)
    _record(world, iid, "BONUS", "4", action_day)

    _asked_once(world, answer)
    assert _closes(world, iid, until=action_day - timedelta(days=25)) == {D("1000")}


def test_gap_fill_with_earlier_shifted_split_and_cleared_metadata_keeps_prefix(
    world: World,
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    orig = date(2026, 6, 15)
    shifted = date(2026, 6, 12)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {orig: 2.0}))
    assert _closes(world, iid, until=orig) == {D("200")}

    _record(world, iid, "SPLIT", "10", shifted)
    _forget(world, iid, date(2026, 3, 15), date(2026, 4, 30), source="yahoo_historical")
    with write_tx(world.conn):
        world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    _sync(world, _daily_yahoo(start, adj, {shifted: 2.0}), only_gaps=True)
    assert _closes(world, iid, until=orig) == {D("200")}


def test_repair_with_later_shifted_split_omitted_bar_and_cleared_metadata_keeps_prefix(
    world: World,
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    orig = date(2026, 6, 15)
    shifted = date(2026, 6, 16)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {orig: 2.0}))
    saved = _history(world, iid)
    assert _closes(world, iid, until=orig) == {D("200")}

    _record(world, iid, "SPLIT", "10", shifted)
    with write_tx(world.conn):
        world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    _sync(world, _daily_yahoo(start, adj, {shifted: 2.0}, omit_days=(orig,)), only_gaps=True)
    assert _history(world, iid) == saved


@pytest.mark.parametrize("missing_day", [date(2026, 5, 5), date(2026, 6, 12)])
def test_pending_repair_survives_truncated_and_single_missing_bar_followups(
    world: World, missing_day: date
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    complete = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, complete)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _sync(world, _daily_yahoo(start, adj, {sept: 2.0}), only_gaps=True)
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}
    assert _closes(world, iid, until=june) == {D("400")}

    # Truncated follow-up starting on June 15 must leave pending repair queued.
    _sync(world, _daily_yahoo(june, adj, {june: 2.0, sept: 2.0}), only_gaps=True)
    assert _closes(world, iid, until=june) == {D("400")}

    # Missing a single bar before June 15 defers the whole span rather than partially raising it.
    _sync(
        world,
        _daily_yahoo(start, adj, {june: 2.0, sept: 2.0}, omit_days=(missing_day,)),
        only_gaps=True,
    )
    assert _closes(world, iid, until=june) == {D("400")}

    _asked_once(world, complete)
    assert _closes(world, iid, until=june) == {D("2000")}
    assert _history(world, iid)[missing_day] == D("2000")


@pytest.mark.parametrize(
    ("gap_start", "gap_end"),
    [(date(2026, 10, 1), date(2026, 11, 15)), (date(2026, 8, 10), date(2026, 9, 18))],
)
def test_gap_fill_with_omitted_earlier_split_does_not_strand_prefix_after_later_gap(
    world: World, gap_start: date, gap_end: date
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    consistent = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, consistent)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _forget(world, iid, gap_start, gap_end, source="yahoo_historical")
    saved = _history(world, iid)
    _sync(world, _daily_yahoo(start, adj, {sept: 2.0}), only_gaps=True)
    assert _history(world, iid) == saved

    _asked_once(world, consistent)
    assert _closes(world, iid, until=june) == {D("2000")}
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}


def test_pending_repair_adjusts_when_source_split_is_edited_down(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    consistent = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, consistent)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _sync(world, _daily_yahoo(start, adj, {sept: 2.0}), only_gaps=True)
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}
    assert _closes(world, iid, until=june) == {D("400")}

    _correct(world, iid, "1", sept, kind="BONUS")
    _asked_once(world, consistent)
    assert _closes(world, iid, since=june, until=sept) == {D("400")}
    assert _closes(world, iid, until=june) == {D("800")}


@pytest.mark.parametrize("ratio", [1.05, 1.01])
@pytest.mark.parametrize("with_gap", [False, True])
def test_small_shifted_split_with_cleared_metadata_keeps_saved_closes(
    world: World, ratio: float, with_gap: bool
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    orig = date(2026, 6, 15)
    shifted = date(2026, 6, 16)
    expected = D("100") * D(str(ratio))
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {orig: ratio}))
    assert _closes(world, iid, until=orig) == {expected}

    _record(world, iid, "SPLIT", "10", shifted)
    if with_gap:
        _forget(world, iid, date(2026, 3, 15), date(2026, 4, 30), source="yahoo_historical")
    with write_tx(world.conn):
        world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    _sync(world, _daily_yahoo(start, adj, {shifted: ratio}), only_gaps=True)
    if with_gap:
        assert _closes(world, iid, until=orig) == {expected}
    else:
        assert _history(world, iid)[orig] == D("100")
        assert _closes(world, iid, until=orig) == {expected}


def test_initial_repair_defers_when_an_earlier_bar_is_omitted(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    may_gap = date(2026, 5, 5)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    complete = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, complete)
    saved = _history(world, iid)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _sync(
        world,
        _daily_yahoo(start, adj, {june: 2.0, sept: 2.0}, omit_days=(may_gap,)),
        only_gaps=True,
    )
    assert _history(world, iid) == saved

    _asked_once(world, complete)
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}
    assert _closes(world, iid, until=june) == {D("2000")}
    assert _history(world, iid)[may_gap] == D("2000")


@pytest.mark.parametrize("scenario", ["edit_down_after_missing_bar", "edit_up"])
def test_pending_repair_handles_missing_bar_then_edit_down_and_edit_up(
    world: World, scenario: str
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    may_gap = date(2026, 5, 5)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    complete = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, complete)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _sync(world, _daily_yahoo(start, adj, {sept: 2.0}), only_gaps=True)
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}
    assert _closes(world, iid, until=june) == {D("400")}

    if scenario == "edit_down_after_missing_bar":
        _sync(
            world,
            _daily_yahoo(start, adj, {june: 2.0, sept: 2.0}, omit_days=(may_gap,)),
            only_gaps=True,
        )
        assert _closes(world, iid, until=june) == {D("400")}
        _correct(world, iid, "1", sept, kind="BONUS")
        _asked_once(world, complete)
        assert _closes(world, iid, since=june, until=sept) == {D("400")}
        assert _closes(world, iid, until=june) == {D("800")}
    else:
        _correct(world, iid, "9", sept, kind="BONUS")
        _asked_once(world, complete)
        assert _closes(world, iid, since=june, until=sept) == {D("2000")}
        assert _closes(world, iid, until=june) == {D("4000")}


@pytest.mark.parametrize(
    ("gap_start", "gap_end"),
    [(date(2026, 10, 1), date(2026, 11, 15)), (date(2026, 8, 10), date(2026, 9, 18))],
)
def test_gap_fill_with_shifted_earlier_split_does_not_strand_prefix_after_later_gap(
    world: World, gap_start: date, gap_end: date
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    gap_day = next(d for d in days if gap_start < d < gap_end)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    consistent = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, consistent)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _forget(world, iid, gap_start, gap_end, source="yahoo_historical")
    saved = _history(world, iid)
    _sync(world, _daily_yahoo(start, adj, {date(2026, 6, 12): 2.0, sept: 2.0}), only_gaps=True)
    assert _history(world, iid) == saved

    _asked_once(world, consistent)
    assert gap_day in _history(world, iid)
    assert _closes(world, iid, until=june) == {D("2000")}
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}


@pytest.mark.parametrize(
    ("ratio", "drop_yahoo_bar", "with_gap", "omit_shifted"),
    [
        (2.0, False, False, False),
        (2.0, True, False, False),
        (2.0, True, False, True),
        (1.05, True, False, False),
        (1.05, True, True, False),
    ],
)
def test_shifted_split_with_exchange_close_on_shifted_date_and_cleared_metadata_keeps_prefix(
    world: World, ratio: float, drop_yahoo_bar: bool, with_gap: bool, omit_shifted: bool
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    orig = date(2026, 6, 15)
    shifted = date(2026, 6, 12)
    expected = D("100") * D(str(ratio))
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {orig: ratio}))
    assert _closes(world, iid, until=orig) == {expected}

    if drop_yahoo_bar:
        _forget(world, iid, shifted, shifted, source="yahoo_historical")
    if with_gap:
        _forget(world, iid, date(2026, 3, 15), date(2026, 4, 30), source="yahoo_historical")
    _price_file(world, shifted, "INE000A01011", str(expected))
    _record(world, iid, "SPLIT", "10", shifted)
    with write_tx(world.conn):
        world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    saved = _history(world, iid)
    omit = (shifted,) if omit_shifted else ()
    _sync(world, _daily_yahoo(start, adj, {shifted: ratio}, omit_days=omit), only_gaps=True)
    if with_gap:
        assert _closes(world, iid, until=orig) == {expected}
    else:
        assert _history(world, iid) == saved


@pytest.mark.parametrize(
    ("ratio", "opening_cost"),
    [(2.0, "500"), (2.0, "2000"), (1.01, "500"), (1.01, "1010")],
)
def test_gap_fill_with_omitted_split_wrong_recorded_split_and_cleared_metadata_keeps_prefix(
    world: World, ratio: float, opening_cost: str
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    expected = D("100") * D(str(ratio))
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", opening_cost)
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {june: ratio}))
    _record(world, iid, "SPLIT", "10", june)
    _forget(world, iid, date(2026, 8, 10), date(2026, 9, 18), source="yahoo_historical")
    with write_tx(world.conn):
        world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    saved = _history(world, iid)
    assert {px for d, px in saved.items() if d < june} == {expected}
    _sync(world, _daily_yahoo(start, adj, {}), only_gaps=True)
    after = _history(world, iid)
    for d, px in saved.items():
        if d < june:
            assert after.get(d) == px


@pytest.mark.parametrize("opening_cost", ["500", "2000"])
def test_gap_fill_with_omitted_unrecorded_split_and_cleared_metadata_keeps_prefix(
    world: World, opening_cost: str
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    may_day = date(2026, 5, 5)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", opening_cost)
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {june: 2.0}))
    assert _history(world, iid)[may_day] == D("200")

    _record(world, iid, "BONUS", "1", date(2026, 9, 15))
    _forget(world, iid, date(2026, 10, 1), date(2026, 11, 15), source="yahoo_historical")
    with write_tx(world.conn):
        world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    _sync(world, _daily_yahoo(start, adj, {}), only_gaps=True)
    assert _history(world, iid).get(may_day) == D("200")


@pytest.mark.parametrize("cons_ratio", [0.5, 0.9])
def test_gap_fill_with_omitted_consolidation_near_listed_split_keeps_prefix(
    world: World, cons_ratio: float
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    cons = date(2026, 9, 10)
    split_day = date(2026, 9, 15)
    may_day = date(2026, 5, 5)
    expected = D("200") * D(str(cons_ratio))
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    _sync(world, _daily_yahoo(start, adj, {cons: cons_ratio, split_day: 2.0}))
    assert _history(world, iid)[may_day] == expected

    _record(world, iid, "BONUS", "1", date(2026, 10, 1))
    _forget(world, iid, date(2026, 4, 1), date(2026, 5, 1), source="yahoo_historical")
    with write_tx(world.conn):
        world.conn.execute("UPDATE instruments SET metadata = '{}' WHERE id = ?", (iid,))

    _sync(world, _daily_yahoo(start, adj, {split_day: 2.0}), only_gaps=True)
    assert _history(world, iid)[may_day] == expected


def test_gap_fill_with_missing_earlier_bar_defers_until_complete(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    may_day = date(2026, 5, 5)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    complete = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, complete)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _forget(world, iid, date(2026, 8, 10), date(2026, 9, 18), source="yahoo_historical")
    saved = _history(world, iid)
    _sync(
        world,
        _daily_yahoo(start, adj, {june: 2.0, sept: 2.0}, omit_days=(may_day,)),
        only_gaps=True,
    )
    assert _history(world, iid) == saved

    _asked_once(world, complete)
    assert _closes(world, iid, until=june) == {D("2000")}
    assert _history(world, iid)[may_day] == D("2000")
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}


def test_progressive_restoration_of_omitted_splits_finishes_pending_repair(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    aug = date(2026, 8, 3)
    sept = date(2026, 9, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    complete = _daily_yahoo(start, adj, {june: 2.0, aug: 2.0, sept: 2.0})
    _sync(world, complete)
    assert _closes(world, iid, until=june) == {D("800")}

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _sync(world, _daily_yahoo(start, adj, {sept: 2.0}), only_gaps=True)
    assert _closes(world, iid, since=aug, until=sept) == {D("1000")}
    assert _closes(world, iid, since=june, until=aug) == {D("400")}
    assert _closes(world, iid, until=june) == {D("800")}

    _sync(world, _daily_yahoo(start, adj, {aug: 2.0, sept: 2.0}), only_gaps=True)
    assert _closes(world, iid, since=june, until=aug) == {D("2000")}
    assert _closes(world, iid, until=june) == {D("800")}

    _asked_once(world, complete)
    assert _closes(world, iid, until=june) == {D("4000")}


@pytest.mark.parametrize(
    "case",
    [
        "pending_source_missing_middle_bar",
        "ordinary_shifted_earlier_split",
        "ordinary_omitted_earlier_split",
        "ordinary_truncated_omitted_earlier_split",
    ],
)
def test_downward_correction_waits_for_missing_bar_or_disrupted_earlier_split(
    world: World, case: str
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    july = date(2026, 7, 6)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    complete = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, complete)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    if case == "pending_source_missing_middle_bar":
        _sync(world, _daily_yahoo(start, adj, {sept: 2.0}), only_gaps=True)
        assert _closes(world, iid, since=june, until=sept) == {D("1000")}
        assert _closes(world, iid, until=june) == {D("400")}
        _correct(world, iid, "1", sept, kind="BONUS")
        _sync(
            world,
            _daily_yahoo(start, adj, {june: 2.0, sept: 2.0}, omit_days=(july,)),
            only_gaps=True,
        )
        assert _closes(world, iid, since=june, until=sept) == {D("1000")}
    else:
        _sync(world, complete, only_gaps=True)
        assert _closes(world, iid, until=june) == {D("2000")}
        assert _closes(world, iid, since=june, until=sept) == {D("1000")}
        _correct(world, iid, "1", sept, kind="BONUS")
        if case == "ordinary_shifted_earlier_split":
            disrupted = _daily_yahoo(start, adj, {date(2026, 6, 12): 2.0, sept: 2.0})
        elif case == "ordinary_truncated_omitted_earlier_split":
            disrupted = _daily_yahoo(june, adj, {sept: 2.0})
        else:
            disrupted = _daily_yahoo(start, adj, {sept: 2.0})
        _sync(world, disrupted, only_gaps=True)
        assert _closes(world, iid, until=june) == {D("2000")}
        assert _closes(world, iid, since=june, until=sept) == {D("1000")}

    _asked_once(world, complete)
    assert _closes(world, iid, since=june, until=sept) == {D("400")}
    assert _history(world, iid)[july] == D("400")
    assert _closes(world, iid, until=june) == {D("800")}


def test_pending_source_edit_down_with_exchange_close_before_split_lowers_yahoo_closes(
    world: World,
) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    july = date(2026, 7, 6)
    ex_day = date(2026, 9, 14)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    complete = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, complete)

    _record(world, iid, "SPLIT", "2", sept)
    _record(world, iid, "BONUS", "4", sept)
    _sync(world, _daily_yahoo(start, adj, {sept: 2.0}), only_gaps=True)
    assert _closes(world, iid, since=june, until=sept) == {D("1000")}
    assert _closes(world, iid, until=june) == {D("400")}

    _correct(world, iid, "1", sept, kind="BONUS")
    _price_file(world, ex_day, "INE000A01011", "400")
    _asked_once(world, complete)
    assert _closes(world, iid, until=june) == {D("800")}
    assert _closes(world, iid, since=june, until=ex_day) == {D("400")}
    assert _history(world, iid)[july] == D("400")
    ex_px = world.conn.execute(
        "SELECT price FROM prices WHERE instrument_id = ? AND as_of = ? AND source = 'nse_bhavcopy'",
        (iid, ex_day.isoformat()),
    ).fetchone()[0]
    assert D(ex_px) == D("400")


def test_damaged_pending_raise_metadata_with_nan_does_not_crash(world: World) -> None:
    start = date(2026, 3, 2)
    days = _business_days(start, TODAY)
    adj = {d: 100.0 for d in days}
    june = date(2026, 6, 15)
    sept = date(2026, 9, 15)
    iid = _share(world)
    world.event(world.acc_a, iid, "OPENING_LOT", "2026-03-10", "10", "500")
    _price_file(world, TODAY, "INE000A01011", "100")
    complete = _daily_yahoo(start, adj, {june: 2.0, sept: 2.0})
    _sync(world, complete)
    _record(world, iid, "SPLIT", "2", sept)
    payload = json.dumps(
        {
            "yahoo_split_repairs_pending": {
                "instrument_id": iid,
                "items": [
                    {
                        "before": june.isoformat(),
                        "source": sept.isoformat(),
                        "orig_factor": "NaN",
                    }
                ],
            }
        }
    )
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE instruments SET metadata = json_patch(metadata, ?) WHERE id = ?",
            (payload, iid),
        )
    _asked_once(world, complete)
    assert _closes(world, iid, until=june) == {D("400")}
