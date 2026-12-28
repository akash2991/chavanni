"""How far your own data goes: the day each statement, export or passbook runs up to.

This isn't the price date, and isn't when a file was imported: an old statement imported today is
still old. Each source's day comes from the first of these that is known:

1. a day you gave for the file (`chavanni source-files set-date`), for files that state none;
2. the end of the period the file itself states, but never after the day it was imported;
3. a day in the file's name, which is only as good as the name, so it is labelled;
4. for something typed by hand, the day it was typed; for a PMS typed in or in your own CSV, the
   day its last value is for.

A tradebook's own end also moves on to the end of the broker's funds statement when that statement
settles the same trades, which shows that none is missing. A row that adds up several sources has
the day of its oldest one.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from itertools import islice
from typing import Any

from chavanni.core.analytics.exposure import BANK_ACCOUNTS, CASH, asset_held, investment_type
from chavanni.core.analytics.fund_types import fund_type
from chavanni.core.analytics.holdings_split import holding_group
from chavanni.core.analytics.summary import asset_label
from chavanni.core.bank.broker_funds import load_broker_funds
from chavanni.core.bank.schema import (
    bank_schema_version,
    bump_revision,
    ensure_bank_schema,
    get_meta,
    set_meta,
)
from chavanni.core.bank.summary import broker_check
from chavanni.core.clock import to_ist_date, today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import write_tx
from chavanni.core.ingest.models import IngestionError
from chavanni.core.ledger.asset_types import PMS
from chavanni.core.ledger.cash_in_hand import cash_in_hand_in_scope
from chavanni.core.ledger.models import ZERO, HoldingSummary, Ledger, ReplayResult
from chavanni.core.log_redaction import mask_pans_in_filename, redact_text
from chavanni.core.settings import source_staleness_limit
from chavanni.core.source_files.deposit_files import (
    deposit_groups,
    deposit_key,
    kept_deposit_files,
)
from chavanni.core.source_files.originals import original_state
from chavanni.core.source_files.sheets import read_sheets

GIVEN = "given"
STATED = "stated"
FILE_NAME = "file_name"
CHECKED = "checked"
TYPED = "typed"

_DATES_KEY = "source_dates"
_ZERODHA = "zerodha_tradebook"
_EPF = "epfo_passbook"
_BANK = "bank_statement"
_DEPOSITS = "broker_deposits"
# Your own CSV, and as old as something typed by hand may get.
_HAND_LIMIT = "chavanni_csv"
# What a broker's export may state above its table. Every other kind keeps its period when imported.
_READ_AGAIN = (_ZERODHA, "column_mapping", _DEPOSITS)
# Taxes and charges on share trades are well under this part of what was traded.
_CHARGES_PART = Decimal("0.01")

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
)}
_NAME_DATE_RE = re.compile(
    r"(?<!\d)(?:(?P<y>20\d\d)[-_. ](?P<m>\d\d)[-_. ](?P<d>\d\d)"
    r"|(?P<d2>\d\d)[-_. ](?P<m2>\d\d)[-_. ](?P<y2>20\d\d)"
    r"|(?P<d3>\d{1,2})[-_. ]?(?P<m3>[A-Za-z]{3})[a-z]*[-_. ]?(?P<y3>20\d\d))(?!\d)"
)
# "Tradebook for Equity from 2026-04-01 to 2026-12-27", "Period To 2026-12-27", "As Of Date 2026-12-27"
_PERIOD_RE = re.compile(r"\bfrom\b.{6,20}\bto\s+([\w./-]{8,11})", re.I)
_AS_OF_RE = re.compile(r"\b(?:period to|as of(?: date)?|as on(?: date)?)\s*:?\s+([\w./-]{8,11})", re.I)
_TOP_ROWS = 40
_MEMBER_ID_RE = re.compile(r"([A-Z]{5})\d{13}(\d{4})(?!\d)")


@dataclass(frozen=True, slots=True)
class Source:
    """One thing you download again to bring your data up to date."""

    # Whose, as `pan_id`, or a HUF's own key; None when the account has no owner.
    owner_id: str | None
    owner: str
    name: str
    kind: str
    up_to: date | None
    # GIVEN, STATED, FILE_NAME, CHECKED or TYPED; None when the day isn't known.
    basis: str | None
    added_on: date | None
    limit_days: int
    file_id: str | None = None
    file_name: str | None = None

    def payload(self, today: date) -> dict[str, object]:
        days = None if self.up_to is None else max(0, (today - self.up_to).days)
        return {
            "owner_id": self.owner_id,
            "owner": self.owner,
            "name": self.name,
            "up_to": self.up_to.isoformat() if self.up_to else None,
            "basis": self.basis,
            "days": days,
            "limit_days": self.limit_days,
            "old": days is not None and days > self.limit_days,
            "added_on": self.added_on.isoformat() if self.added_on else None,
            "file_id": self.file_id,
            "file_name": self.file_name,
        }


@dataclass(slots=True)
class DataAge:
    """Every source, oldest first, and the places in `sources` that each figure rests on."""

    sources: list[Source]
    holdings: dict[int, list[int]] = field(default_factory=dict)
    groups: dict[str, list[int]] = field(default_factory=dict)
    asset_types: dict[str, list[int]] = field(default_factory=dict)
    investment_types: dict[str, list[int]] = field(default_factory=dict)
    assets: dict[str, list[int]] = field(default_factory=dict)
    people: dict[str, list[int]] = field(default_factory=dict)
    bank_accounts: dict[int, int] = field(default_factory=dict)

    def payload(self, today: date, *, files: bool = True) -> dict[str, object]:
        """`files` says whether to name them; a connected app isn't told."""
        listed = [s.payload(today) for s in self.sources]
        if not files:
            listed = [{k: v for k, v in s.items() if not k.startswith("file_")} for s in listed]

        def combined(of: Mapping[Any, list[int]]) -> dict[str, object]:
            return {str(key): self._oldest(places, listed) for key, places in of.items()}

        return {
            "as_of": today.isoformat(),
            "sources": listed,
            "holdings": combined(self.holdings),
            "groups": combined(self.groups),
            "asset_types": combined(self.asset_types),
            "investment_types": combined(self.investment_types),
            "assets": combined(self.assets),
            "people": combined(self.people),
            "bank_accounts": combined({k: [at] for k, at in self.bank_accounts.items()}),
        }

    @staticmethod
    def _oldest(places: list[int], listed: list[dict[str, object]]) -> dict[str, object]:
        known = [at for at in places if listed[at]["up_to"] is not None]
        first = listed[known[0]] if known else None
        return {
            "up_to": first["up_to"] if first else None,
            "days": first["days"] if first else None,
            "old": bool(first and first["old"]),
            "not_known": len(places) - len(known),
            "sources": places,
        }


