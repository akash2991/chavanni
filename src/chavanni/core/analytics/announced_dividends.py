"""Dividends NSE announced on shares that were held, and whether each is recorded (issue #381)."""

from __future__ import annotations

import json
import sqlite3
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from chavanni.core.account_labels import account_label
from chavanni.core.feeds.corporate_actions_nse import ticker_is_another_companys
from chavanni.core.feeds.dividend_announcements import all_interim, dividend_files_read
from chavanni.core.ledger.account_links import account_links
from chavanni.core.ledger.engine import (
    HELD_UNITS_MIN,
    acquisition_date,
    compute_reconcile,
    event_facts,
    events_for_instrument,
    ledger_instrument_id,
    replay_checkpoints,
    replay_lots,
    splits_over_held_units,
    units_added_by_split,
)
from chavanni.core.ledger.isin_history import clean_isin
from chavanni.core.ledger.listing import _normalize_ticker
from chavanni.core.ledger.models import (
    Account,
    Ledger,
    LedgerEvent,
    ReconcileRow,
    effective_instrument_kind,
)
from chavanni.core.ledger.quality import ACQUIRED_ON_KEY, is_opening_balance
from chavanni.core.ledger.settlement import (
    DEPOSITORY_ACCOUNT_KINDS,
    KIND_OFF_MARKET,
    classify_narration,
    is_depository_row,
)
from chavanni.core.rounding import to_paisa
from chavanni.core.tax.fund_class import (
    LISTING_STATUS_NOT_INDIAN,
    indian_listed_answer,
    instrument_listing_status,
    is_indian_share_or_etf_isin,
)

AnnouncedDividendStatus = Literal["recorded", "possibly_recorded", "not_recorded"]
# The key in a dividend's `detail` that says which announcement it was added from.
LINK_FIELD = "announced_dividend"
# How long after the ex-date a dividend in the ledger can still be this one.
_MATCH_DAYS = 90
# Files come every trading day. A longer time between two of them can hide a dividend.
_GAP_DAYS = 5


@dataclass(frozen=True, slots=True)
class MatchedDividend:
    event_id: int
    received_on: date
    amount: Decimal
    account_id: int


@dataclass(frozen=True, slots=True)
class AnnouncedDividend:
    announcement_id: int
    account_id: int
    account_label: str
    owner_pan: str | None
    instrument_id: int  # The surviving instrument
    instrument_name: str
    symbol: str
    ex_date: date | None
    record_date: date | None
    raw_purpose: str  # NSE's words
    units: Decimal | None  # Held at the end of the day before the ex-date
    amount_per_share: Decimal | None
    gross_amount: Decimal | None
    unknown_reason: str | None  # Set whenever units, amount or gross is None
    may_need_approval: bool  # True unless every dividend in the row is clearly interim
    status: AnnouncedDividendStatus
    matches: tuple[MatchedDividend, ...]
    dismissed: bool


@dataclass(frozen=True, slots=True)
class DividendCoverage:
    starts_on: date | None
    last_file_on: date | None
    gaps: tuple[tuple[date, date], ...]  # (last file before the gap, first file after it)


@dataclass(frozen=True, slots=True)
class _Announcement:
    id: int
    symbol: str
    instrument_id: int
    ex_date: date | None
    record_date: date | None
    raw_purpose: str
    amount_per_share: Decimal | None
    withdrawn: bool

    @property
    def day(self) -> date:
        """The ex-date, or the record date when NSE gave only that."""
        day = self.ex_date or self.record_date
        assert day is not None  # A CHECK in migration 017
        return day

    @property
    def held_on(self) -> date:
        return self.day - timedelta(days=1)


