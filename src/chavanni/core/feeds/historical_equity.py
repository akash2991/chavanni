"""Historical NSE/BSE equity, ETF, and SGB EOD price backfill via Yahoo Finance chart API."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from chavanni.core.clock import IST, today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.feeds.lookups import PER_HOLDING_LOOKUPS_KEY, per_holding_lookups_enabled
from chavanni.core.ledger.isin_history import instrument_group_ids
from chavanni.core.ledger.listed_splits import YAHOO_LISTED_SPLITS_KEY
from chavanni.core.ledger.models import Ledger, ReplayResult
from chavanni.core.ledger.scope import instruments_that_matter

YAHOO_CHART_URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    "?period1={period1}&period2={period2}&interval=1d&events=split"
)
# Generic User-Agent, as for NPS NAVs. Yahoo answers one that claims to be Chrome with HTTP 429.
HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json,text/plain,*/*",
}
# A longer time without any price is a gap: exchange holidays are never this long.
HISTORY_GAP_DAYS = 15
# How far Yahoo's date for a split may be from the real one, as in the ledger's `split_date_conflicts`.
SPLIT_DATE_SLACK_DAYS = 7
# `instruments.metadata`: the edited or removed splits and bonuses whose effect on saved closes is
# settled. The instrument id is kept with them, as an ISIN change copies metadata to the new share.
CHECKED_CORRECTIONS_KEY = "yahoo_split_corrections_checked"
# `instruments.metadata`: raises paused before an omitted earlier split so the next clean sync
# finishes them without stranding stale closes.
PENDING_RAISES_KEY = "yahoo_split_repairs_pending"
# How far rounding to paise can move a saved or downloaded close.
_PAISE_ROUNDING = Decimal("0.005")
US_PRICE_SOURCE = "yahoo_us"
DEFAULT_US_TIMEZONE = ZoneInfo("America/New_York")
# Blocklist known non-US venues so free-text US spellings (NasdaqGS, XNAS, XNYS, ARCX, NYSE ARCA,
# PINK, OTCMKTS, or blank manual entries) still query Yahoo Finance.
_NON_US_EXCHANGES = frozenset(
    {
        "NSE",
        "BSE",
        "MCX",
        "NCDEX",
        "LSE",
        "LON",
        "XLON",
        "TSX",
        "TSE",
        "XTSE",
        "TSXV",
        "XETRA",
        "IBIS",
        "IBIS2",
        "FRA",
        "XFRA",
        "AMS",
        "XAMS",
        "EPA",
        "XPAR",
        "SWX",
        "XSWX",
        "SIX",
        "HKEX",
        "HKG",
        "XHKG",
        "ASX",
        "XASX",
        "SGX",
        "XSES",
        "TYO",
        "JPX",
        "XTKS",
        "KRX",
        "XKOS",
        "TWSE",
        "SHG",
        "SHE",
    }
)
_YAHOO_SUFFIX_BY_EXCHANGE = {
    "LSEETF": ".L",
}
# Recognised US venues where a discounted trade (ESPP / option exercise) shouldn't be mistaken
# for a wrong-exchange ticker collision. Any blank or unrecognised exchange (e.g. LSEETF,
# "London", "LSE - USD") still runs the own-price check unless the ISIN starts with "US".
_KNOWN_US_EXCHANGES = frozenset(
    {
        "NASDAQ",
        "NASDAQGS",
        "NASDAQGM",
        "NASDAQCM",
        "NMS",
        "NGM",
        "NCM",
        "XNAS",
        "NASD",
        "NYSE",
        "NYQ",
        "XNYS",
        "ARCA",
        "NYSEARCA",
        "NYSE ARCA",
        "ARCX",
        "PCX",
        "AMEX",
        "NYSE AMERICAN",
        "NYSEAMERICAN",
        "ASE",
        "XASE",
        "BATS",
        "CBOE",
        "BZX",
        "BYX",
        "EDGX",
        "EDGA",
        "IEX",
        "IEXG",
        "MEMX",
        "OTC",
        "OTCQX",
        "OTCQB",
        "OTCMKTS",
        "PINK",
        "PNK",
        "US",
        "USA",
    }
)
_UNIT_CHANGING_EVENTS = (
    "OPENING_LOT",
    "BUY",
    "SELL",
    "TRANSFER_IN",
    "TRANSFER_OUT",
    "RSU_VEST",
    "SWITCH_IN",
    "SWITCH_OUT",
    "SWITCH_IN_MERGER",
    "SWITCH_OUT_MERGER",
    "REDEMPTION",
    "DIVIDEND_REINVEST",
    "SEGREGATION",
)
_BHAVCOPY_SOURCES = ("nse_bhavcopy", "bse_bhavcopy")
_US_INCREMENTAL_OVERLAP_DAYS = 14


class HistoryUnavailableError(RuntimeError):
    """Yahoo Finance answered none of the requests, so no price history could be loaded."""


def _yahoo_splits(entry: dict, *, tz: tzinfo = IST) -> dict[date, float]:
    """Yahoo's splits and bonuses: ex-date (in exchange timezone) -> units after for one before."""
    splits: dict[date, float] = {}
    raw_splits = ((entry.get("events") or {}).get("splits") or {})
    if isinstance(raw_splits, dict):
        for sdata in raw_splits.values():
            if not isinstance(sdata, dict):
                continue
            ts = sdata.get("date")
            num = sdata.get("numerator")
            den = sdata.get("denominator")
            if ts is None or num is None or den is None:
                continue
            try:
                num_f = float(num)
                den_f = float(den)
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(num_f) and math.isfinite(den_f) and num_f > 0 and den_f > 0):
                continue
            ex_d = datetime.fromtimestamp(int(ts), tz=tz).date()
            splits[ex_d] = splits.get(ex_d, 1.0) * num_f / den_f
    return splits


def _as_fraction(ratio: float) -> Fraction:
    """The simple fraction behind a split ratio, also for one far below 1."""
    if ratio < 1:
        return 1 / Fraction(1 / ratio).limit_denominator(1000)
    return Fraction(ratio).limit_denominator(1000)


def iter_yahoo_chart_closes(entry: dict, *, tz: tzinfo = IST) -> list[tuple[date, float]]:
    """Extract valid positive ``(exchange_date, close_float)`` pairs from one Yahoo chart entry."""
    timestamps = entry.get("timestamp") or []
    closes = ((entry.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    out: list[tuple[date, float]] = []
    for ts, close in zip(timestamps, closes, strict=False):
        if ts is None or close is None:
            continue
        try:
            close_f = float(close)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(close_f) or close_f <= 0:
            continue
        out.append((datetime.fromtimestamp(int(ts), tz=tz).date(), close_f))
    return out


def yahoo_us_symbol(ticker: str, exchange: object = None) -> str | None:
    """Normalize a stored US/LSEETF ticker for Yahoo Finance (e.g. BRK.B -> BRK-B, CSPX on LSEETF -> CSPX.L)."""
    clean = " ".join(str(ticker or "").strip().upper().split())
    if not clean or ".." in clean or clean.startswith("/"):
        return None
    if not re.match(r"^[A-Z0-9][A-Z0-9.\-/ ^]{0,19}$", clean):
        return None
    clean_exch = str(exchange or "").strip().upper()
    suffix = _YAHOO_SUFFIX_BY_EXCHANGE.get(clean_exch)
    if suffix:
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)]
        if not clean or clean.endswith("."):
            return None
        sym = clean.replace(".", "-").replace(" ", "-").replace("/", "-")
        if "--" in sym or sym.endswith("-"):
            return None
        return f"{sym}{suffix}"
    # US class shares use dot, space (IBKR), or slash in broker files and hyphen on Yahoo Finance.
    sym = clean.replace(".", "-").replace(" ", "-").replace("/", "-")
    if "--" in sym or sym.endswith("-"):
        return None
    return sym


def is_us_exchange(exchange: object) -> bool:
    """True when the stored exchange is blank or not a known non-US exchange."""
    return str(exchange or "").strip().upper() not in _NON_US_EXCHANGES


def _format_us_price(unadj: float) -> Decimal:
    """Plain decimal price rounded to 4dp (keeping 2dp when exact) without scientific notation."""
    rounded = round(unadj, 4)
    d = Decimal(f"{rounded:.4f}")
    d2 = Decimal(f"{round(unadj, 2):.2f}")
    if d == d2:
        return d2
    text = format(d, "f").rstrip("0")
    return Decimal(text + "0" if text.endswith(".") else text)


def _exchange_timezone(meta: Mapping[str, object]) -> tzinfo:
    tz_name = str(meta.get("exchangeTimezoneName") or "").strip()
    if tz_name:
        try:
            return ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            pass
    return DEFAULT_US_TIMEZONE