def date_in_name(name: str, *, latest: date | None = None) -> date | None:
    """The last day written in a file's name. One after `latest`, when it was imported, is no such day."""
    found: date | None = None
    for m in _NAME_DATE_RE.finditer(name):
        year, day = m["y"] or m["y2"] or m["y3"], m["d"] or m["d2"] or m["d3"]
        month = _MONTHS.get(m["m3"].lower()) if m["m3"] else int(m["m"] or m["m2"])
        try:
            read = date(int(year), int(month or 0), int(day))
        except ValueError:
            continue
        if latest is None or read <= latest:
            found = read
    return found


def shown_file_name(name: str, pans: Iterable[str]) -> str:
    """Without a PAN, or the EPF member ID that EPFO names its files by."""
    return _MEMBER_ID_RE.sub(r"\1…\2", mask_pans_in_filename(name, pans))


def saved_dates(conn: sqlite3.Connection) -> dict[str, tuple[date, str]]:
    """Days kept apart from the imports, by the file's SHA-256, each with its basis."""
    if not bank_schema_version(conn):
        return {}
    saved = json.loads(get_meta(conn, _DATES_KEY) or "{}")
    return {str(sha): (date.fromisoformat(day), str(basis)) for sha, (day, basis) in saved.items()}


def save_dates(conn: sqlite3.Connection, days: Mapping[str, tuple[date, str]]) -> None:
    """Keep the day each file's data runs up to. It changes no figure."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        saved = {**saved_dates(conn), **days}
        text = json.dumps({sha: (day.isoformat(), basis) for sha, (day, basis) in saved.items()})
        set_meta(conn, _DATES_KEY, text)
        bump_revision(conn)


def stated_end(rows: Iterable[Iterable[str | None]]) -> date | None:
    """The end of the period written above a broker file's table."""
    for row in islice(rows, _TOP_ROWS):
        cells = [str(c).strip() for c in row if c]
        text = " ".join(cells)
        if m := _PERIOD_RE.search(text) or _AS_OF_RE.search(text):
            return date_in_name(m[1])
    return None