def announced_dividends(
    conn: sqlite3.Connection, ledger: Ledger, *, pan: str | None = None
) -> list[AnnouncedDividend]:
    """One row per dividend and account that held the share the day before, or may have.

    Newest ex-date first. A row whose units the ledger can't vouch for has none, and says why.
    """
    announcements = _announcements(conn, ledger)
    if not announcements:
        return []
    days = sorted({a.held_on for a in announcements})
    held = replay_checkpoints(ledger, days)
    doubts = _UnitDoubts(ledger, pan)
    dismissed = {
        tuple(row)
        for row in conn.execute(
            "SELECT account_id, symbol, raw_purpose, announced_for FROM dismissed_dividends"
        )
    }
    accounts = [
        acc
        for acc in ledger.accounts.values()
        if acc.status != "superseded"
        and acc.superseded_by is None
        and (pan is None or acc.owner_pan == pan)
    ]
    rows: list[AnnouncedDividend] = []
    for a in announcements:
        at = bisect_left(days, a.held_on)
        units_by_account = {
            acc.id: series[at][0]
            for acc in accounts
            if (series := held.get((acc.id, a.instrument_id)))
            and series[at][0] > HELD_UNITS_MIN
        }
        for acc in accounts:
            units = units_by_account.get(acc.id)
            doubt = doubts.reason(a, acc, units_by_account)
            series = held.get((acc.id, a.instrument_id))
            if doubt is None and series and series[at][4] > 0:
                doubt = (
                    f"Bonus shares were due but not credited yet on {_on(a.held_on)}, "
                    "so the units that count aren't known."
                )
            if units is None and doubt is None:
                continue
            if a.withdrawn and not any(
                ev.account_id == acc.id and _added_from(ev, a)
                for ev in _dividends(ledger, a.instrument_id)
            ):
                continue
            reasons = [doubt] if doubt else []
            if a.ex_date is None:
                reasons.append(
                    "NSE gave a record date but no ex-date, so the units that count aren't known."
                )
            if reasons:
                units = None
            if a.amount_per_share is None:
                reasons.append("NSE's words don't give a clear amount per share.")
            rows.append(
                AnnouncedDividend(
                    announcement_id=a.id,
                    account_id=acc.id,
                    account_label=account_label(acc.institution, acc.external_id, acc.kind),
                    owner_pan=acc.owner_pan,
                    instrument_id=a.instrument_id,
                    instrument_name=ledger.instruments[a.instrument_id].name,
                    symbol=a.symbol,
                    ex_date=a.ex_date,
                    record_date=a.record_date,
                    raw_purpose=a.raw_purpose,
                    units=units,
                    amount_per_share=a.amount_per_share,
                    gross_amount=(
                        to_paisa(units * a.amount_per_share)
                        if units is not None and a.amount_per_share is not None
                        else None
                    ),
                    unknown_reason=" ".join(reasons) or None,
                    may_need_approval=not all_interim(a.raw_purpose),
                    status="not_recorded",
                    matches=(),
                    # It may have been dismissed before NSE gave the ex-date.
                    dismissed=any(
                        (acc.id, a.symbol, a.raw_purpose, announced_for) in dismissed
                        for announced_for in (str(a.ex_date), f"record {a.record_date}")
                    ),
                )
            )
    rows = _with_matches(ledger, rows, [a for a in announcements if not a.withdrawn])
    rows.sort(
        key=lambda r: (
            -_day(r).toordinal(),
            r.instrument_name,
            r.account_label,
            r.account_id,
            r.announcement_id,
        )
    )
    return rows


def may_be_same_payment(ledger: Ledger, a: AnnouncedDividend, b: AnnouncedDividend) -> bool:
    """Whether two rows can be one dividend, as their accounts may hold the same shares."""
    return (
        a.announcement_id == b.announcement_id
        and a.account_id != b.account_id
        and account_links(ledger).possibly_same_demat(a.account_id, b.account_id)
    )


def dividend_coverage(conn: sqlite3.Connection) -> DividendCoverage:
    """The days whose files were read. Nothing is known of dividends before the first one."""
    days = sorted(date.fromisoformat(day) for day in dividend_files_read(conn))
    return DividendCoverage(
        starts_on=days[0] if days else None,
        last_file_on=days[-1] if days else None,
        gaps=tuple(
            (before, after)
            for before, after in pairwise(days)
            if (after - before).days > _GAP_DAYS
        ),
    )