def _parse_yahoo_us_chart(
    payload: dict,
    recorded_splits: Mapping[date, float],
    *,
    expected_currency: str = "USD",
    now_utc: datetime | None = None,
) -> tuple[list[tuple[date, Decimal, Decimal | None]], dict[date, float], str | None]:
    """Parse settled daily US closes (and previous closes) dated in the exchange timezone.

    - Refuses the response when Yahoo's `meta.currency` doesn't match `expected_currency`.
    - Skips any session that has not yet closed according to `meta.currentTradingPeriod.regular`
      (handles open trading days at 21:00 IST and half-days like Christmas Eve).
    - Deduplicates duplicate dates before pairing `prev_close`, and leaves `prev_close` None
      across a null/missing bar.
    """
    result = (payload.get("chart") or {}).get("result") or []
    if not result or not isinstance(result[0], dict):
        return [], {}, None
    entry = result[0]
    meta = entry.get("meta") if isinstance(entry.get("meta"), dict) else {}
    got_ccy = str(meta.get("currency") or "").strip().upper()
    want_ccy = expected_currency.strip().upper()
    if got_ccy != want_ccy:
        return [], {}, f"Yahoo returned currency {got_ccy or 'unknown'}, expected {want_ccy}"

    exch_tz = _exchange_timezone(meta)
    now = (now_utc or datetime.now(UTC)).astimezone(UTC)
    skip_on_or_after: date | None = None
    ctp = meta.get("currentTradingPeriod")
    reg = ctp.get("regular") if isinstance(ctp, dict) else None
    if isinstance(reg, dict) and reg.get("start") is not None and reg.get("end") is not None:
        try:
            reg_start = int(reg["start"])
            reg_end = int(reg["end"])
            if now.timestamp() < reg_end:
                skip_on_or_after = datetime.fromtimestamp(reg_start, tz=exch_tz).date()
        except (TypeError, ValueError):
            reg = None
    if skip_on_or_after is None and not (
        isinstance(reg, dict) and reg.get("start") is not None and reg.get("end") is not None
    ):
        now_local = now.astimezone(exch_tz)
        skip_on_or_after = (
            now_local.date()
            if now_local.time() < time(16, 0)
            else (now_local.date() + timedelta(days=1))
        )

    yahoo_splits = _yahoo_splits(entry, tz=exch_tz)
    splits = {
        day: max(factor, recorded_splits.get(day, 0.0))
        for day, factor in yahoo_splits.items()
    }

    timestamps = entry.get("timestamp") or []
    closes = ((entry.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    # Keep track of settled bars in chronological order; a null close breaks prev_close continuity.
    by_date: dict[date, Decimal] = {}
    null_gap_before: dict[date, bool] = {}
    saw_null_since_last = False
    for ts, close in zip(timestamps, closes, strict=False):
        if ts is None:
            saw_null_since_last = True
            continue
        try:
            d = datetime.fromtimestamp(int(ts), tz=exch_tz).date()
        except (TypeError, ValueError, OSError):
            saw_null_since_last = True
            continue
        if skip_on_or_after is not None and d >= skip_on_or_after:
            continue
        if close is None:
            saw_null_since_last = True
            continue
        try:
            close_f = float(close)
        except (TypeError, ValueError):
            saw_null_since_last = True
            continue
        if not math.isfinite(close_f) or close_f <= 0:
            saw_null_since_last = True
            continue
        unadj = close_f
        for ex_d, factor in splits.items():
            if d < ex_d:
                unadj *= factor
        if not (math.isfinite(unadj) and unadj > 0):
            saw_null_since_last = True
            continue
        if d not in by_date:
            null_gap_before[d] = saw_null_since_last
        by_date[d] = _format_us_price(unadj)
        saw_null_since_last = False

    ordered: list[tuple[date, Decimal, Decimal | None]] = []
    prev_px: Decimal | None = None
    for d in sorted(by_date):
        px = by_date[d]
        pc = None if null_gap_before.get(d, False) else prev_px
        ordered.append((d, px, pc))
        prev_px = px
    return ordered, yahoo_splits, None


def _parse_yahoo_chart(
    payload: dict, recorded_splits: Mapping[date, float]
) -> tuple[list[tuple[date, Decimal]], dict[date, float]]:
    """Closes as they were traded, and the splits Yahoo adjusts them for, as it lists them.

    Yahoo lists one event for a split and a bonus on the same day but adjusts for both, so the
    actions recorded for that day count when they give more units.
    """
    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        return [], {}
    entry = result[0]
    listed = _yahoo_splits(entry)
    splits = {day: max(factor, recorded_splits.get(day, 0.0)) for day, factor in listed.items()}

    out_by_date: dict[date, Decimal] = {}
    for d, close_f in iter_yahoo_chart_closes(entry):
        # Reverse Yahoo's backward split adjustment so prices match pre-split units in FIFO replay
        unadj = close_f
        for ex_d, factor in splits.items():
            if d < ex_d:
                unadj *= factor
        if math.isfinite(unadj) and unadj > 0:
            out_by_date[d] = Decimal(str(round(unadj, 2)))

    return sorted(out_by_date.items()), dict(sorted(listed.items()))


def _units_factor(action: sqlite3.Row) -> float:
    """Units after a split or bonus for one unit before."""
    ratio = float(action["ratio_num"]) / float(action["ratio_den"])
    return ratio if action["action_kind"] == "SPLIT" else 1 + ratio


def _recorded_splits(conn: sqlite3.Connection, ids: Collection[int]) -> dict[date, float]:
    """The recorded splits and bonuses of a share: ex-date -> units after for one unit before."""
    factors: dict[date, float] = {}
    for r in conn.execute(
        "SELECT action_kind, ex_date, ratio_num, ratio_den FROM corporate_actions "
        "WHERE retired_at IS NULL AND action_kind IN ('SPLIT', 'BONUS') "
        f"AND instrument_id IN ({','.join('?' for _ in ids)})",
        tuple(ids),
    ):
        try:
            day = date.fromisoformat(str(r["ex_date"])[:10])
            factor = _units_factor(r)
        except (ValueError, ZeroDivisionError):
            continue
        factors[day] = factors.get(day, 1.0) * factor
    return factors


def _retired_splits(
    conn: sqlite3.Connection, ids: Collection[int]
) -> dict[date, list[tuple[int, float]]]:
    """The edited or removed splits and bonuses of a share: ex-date -> (action id, units factor).

    The factor is the whole day's just before the action was retired.
    """
    actions = conn.execute(
        "SELECT id, action_kind, ex_date, ratio_num, ratio_den, created_at, retired_at "
        "FROM corporate_actions WHERE action_kind IN ('SPLIT', 'BONUS') "
        f"AND instrument_id IN ({','.join('?' for _ in ids)})",
        tuple(ids),
    ).fetchall()
    retired: dict[date, list[tuple[int, float]]] = defaultdict(list)
    for action in actions:
        until = action["retired_at"]
        if until is None:
            continue
        try:
            day = date.fromisoformat(str(action["ex_date"])[:10])
            factor = math.prod(
                _units_factor(other)
                for other in actions
                if other["ex_date"] == action["ex_date"]
                and (
                    other["id"] == action["id"]
                    or other["created_at"] < until
                    and (other["retired_at"] is None or other["retired_at"] >= until)
                )
            )
        except (ValueError, ZeroDivisionError):
            continue
        retired[day].append((int(action["id"]), factor))
    return retired


def _metadata(raw: object) -> dict:
    try:
        meta = json.loads(str(raw or "{}"))
    except ValueError:
        return {}
    return meta if isinstance(meta, dict) else {}


def _listed_splits(meta: Mapping[str, object]) -> dict[date, float]:
    """Splits Yahoo listed before as ex-date -> units factor, skipping damaged entries."""
    listed = meta.get(YAHOO_LISTED_SPLITS_KEY)
    out: dict[date, float] = {}
    if not isinstance(listed, dict):
        return out
    for text, raw_ratio in listed.items():
        try:
            day = date.fromisoformat(str(text))
            val = float(Fraction(str(raw_ratio)))
        except (ValueError, ZeroDivisionError, OverflowError):
            continue
        if math.isfinite(val) and val > 0:
            out[day] = val
    return out


def _about_tol(ratio: Decimal, expected: Decimal, tol: Decimal, *prices: Decimal) -> bool:
    """Whether `ratio` matches `expected` within `tol` plus paise rounding on `prices`."""
    rounding = sum(_PAISE_ROUNDING / price for price in prices)
    return abs(ratio / expected - 1) <= tol + rounding


def _about(ratio: Decimal, expected: Decimal, *prices: Decimal) -> bool:
    """Whether `ratio` matches `expected` within 1% plus paise rounding on `prices`."""
    return _about_tol(ratio, expected, Decimal("0.01"), *prices)


def _near(day: date, dates: Collection[date]) -> bool:
    """Whether one of `dates` can be Yahoo's or the ledger's date for a split on `day`."""
    return any(abs((day - d).days) <= SPLIT_DATE_SLACK_DAYS for d in dates)


def _checked_corrections(meta: Mapping[str, object], instrument_id: int) -> set[int]:
    checked = meta.get(CHECKED_CORRECTIONS_KEY)
    if not isinstance(checked, dict) or checked.get("instrument_id") != instrument_id:
        return set()
    ids = checked.get("action_ids")
    return {i for i in ids if isinstance(i, int)} if isinstance(ids, list) else set()


def _recorded_demerger_dates(conn: sqlite3.Connection, ids: Collection[int]) -> set[date]:
    """Dates of recorded DEMERGER actions, so Yahoo spin-off ratios on those dates are explained."""
    dates: set[date] = set()
    for r in conn.execute(
        "SELECT ex_date FROM corporate_actions "
        "WHERE retired_at IS NULL AND action_kind = 'DEMERGER' "
        f"AND instrument_id IN ({','.join('?' for _ in ids)})",
        tuple(ids),
    ):
        try:
            dates.add(date.fromisoformat(str(r["ex_date"])[:10]))
        except ValueError:
            continue
    return dates


def _own_prices(conn: sqlite3.Connection, ids: Collection[int]) -> list[tuple[date, Decimal]]:
    """Prices of the user's own trades and statement balances of a share, by day."""
    out: list[tuple[date, Decimal]] = []
    for r in conn.execute(
        f"""
        SELECT le.trade_date, le.amount, le.quantity FROM ledger_events le
        WHERE le.event_type IN ('BUY', 'SELL', 'OPENING_LOT')
          AND le.instrument_id IN ({','.join('?' for _ in ids)})
          AND NOT EXISTS (
              SELECT 1 FROM ledger_events rev
              WHERE rev.event_type = 'REVERSAL' AND rev.related_event_id = le.id
          )
        """,
        tuple(ids),
    ):
        try:
            day = date.fromisoformat(str(r["trade_date"])[:10])
            out.append((day, Decimal(str(r["amount"])) / abs(Decimal(str(r["quantity"])))))
        except (ValueError, ArithmeticError):
            continue
    return sorted(out)


def _believable_prices(
    prices: list[tuple[date, Decimal]],
    yahoo_splits: Collection[date],
    recorded_splits: Collection[date],
    own_prices: list[tuple[date, Decimal]],
    *,
    isin_current_on: date | None,
    cut_after_last_trade: bool = True,
) -> list[tuple[date, Decimal]]:
    """Leave out the days when a split makes Yahoo's prices wrong for this share's units.

    - Before a split that Yahoo reports too small or not at all: the user's own price of that time
      is then far above the close.
    - From the first split after the last trade, unless it is recorded or a price file had this ISIN
      since (`isin_current_on`): a split gives a share a new ISIN, and the ticker follows that one.
      `cut_after_last_trade=False` leaves this to the caller, which checks the units held instead.
    """
    splits = sorted({*yahoo_splits, *recorded_splits})
    if not splits:
        return prices
    closes = dict(prices)
    unlisted = max(set(recorded_splits) - set(yahoo_splits), default=date.min)
    right_since: date | None = None  # an own price that fits: every split after it is right
    wrong: list[date] = []
    for day, own in own_prices:
        near = next((closes[d] for n in range(5) if (d := day - timedelta(days=n)) in closes), None)
        if near is None or own <= 0:
            continue
        # Half as much again is surely not a day's price move. Less is enough when a recorded
        # split or bonus is missing from Yahoo's list and can explain it.
        if own > near * Decimal("1.2" if day < unlisted else "1.5"):
            wrong.append(day)
        elif right_since is None:
            right_since = day
    start = max(
        (s for s in splits for day in wrong if day < s and (right_since is None or s <= right_since)),
        default=date.min,
    )
    end = date.max
    if own_prices and cut_after_last_trade:
        last_trade = own_prices[-1][0]
        end = next(
            (
                s
                for s in splits
                if s > last_trade
                and s not in recorded_splits
                and (isin_current_on is None or isin_current_on < s)
            ),
            date.max,
        )
    return [(d, px) for d, px in prices if start <= d < end]


def _has_history_gap(first_trade: date, price_days: Collection[date]) -> bool:
    """Whether a time after the first trade has no price: no history, or prices of only a few days."""
    known = first_trade
    for day in sorted(price_days):
        if (day - known).days > HISTORY_GAP_DAYS:
            return True
        known = max(known, day)
    return not price_days


def _too_low_splits(
    yahoo: Mapping[date, Decimal],
    closes: Mapping[date, Decimal],
    recorded_splits: Mapping[date, float],
    today: date,
) -> set[date]:
    """Recorded splits or bonuses that show a share's saved Yahoo closes before them too low.

    Yahoo can adjust for an action that it doesn't list: one of a split and a bonus on the same day,
    or a very recent one. Closes saved before the action was recorded then don't fall enough on its
    day. `closes` also has the closes from the exchanges' price files.
    """
    found: set[date] = set()
    for ex, factor in recorded_splits.items():
        before = max((d for d in yahoo if d < ex), default=None)
        if before is None or ex > today or factor <= 1:  # a consolidation makes them too high
            continue
        after = min((d for d in closes if d > before), default=None)
        if after is None:
            found.add(ex)  # The history was cut at a split that wasn't recorded yet.
        elif (after - before).days <= HISTORY_GAP_DAYS:
            fall = Decimal(str(factor)) if after >= ex else 1
            # A day's price rarely rises by more than a fifth.
            if yahoo[before] * Decimal("1.2") < closes[after] * fall:
                found.add(ex)
    return found


def _active_split_prefixes(conn: sqlite3.Connection, ids: Collection[int]) -> dict[date, list[float]]:
    """Earlier cumulative factors on days with multiple active splits or bonuses.

    Adding a second action on the same day leaves the first active, so no retired row records the
    factor that was in force when older closes were saved.
    """
    by_day: dict[date, list[float]] = defaultdict(list)
    for r in conn.execute(
        "SELECT action_kind, ex_date, ratio_num, ratio_den FROM corporate_actions "
        "WHERE retired_at IS NULL AND action_kind IN ('SPLIT', 'BONUS') "
        f"AND instrument_id IN ({','.join('?' for _ in ids)}) ORDER BY created_at, id",
        tuple(ids),
    ):
        try:
            day = date.fromisoformat(str(r["ex_date"])[:10])
            factor = _units_factor(r)
        except (ValueError, ZeroDivisionError):
            continue
        by_day[day].append(factor)
    prefixes: dict[date, list[float]] = {}
    for day, factors in by_day.items():
        if len(factors) > 1:
            running = 1.0
            vals: list[float] = []
            for f in factors[:-1]:
                running *= f
                vals.append(running)
            prefixes[day] = vals
    return prefixes


def _pending_raises(
    meta: Mapping[str, object],
    instrument_id: int,
    recorded_splits: Mapping[date, float],
) -> list[tuple[date, date, Decimal]]:
    """Deferred partial raises `(before, source, orig_factor)` still active for a share."""
    raw = meta.get(PENDING_RAISES_KEY)
    if not isinstance(raw, dict) or raw.get("instrument_id") != instrument_id:
        return []
    items = raw.get("items")
    if not isinstance(items, list):
        return []
    out: list[tuple[date, date, Decimal]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            before = date.fromisoformat(str(item["before"]))
            source = date.fromisoformat(str(item["source"]))
            orig_factor = Decimal(str(item["orig_factor"]))
        except (KeyError, ValueError, ArithmeticError):
            continue
        if (
            orig_factor.is_finite()
            and orig_factor > Decimal(0)
            and recorded_splits.get(source, 0.0) > float(orig_factor)
        ):
            out.append((before, source, orig_factor))
    return out


def _bridged(start: date, end: date, saved_parsed: Sequence[date]) -> bool:
    """Whether `saved_parsed` covers `start..end` with no gap longer than `HISTORY_GAP_DAYS`."""
    return (end - start).days <= HISTORY_GAP_DAYS or all(
        (b - a).days <= HISTORY_GAP_DAYS
        for a, b in pairwise([start, *(d for d in saved_parsed if start < d < end), end])
    )


def _disputed_split_windows(
    listed: Mapping[date, float],
    listed_before: Mapping[date, float],
    recorded_splits: Mapping[date, float],
    parsed: Mapping[date, Decimal],
    yahoo: Mapping[date, Decimal],
    exchange: Mapping[date, Decimal],
    today: date,
) -> tuple[list[tuple[date, date]], set[date]]:
    """Intervals `[lo, hi)` and shifted split dates where Yahoo shifted a known action."""
    windows: list[tuple[date, date]] = []
    shifted_dates: set[date] = set()
    yahoo_parsed = sorted(yahoo.keys() & parsed.keys())
    for y, l_fac in listed.items():
        if y > today:
            continue
        if l_fac > 1 or l_fac < 1:
            same_dir = (lambda f: f > 1) if l_fac > 1 else (lambda f: f < 1)
            for prev_y, prev_f in listed_before.items():
                if (
                    prev_y not in listed
                    and y not in listed_before
                    and same_dir(prev_f)
                    and 0 < abs((y - prev_y).days) <= SPLIT_DATE_SLACK_DAYS
                ):
                    lo, hi = (prev_y, y) if prev_y < y else (y, prev_y)
                    eff_y = max(l_fac, recorded_splits.get(y, 0.0))
                    # Compare against `prev_f` (what saved prices reflect), not today's recorded value.
                    if not math.isclose(eff_y, prev_f, rel_tol=1e-4, abs_tol=1e-6):
                        windows.append((date.min, hi))
                    else:
                        windows.append((lo, hi))
                    shifted_dates.add(y)
        mag = l_fac if l_fac > 1 else (1.0 / l_fac if l_fac > 0 else 1.0)
        thresh = min(Decimal("1.2"), Decimal(str(math.sqrt(mag))))
        noise_tol = min(Decimal("0.01"), (thresh - Decimal(1)) / Decimal(2))
        if y not in listed_before and l_fac > 1:
            # Detect a local shift spike or dip even when `listed_before` is absent.
            slack_cut = y - timedelta(days=SPLIT_DATE_SLACK_DAYS)
            earlier = max((d for d in yahoo_parsed if d < slack_cut), default=None)
            if (
                earlier is not None
                and not any(earlier < s < y for s in listed)
                and yahoo[earlier] >= Decimal("0.1")
            ):
                base_ratio = max(parsed[earlier] / yahoo[earlier], Decimal(1))
                spiked = [
                    d
                    for d in yahoo_parsed
                    if slack_cut <= d < y
                    and yahoo[d] >= Decimal("0.1")
                    and (ratio_d := parsed[d] / yahoo[d]) > base_ratio * thresh
                    and not _about_tol(
                        ratio_d / base_ratio,
                        Decimal(1),
                        noise_tol,
                        yahoo[d],
                        parsed[d],
                        yahoo[earlier],
                        parsed[earlier],
                    )
                ]
                if spiked:
                    windows.append(
                        (date.min, y)
                        if (base_ratio > Decimal("1.2") or recorded_splits.get(y, 0.0) > l_fac)
                        else (min(spiked), y)
                    )
                    shifted_dates.add(y)
            slack_hi = y + timedelta(days=SPLIT_DATE_SLACK_DAYS)
            later = min((d for d in yahoo_parsed if d > slack_hi), default=None)
            if (
                later is not None
                and not any(y < s < later for s in listed)
                and yahoo[later] >= Decimal("0.1")
            ):
                base_after = parsed[later] / yahoo[later]
                dipped = [
                    d
                    for d in yahoo_parsed
                    if y <= d <= slack_hi
                    and yahoo[d] >= Decimal("0.1")
                    and (ratio_d := parsed[d] / yahoo[d]) * thresh < base_after
                    and not _about_tol(
                        base_after / ratio_d,
                        Decimal(1),
                        noise_tol,
                        yahoo[d],
                        parsed[d],
                        yahoo[later],
                        parsed[later],
                    )
                ]
                ex_dipped = [
                    d
                    for d in exchange
                    if y <= d <= slack_hi
                    and d in parsed
                    and exchange[d] >= Decimal("0.1")
                    and (
                        parsed[d] * Decimal("1.06") < exchange[d]
                        or (
                            (ratio_ex := exchange[d] / parsed[d]) > thresh
                            and _about_tol(
                                ratio_ex, Decimal(str(l_fac)), noise_tol, exchange[d], parsed[d]
                            )
                            and not _about_tol(
                                ratio_ex, Decimal(1), noise_tol, exchange[d], parsed[d]
                            )
                        )
                    )
                ]
                dipped = sorted({*dipped, *ex_dipped})
                if dipped:
                    hi = max(dipped) + timedelta(days=1)
                    earlier_bar = max((d for d in yahoo_parsed if d < y), default=None)
                    inflated_prefix = recorded_splits.get(y, 0.0) > l_fac or (
                        earlier_bar is not None
                        and yahoo[earlier_bar] >= Decimal("0.1")
                        and parsed[earlier_bar] / yahoo[earlier_bar] > Decimal("1.2")
                    )
                    windows.append((date.min, hi) if inflated_prefix else (y, hi))
                    shifted_dates.add(y)
        elif y not in listed_before and l_fac < 1:
            slack_hi = y + timedelta(days=SPLIT_DATE_SLACK_DAYS)
            later = min((d for d in yahoo_parsed if d > slack_hi), default=None)
            if (
                later is not None
                and not any(y < s < later for s in listed)
                and yahoo[later] >= Decimal("0.1")
            ):
                base_ratio = max(parsed[later] / yahoo[later], Decimal(1))
                spiked = [
                    d
                    for d in yahoo_parsed
                    if y <= d <= slack_hi
                    and yahoo[d] >= Decimal("0.1")
                    and (ratio_d := parsed[d] / yahoo[d]) > base_ratio * thresh
                    and not _about_tol(
                        ratio_d / base_ratio,
                        Decimal(1),
                        noise_tol,
                        yahoo[d],
                        parsed[d],
                        yahoo[later],
                        parsed[later],
                    )
                ]
                if spiked:
                    hi = max(spiked) + timedelta(days=1)
                    windows.append((date.min, hi) if base_ratio > Decimal("1.2") else (y, hi))
                    shifted_dates.add(y)
            slack_cut = y - timedelta(days=SPLIT_DATE_SLACK_DAYS)
            earlier = max((d for d in yahoo_parsed if d < slack_cut), default=None)
            if (
                earlier is not None
                and not any(earlier < s < y for s in listed)
                and yahoo[earlier] >= Decimal("0.1")
            ):
                base_before = parsed[earlier] / yahoo[earlier]
                dipped = [
                    d
                    for d in yahoo_parsed
                    if slack_cut <= d < y
                    and yahoo[d] >= Decimal("0.1")
                    and (ratio_d := parsed[d] / yahoo[d]) * thresh < base_before
                    and not _about_tol(
                        base_before / ratio_d,
                        Decimal(1),
                        noise_tol,
                        yahoo[d],
                        parsed[d],
                        yahoo[earlier],
                        parsed[earlier],
                    )
                ]
                if dipped:
                    windows.append((min(dipped), y))
                    shifted_dates.add(y)
        win_lo = y - timedelta(days=SPLIT_DATE_SLACK_DAYS)
        win_hi = y + timedelta(days=SPLIT_DATE_SLACK_DAYS)
        saved_all = {**exchange, **yahoo}
        if y not in listed_before and any(
            win_lo <= d <= win_hi and d not in parsed for d in saved_all
        ):
            # A missing saved bar near `y` can hide a shift spike; check saved closes' own step.
            near_saved = sorted(
                d
                for d in saved_all
                if y - timedelta(days=HISTORY_GAP_DAYS) <= d <= y + timedelta(days=HISTORY_GAP_DAYS)
            )
            for d1, d2 in pairwise(near_saved):
                if (
                    (d2 - d1).days <= HISTORY_GAP_DAYS
                    and d2 != y
                    and abs((y - d2).days) <= SPLIT_DATE_SLACK_DAYS
                    and saved_all[d1] >= Decimal("0.1")
                    and saved_all[d2] >= Decimal("0.1")
                    and (
                        (
                            l_fac > 1
                            and (
                                saved_all[d1] > saved_all[d2] * Decimal("1.2")
                                or (
                                    saved_all[d1] > saved_all[d2]
                                    and _about_tol(
                                        saved_all[d1] / saved_all[d2],
                                        Decimal(str(l_fac)),
                                        noise_tol,
                                        saved_all[d1],
                                        saved_all[d2],
                                    )
                                    and not _about_tol(
                                        saved_all[d1] / saved_all[d2],
                                        Decimal(1),
                                        noise_tol,
                                        saved_all[d1],
                                        saved_all[d2],
                                    )
                                )
                            )
                        )
                        or (
                            l_fac < 1
                            and (
                                saved_all[d2] > saved_all[d1] * Decimal("1.2")
                                or (
                                    saved_all[d2] > saved_all[d1]
                                    and _about_tol(
                                        saved_all[d2] / saved_all[d1],
                                        Decimal(str(1.0 / l_fac)),
                                        noise_tol,
                                        saved_all[d1],
                                        saved_all[d2],
                                    )
                                    and not _about_tol(
                                        saved_all[d2] / saved_all[d1],
                                        Decimal(1),
                                        noise_tol,
                                        saved_all[d1],
                                        saved_all[d2],
                                    )
                                )
                            )
                        )
                    )
                ):
                    lo, hi = (d2, y) if d2 < y else (y, d2)
                    earlier_bar = max((d for d in yahoo_parsed if d < lo), default=None)
                    inflated_prefix = recorded_splits.get(y, 0.0) > l_fac or (
                        earlier_bar is not None
                        and yahoo[earlier_bar] >= Decimal("0.1")
                        and parsed[earlier_bar] / yahoo[earlier_bar] > Decimal("1.2")
                    )
                    windows.append((date.min, hi) if inflated_prefix else (lo, hi))
                    shifted_dates.add(y)
    return windows, shifted_dates


def _omitted_split_cutoff(
    listed: Mapping[date, float],
    listed_before: Mapping[date, float],
    recorded_splits: Mapping[date, float],
    retired: Mapping[date, object],
    disputed: Sequence[tuple[date, date]],
    yahoo: Mapping[date, Decimal],
    closes: Mapping[date, Decimal],
    parsed_pos: Mapping[date, Decimal],
    min_bar: date,
    today: date,
) -> date:
    """Latest known split/bonus inside the returned window that Yahoo omitted (or `date.min`)."""
    listed_raising = [d for d, f in listed.items() if f > 1]
    prev_raising = [d for d, f in listed_before.items() if f > 1 and min_bar < d <= today]
    omitted = _left_out_splits(prev_raising, listed_raising)
    # Also catch omitted recorded splits even when `listed_before` metadata is absent.
    too_low_now = _too_low_splits(yahoo, closes, recorded_splits, today)
    yahoo_parsed_days = sorted(yahoo.keys() & parsed_pos.keys())
    tight_tol = Decimal("0.002")
    rec_reflected: list[date] = []
    for d, f in recorded_splits.items():
        if not (f > 1 and min_bar < d <= today and any(c < d for c in closes)):
            continue
        if d not in too_low_now:
            rec_reflected.append(d)
            continue
        before_y = max((c for c in yahoo if c < d), default=None)
        after_c = min((c for c in closes if c >= d), default=None)
        saved_step = (
            before_y is not None
            and after_c is not None
            and (after_c - before_y).days <= HISTORY_GAP_DAYS
            and yahoo[before_y] > closes[after_c] * Decimal("1.2")
        )
        ratio_step = False
        before_p = max((c for c in yahoo_parsed_days if c < d), default=None)
        if before_p is not None and yahoo[before_p] >= Decimal("0.1"):
            after_p = min((c for c in yahoo_parsed_days if c >= d), default=None)
            r_before = parsed_pos[before_p] / yahoo[before_p]
            if after_p is not None and yahoo[after_p] >= Decimal("0.1"):
                r_after = parsed_pos[after_p] / yahoo[after_p]
                cmp_prices: tuple[Decimal, ...] = (
                    yahoo[before_p],
                    parsed_pos[before_p],
                    yahoo[after_p],
                    parsed_pos[after_p],
                )
            else:
                r_after = Decimal(1)
                cmp_prices = (yahoo[before_p], parsed_pos[before_p])
            ratio_step = r_before < r_after and not _about_tol(
                r_before / r_after, Decimal(1), tight_tol, *cmp_prices
            )
        if saved_step or ratio_step:
            rec_reflected.append(d)
    omitted |= _left_out_splits(rec_reflected, listed_raising)
    # Catch unrecorded splits omitted with cleared metadata by scanning `parsed / yahoo` steps.
    for d1, d2 in pairwise(yahoo_parsed_days):
        if (
            yahoo[d1] < Decimal("0.1")
            or yahoo[d2] < Decimal("0.1")
            or _in_windows(d2, disputed)
            or any(d1 < s <= d2 for s in listed)
            or any(d1 < s <= d2 for s in retired)
            or _near(d2, retired)
        ):
            continue
        r1 = parsed_pos[d1] / yahoo[d1]
        r2 = parsed_pos[d2] / yahoo[d2]
        if r1 >= r2:
            continue
        if r2 > r1 * Decimal("1.2"):
            omitted.add(d2)
            continue
        if _about_tol(
            r1 / r2, Decimal(1), tight_tol, yahoo[d1], parsed_pos[d1], yahoo[d2], parsed_pos[d2]
        ):
            continue
        d0 = yahoo_parsed_days[0]
        sustained = (
            d0 < d1
            and yahoo[d0] >= Decimal("0.1")
            and not any(d0 < s <= d1 for s in listed)
            and _about_tol(
                (parsed_pos[d0] / yahoo[d0]) / r1,
                Decimal(1),
                tight_tol,
                yahoo[d0],
                parsed_pos[d0],
                yahoo[d1],
                parsed_pos[d1],
            )
        )
        if sustained or any(d1 < s <= d2 for s in recorded_splits):
            omitted.add(d2)
    return max(omitted, default=date.min)


def _in_windows(day: date, windows: Sequence[tuple[date, date]]) -> bool:
    return any(lo <= day < hi for lo, hi in windows)


def _misses_recorded_consolidation(
    parsed_sorted: list[tuple[date, Decimal]],
    listed_consolidations: Collection[date],
    listed: Collection[date],
    exchange: Mapping[date, Decimal],
    recorded_splits: Mapping[date, float],
    today: date,
    *,
    too_low: Collection[date] = (),
) -> bool:
    """Whether Yahoo omits a recorded consolidation that its bars appear to adjust for."""
    for ex, factor in recorded_splits.items():
        if factor < 1 and ex <= today and not _near(ex, listed_consolidations):
            before = next((px for day, px in reversed(parsed_sorted) if day < ex), None)
            after = next((px for day, px in parsed_sorted if day >= ex), None)
            if before is None or after is None:
                if any(ex > t for t in too_low):
                    return True
                continue
            # What it should be before that day: the exchange's close, or else as much lower as the
            # consolidation makes it. Halfway to a price adjusted for it decides, as prices move too.
            before, right = next(
                (
                    (px, exchange[d])
                    for d, px in reversed(parsed_sorted)
                    if d < ex and d in exchange and not _near(d, listed)
                ),
                (before, after * Decimal(str(factor))),
            )
            if before > right / Decimal(str(math.sqrt(factor))):
                return True
    return False


def _misses_listed_consolidation(
    listed_before: Mapping[date, float],
    listed_consolidations: Collection[date],
    min_bar: date,
    today: date,
) -> bool:
    """Whether Yahoo omits a previously listed consolidation inside the returned history window."""
    # Metadata copied across an ISIN change can hold consolidations before `min_bar` that Yahoo
    # will never return for the newer share.
    return any(
        factor < 1 and min_bar < ex <= today and not _near(ex, listed_consolidations)
        for ex, factor in listed_before.items()
    )


def _would_fill_a_gap_too_high(
    parsed: list[tuple[date, Decimal]],
    splits: Mapping[date, float],
    yahoo: Mapping[date, Decimal],
    exchange: Mapping[date, Decimal],
    recorded_splits: Mapping[date, float],
    listed_before: Mapping[date, float],
    today: date,
) -> bool:
    """Whether Yahoo's answer for a share with a gap seems to miss a consolidation it adjusts for.

    `yahoo` and `exchange` are the saved closes. Yahoo's can be too low because of any split or
    bonus that wasn't known when they were saved.
    """
    listed_consolidations = {d for d, f in splits.items() if f < 1}
    if _misses_recorded_consolidation(
        parsed, listed_consolidations, splits, exchange, recorded_splits, today
    ):
        return True
    if parsed and _misses_listed_consolidation(
        listed_before, listed_consolidations, parsed[0][0], today
    ):
        return True
    if any(
        ex <= today and l_fac < 1 and recorded_splits.get(ex, 0.0) > 1
        for ex, l_fac in splits.items()
    ):
        return True
    # Such a split or bonus makes all of Yahoo's closes before it too low, so between two of them a
    # rise in only the older ones is a consolidation. The exchange's closes are never too low. Left
    # out are closes under 10 paise, which rounding alone changes too much, and days near a split,
    # which Yahoo can count on the wrong side of it.
    known = {*splits, *recorded_splits}
    raising = sorted(ex for ex, f in splits.items() if ex <= today and f > 1)
    tight_tol = Decimal("0.002")
    for start, end in pairwise([date.min, *raising, date.max]):
        for saved, can_be_low, skip_near in (
            (yahoo, end != date.max, listed_consolidations),
            (exchange, False, known),
        ):
            entries = [
                (px / saved[d], saved[d], px)
                for d, px in parsed
                if start <= d < end
                and not _near(d, skip_near)
                and saved.get(d, 0) >= Decimal("0.1")
            ]
            if not entries:
                continue
            r0, s0, p0 = entries[0]
            r_last, s_last, p_last = entries[-1]
            if can_be_low and r_last >= Decimal(1):
                ref = r_last
                ref_prices: tuple[Decimal, ...] = (s0, p0, s_last, p_last)
            else:
                ref = Decimal(1)
                ref_prices = (s0, p0)
            if r0 > Decimal("1.2") * ref:
                return True
            if saved is yahoo and r0 > ref:
                if r0 > Decimal("1.05") * ref:
                    return True
                if (
                    not _about_tol(r0 / ref, Decimal(1), tight_tol, *ref_prices)
                    and len(entries) >= 2
                    and _about_tol(
                        entries[1][0] / r0, Decimal(1), tight_tol, s0, p0, entries[1][1], entries[1][2]
                    )
                ):
                    return True
    return False


def _left_out_splits(known: Collection[date], listed: Collection[date]) -> set[date]:
    """The days in `known` without a listed split of their own, on that day or a few days off."""
    pairs = sorted(
        (abs((day - other).days), day, other)
        for day in known
        for other in listed
        if abs((day - other).days) <= SPLIT_DATE_SLACK_DAYS
    )
    matched: dict[date, date] = {}
    for _apart, day, other in pairs:
        if day not in matched and other not in matched.values():
            matched[day] = other
    return set(known) - matched.keys()


def _repaired_closes(
    too_low: Collection[date],
    pending: Mapping[date, Collection[float]],
    pending_raises: Sequence[tuple[date, date, Decimal]],
    omitted_split_cutoff: date,
    disputed: Sequence[tuple[date, date]],
    recorded: Mapping[date, float],
    prior_factors: Mapping[date, Collection[float]],
    listed: Mapping[date, float],
    listed_before: Mapping[date, float],
    split_days: Collection[date],
    missing: Collection[date],
    parsed: Mapping[date, Decimal],
    yahoo: Mapping[date, Decimal],
    exchange: Mapping[date, Decimal],
    saved: Mapping[date, Decimal],
    since: date,
    today: date,
) -> tuple[dict[date, Decimal], set[date], list[tuple[date, date, Decimal]], bool]:
    """Saved Yahoo closes to raise or lower during a repair, plus waiting/pending state and ok.

    Processes `too_low` and `pending` split dates newest-to-oldest using one net factor so
    opposite-direction edits on different dates account for each other in one pass. A close only
    changes when the recorded/retired factors explain the jump across its split within 1% plus
    paise rounding. Partial raises left behind by an omitted earlier split stay queued until a
    clean response covers every saved close before the split.
    """
    if (too_low or pending_raises or pending) and disputed:
        return {}, set(pending), list(pending_raises), False

    parsed_sorted = sorted(parsed.items())
    listed_consolidations = {d for d, f in listed.items() if f < 1}
    if (too_low or pending_raises) and (
        _misses_recorded_consolidation(
            parsed_sorted, listed_consolidations, listed, exchange, recorded, today, too_low=too_low
        )
        or (
            parsed_sorted
            and _misses_listed_consolidation(
                listed_before, listed_consolidations, parsed_sorted[0][0], today
            )
        )
    ):
        return {}, set(pending), list(pending_raises), False

    active_pending: list[tuple[date, date, Decimal]] = []
    deferred_pending: list[tuple[date, date, Decimal]] = []
    deferred_seen: set[tuple[date, date]] = set()
    for before_day, source_day, orig_factor in pending_raises:
        if omitted_split_cutoff >= before_day or source_day not in listed:
            if (before_day, source_day) not in deferred_seen:
                deferred_pending.append((before_day, source_day, orig_factor))
                deferred_seen.add((before_day, source_day))
            continue
        window_lo = max(since, omitted_split_cutoff)
        missing_end = source_day if source_day in pending else before_day
        has_missing = any(window_lo <= d < missing_end and d not in parsed for d in yahoo)
        if has_missing:
            if (before_day, source_day) not in deferred_seen:
                deferred_pending.append((before_day, source_day, orig_factor))
                deferred_seen.add((before_day, source_day))
            continue
        live_factor = (
            Decimal(str(max(listed[source_day], recorded.get(source_day, 0.0)))) / orig_factor
        )
        if live_factor > Decimal(1):
            active_pending.append((before_day, source_day, live_factor))
        if (
            omitted_split_cutoff > date.min
            and any(d < omitted_split_cutoff for d in yahoo)
            and (omitted_split_cutoff, source_day) not in deferred_seen
        ):
            deferred_pending.append((omitted_split_cutoff, source_day, orig_factor))
            deferred_seen.add((omitted_split_cutoff, source_day))

    yahoo_parsed = sorted(yahoo.keys() & parsed.keys())
    saved_parsed = sorted(saved.keys() & parsed.keys())
    newest_missing = max(missing, default=date.min)

    raise_factors: dict[date, Decimal] = {}
    raise_cutoffs: dict[date, date] = {}
    lower_factors: dict[date, Decimal] = {}
    waiting: set[date] = set()

    def net_factor(day: date) -> Decimal:
        covered_sources = {s for b, s, _lf in active_pending if day < b}
        up = math.prod(
            (f for ex, f in raise_factors.items() if ex > day and ex not in covered_sources),
            start=Decimal(1),
        )
        up *= math.prod((lf for b, _s, lf in active_pending if day < b), start=Decimal(1))
        down = math.prod(
            (f for ex, f in lower_factors.items() if ex > day and ex not in covered_sources),
            start=Decimal(1),
        )
        return up / down

    raise_candidates: dict[date, date] = {}
    if too_low:
        for y, l_fac in listed.items():
            # Reject conflicting action directions (e.g. consolidation listed vs split recorded).
            if y > today or l_fac <= 1:
                continue
            if y in too_low:
                shifted_from = any(
                    prev_y not in listed
                    and prev_f > 1
                    and 0 < abs((y - prev_y).days) <= SPLIT_DATE_SLACK_DAYS
                    for prev_y, prev_f in listed_before.items()
                )
                if shifted_from:
                    continue
                raise_candidates[y] = y
            elif not _near(y, listed_before):
                near_rec = [
                    ex
                    for ex in too_low
                    if abs((y - ex).days) <= SPLIT_DATE_SLACK_DAYS
                    and l_fac <= recorded[ex] * 1.05
                ]
                if len(near_rec) == 1:
                    raise_candidates[y] = near_rec[0]

    for ex in sorted({*raise_candidates, *pending}, reverse=True):
        if ex in raise_candidates:
            rec_ex = raise_candidates[ex]
            before = max((d for d in yahoo_parsed if d < ex), default=None)
            after_yahoo = min((d for d in yahoo_parsed if d >= ex), default=None)
            if (
                after_yahoo is not None
                and (after_yahoo - ex).days <= HISTORY_GAP_DAYS
                and not any(ex < s <= after_yahoo for s in listed)
            ):
                after = after_yahoo
            else:
                after = min((d for d in saved_parsed if d >= ex), default=None)
            mag_ex = listed[ex]
            thresh_ex = min(Decimal("1.2"), Decimal(str(math.sqrt(mag_ex))))
            tol_ex = min(Decimal("0.01"), (thresh_ex - Decimal(1)) / Decimal(2))
            exchange_contradicts = any(
                ex <= d <= ex + timedelta(days=SPLIT_DATE_SLACK_DAYS)
                and d in parsed
                and exchange[d] >= Decimal("0.1")
                and (
                    not (Decimal("0.95") <= parsed[d] / exchange[d] <= Decimal("1.05"))
                    or (
                        (ratio_ex := exchange[d] / parsed[d]) > thresh_ex
                        and _about_tol(
                            ratio_ex, Decimal(str(mag_ex)), tol_ex, exchange[d], parsed[d]
                        )
                        and not _about_tol(
                            ratio_ex, Decimal(1), tol_ex, exchange[d], parsed[d]
                        )
                    )
                )
                for d in exchange
            )
            if (
                before is not None
                and not any(
                    max(since, omitted_split_cutoff) <= d < ex and d not in parsed for d in yahoo
                )
                and not exchange_contradicts
                and _bridged(before, ex, saved_parsed)
                and (after is None or (after - ex).days <= HISTORY_GAP_DAYS)
            ):
                r_before = (parsed[before] / yahoo[before]) / net_factor(before)
                if after is not None:
                    r_after = (parsed[after] / saved[after]) / (
                        net_factor(after) if after in yahoo else Decimal(1)
                    )
                    if after not in yahoo and Decimal("0.95") <= r_after <= Decimal("1.05"):
                        # Exchange close confirms post-split scale within normal exchange-vs-Yahoo spread.
                        r_after_cmp = Decimal(1)
                        jump = r_before
                        prices = (yahoo[before], parsed[before])
                    else:
                        r_after_cmp = r_after
                        jump = r_before / r_after
                        prices = (yahoo[before], parsed[before], saved[after], parsed[after])
                else:
                    r_after_cmp = Decimal(1)
                    jump = r_before
                    prices = (yahoo[before], parsed[before])
                if jump > Decimal(1) and not _about(jump, Decimal(1), *prices):
                    eff = Decimal(str(max(listed[ex], recorded.get(ex, 0.0))))
                    prev_factors: set[Decimal] = {Decimal(1), Decimal(str(listed[ex]))}
                    if ex == rec_ex:
                        prev_factors.update(Decimal(str(v)) for v in prior_factors.get(ex, ()))
                        if ex in listed_before:
                            prev_factors.add(Decimal(str(listed_before[ex])))
                    matches = [
                        e
                        for pf in prev_factors
                        if pf > 0 and eff > pf and _about(jump, (e := eff / pf), *prices)
                    ]
                    if matches:
                        best_match = min(matches, key=lambda e: abs(jump - e))
                        # Reject a short spike from a shifted split even without `listed_before`.
                        pulse = False
                        slack_cut = ex - timedelta(days=SPLIT_DATE_SLACK_DAYS)
                        earlier = max((d for d in yahoo_parsed if d < slack_cut), default=None)
                        if (
                            earlier is not None
                            and earlier >= omitted_split_cutoff
                            and not any(earlier < s < ex for s in listed)
                        ):
                            r_earlier = (parsed[earlier] / yahoo[earlier]) / net_factor(earlier)
                            pulse_prices = (
                                (yahoo[earlier], parsed[earlier])
                                if after is None
                                or (r_after_cmp == Decimal(1) and after not in yahoo)
                                else (
                                    yahoo[earlier],
                                    parsed[earlier],
                                    saved[after],
                                    parsed[after],
                                )
                            )
                            if not _about(r_earlier / r_after_cmp, best_match, *pulse_prices):
                                pulse = True
                        if not pulse:
                            raise_factors[ex] = best_match
                            raise_cutoffs[ex] = min(ex, rec_ex)

        if ex in pending and ex not in raise_factors:
            now = Decimal(str(recorded.get(ex, 1)))
            versions = [v for v in (Decimal(str(f)) for f in pending[ex]) if v > now]
            ours = [d for d in yahoo if d < ex]
            if not versions or not ours:
                continue
            asked_for = {d for d in ours if d >= since}
            # An answer without the saved bars on one side of the day settles nothing.
            if (asked_for and not asked_for & parsed.keys()) or (
                any(d >= ex for d in saved) and not any(d >= ex for d in parsed)
            ):
                waiting.add(ex)
                continue
            before = max((d for d in yahoo_parsed if d < ex), default=None)
            if before is None:
                continue
            after_yahoo = min((d for d in yahoo_parsed if d >= ex), default=None)
            if (
                after_yahoo is not None
                and (after_yahoo - ex).days <= HISTORY_GAP_DAYS
                and not any(ex < s <= after_yahoo for s in split_days)
            ):
                after = after_yahoo
            else:
                after = min((d for d in saved_parsed if d >= ex), default=None)
            days_pair = (before,) if after is None else (before, after)
            prices = [price for d in days_pair for price in (saved[d], parsed[d])]
            ratios = [
                (saved[d] / parsed[d]) * (net_factor(d) if d in yahoo else Decimal(1))
                for d in days_pair
            ]
            jump = ratios[0] / ratios[1] if after is not None else ratios[0]
            if _about(jump, Decimal(1), *prices):
                continue
            if ex not in listed:
                # Yahoo may list it again.
                if any(_about(jump, e, *prices) for v in versions for e in (v, v / now)):
                    waiting.add(ex)
                continue
            factor = Decimal(str(listed[ex]))
            matches = [
                e
                for v in versions
                if (e := max(factor, v) / max(factor, now)) > 1 and _about(jump, e, *prices)
            ]
            if newest_missing > ex:
                # No close before `ex` can be judged until an answer has that later split again.
                if matches:
                    waiting.add(ex)
                continue
            if after is None or not _bridged(before, ex, saved_parsed) or (after - ex).days > HISTORY_GAP_DAYS:
                continue
            if any(before < d < ex or ex < d <= after for d in split_days):
                continue
            from_ex = saved[after]
            later_net = net_factor(after)
            if (
                after in yahoo
                and later_net != Decimal(1)
                and _about(parsed[after] / from_ex, later_net, from_ex, parsed[after])
            ):
                from_ex = parsed[after]
            # An answer that misses another split doesn't fit across this one.
            if parsed[before] * Decimal("1.2") < from_ex * max(factor, now):
                continue
            if matches:
                best_down = min(matches, key=lambda e: abs(jump - e))
                if any(max(since, newest_missing) <= d < ex and d not in parsed for d in yahoo):
                    waiting.add(ex)
                    continue
                if any(
                    any(since <= d < m for d in yahoo) and not any(since <= d < m for d in parsed)
                    for m in missing
                    if m < ex
                ):
                    waiting.add(ex)
                    continue
                omitted_listed = [
                    m for m in missing if m < ex and m in listed_before and listed_before[m] > 1
                ]
                still_inflated_before_missing = False
                for m in omitted_listed:
                    d_old = max((d for d in yahoo_parsed if d < m), default=None)
                    if d_old is None:
                        continue
                    missing_fac = math.prod(
                        (Decimal(str(listed_before[k])) for k in omitted_listed if k > d_old),
                        start=Decimal(1),
                    )
                    old_ratio = (yahoo[d_old] / (parsed[d_old] * missing_fac)) * net_factor(d_old)
                    if _about(old_ratio, best_down, yahoo[d_old], parsed[d_old]):
                        still_inflated_before_missing = True
                        break
                if still_inflated_before_missing:
                    waiting.add(ex)
                    continue
                lower_factors[ex] = best_down

    if too_low or pending_raises:
        for d in saved_parsed:
            base = saved[d]
            if base < Decimal("0.1"):
                continue
            # A permanent 1-day exchange-vs-Yahoo date offset must not block repairing a later split.
            if d not in yahoo and _near(d, listed):
                continue
            exp = net_factor(d) if d in yahoo else Decimal(1)
            ratio = parsed[d] / base
            if ratio > exp * Decimal("1.2") and not _about(ratio, exp, base, parsed[d]):
                return {}, set(pending), list(pending_raises), False

    updates: dict[date, Decimal] = {}
    for d in yahoo_parsed:
        covered_sources = {s for b, s, _lf in active_pending if d < b}
        up = math.prod(
            (
                f
                for ex, f in raise_factors.items()
                if d < raise_cutoffs[ex] and ex not in covered_sources
            ),
            start=Decimal(1),
        )
        up *= math.prod((lf for b, _s, lf in active_pending if d < b), start=Decimal(1))
        down = math.prod(
            (f for ex, f in lower_factors.items() if ex > d and ex not in covered_sources),
            start=Decimal(1),
        )
        if up == Decimal(1) and down == Decimal(1):
            continue
        expected = up / down
        px = parsed[d]
        old = yahoo[d]
        if px > old:
            if (
                up > Decimal(1)
                and expected > Decimal(1)
                and d >= omitted_split_cutoff
                and not _about(px / old, Decimal(1), px, old)
                and _about(px / old, expected, px, old)
            ):
                updates[d] = px
        elif px < old:
            if (
                down > Decimal(1)
                and expected < Decimal(1)
                and d >= newest_missing
                and _about(old / px, Decimal(1) / expected, old, px)
            ):
                updates[d] = px

    if (
        raise_factors
        and omitted_split_cutoff != date.min
        and any(updates[d] > yahoo[d] for d in updates)
        and any(d < omitted_split_cutoff and d not in updates for d in yahoo_parsed)
    ):
        seen = {(b, s) for b, s, _of in deferred_pending}
        for ex, jump_f in raise_factors.items():
            if omitted_split_cutoff <= raise_cutoffs[ex] and (omitted_split_cutoff, ex) not in seen:
                eff_ex = Decimal(str(max(listed[ex], recorded.get(ex, 0.0))))
                orig_f = (eff_ex / jump_f).quantize(Decimal("0.00000001")).normalize()
                deferred_pending.append((omitted_split_cutoff, ex, orig_f))
                seen.add((omitted_split_cutoff, ex))
    return updates, waiting, deferred_pending, True


def sync_historical_equity_prices(
    conn: sqlite3.Connection,
    http: httpx.Client | None = None,
    *,
    only_gaps: bool = False,
    as_of: date | None = None,
    instrument_ids: set[int] | list[int] | tuple[int, ...] | None = None,
) -> dict[str, object]:
    """Backfill historical daily closes for held equities, ETFs, and SGBs.

    Yahoo Finance is asked about one ticker at a time, so it learns what is held. Nothing is sent
    when the `per_holding_lookups_enabled` setting is off. `only_gaps` skips a share whose stored
    prices already cover the time since its first trade, unless a recorded split or bonus shows that
    they are too low. Then a saved close goes up only where recorded splits or bonuses explain the
    jump exactly, and stays as it is while Yahoo's answer omits a consolidation or shifts a split's
    date by a few days. A gap isn't filled while it seems to miss a consolidation either, and
    disputed shifted-split windows are left alone during gap-fill. A share is also asked about after
    a split or bonus is edited or removed, and a saved close goes down only where that action had
    made it too high.

    Raises `HistoryUnavailableError` when every request failed, so the job isn't shown as done.
    """
    today = as_of or today_ist()
    matter = instruments_that_matter(conn).priced
    allowed = {int(i) for i in instrument_ids} if instrument_ids is not None else None
    from chavanni.core.ledger.models import effective_instrument_kind
    from chavanni.core.tax.fund_class import LISTING_STATUS_INDIAN, listing_status

    held = []
    for r in conn.execute(
        """
        SELECT i.id, i.kind, i.isin, i.amfi_code, i.ticker, i.exchange, i.name,
               i.category, i.sub_category, i.currency, i.metadata, MIN(le.trade_date) AS first_trade
        FROM instruments i
        JOIN ledger_events le ON le.instrument_id = i.id
        WHERE i.kind IN ('equity', 'etf', 'sgb')
          AND i.ticker IS NOT NULL AND trim(i.ticker) != ''
        GROUP BY i.id, i.kind, i.isin, i.amfi_code, i.ticker, i.exchange, i.name,
                 i.category, i.sub_category, i.currency, i.metadata
        """
    ):
        iid = int(r["id"])
        if iid not in matter or (allowed is not None and iid not in allowed):
            continue
        if str(r["kind"]) != "sgb":
            meta = _metadata(r["metadata"])
            eff_kind = effective_instrument_kind(
                kind=str(r["kind"]),
                isin=r["isin"],
                ticker=r["ticker"],
                name=str(r["name"] or ""),
                category=r["category"],
                sub_category=r["sub_category"],
                metadata=meta,
            )
            if (
                listing_status(
                    r["kind"],
                    r["isin"],
                    metadata=meta,
                    effective_kind=eff_kind,
                    amfi_code=r["amfi_code"],
                    currency=r["currency"],
                )
                != LISTING_STATUS_INDIAN
            ):
                continue
        held.append(r)

    if not held:
        return {
            "held_instruments": 0,
            "synced_instruments": 0,
            "prices_upserted": 0,
            "failed_tickers": [],
        }

    if not per_holding_lookups_enabled(conn):
        return {
            "held_instruments": len(held),
            "synced_instruments": 0,
            "prices_upserted": 0,
            "failed_tickers": [],
            "skipped": f"Per-holding lookups are off ({PER_HOLDING_LOOKUPS_KEY} = false); "
            "Yahoo Finance was not asked about any ticker.",
        }

    held_ids = [int(r["id"]) for r in held]
    existing_bhav_dates = {
        (int(r["instrument_id"]), str(r["as_of"]))
        for r in conn.execute(
            f"SELECT instrument_id, as_of FROM prices WHERE source IN {_BHAVCOPY_SOURCES} "
            f"AND instrument_id IN ({','.join('?' for _ in held_ids)})",
            tuple(held_ids),
        ).fetchall()
    }

    own_client = http is None
    client = http or httpx.Client(timeout=20.0, follow_redirects=True, headers=HEADERS)
    synced_instruments = 0
    prices_upserted = 0
    failed_tickers: list[str] = []
    errored_instruments: list[int] = []
    asked = 0

    period2 = int(datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=UTC).timestamp())

    try:
        for r in held:
            inst_id = int(r["id"])
            ticker = str(r["ticker"]).strip().upper()
            group = instrument_group_ids(conn, inst_id)
            price_days: set[date] = set()
            closes: dict[date, Decimal] = {}
            yahoo: dict[date, Decimal] = {}  # this share's, for days without an exchange's close
            yahoo_all: dict[date, Decimal] = {}  # every Yahoo row, including dates with bhavcopy
            exchange: dict[date, Decimal] = {}
            isin_current_on: date | None = None if r["isin"] else date.max
            for p in conn.execute(
                "SELECT instrument_id, as_of, source, price FROM prices "
                f"WHERE instrument_id IN ({','.join('?' for _ in group)})",
                group,
            ):
                day = date.fromisoformat(str(p["as_of"])[:10])
                price_days.add(day)
                if p["source"] in ("yahoo_historical", *_BHAVCOPY_SOURCES):
                    close = Decimal(p["price"])
                    closes[day] = max(closes.get(day, close), close)
                    if p["source"] == "yahoo_historical" and p["instrument_id"] == inst_id:
                        yahoo_all[day] = close
                        if (inst_id, day.isoformat()) not in existing_bhav_dates:
                            yahoo[day] = close
                if p["source"] in _BHAVCOPY_SOURCES:
                    exchange[day] = max(exchange.get(day, close), close)
                    if isin_current_on is None or day > isin_current_on:
                        isin_current_on = day
            # Exchange closes override stale Yahoo rows on the same date.
            closes.update(exchange)

            try:
                first_trade = date.fromisoformat(str(r["first_trade"])[:10])
                start_d = first_trade - timedelta(days=7)
            except ValueError:
                first_trade = start_d = today - timedelta(days=365 * 5)
            recorded_splits = _recorded_splits(conn, group)
            meta = _metadata(r["metadata"])
            # Without a gap only saved closes that are wrong change; a gap replaces them all.
            repairing = only_gaps and not _has_history_gap(first_trade, price_days)
            too_low: set[date] = set()
            retired: dict[date, list[tuple[int, float]]] = _retired_splits(conn, group) if only_gaps else {}
            checked: set[int] = set()
            pending: dict[date, list[float]] = {}
            pending_raises: list[tuple[date, date, Decimal]] = []
            had_pending_raises_key = PENDING_RAISES_KEY in meta
            if repairing:
                too_low = _too_low_splits(yahoo, closes, recorded_splits, today)
                checked = _checked_corrections(meta, inst_id)
                pending = {
                    day: [factor for _id, factor in versions]
                    for day, versions in retired.items()
                    if any(action_id not in checked for action_id, _factor in versions)
                }
                pending_raises = _pending_raises(meta, inst_id, recorded_splits)
                if not too_low and not pending and not pending_raises and not had_pending_raises_key:
                    continue
            asked += 1
            period1 = int(datetime.combine(start_d, datetime.min.time(), tzinfo=UTC).timestamp())

            exch = str(r["exchange"] or "NSE").strip().upper()
            suffixes = (".BO", ".NS") if exch == "BSE" else (".NS", ".BO")

            parsed: list[tuple[date, Decimal]] = []
            splits: dict[date, float] = {}
            had_network_error = False
            for suf in suffixes:
                sym = ticker if ("." in ticker) else f"{ticker}{suf}"
                url = YAHOO_CHART_URL.format(symbol=sym, period1=period1, period2=period2)
                try:
                    resp = client.get(url)
                    if resp.status_code != 200:
                        if resp.status_code in (401, 403, 429) or resp.status_code >= 500:
                            had_network_error = True
                        continue
                    parsed, splits = _parse_yahoo_chart(resp.json(), recorded_splits)
                    if parsed:
                        break
                except Exception:  # counted as a failed download
                    had_network_error = True
                    continue

            if not parsed:
                failed_tickers.append(ticker)
                if had_network_error:
                    errored_instruments.append(inst_id)
                continue

            listed_before_map: dict[date, float] = {}
            if only_gaps:
                # What Yahoo listed before, under any of the share's ISINs.
                for (raw,) in conn.execute(
                    "SELECT metadata FROM instruments "
                    f"WHERE id IN ({','.join('?' for _ in group)})",
                    group,
                ):
                    listed_before_map.update(_listed_splits(_metadata(raw)))
            parsed_pos = {d: px for d, px in parsed if px > 0}
            yahoo_pos = {d: px for d, px in yahoo.items() if d not in exchange and px > 0}
            yahoo_all_pos = {d: px for d, px in yahoo_all.items() if px > 0}
            saved_pos = {d: px for d, px in {**closes, **yahoo, **exchange}.items() if px > 0}
            disputed, shifted_dates = (
                _disputed_split_windows(
                    splits,
                    listed_before_map,
                    recorded_splits,
                    parsed_pos,
                    yahoo_all_pos,
                    exchange,
                    today,
                )
                if only_gaps
                else ([], set())
            )
            omitted_split_cutoff = (
                _omitted_split_cutoff(
                    splits,
                    listed_before_map,
                    recorded_splits,
                    retired,
                    disputed,
                    yahoo,
                    closes,
                    parsed_pos,
                    parsed[0][0],
                    today,
                )
                if only_gaps
                else date.min
            )

            repaired: dict[date, Decimal] = {}
            waiting: set[date] = set()
            remaining_pending_raises: list[tuple[date, date, Decimal]] = []
            if repairing:
                if not too_low and not pending_raises and _would_fill_a_gap_too_high(
                    parsed, splits, yahoo, exchange, recorded_splits, listed_before_map, today
                ):
                    continue  # The next sync asks again.
                prior: dict[date, list[float]] = defaultdict(list)
                for day, versions in retired.items():
                    prior[day].extend(f for _id, f in versions)
                for day, vals in _active_split_prefixes(conn, group).items():
                    prior[day].extend(vals)
                listed_before = set(listed_before_map)
                repaired, waiting, remaining_pending_raises, ok = _repaired_closes(
                    too_low,
                    pending,
                    pending_raises,
                    omitted_split_cutoff,
                    disputed,
                    recorded_splits,
                    prior,
                    splits,
                    listed_before_map,
                    {*recorded_splits, *retired, *splits, *listed_before},
                    _left_out_splits(recorded_splits, splits)
                    | _left_out_splits(listed_before, splits),
                    parsed_pos,
                    yahoo_pos,
                    exchange,
                    saved_pos,
                    start_d,
                    today,
                )
                if not ok:
                    continue  # The next sync asks again.
            elif only_gaps:
                changed_yahoo = [
                    d
                    for d in parsed_pos
                    if d in yahoo_pos
                    and yahoo_pos[d] >= Decimal("0.1")
                    and not _about(
                        parsed_pos[d] / yahoo_pos[d], Decimal(1), yahoo_pos[d], parsed_pos[d]
                    )
                ]
                split_cutoffs = [
                    s
                    for s in (*splits, *recorded_splits)
                    if s <= today
                    and (
                        any(c < s for c in changed_yahoo)
                        or (s in splits and recorded_splits.get(s, 0.0) > splits[s])
                    )
                ]
                affected_before = max(
                    split_cutoffs,
                    default=(max(changed_yahoo) + timedelta(days=1) if changed_yahoo else date.min),
                )
                missing_affected_bar = affected_before != date.min and any(
                    start_d <= d < affected_before and d not in parsed_pos for d in yahoo_pos
                )
                disputed_blocks_gap_fill = bool(disputed) and (
                    any(lo == date.min for lo, _hi in disputed)
                    or bool(_pending_raises(meta, inst_id, recorded_splits))
                    or any(s <= today and recorded_splits.get(s, 0.0) > f for s, f in splits.items())
                    or any(
                        d in yahoo_pos
                        and yahoo_pos[d] >= Decimal("0.1")
                        and not _about(
                            parsed_pos[d] / yahoo_pos[d], Decimal(1), yahoo_pos[d], parsed_pos[d]
                        )
                        for d in parsed_pos
                        if not _in_windows(d, disputed)
                    )
                )
                if (
                    omitted_split_cutoff != date.min
                    or disputed_blocks_gap_fill
                    or missing_affected_bar
                    or _would_fill_a_gap_too_high(
                        parsed, splits, yahoo, exchange, recorded_splits, listed_before_map, today
                    )
                ):
                    continue  # The next sync asks again.

            believable = _believable_prices(
                parsed,
                splits,
                recorded_splits,
                _own_prices(conn, group),
                isin_current_on=isin_current_on,
            )
            # Compute `left_out` before dropping disputed windows; during `only_gaps`, never delete
            # saved closes when Yahoo's answer shifts a known split.
            kept = {d for d, _px in believable}
            left_out = (
                []
                if repairing or (only_gaps and bool(disputed))
                else [(inst_id, d.isoformat()) for d, _px in parsed if d not in kept]
            )
            if repairing:
                believable = [
                    (d, px)
                    for d, px in believable
                    if d in repaired
                    or (
                        too_low
                        and d not in price_days
                        and not _in_windows(d, disputed)
                        and d >= omitted_split_cutoff
                    )
                ]
            elif only_gaps and disputed:
                believable = [(d, px) for d, px in believable if not _in_windows(d, disputed)]
            batch = [
                (inst_id, d.isoformat(), str(px))
                for d, px in believable
                if (inst_id, d.isoformat()) not in existing_bhav_dates
            ]
            # The ledger needs the ratios, for splits nobody has recorded.
            listed = {
                day.isoformat(): str(_as_fraction(ratio))
                for day, ratio in splits.items()
                if believable and day not in shifted_dates
            }
            # Merged in: a later answer that leaves a split out doesn't undo it.
            patch: dict[str, object] = {YAHOO_LISTED_SPLITS_KEY: listed} if listed else {}
            settled = {
                action_id
                for day in pending
                if day not in waiting
                for action_id, _factor in retired[day]
            }
            if settled - checked:
                patch[CHECKED_CORRECTIONS_KEY] = {
                    "instrument_id": inst_id,
                    "action_ids": sorted(checked | settled),
                }
            if repairing:
                new_pending: dict[str, object] | None = (
                    {
                        "instrument_id": inst_id,
                        "items": [
                            {
                                "before": b.isoformat(),
                                "source": s.isoformat(),
                                "orig_factor": str(of),
                            }
                            for b, s, of in remaining_pending_raises
                        ],
                    }
                    if remaining_pending_raises
                    else None
                )
                if new_pending != meta.get(PENDING_RAISES_KEY):
                    patch[PENDING_RAISES_KEY] = new_pending
            if batch or left_out or patch:
                with write_tx(conn):
                    if patch:
                        conn.execute(
                            "UPDATE instruments SET metadata = json_patch(CASE WHEN "
                            "json_valid(coalesce(metadata, '')) THEN metadata ELSE '{}' END, ?) "
                            "WHERE id = ?",
                            (json.dumps(patch), inst_id),
                        )
                    # A price stored before the split was known is wrong too.
                    conn.executemany(
                        "DELETE FROM prices WHERE instrument_id = ? AND as_of = ? "
                        "AND source = 'yahoo_historical'",
                        left_out,
                    )
                    conn.executemany(
                        """
                        INSERT INTO prices (instrument_id, as_of, source, price, currency)
                        VALUES (?, ?, 'yahoo_historical', ?, 'INR')
                        ON CONFLICT(instrument_id, as_of, source) DO UPDATE SET price = excluded.price
                        """,
                        batch,
                    )
                prices_upserted += len(batch)
            synced_instruments += 1
    finally:
        if own_client:
            client.close()

    if asked and len(errored_instruments) == asked:
        shares = "the share" if asked == 1 else f"any of the {asked} shares"
        raise HistoryUnavailableError(
            f"Yahoo Finance gave no price history for {shares} it was asked about. "
            "Chavanni tries again at the next sync."
        )
    return {
        "held_instruments": len(held),
        "synced_instruments": synced_instruments,
        "prices_upserted": prices_upserted,
        "failed_tickers": failed_tickers,
        "errored_instruments": errored_instruments,
    }


def us_price_feed_enabled(conn: sqlite3.Connection) -> bool:
    """Whether daily US price sync is enabled (requires both per-holding lookups and schedule)."""
    from chavanni.core.settings import get_app_settings

    if not per_holding_lookups_enabled(conn):
        return False
    return get_app_settings(conn).get("sched_sync_us_prices_enabled", "true") == "true"


def _open_usd_holdings(
    conn: sqlite3.Connection,
    *,
    as_of: date,
    ledger: Ledger | None = None,
    replay: ReplayResult | None = None,
) -> tuple[dict[int, date | None], object]:
    """Return `(canonical_id -> earliest_open_lot_acq_date, ledger)` for open US holdings."""
    from chavanni.core.ledger.engine import compute_holdings, load_ledger, replay_lots

    if ledger is None:
        ledger = load_ledger(conn, as_of=as_of, basis="native")
    rep = replay if replay is not None else replay_lots(ledger)
    earliest_lot: dict[int, date] = {}
    for lot in rep.open_lots:
        if lot.remaining_units <= Decimal("0"):
            continue
        cur = earliest_lot.get(lot.instrument_id)
        if cur is None or lot.acq_date < cur:
            earliest_lot[lot.instrument_id] = lot.acq_date
    out: dict[int, date | None] = {}
    for h in compute_holdings(ledger, rep):
        if h.units <= Decimal("0"):
            continue
        inst = ledger.instruments.get(h.instrument_id)
        if inst is None:
            continue
        if inst.kind not in ("equity", "etf"):
            continue
        if str(inst.currency or "INR").strip().upper() != "USD":
            continue
        if not str(inst.ticker or "").strip() or not is_us_exchange(inst.exchange):
            continue
        out[int(h.instrument_id)] = earliest_lot.get(int(h.instrument_id))
    return out, ledger


def has_us_equity_holdings(
    conn: sqlite3.Connection,
    *,
    open_only: bool = True,
    as_of: date | None = None,
    ledger: Ledger | None = None,
    replay: ReplayResult | None = None,
) -> bool:
    """True when the ledger has a US-listed USD equity/ETF with a ticker (open-only by default).

    `ledger` is everyone's as of `as_of`, on any basis, when it is loaded already.
    """
    if open_only:
        open_map, _ = _open_usd_holdings(
            conn, as_of=as_of or today_ist(), ledger=ledger, replay=replay
        )
        return bool(open_map)
    rows = conn.execute(
        """
        SELECT i.exchange
        FROM instruments i
        WHERE i.kind IN ('equity', 'etf')
          AND upper(trim(coalesce(i.currency, 'INR'))) = 'USD'
          AND i.ticker IS NOT NULL AND trim(i.ticker) != ''
          AND (
              EXISTS (
                  SELECT 1 FROM ledger_events le
                  WHERE le.instrument_id = i.id AND le.event_type != 'REVERSAL'
                    AND NOT EXISTS (
                        SELECT 1 FROM ledger_events rev
                        WHERE rev.event_type = 'REVERSAL' AND rev.related_event_id = le.id
                    )
              )
              OR EXISTS (
                  SELECT 1 FROM corporate_actions ca
                  WHERE ca.retired_at IS NULL AND ca.new_instrument_id = i.id
              )
          )
        """
    ).fetchall()
    return any(is_us_exchange(r["exchange"]) for r in rows)


def _own_trade_prices(conn: sqlite3.Connection, ids: Collection[int]) -> list[tuple[date, Decimal]]:
    """Own BUY/SELL trade prices (excluding OPENING_LOT, whose price is average cost, not market)."""
    out: list[tuple[date, Decimal]] = []
    for r in conn.execute(
        f"""
        SELECT le.trade_date, le.amount, le.quantity FROM ledger_events le
        WHERE le.event_type IN ('BUY', 'SELL')
          AND le.instrument_id IN ({','.join('?' for _ in ids)})
          AND NOT EXISTS (
              SELECT 1 FROM ledger_events rev
              WHERE rev.event_type = 'REVERSAL' AND rev.related_event_id = le.id
          )
        """,
        tuple(ids),
    ):
        try:
            day = date.fromisoformat(str(r["trade_date"])[:10])
            out.append((day, Decimal(str(r["amount"])) / abs(Decimal(str(r["quantity"])))))
        except (ValueError, ArithmeticError):
            continue
    return sorted(out)


def _matches_split_adjusted_close(
    day: date,
    own: Decimal,
    near: Decimal,
    unexplained: list[date],
    yahoo_splits: Mapping[date, float],
    *,
    min_split_date: date | None = None,
) -> bool:
    """True if `own` matches `near / (product of unexplained split factors after day up to some t)`."""
    cum_factor = Decimal("1")
    for u in unexplained:
        if u <= day:
            continue
        raw_factor = yahoo_splits.get(u)
        if raw_factor is None or raw_factor <= 0:
            continue
        cum_factor *= Decimal(str(raw_factor))
        if min_split_date is not None and u < min_split_date:
            continue
        expected = near / cum_factor
        if expected * Decimal("0.65") <= own <= expected * Decimal("1.5"):
            return True
    return False


def _matches_own_prices_for_exchange(
    parsed: list[tuple[date, Decimal, Decimal | None]],
    trade_prices: list[tuple[date, Decimal]],
    yahoo_splits: Mapping[date, float],
    explained_dates: set[date],
    *,
    isin: str | None,
    exchange: str | None,
) -> bool:
    """Reject a wrong-exchange Yahoo ticker unless a US ISIN or known US venue proves US listing."""
    clean_isin = str(isin or "").strip().upper()
    clean_exch = " ".join(str(exchange or "").strip().upper().split())
    # A US ISIN or recognised US venue identifies a US listing; don't reject discounted employee
    # purchases or option exercises there. Blank or unrecognised exchanges still run the check.
    if clean_isin.startswith("US") or clean_exch in _KNOWN_US_EXCHANGES:
        return True
    if not trade_prices or not parsed:
        return True
    unexplained = [s for s in sorted(yahoo_splits) if s not in explained_dates]
    closes = {d: px for d, px, _ in parsed}
    compared = 0
    matched = 0
    for day, own in trade_prices:
        if own <= Decimal("0"):
            continue
        near = next(
            (closes[d] for n in range(5) if (d := day - timedelta(days=n)) in closes),
            None,
        )
        if near is None or near <= Decimal("0"):
            continue
        compared += 1
        if (
            near * Decimal("0.65") <= own <= near * Decimal("1.5")
            or _matches_split_adjusted_close(day, own, near, unexplained, yahoo_splits)
        ):
            matched += 1
    return compared == 0 or matched > 0


def _closes_miss_trades(
    closes: Mapping[date, Decimal], trade_prices: list[tuple[date, Decimal]]
) -> bool:
    """Whether a saved close is far from what was paid or received that day.

    Closes from before a split that the trades already count look like this. An incremental window
    shows neither the split nor those days.
    """
    for day, own in trade_prices:
        near = next(
            (closes[d] for n in range(5) if (d := day - timedelta(days=n)) in closes), None
        )
        if (
            near is not None
            and own > Decimal("0")
            and not near * Decimal("0.65") <= own <= near * Decimal("1.5")
        ):
            return True
    return False


def _unrecorded_pre_split_cutoff(
    native_ledger,
    inst_id: int,
    parsed: list[tuple[date, Decimal, Decimal | None]],
    yahoo_splits: Mapping[date, float],
    explained_dates: set[date],
    trade_prices: list[tuple[date, Decimal]],
) -> tuple[date, list[date], list[date]]:
    """Detect unrecorded Yahoo splits where units were actually held on the split date.

    - Replays the native ledger on `s - 1 day`: if no units were held (e.g. sold before split and
      rebought after), the split is NOT blocking.
    - Covers BUY, RSU_VEST, TRANSFER_IN, OPENING_LOT, and demerger children equally.
    - Exempts split `s` only when a pre-split BUY/SELL trade price (never OPENING_LOT average
      cost) matches `near / (product of unexplained split factors after the trade up to some
      t >= s)`. That recognises both forward and reverse splits already folded into imported lots
      while rejecting discounted buys whose price does not fit the split ratio. This holds whether
      or not units were still held at `s`: the history before it is in the new shares either way.

    Returns the first blocking split, all blocking splits, and the exempted ones, whose earlier
    closes are per share as it was before and so don't fit the lots.
    """
    unexplained = [s for s in sorted(yahoo_splits) if s not in explained_dates]
    if not unexplained:
        return date.max, [], []
    from chavanni.core.ledger.engine import replay_lots

    closes = {d: px for d, px, _ in parsed}
    blocking: list[date] = []
    already_counted: list[date] = []
    for s in unexplained:
        pre_trades = [(d, px) for d, px in trade_prices if d < s and px > Decimal("0")]
        saw_pre_split_match = False
        saw_post_split_price = False
        for day, own in pre_trades:
            near = next(
                (closes[d] for n in range(5) if (d := day - timedelta(days=n)) in closes),
                None,
            )
            if near is None or near <= Decimal("0"):
                continue
            if near * Decimal("0.65") <= own <= near * Decimal("1.5"):
                saw_pre_split_match = True
                break
            if _matches_split_adjusted_close(
                day, own, near, unexplained, yahoo_splits, min_split_date=s
            ):
                saw_post_split_price = True
        if saw_post_split_price and not saw_pre_split_match:
            already_counted.append(s)
            continue
        rep_before = replay_lots(native_ledger, as_of=s - timedelta(days=1))
        units_before = sum(
            (
                lot.remaining_units
                for lot in rep_before.open_lots
                if lot.instrument_id == inst_id and lot.remaining_units > Decimal("0")
            ),
            Decimal("0"),
        )
        if units_before <= Decimal("0"):
            continue
        blocking.append(s)
    return min(blocking, default=date.max), blocking, already_counted


def sync_us_equity_prices(
    conn: sqlite3.Connection,
    http: httpx.Client | None = None,
    *,
    as_of: date | None = None,
    now_utc: datetime | None = None,
    instrument_ids: set[int] | list[int] | tuple[int, ...] | None = None,
    refetch_history: bool = False,
) -> dict[str, object]:
    """Fetch daily and historical EOD USD closes from Yahoo Finance for US equities/ETFs.

    - Respects `per_holding_lookups_enabled`: makes zero network requests when off.
    - Daily sync (no `instrument_ids`) asks ONLY for open US holdings (including spun-off
      demerger children with no direct ledger events) so sold-out positions aren't polled again.
    - Sold-out shares (only when named in `instrument_ids`) request through today so Yahoo includes later splits for accurate unadjustment, then discard bars
      after the last unit-changing trade date.
    - `refetch_history` asks again from the first trade, to fill single missing days that are too
      short to count as a gap.
    - Dates bars and splits in the exchange timezone, skips open sessions, refuses mismatched
      currencies and wrong-exchange tickers, preserves saved `prev_close` across incremental
      windows, and withholds prices from any unrecorded split affecting held units.
    """
    today = as_of or today_ist()
    if not per_holding_lookups_enabled(conn):
        return {
            "skipped": True,
            "reason": (
                f"Per-holding lookups are off ({PER_HOLDING_LOOKUPS_KEY} = false); "
                "Yahoo Finance was not asked about any ticker."
            ),
            "held_instruments": 0,
            "synced_instruments": 0,
            "prices_upserted": 0,
            "failed_tickers": [],
        }

    from chavanni.core.ledger.isin_history import canonical_instrument_id

    allowed = {int(i) for i in instrument_ids} if instrument_ids is not None else None
    open_holdings, native_ledger = _open_usd_holdings(conn, as_of=today)
    # Build candidate instrument IDs: open USD holdings always; sold-out only when explicitly asked.
    candidate_ids: set[int] = set(open_holdings)
    if allowed is not None:
        matter = instruments_that_matter(conn).priced
        unit_ev_marks = ",".join("?" for _ in _UNIT_CHANGING_EVENTS)
        for r in conn.execute(
            f"""
            SELECT DISTINCT i.id, i.exchange
            FROM instruments i
            JOIN ledger_events le ON le.instrument_id = i.id
            WHERE i.kind IN ('equity', 'etf')
              AND upper(trim(coalesce(i.currency, 'INR'))) = 'USD'
              AND i.ticker IS NOT NULL AND trim(i.ticker) != ''
              AND le.event_type IN ({unit_ev_marks})
              AND NOT EXISTS (
                  SELECT 1 FROM ledger_events rev
                  WHERE rev.event_type = 'REVERSAL' AND rev.related_event_id = le.id
              )
            """,
            _UNIT_CHANGING_EVENTS,
        ):
            iid = int(r["id"])
            if iid in matter and is_us_exchange(r["exchange"]):
                candidate_ids.add(canonical_instrument_id(conn, iid))
    if allowed is not None:
        allowed_canon = {canonical_instrument_id(conn, i) for i in allowed}
        candidate_ids &= allowed_canon

    if not candidate_ids:
        return {
            "skipped": True,
            "reason": "No US shares held.",
            "held_instruments": 0,
            "synced_instruments": 0,
            "prices_upserted": 0,
            "failed_tickers": [],
        }

    inst_rows = conn.execute(
        f"""
        SELECT id, kind, isin, ticker, exchange, name, currency
        FROM instruments
        WHERE id IN ({','.join('?' for _ in candidate_ids)})
        ORDER BY id
        """,
        tuple(sorted(candidate_ids)),
    ).fetchall()
    candidates = [
        r
        for r in inst_rows
        if r["kind"] in ("equity", "etf")
        and str(r["currency"] or "INR").strip().upper() == "USD"
        and str(r["ticker"] or "").strip() != ""
        and is_us_exchange(r["exchange"])
    ]
    if not candidates:
        return {
            "skipped": True,
            "reason": "No US shares held.",
            "held_instruments": 0,
            "synced_instruments": 0,
            "prices_upserted": 0,
            "failed_tickers": [],
        }

    own_client = http is None
    client = http or httpx.Client(timeout=20.0, follow_redirects=True, headers=HEADERS)
    synced_instruments = 0
    prices_upserted = 0
    failed_tickers: list[str] = []
    errored_instruments: list[int] = []
    asked = 0
    newest_saved_date: date | None = None
    unit_ev_marks = ",".join("?" for _ in _UNIT_CHANGING_EVENTS)

    try:
        for r in candidates:
            inst_id = int(r["id"])
            is_open = inst_id in open_holdings
            ticker = str(r["ticker"]).strip().upper()
            sym = yahoo_us_symbol(ticker, exchange=r["exchange"])
            if sym is None:
                failed_tickers.append(ticker)
                continue
            group = sorted(set(instrument_group_ids(conn, inst_id)) | {inst_id})
            group_marks = ",".join("?" for _ in group)
            # Count only yahoo_us rows for history gaps so one manual price never hides missing history.
            us_closes = {
                date.fromisoformat(str(p["as_of"])[:10]): Decimal(p["price"])
                for p in conn.execute(
                    f"SELECT as_of, price FROM prices WHERE source = ? "
                    f"AND instrument_id IN ({group_marks})",
                    (US_PRICE_SOURCE, *group),
                )
            }
            us_price_days = us_closes.keys()
            ev_bounds = conn.execute(
                f"""
                SELECT MIN(le.trade_date) AS first_trade, MAX(le.trade_date) AS last_trade
                FROM ledger_events le
                WHERE le.instrument_id IN ({group_marks})
                  AND le.event_type IN ({unit_ev_marks})
                  AND NOT EXISTS (
                      SELECT 1 FROM ledger_events rev
                      WHERE rev.event_type = 'REVERSAL' AND rev.related_event_id = le.id
                  )
                """,
                (*group, *_UNIT_CHANGING_EVENTS),
            ).fetchone()
            first_trade: date | None = None
            last_unit_trade: date | None = None
            if ev_bounds is not None and ev_bounds["first_trade"]:
                try:
                    first_trade = date.fromisoformat(str(ev_bounds["first_trade"])[:10])
                    last_unit_trade = date.fromisoformat(str(ev_bounds["last_trade"])[:10])
                except ValueError:
                    first_trade = None
                    last_unit_trade = None
            if first_trade is None:
                # Demerger/merger child with no direct events: start from corporate action ex-date or open lot.
                ca_row = conn.execute(
                    f"SELECT MIN(ex_date) AS d FROM corporate_actions "
                    f"WHERE retired_at IS NULL AND new_instrument_id IN ({group_marks})",
                    tuple(group),
                ).fetchone()
                if ca_row is not None and ca_row["d"]:
                    try:
                        first_trade = date.fromisoformat(str(ca_row["d"])[:10])
                    except ValueError:
                        first_trade = None
            if first_trade is None:
                first_trade = open_holdings.get(inst_id) or (today - timedelta(days=365 * 5))
            if last_unit_trade is None:
                last_unit_trade = today

            trade_px = _own_trade_prices(conn, group)
            needs_history = _has_history_gap(first_trade, us_price_days) or _closes_miss_trades(
                us_closes, trade_px
            )
            is_incremental = False
            if refetch_history:
                start_d = first_trade - timedelta(days=7)
            elif not is_open:
                if not needs_history and max(us_price_days) >= last_unit_trade:
                    continue
                start_d = first_trade - timedelta(days=7)
            else:
                if needs_history:
                    start_d = first_trade - timedelta(days=7)
                else:
                    latest_us = max(us_price_days)
                    cand_start = latest_us - timedelta(days=_US_INCREMENTAL_OVERLAP_DAYS)
                    full_start = first_trade - timedelta(days=7)
                    if cand_start > full_start:
                        start_d = cand_start
                        is_incremental = True
                    else:
                        start_d = full_start

            # Always request through today so Yahoo returns every later split for accurate unadjustment.
            end_d = today + timedelta(days=2)
            asked += 1
            period1 = int(datetime.combine(start_d, datetime.min.time(), tzinfo=UTC).timestamp())
            period2 = int(datetime.combine(end_d, datetime.min.time(), tzinfo=UTC).timestamp())
            url = YAHOO_CHART_URL.format(symbol=sym, period1=period1, period2=period2)

            recorded_splits = _recorded_splits(conn, group)
            recorded_demergers = _recorded_demerger_dates(conn, group)
            explained_dates = set(recorded_splits) | recorded_demergers
            parsed: list[tuple[date, Decimal, Decimal | None]] = []
            yahoo_splits_map: dict[date, float] = {}
            had_network_error = False
            try:
                resp = client.get(url)
                if resp.status_code != 200:
                    if resp.status_code in (401, 403, 429) or resp.status_code >= 500:
                        had_network_error = True
                else:
                    parsed, yahoo_splits_map, ccy_err = _parse_yahoo_us_chart(
                        resp.json(),
                        recorded_splits,
                        expected_currency=str(r["currency"] or "USD"),
                        now_utc=now_utc,
                    )
                    if ccy_err is not None:
                        parsed = []
            except Exception:  # counted as a failed download
                had_network_error = True

            if not parsed:
                failed_tickers.append(ticker)
                if had_network_error:
                    errored_instruments.append(inst_id)
                continue

            # If an incremental window sees an unexplained split, refetch full history so the
            # split guard can compare pre-split trade prices instead of missing them and blocking.
            if is_incremental and any(s not in explained_dates for s in yahoo_splits_map):
                full_p1 = int(
                    datetime.combine(
                        first_trade - timedelta(days=7), datetime.min.time(), tzinfo=UTC
                    ).timestamp()
                )
                full_url = YAHOO_CHART_URL.format(symbol=sym, period1=full_p1, period2=period2)
                full_parsed: list[tuple[date, Decimal, Decimal | None]] = []
                full_splits_map: dict[date, float] = {}
                try:
                    full_resp = client.get(full_url)
                    if full_resp.status_code != 200:
                        if full_resp.status_code in (401, 403, 429) or full_resp.status_code >= 500:
                            had_network_error = True
                    else:
                        full_parsed, full_splits_map, full_ccy_err = _parse_yahoo_us_chart(
                            full_resp.json(),
                            recorded_splits,
                            expected_currency=str(r["currency"] or "USD"),
                            now_utc=now_utc,
                        )
                        if full_ccy_err is not None:
                            full_parsed = []
                except Exception:  # counted as a failed download
                    had_network_error = True
                if not full_parsed:
                    failed_tickers.append(ticker)
                    if had_network_error:
                        errored_instruments.append(inst_id)
                    continue
                parsed = full_parsed
                yahoo_splits_map = full_splits_map
                is_incremental = False

            yahoo_splits = sorted(yahoo_splits_map)
            own_px = _own_prices(conn, group)
            if not _matches_own_prices_for_exchange(
                parsed,
                trade_px,
                yahoo_splits_map,
                explained_dates,
                isin=r["isin"],
                exchange=r["exchange"],
            ):
                with write_tx(conn):
                    conn.executemany(
                        """
                        UPDATE instruments
                        SET metadata = json_set(
                            CASE WHEN json_valid(coalesce(metadata, '')) THEN metadata ELSE '{}' END,
                            '$.yahoo_us_exchange_mismatch',
                            ?
                        )
                        WHERE id = ?
                        """,
                        [(sym, gid) for gid in group],
                    )
                failed_tickers.append(ticker)
                continue

            # For sold-out shares, discard bars after the last unit-changing trade after unadjustment.
            effective_parsed = (
                parsed if is_open else [row for row in parsed if row[0] <= last_unit_trade]
            )
            if not effective_parsed:
                failed_tickers.append(ticker)
                continue

            believable = _believable_prices(
                [(d, px) for d, px, _pc in effective_parsed],
                yahoo_splits,
                explained_dates,
                own_px,
                isin_current_on=None,
                # A US split keeps the ISIN, and shares can arrive later without a trade.
                cut_after_last_trade=False,
            )
            pre_split_cutoff, blocking_splits, already_counted = _unrecorded_pre_split_cutoff(
                native_ledger,
                inst_id,
                effective_parsed,
                yahoo_splits_map,
                explained_dates,
                trade_px,
            )
            if pre_split_cutoff < date.max:
                believable = [(d, px) for d, px in believable if d < pre_split_cutoff]
            # These lots already count the split's new shares; an older close is per old share.
            counted_from = max(already_counted, default=date.min)
            believable = [(d, px) for d, px in believable if d >= counted_from]

            kept = {d for d, _px in believable}
            prev_by_date = {d: pc for d, _px, pc in effective_parsed}
            if already_counted and believable:
                prev_by_date[believable[0][0]] = None  # the close before it is per old share
            first_parsed_date = effective_parsed[0][0]
            batch = [
                (
                    inst_id,
                    d.isoformat(),
                    US_PRICE_SOURCE,
                    str(px),
                    str(prev_by_date[d]) if prev_by_date.get(d) is not None else None,
                    "USD",
                )
                for d, px in believable
                # Skip the anchor bar of an incremental window so its stored prev_close isn't erased.
                if not (
                    is_incremental
                    and d == first_parsed_date
                    and prev_by_date.get(d) is None
                    and d in us_price_days
                )
            ]
            left_out = [
                (gid, d.isoformat(), US_PRICE_SOURCE)
                for gid in group
                for d, _px, _pc in effective_parsed
                if d not in kept
            ]
            withheld_split_dates = sorted(
                {
                    *(s.isoformat() for s in blocking_splits),
                    *(
                        s.isoformat()
                        for s in yahoo_splits
                        if s not in explained_dates
                        and s not in already_counted
                        and any(d >= s and d not in kept for d, _px, _pc in effective_parsed)
                    ),
                }
            )
            with write_tx(conn):
                if left_out:
                    conn.executemany(
                        "DELETE FROM prices WHERE instrument_id = ? AND as_of = ? AND source = ?",
                        left_out,
                    )
                if pre_split_cutoff < date.max:
                    conn.execute(
                        f"DELETE FROM prices WHERE instrument_id IN ({group_marks}) "
                        f"AND source = ? AND as_of >= ?",
                        (*group, US_PRICE_SOURCE, pre_split_cutoff.isoformat()),
                    )
                if already_counted:
                    # Also days this answer doesn't have, saved by an earlier sync.
                    conn.execute(
                        f"DELETE FROM prices WHERE instrument_id IN ({group_marks}) "
                        f"AND source = ? AND as_of < ?",
                        (*group, US_PRICE_SOURCE, counted_from.isoformat()),
                    )
                if batch:
                    conn.executemany(
                        """
                        INSERT INTO prices (instrument_id, as_of, source, price, prev_close, currency)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(instrument_id, as_of, source) DO UPDATE SET
                            price = excluded.price,
                            prev_close = excluded.prev_close,
                            currency = excluded.currency
                        """,
                        batch,
                    )
                if withheld_split_dates:
                    split_factors = json.dumps(
                        {d: yahoo_splits_map[date.fromisoformat(d)] for d in withheld_split_dates}
                    )
                    conn.executemany(
                        """
                        UPDATE instruments
                        SET metadata = json_remove(
                            json_set(
                                CASE WHEN json_valid(coalesce(metadata, '')) THEN metadata ELSE '{}' END,
                                '$.yahoo_us_unrecorded_split_dates',
                                json(?),
                                '$.yahoo_us_unrecorded_split_factors',
                                json(?)
                            ),
                            '$.yahoo_us_exchange_mismatch'
                        )
                        WHERE id = ?
                        """,
                        [
                            (json.dumps(withheld_split_dates), split_factors, gid)
                            for gid in group
                        ],
                    )
                else:
                    conn.executemany(
                        """
                        UPDATE instruments
                        SET metadata = json_remove(
                            CASE WHEN json_valid(coalesce(metadata, '')) THEN metadata ELSE '{}' END,
                            '$.yahoo_us_unrecorded_split_dates',
                            '$.yahoo_us_unrecorded_split_factors',
                            '$.yahoo_us_exchange_mismatch'
                        )
                        WHERE id = ?
                        """,
                        [(gid,) for gid in group],
                    )
                # Keep Yahoo's ratio even when it matches today: the user can edit the
                # split after this date leaves the daily sync window. These observations
                # are for advice only, separate from the dates that withhold prices.
                meta = native_ledger.instruments[inst_id].metadata
                previous = (
                    meta.get("yahoo_us_split_ratio_checks") if isinstance(meta, dict) else None
                )
                checks = {
                    day.isoformat(): factor
                    for day, factor in yahoo_splits_map.items()
                    if day in recorded_splits and day not in recorded_demergers
                }
                if is_incremental and isinstance(previous, dict):
                    # An edit may have moved the recorded split since the full sync.
                    checks.update({d: f for d, f in previous.items() if d < start_d.isoformat()})
                if checks != (previous or {}):
                    conn.executemany(
                        """
                        UPDATE instruments
                        SET metadata = json_patch(
                            json_remove(metadata, '$.yahoo_us_split_ratio_checks'), json(?)
                        )
                        WHERE id = ?
                        """,
                        [
                            (json.dumps({"yahoo_us_split_ratio_checks": checks or None}), gid)
                            for gid in group
                        ],
                    )
            if believable:
                max_d = max(d for d, _px in believable)
                if newest_saved_date is None or max_d > newest_saved_date:
                    newest_saved_date = max_d
            prices_upserted += len(batch)
            synced_instruments += 1
    finally:
        if own_client:
            client.close()

    if asked and len(errored_instruments) == asked:
        shares = "the US share" if asked == 1 else f"any of the {asked} US shares"
        raise HistoryUnavailableError(
            f"Yahoo Finance gave no prices for {shares} it was asked about. "
            "Chavanni tries again at the next sync."
        )
    if newest_saved_date is None:
        row = conn.execute(
            "SELECT MAX(as_of) AS d FROM prices WHERE source = ?", (US_PRICE_SOURCE,)
        ).fetchone()
        if row is not None and row["d"]:
            try:
                newest_saved_date = date.fromisoformat(str(row["d"])[:10])
            except ValueError:
                newest_saved_date = None
    if asked == 0:
        return {
            "skipped": True,
            "reason": "No open US shares needed a price update.",
            "held_instruments": len(candidates),
            "synced_instruments": 0,
            "prices_upserted": 0,
            "failed_tickers": failed_tickers,
            "errored_instruments": errored_instruments,
            "data_date": newest_saved_date.isoformat() if newest_saved_date else None,
        }
    return {
        "held_instruments": len(candidates),
        "synced_instruments": synced_instruments,
        "prices_upserted": prices_upserted,
        "failed_tickers": failed_tickers,
        "errored_instruments": errored_instruments,
        "data_date": newest_saved_date.isoformat() if newest_saved_date else None,
    }