def imported_files(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    """Name and kind, by SHA-256, of the files a day can be kept for. Bank statements state theirs."""
    files = {
        str(r[0]): (str(r[1]), str(r[2]))
        for r in conn.execute("SELECT sha256, filename, source_kind FROM import_files WHERE status = 'committed'")
    }
    kept = kept_deposit_files(conn)
    for group in deposit_groups(conn) if kept else ():
        if sha := kept.get(deposit_key(conn, group)):
            files[sha] = (group[2], _DEPOSITS)
    return files


def read_stated_dates(conn: sqlite3.Connection, config: Config) -> dict[str, tuple[date, str]]:
    """Days written in saved originals that their import didn't keep. A day you gave stays."""
    saved, found = saved_dates(conn), {}
    for sha, (_, kind) in imported_files(conn).items():
        if sha in saved or kind not in _READ_AGAIN:
            continue
        raw, _ = original_state(config, sha)
        try:
            sheets = read_sheets(raw).sheets if raw else []
        except IngestionError:
            continue
        if days := [day for sheet in sheets if (day := stated_end(sheet.rows))]:
            found[sha] = (min(max(days), today_ist()), STATED)
    return found


def data_age_stamp(conn: sqlite3.Connection) -> tuple[object, ...]:
    """Changes when something outside the ledger that a day comes from does."""
    files = conn.execute(
        "SELECT count(*), max(id), max(imported_at), sum(status = 'committed') FROM import_files"
    ).fetchone()
    return (*files, get_meta(conn, "revision") if bank_schema_version(conn) else None)


@dataclass(frozen=True, slots=True)
class _File:
    number: int
    up_to: date | None
    basis: str | None
    added_on: date
    name: str
    kind: str


def _best(files: Iterable[_File], instrument_id: int | None, rows: Mapping[int, set[int]]) -> _File:
    """The file that goes furthest, so an older one imported later never sets the day back.

    Of several, the one that has the holding, then the one with the most holdings.
    """

    def rank(f: _File) -> tuple[object, ...]:
        inside = rows.get(f.number, set())
        return (f.up_to or date.min, instrument_id in inside, len(inside), f.added_on, f.number)

    return max(files, key=rank)


def _files_by_account(
    conn: sqlite3.Connection, saved: Mapping[str, tuple[date, str]]
) -> dict[int, list[_File]]:
    found: dict[int, list[_File]] = defaultdict(list)
    for r in conn.execute(
        "SELECT c.account_id, c.coverage_end, f.id, f.sha256, f.filename, f.source_kind, f.imported_at "
        "FROM import_file_coverage c JOIN import_files f ON f.id = c.import_file_id "
        "WHERE f.status = 'committed'"
    ):
        added = to_ist_date(r["imported_at"])
        stated = date.fromisoformat(r["coverage_end"]) if r["coverage_end"] else None
        up_to, basis = saved.get(r["sha256"], (None, STATED))
        if up_to is None:
            # A period chosen to end after the download can't be known that far.
            up_to = min(stated, added) if stated else None
            if stated is None:
                up_to, basis = date_in_name(r["filename"], latest=added), FILE_NAME
        found[int(r["account_id"])].append(
            _File(int(r["id"]), up_to, basis if up_to else None, added, r["filename"], r["source_kind"])
        )
    return found


def _rows_by_origin(
    conn: sqlite3.Connection,
) -> tuple[dict[tuple[int, int], date], dict[int, set[int]], set[int]]:
    """By account and holding, the last day something was typed if no file has it; the holdings in
    each file; and the accounts with rows from files."""
    typed: dict[tuple[int, int], date] = {}
    in_file: set[tuple[int, int]] = set()
    rows: dict[int, set[int]] = defaultdict(set)
    for account, instrument, file, last in conn.execute(
        "SELECT account_id, instrument_id, import_file_id, max(created_at) FROM ledger_events "
        "WHERE event_type != 'REVERSAL' AND id NOT IN (SELECT related_event_id FROM ledger_events "
        "WHERE event_type = 'REVERSAL' AND related_event_id IS NOT NULL) GROUP BY account_id, instrument_id, import_file_id"
    ):
        if file is None:
            typed[(account, instrument)] = to_ist_date(last)
        else:
            in_file.add((account, instrument))
            rows[file].add(instrument)
    return {key: day for key, day in typed.items() if key not in in_file}, rows, {a for a, _ in in_file}


@dataclass(frozen=True, slots=True)
class _Funds:
    start: date
    end: date
    file_id: str
    file_name: str


def _checked_ends(conn: sqlite3.Connection, ledger: Ledger) -> dict[tuple[str, str], _Funds]:
    """Broker funds statements that settle just the trades in the ledger, but for charges."""
    if not bank_schema_version(conn):
        return {}
    files = {
        (r[0], r[1], r[2]): (f"broker-{r[3]}", str(r[4]))
        for r in conn.execute(
            "SELECT owner_id, broker, period_to, id, file_name FROM bank_broker_statements ORDER BY id"
        )
    }
    out: dict[tuple[str, str], _Funds] = {}
    for saved in load_broker_funds(conn):
        funds, gap = saved.funds, broker_check(ledger, saved).trade_gap
        turnover = funds.purchases + funds.sales
        # No trades on either side leaves nothing to compare, and nothing missing.
        if gap is None and turnover:
            continue
        if gap is None or ZERO <= gap <= turnover * _CHARGES_PART:
            file_id, name = files[(saved.owner_id, funds.broker, funds.period_to.isoformat())]
            out[(saved.owner_id, funds.broker.casefold())] = _Funds(
                funds.period_from, funds.period_to, file_id, name
            )
    return out


class _Builder:
    def __init__(self, conn: sqlite3.Connection, ledger: Ledger, limits: Mapping[str, int]) -> None:
        self.conn, self.ledger, self.limits = conn, ledger, limits
        self.pans = [str(r[0]) for r in conn.execute("SELECT pan FROM pans")]
        self.saved = saved_dates(conn)
        self.files = _files_by_account(conn, self.saved)
        self.typed, self.rows, self.in_use = _rows_by_origin(conn)
        self.checked = _checked_ends(conn, ledger)
        self._deposit_sources: dict[tuple[str, str], Source] | None = None

    def shown(self, name: str) -> str:
        return shown_file_name(name, self.pans)

    def owner(self, pan: str | None) -> tuple[str | None, str]:
        info = self.ledger.pans.get(pan) if pan else None
        return (str(info.pan_id), redact_text(info.label)) if info else (None, "")

    def _name(self, account_id: int, kind: str) -> str:
        account = self.ledger.accounts[account_id]
        if kind.startswith("cas_"):
            return "Mutual fund statement" if account.kind == "mf_folio" else "Depository statement"
        name = redact_text(account.institution)
        # Not to be taken for the bank account at the same bank.
        return f"{name} deposits" if account.kind == "fixed_income" and kind != _EPF else name

    def held(self, account_id: int, instrument_id: int | None) -> Source:
        """What a holding rests on; without one, what the whole account does."""
        account = self.ledger.accounts[account_id]
        owner_id, owner = self.owner(account.owner_pan)
        files = self.files.get(account_id)
        day = None if instrument_id is None else self.typed.get((account_id, instrument_id))
        if not files or day:
            return Source(
                owner_id, owner, f"{self._name(account_id, '')}, typed by hand", "typed", day,
                TYPED if day else None, day, source_staleness_limit(_HAND_LIMIT, self.limits),
            )
        best = _best(files, instrument_id, self.rows)
        up_to, basis, file_id, name = best.up_to, best.basis, f"import-{best.number}", best.name
        proof = self.checked.get((owner_id or "", account.institution.casefold()))
        # It says nothing about days between the tradebook's end and its own start.
        if best.kind == _ZERODHA and proof and up_to and proof.start <= up_to < proof.end:
            up_to, basis, file_id, name = proof.end, CHECKED, proof.file_id, proof.file_name
        return Source(
            owner_id, owner, self._name(account_id, best.kind), best.kind, up_to, basis, best.added_on,
            source_staleness_limit(best.kind, self.limits), file_id, self.shown(name),
        )

    def deposits(self, pan: str | None, broker: str) -> Source | None:
        """The list of money sent to a US broker, which its cash is worked out from."""
        if self._deposit_sources is None:
            self._deposit_sources = self._read_deposits()
        owner_id, _ = self.owner(pan)
        return self._deposit_sources.get((owner_id or "", broker.casefold()))

    def _read_deposits(self) -> dict[tuple[str, str], Source]:
        kept = kept_deposit_files(self.conn)
        labels = {str(p.pan_id): redact_text(p.label) for p in self.ledger.pans.values()}
        out: dict[tuple[str, str], Source] = {}
        ranks: dict[tuple[str, str], tuple[date, date]] = {}
        for group, rows in deposit_groups(self.conn).items():
            owner_id, broker, name = group
            number = deposit_key(self.conn, group) if kept else ""
            sha = kept.get(number)
            up_to, basis = self.saved.get(sha or "", (None, STATED))
            if up_to is None:
                up_to, basis = date_in_name(name), FILE_NAME
            source = Source(
                owner_id, labels.get(owner_id, ""), f"{redact_text(broker)} bank transfers", _DEPOSITS,
                up_to, basis if up_to else None, None, source_staleness_limit(_DEPOSITS, self.limits),
                f"deposits-{number}" if sha else None, self.shown(name),
            )
            last = max(d.paid_on for d in rows)
            key = (owner_id, broker.casefold())
            # Without days, the file with the newest transfer is the one to download again.
            rank = (up_to or date.min, last)
            if key not in ranks or rank > ranks[key]:
                out[key], ranks[key] = source, rank
        return out

    def banks(self, owner_id: str | None, everyone: bool) -> dict[int, Source]:
        if not bank_schema_version(self.conn):
            return {}
        known = {str(p.pan_id) for p in self.ledger.pans.values()}
        out: dict[int, Source] = {}
        for r in self.conn.execute(
            "SELECT a.id, a.bank, a.last4, a.owner_id, a.owner_label, s.id AS file, s.file_name, "
            "s.period_to, s.imported_at FROM bank_accounts a JOIN bank_statements s ON s.account_id = a.id "
            "ORDER BY a.id, s.period_to, s.id"
        ):
            if (owner_id and r["owner_id"] != owner_id) or (not everyone and r["owner_id"] not in known):
                continue
            out[int(r["id"])] = Source(
                r["owner_id"], redact_text(r["owner_label"]), f"{r['bank']} ••{r['last4']}", _BANK,
                date.fromisoformat(r["period_to"]), STATED, to_ist_date(r["imported_at"]),
                source_staleness_limit(_BANK, self.limits), f"bank-{r['file']}",
                self.shown(r["file_name"]),
            )
        return out


def build_data_age(
    conn: sqlite3.Connection,
    ledger: Ledger,
    replay: ReplayResult,
    holdings: Iterable[HoldingSummary],
    limits: Mapping[str, int],
    *,
    pan: str | None = None,
    bucket: str | None = None,
    everyone: bool = False,
) -> DataAge:
    """The age of `holdings`, and of the bank accounts of `pan` or of everybody.

    `everyone` says that `ledger` isn't limited to some people; only then are accounts of a HUF or of
    someone outside the family listed.
    """
    build = _Builder(conn, ledger, limits)
    wanted = {h.instrument_id: h for h in holdings}
    held: set[tuple[int, int]] = {
        (lot.account_id, lot.instrument_id) for lot in replay.open_lots if lot.remaining_units > ZERO
    } | {key for key, state in replay.cash_balances.items() if state.balance > ZERO}
    rests_on: dict[int, set[Source]] = defaultdict(set)
    for account_id, instrument_id in held:
        account = ledger.accounts.get(account_id)
        if instrument_id not in wanted or account is None or (pan and account.owner_pan != pan):
            continue
        source = build.held(account_id, instrument_id)
        valued = wanted[instrument_id].price_date
        own_csv = source.kind == _HAND_LIMIT and source.up_to is None
        if (source.basis == TYPED or own_csv) and valued and ledger.instruments[instrument_id].asset_type == PMS:
            source = replace(source, up_to=valued, basis=STATED if own_csv else TYPED)
        rests_on[instrument_id].add(source)
    for cash in cash_in_hand_in_scope(ledger, pan=pan, bucket=bucket):
        if cash.instrument_id in wanted and cash.balance != ZERO:
            source = build.held(cash.account_id, cash.instrument_id)
            # A count is as good as the day it is for, however lately it was typed.
            rests_on[cash.instrument_id].add(replace(source, up_to=cash.as_of, basis=TYPED))
    for wallet in ledger.us_wallets:
        if wallet.instrument_id not in wanted or not wallet.counted or (pan and wallet.owner_pan != pan):
            continue
        parts = rests_on[wallet.instrument_id]
        for account_id in wallet.account_ids:
            # Cash once typed or imported, and undone since the wallet replaced it, isn't a source.
            if account_id in build.in_use:
                parts.add(build.held(account_id, None))
        if deposits := build.deposits(wallet.owner_pan, wallet.broker):
            parts.add(deposits)

    owner_id = build.owner(pan)[0] if pan else None
    banks = build.banks(owner_id, everyone)
    # Folios with the same newest file are one source.
    sources = sorted({*banks.values(), *(s for parts in rests_on.values() for s in parts)}, key=_oldest_first)
    at = {source: i for i, source in enumerate(sources)}

    out = DataAge(sources, bank_accounts={k: at[s] for k, s in banks.items()})
    groups: dict[str, set[int]] = defaultdict(set)
    types: dict[str, set[int]] = defaultdict(set)
    investments: dict[str, set[int]] = defaultdict(set)
    assets: dict[str, set[int]] = defaultdict(set)
    people: dict[str, set[int]] = defaultdict(set)
    for instrument_id, parts in rests_on.items():
        places = {at[s] for s in parts}
        out.holdings[instrument_id] = sorted(places)
        groups[holding_group(ledger, wanted[instrument_id], bucket)] |= places
        if kind := fund_type(ledger, instrument_id):
            groups[f"fund_type:{kind}"] |= places
        types[asset_label(ledger, wanted[instrument_id])] |= places
        investments[investment_type(ledger, instrument_id)] |= places
        assets[asset_held(ledger, instrument_id).label] |= places
        for s in parts:
            if s.owner_id:
                people[s.owner_id].add(at[s])
    out.groups = {k: sorted(v) for k, v in groups.items()}
    out.asset_types = {k: sorted(v) for k, v in types.items()}
    if banks:
        investments[BANK_ACCOUNTS] |= {at[s] for s in banks.values()}
        assets[CASH] |= {at[s] for s in banks.values()}
    out.investment_types = {k: sorted(v) for k, v in investments.items()}
    out.assets = {k: sorted(v) for k, v in assets.items()}
    out.people = {k: sorted(v) for k, v in people.items()}
    return out


def _oldest_first(source: Source) -> tuple[object, ...]:
    # What has no day comes first: nobody can say how old it is.
    return (source.up_to or date.min, source.owner, source.name, source.file_id or "")