def _announcements(conn: sqlite3.Connection, ledger: Ledger) -> list[_Announcement]:
    """The dividends up to the ledger's day on company shares in it."""
    by_isin = {
        clean_isin(isin): ledger_instrument_id(ledger, stored_id)
        for stored_id, isin in ledger.instrument_isins.items()
    }
    listed = conn.execute(
        """
        SELECT a.*, EXISTS (
            SELECT 1 FROM dividend_announcement_files f
            WHERE f.file_date > a.last_file_date
              AND f.file_date <= COALESCE(a.ex_date, a.record_date)
        ) AS withdrawn
        FROM dividend_announcements a
        WHERE COALESCE(a.ex_date, a.record_date) <= ?
        ORDER BY a.id
        """,
        (ledger.as_of.isoformat(),),
    ).fetchall()
    by_symbol = _shares_by_symbol(conn, ledger, {row["symbol"] for row in listed if not row["isin"]})
    out: list[_Announcement] = []
    for row in listed:
        symbol = str(row["symbol"])
        instrument_id = (
            by_isin.get(clean_isin(row["isin"])) if row["isin"] else by_symbol.get(symbol)
        )
        if instrument_id is None or not _is_company_share(ledger, instrument_id):
            continue
        amount = row["amount_per_share"]
        out.append(
            _Announcement(
                id=int(row["id"]),
                symbol=symbol,
                instrument_id=instrument_id,
                ex_date=date.fromisoformat(row["ex_date"]) if row["ex_date"] else None,
                record_date=date.fromisoformat(row["record_date"]) if row["record_date"] else None,
                raw_purpose=str(row["raw_purpose"]),
                amount_per_share=Decimal(amount) if amount is not None else None,
                withdrawn=bool(row["withdrawn"]),
            )
        )
    return out


def _shares_by_symbol(
    conn: sqlite3.Connection, ledger: Ledger, symbols: Collection[str]
) -> dict[str, int]:
    """The one share with each ticker, unless NSE now uses the symbol for another company."""
    if not symbols:
        return {}
    named: dict[str, list[sqlite3.Row]] = {_normalize_ticker(symbol): [] for symbol in symbols}
    for row in conn.execute(
        "SELECT id, kind, isin, ticker, name, metadata FROM instruments "
        "WHERE kind = 'equity' AND isin IS NOT NULL AND ticker IS NOT NULL"
    ):
        if (ticker := _normalize_ticker(row["ticker"])) in named:
            named[ticker].append(row)
    out: dict[str, int] = {}
    for symbol in symbols:
        rows = named[_normalize_ticker(symbol)]
        if not any(ledger_instrument_id(ledger, row["id"]) in ledger.instruments for row in rows):
            continue
        found: set[int] = set()
        for row in rows:
            metadata = json.loads(row["metadata"] or "{}")
            kind = effective_instrument_kind(
                kind="equity",
                isin=row["isin"],
                ticker=row["ticker"],
                name=row["name"],
                metadata=metadata,
            )
            if (
                kind == "equity"
                and is_indian_share_or_etf_isin(row["isin"])
                and indian_listed_answer(metadata) is not False
                and not ticker_is_another_companys(conn, symbol, row["isin"])
            ):
                found.add(ledger_instrument_id(ledger, row["id"]))
        if len(found) == 1:
            out[symbol] = found.pop()
    return out


def _is_company_share(ledger: Ledger, instrument_id: int) -> bool:
    """An Indian company's share. A REIT or InvIT unit has another security type in its ISIN."""
    inst = ledger.instruments.get(instrument_id)
    return (
        inst is not None
        and inst.effective_kind == "equity"
        and inst.currency == "INR"
        and instrument_listing_status(inst) != LISTING_STATUS_NOT_INDIAN
        and (inst.isin or "")[:2] == "IN"
        and (inst.isin or "")[7:9] == "01"
    )


def _on(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


class _UnitDoubts:
    """Why the ledger can't say how many units an account held on a past day."""

    def __init__(self, ledger: Ledger, pan: str | None) -> None:
        self.ledger = ledger
        # What each account's records say of the units before them, oldest first: the day, a problem
        # or None for a balance that agrees with the records, and when the units were bought.
        self._found: dict[tuple[int, int], list[tuple[date, str | None, date | None]]] = (
            defaultdict(list)
        )
        self._depository_days: set[tuple[int, int, date]] = set()
        for ev in ledger.events:
            key = (ev.account_id, ev.instrument_id)
            if ev.event_type == "OPENING_LOT":
                self._found[key].append(
                    (ev.trade_date, self._opening_problem(ev), self._bought_on(ev))
                )
            elif is_depository_row(ev) and classify_narration(ev.detail) != KIND_OFF_MARKET:
                self._depository_days.add((*key, ev.trade_date))
        for gone in replay_lots(ledger).unmatched_disposals:
            self._found[(gone.account_id, gone.instrument_id)].append(
                (gone.date, f"Units that left on {_on(gone.date)} have no matching purchase", None)
            )
        for found in self._found.values():
            # On one day, a problem comes before a balance that agrees.
            found.sort(key=lambda item: (item[0], item[1] is None))
        self._mismatches: dict[int, list[ReconcileRow]] = defaultdict(list)
        for row in compute_reconcile(ledger, pan=pan):
            if row.status == "mismatch":
                self._mismatches[row.instrument_id].append(row)

    def _opening_problem(self, ev: LedgerEvent) -> str | None:
        if abs(ev.quantity) <= units_added_by_split(self.ledger, ev):
            return None
        return f"The balance of {_on(ev.trade_date)} has units that no earlier record explains"

    def _bought_on(self, ev: LedgerEvent) -> date | None:
        """The purchase date entered for an opening balance. A statement's own date isn't one."""
        if is_opening_balance(ev.detail) and not ev.detail.get(ACQUIRED_ON_KEY):
            return None
        known = event_facts(self.ledger, ev).acquired_known
        return acquisition_date(ev) if known else None

    def reason(
        self, a: _Announcement, acc: Account, units_by_account: Mapping[int, Decimal]
    ) -> str | None:
        """Why the units on the day before `a` aren't known, or None when the ledger is clear."""
        problem = self._problem(a, acc, units_by_account)
        if problem is None:
            return None
        before = "ex-date" if a.ex_date else "record date"
        return f"{problem}, so the units held before the {before} aren't known."

    def _problem(
        self, a: _Announcement, acc: Account, units_by_account: Mapping[int, Decimal]
    ) -> str | None:
        key = (acc.id, a.instrument_id)
        # The first one from the ex-date on decides: later ones are about units since then.
        _, problem, bought_on = next(
            (found for found in self._found.get(key, ()) if found[0] >= a.day), (None, None, None)
        )
        if problem and (bought_on is None or bought_on < a.day):
            return problem
        if (*key, a.day) in self._depository_days:
            # A depository shows a trade when it settles, the trading day after.
            return f"The demat statement moves units on {_on(a.day)}, a day or more after the trade"
        splits = splits_over_held_units(
            self.ledger, a.instrument_id, account_id=acc.id, on=a.held_on
        )
        if splits:
            return f"The split or bonus of {_on(splits[-1])} isn't recorded"
        for row in self._mismatches.get(a.instrument_id, ()):
            together = {
                other.id
                for other in self.ledger.accounts.values()
                if row.scope == "pan"
                and other.owner_pan == row.owner_pan
                and other.kind in DEPOSITORY_ACCOUNT_KINDS
            } | {row.account_id}
            # Units that are missing from the records may have been held on any day.
            missing = (
                acc.id == row.account_id
                and row.computed_units < row.reported_units
                and not together & units_by_account.keys()
            )
            if missing or (acc.id in together and acc.id in units_by_account):
                return f"Your records don't match the statement of {_on(row.as_of)}"
        return None


def _day(row: AnnouncedDividend) -> date:
    day = row.ex_date or row.record_date
    assert day is not None  # A CHECK in migration 017
    return day


def _dividends(ledger: Ledger, instrument_id: int) -> list[LedgerEvent]:
    return [
        ev for ev in events_for_instrument(ledger, instrument_id) if ev.event_type == "DIVIDEND"
    ]


def _added_from(ev: LedgerEvent, a: _Announcement | AnnouncedDividend) -> bool:
    """Whether this dividend in the ledger was added from this announcement."""
    link = ev.detail.get(LINK_FIELD)
    if not isinstance(link, dict):
        return False
    if (link.get("symbol"), link.get("raw_purpose")) != (a.symbol, a.raw_purpose):
        return False
    # NSE can give the ex-date after the dividend was added by its record date.
    if link.get("ex_date") and a.ex_date:
        return bool(link["ex_date"] == a.ex_date.isoformat())
    return a.record_date is not None and link.get("record_date") == a.record_date.isoformat()


def _with_matches(
    ledger: Ledger, rows: list[AnnouncedDividend], current: list[_Announcement]
) -> list[AnnouncedDividend]:
    """The rows with the dividends in the ledger that record them, or may.

    A dividend that records one row may also be the same announcement's in an account that can hold
    the same shares. It isn't another announcement's, unless it was added from one that NSE has since
    changed or withdrawn (not in `current`).
    """
    links = account_links(ledger)
    current_by_share: dict[int, list[_Announcement]] = defaultdict(list)
    for a in current:
        current_by_share[a.instrument_id].append(a)

    def may_record(ev: LedgerEvent, row: AnnouncedDividend) -> bool:
        if not links.possibly_same_demat(ev.account_id, row.account_id):
            return False
        if _added_from(ev, row):
            return True
        return 0 <= (ev.trade_date - _day(row)).days <= _MATCH_DAYS and not any(
            _added_from(ev, a) for a in current_by_share[row.instrument_id]
        )

    added: list[list[LedgerEvent]] = []
    near: list[list[LedgerEvent]] = []
    exact: list[list[LedgerEvent]] = []
    for row in rows:
        dividends = _dividends(ledger, row.instrument_id)
        added.append(
            [ev for ev in dividends if ev.account_id == row.account_id and _added_from(ev, row)]
        )
        near.append([] if added[-1] else [ev for ev in dividends if may_record(ev, row)])
        exact.append(
            [
                ev
                for ev in near[-1]
                if LINK_FIELD not in ev.detail
                and ev.account_id == row.account_id
                and to_paisa(ev.amount) == row.gross_amount
            ]
        )
    # A dividend that fits two rows exactly proves neither.
    fits = Counter(ev.id for events in exact for ev in events)
    sure = [events if len(events) == 1 and fits[events[0].id] == 1 else [] for events in exact]
    # The announcement that each of the sure ones is for.
    used = {
        ev.id: row.announcement_id
        for row, events in zip(rows, sure, strict=True)
        for ev in events
    }
    out: list[AnnouncedDividend] = []
    for row, own, fitting, possible in zip(rows, added, sure, near, strict=True):
        recorded = own or fitting
        matches = recorded or [
            ev for ev in possible if used.get(ev.id, row.announcement_id) == row.announcement_id
        ]
        status: AnnouncedDividendStatus = (
            "recorded" if recorded else "possibly_recorded" if matches else "not_recorded"
        )
        out.append(
            replace(
                row,
                status=status,
                matches=tuple(
                    MatchedDividend(ev.id, ev.trade_date, ev.amount, ev.account_id)
                    for ev in matches
                ),
            )
        )
    return out
