"""Linking a holding saved without an ISIN to the same security saved with one.

A broker file with a blank ISIN and a depository statement each save their own instrument, so one
bond shows as two holdings. The user picks the one with the ISIN and approves the link in the
Inbox. Like an ISIN change the link moves nothing (see `isin_history.py`), but it has no date and
doesn't touch either instrument, so undoing it brings back exactly what was there.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from chavanni.core import clock
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.corporate_actions import (
    MANUAL_SOURCE,
    CorporateActionError,
    CorporateActionNotFound,
    check_no_action_twice,
    instruments_can_join,
    instruments_same_stored_kind,
    link_delete_blockers,
    link_delete_refusal,
    undo_link,
)
from chavanni.core.ledger.disclosure_rows import is_government_security_isin
from chavanni.core.ledger.fmv_2018 import listed_fmv_for_isin
from chavanni.core.ledger.isin_history import (
    active_link_rows,
    canonical_instrument_id,
    clean_isin,
    instrument_group_ids,
    link_closes_share_action_circle,
    link_resolution,
    resolve_isin_row,
    statement_blocks_link,
    stored_instrument_on_date,
    would_close_link_circle,
)
from chavanni.core.ledger.listing import _json_obj, _normalize_ticker
from chavanni.core.ledger.models import normalize_currency
from chavanni.core.ledger.settlement import DEPOSITORY_TXN_KEY
from chavanni.core.number_format import plain_decimal
from chavanni.core.sgb import tranche_for_isin, tranche_for_symbol
from chavanni.core.tax.fund_class import (
    LISTING_STATUS_INDIAN,
    LISTING_STATUS_NOT_APPLICABLE,
    LISTING_STATUS_NOT_INDIAN,
    company_share_answer,
    indian_listed_answer,
    is_indian_bond_isin,
    listing_status,
)

LINKABLE_KINDS = frozenset({"equity", "etf", "mutual_fund", "sgb", "custom"})
# Two brokers' records of one trade can differ by a day or two and by rounding.
_NEAR_DAYS = 2
_NEAR_AMOUNT = Decimal("1.00")
_FMV_DATE = date(2018, 1, 31)


@dataclass(frozen=True, slots=True)
class SameSecurityOption:
    """An instrument that a holding without an ISIN could be linked to."""

    isin: str
    name: str
    symbol_matches: bool


@dataclass(frozen=True, slots=True)
class SameSecurityLink:
    link_id: int
    name: str
    ticker: str | None


@dataclass(frozen=True, slots=True)
class _Trade:
    account_id: int
    owner_pan: str | None
    event_type: str
    day: date
    units: Decimal
    amount: Decimal
    trade_id: str


def _isin_says_bond(isin: str | None) -> bool:
    return is_government_security_isin(isin) or is_indian_bond_isin(isin)


def stored_kinds_can_be_one_security(
    source_kind: str, target_kind: str, target_isin: str | None
) -> bool:
    """The part of the kind check that can't change after a link is saved (the archive uses it).

    A broker file without ISINs saves a bond as a share, and a depository statement saves it as
    `custom`. Only an ISIN that says bond makes up for that.
    """
    if source_kind not in LINKABLE_KINDS:
        return False
    if tranche_for_isin(target_isin) is not None:
        return True
    return instruments_same_stored_kind({"kind": source_kind}, {"kind": target_kind}) or (
        source_kind == "equity" and target_kind == "custom" and _isin_says_bond(target_isin)
    )


def _symbol(row: sqlite3.Row) -> str:
    return _normalize_ticker(row["ticker"])


def _listing(row: sqlite3.Row) -> str:
    return listing_status(
        row["kind"],
        row["isin"],
        metadata=_json_obj(row["metadata"]),
        amfi_code=row["amfi_code"],
        currency=row["currency"],
    )


def _pair_refusal(conn: sqlite3.Connection, source: sqlite3.Row, target: sqlite3.Row) -> str | None:
    """Why these two instruments can't be one security, from what is saved about them."""
    isin = clean_isin(target["isin"])
    named = f"{target['name']} ({isin})"
    ccy, target_ccy = (normalize_currency(r["currency"]) for r in (source, target))
    if ccy != target_ccy:
        return f"{source['name']} is in {ccy} and {named} is in {target_ccy}."
    tranche = tranche_for_isin(isin)
    by_symbol = tranche_for_symbol(source["ticker"])
    if by_symbol is not None and by_symbol.isin != isin:
        return (
            f"{source['ticker']} is the gold bond {by_symbol.series_name} with ISIN "
            f"{by_symbol.isin}, not {isin}."
        )
    if tranche is not None:
        fits = source["kind"] == "sgb" or by_symbol is tranche
    else:
        fits = instruments_can_join(source, target) or (
            source["kind"] == "equity"
            and target["kind"] == "custom"
            and _isin_says_bond(isin)
        )
    if not fits or source["kind"] not in LINKABLE_KINDS:
        return f"{source['name']} and {named} are different kinds of holding."
    if source["amfi_code"] and target["amfi_code"] and source["amfi_code"] != target["amfi_code"]:
        return f"{source['name']} and {named} have different AMFI codes."
    answer = indian_listed_answer(_json_obj(source["metadata"]))
    if answer is not None and _listing(target) not in (
        LISTING_STATUS_NOT_APPLICABLE,
        LISTING_STATUS_INDIAN if answer else LISTING_STATUS_NOT_INDIAN,
    ):
        said = "listed in India" if answer else "not listed in India"
        return (
            f"you marked {source['name']} as {said}, and {named} is not. Tax is worked out "
            "differently for the two, so correct the wrong answer in its details first."
        )
    # Only the target's answer is read after linking, so one it doesn't share would be lost.
    company = company_share_answer(_json_obj(source["metadata"]))
    if company is not None and source["kind"] == "equity" and ccy != "INR":
        target_company = company_share_answer(_json_obj(target["metadata"]))
        if target_company is None and target["kind"] in ("etf", "mutual_fund"):
            target_company = False
        if target_company is not company:
            said = "a company share" if company else "an ETF or fund"
            return (
                f"you marked {source['name']} as {said}, and {named} is not marked the same way. "
                "Tax is worked out differently for the two, so give both the same answer in their "
                "details first."
            )
    source_id, target_id = int(source["id"]), int(target["id"])
    if would_close_link_circle(conn, source_id, target_id) or link_closes_share_action_circle(
        conn, source_id, target_id
    ):
        return f"{source['name']} and {named} are already joined by a link, merger or demerger."
    return None


def _trades(conn: sqlite3.Connection, instrument_id: int) -> list[_Trade]:
    """Live trades of the instrument and those linked to it, without depository and balance rows.

    A depository's record of a trade isn't a copy of the broker's: replay settles the two.
    """
    group = instrument_group_ids(conn, instrument_id)
    out: list[_Trade] = []
    for row in conn.execute(
        f"""
        SELECT le.account_id, a.owner_pan, le.event_type, le.trade_date, le.quantity, le.amount,
               le.detail
        FROM ledger_events le JOIN accounts a ON a.id = le.account_id
        WHERE le.instrument_id IN ({",".join("?" for _ in group)})
          AND le.event_type NOT IN ('REVERSAL', 'VALUATION')
          AND NOT EXISTS (
              SELECT 1 FROM ledger_events rev
              WHERE rev.event_type = 'REVERSAL' AND rev.related_event_id = le.id
          )
        ORDER BY le.trade_date, le.id
        """,
        group,
    ):
        detail = json.loads(row["detail"] or "{}")
        if (
            detail.get(DEPOSITORY_TXN_KEY)
            or detail.get("opening_balance_only")
            or detail.get("demat_opening_balance")
        ):
            continue
        out.append(
            _Trade(
                account_id=int(row["account_id"]),
                owner_pan=row["owner_pan"],
                event_type=str(row["event_type"]),
                day=date.fromisoformat(row["trade_date"]),
                units=abs(Decimal(row["quantity"])),
                amount=abs(Decimal(row["amount"])),
                trade_id=str(detail.get("trade_id") or "").strip().upper(),
            )
        )
    return out


def _shared_trades(
    conn: sqlite3.Connection, source_id: int, target_id: int
) -> tuple[list[_Trade], list[_Trade]]:
    """The source's trades that the target has too, and those that only look like one of its."""
    others: dict[tuple[str, Decimal], list[_Trade]] = defaultdict(list)
    for trade in _trades(conn, target_id):
        others[(trade.event_type, trade.units)].append(trade)
    same: list[_Trade] = []
    alike: list[_Trade] = []
    for trade in _trades(conn, source_id):
        found = [
            other
            for other in others[(trade.event_type, trade.units)]
            if not (trade.trade_id and other.trade_id and trade.trade_id != other.trade_id)
        ]
        if any(
            (other.account_id, other.day, other.amount)
            == (trade.account_id, trade.day, trade.amount)
            for other in found
        ):
            same.append(trade)
        elif any(
            trade.owner_pan == other.owner_pan
            and abs((trade.day - other.day).days) <= _NEAR_DAYS
            and abs(trade.amount - other.amount) <= _NEAR_AMOUNT
            for other in found
        ):
            alike.append(trade)
    return same, alike


def _trade_words(trades: list[_Trade]) -> str:
    first = trades[0]
    kind = first.event_type.lower().replace("_", " ")
    text = f"{kind} of {plain_decimal(first.units)} on {first.day.isoformat()}"
    more = len(trades) - 1
    return f"{text} and {more} more" if more else text


def _load_pair(
    conn: sqlite3.Connection, instrument_id: int, isin: str
) -> tuple[sqlite3.Row, sqlite3.Row]:
    source = conn.execute("SELECT * FROM instruments WHERE id = ?", (instrument_id,)).fetchone()
    if source is None:
        raise CorporateActionNotFound(f"Instrument #{instrument_id} is not in your portfolio.")
    # An ISIN that was later replaced stands for the holding that carries its answers now.
    target = resolve_isin_row(conn, isin)
    if target is None:
        raise CorporateActionNotFound(f"No holding with ISIN {isin} is in your portfolio.")
    return source, target


def create_same_security_link(conn: sqlite3.Connection, instrument_id: int, isin: str) -> int:
    """Read the holding without an ISIN as the one with `isin` from now on; returns the link's id."""
    with write_tx(conn):
        source, target = _load_pair(conn, instrument_id, isin)
        source_id, target_id = int(source["id"]), int(target["id"])
        if clean_isin(source["isin"]):
            raise CorporateActionError(
                f"{source['name']} already has an ISIN ({source['isin']}). If its ISIN changed, "
                "record an ISIN change instead."
            )
        if canonical_instrument_id(conn, source_id) != source_id:
            raise CorporateActionError(
                f"{source['name']} is already linked to another holding. Undo that link first."
            )
        if refusal := _pair_refusal(conn, source, target):
            raise CorporateActionError(f"These can't be linked: {refusal}")
        if block := statement_blocks_link(conn, source_id, target_id):
            raise CorporateActionError(
                f"These can't be linked: {block}, so they look like two different holdings."
            )
        same, _alike = _shared_trades(conn, source_id, target_id)
        if same:
            raise CorporateActionError(
                f"Both holdings have the same trade in the same account: {_trade_words(same)}. "
                "Linking them would count it twice. Undo the import that added the copy, or "
                "delete the copy, then link them."
            )
        check_no_action_twice(conn, source_id, target_id)
        return int(
            conn.execute(
                "INSERT INTO instrument_links (old_instrument_id, new_instrument_id, new_isin, "
                "source, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    source_id,
                    target_id,
                    clean_isin(target["isin"]),
                    MANUAL_SOURCE,
                    clock.now_utc().isoformat(),
                ),
            ).lastrowid
        )


def undo_same_security_link(conn: sqlite3.Connection, link_id: int) -> None:
    with write_tx(conn):
        link = conn.execute(
            "SELECT * FROM instrument_links WHERE id = ? AND changed_on IS NULL", (link_id,)
        ).fetchone()
        if link is None:
            raise CorporateActionNotFound(f"Same-security link #{link_id} not found.")
        if link["undone_at"] is not None:
            raise CorporateActionError("This link was already undone.")
        if blockers := link_delete_blockers(conn, link):
            raise CorporateActionError(
                link_delete_refusal(blockers, link_words="undo this same-security link")
            )
        undo_link(conn, link, clock.now_utc().isoformat())


def _fmv_warning(conn: sqlite3.Connection, source: sqlite3.Row, target: sqlite3.Row) -> str | None:
    """Warn when the source's 31-Jan-2018 value differs from the one the target uses now.

    `load_ledger()` prefers the value saved for the ISIN of that day, then the first one entered
    for a holding without an ISIN that is linked to it.
    """
    source_id, target_id = int(source["id"]), int(target["id"])
    named = stored_instrument_on_date(conn, target_id, _FMV_DATE)
    group = instrument_group_ids(conn, target_id)
    linked = [
        int(row["old_instrument_id"])
        for row in active_link_rows(conn)
        if row["changed_on"] is None and int(row["old_instrument_id"]) in group
    ]
    ids = [
        named,
        source_id,
        *(i for i in linked if stored_instrument_on_date(conn, i, _FMV_DATE) == named),
    ]
    saved = conn.execute(
        f"SELECT instrument_id, fmv FROM nav_2018_01_31 WHERE instrument_id IN "
        f"({','.join('?' for _ in ids)}) ORDER BY instrument_id != ?, source != 'user', rowid",
        (*ids, named),
    ).fetchall()
    typed = next((Decimal(r["fmv"]) for r in saved if r["instrument_id"] == source_id), None)
    if typed is None:
        return None
    current = next((Decimal(r["fmv"]) for r in saved if r["instrument_id"] != source_id), None)
    if current is None:
        row = conn.execute("SELECT kind, isin FROM instruments WHERE id = ?", (named,)).fetchone()
        listed = listed_fmv_for_isin(row["isin"]) if row["kind"] in ("equity", "etf") else None
        current = listed[0] if listed is not None else None
    if current is None or current == typed:
        return None
    return (
        f"Their 31-Jan-2018 values differ: {plain_decimal(typed)} for {source['name']} and "
        f"{plain_decimal(current)} for {target['name']}. {plain_decimal(Decimal(saved[0]['fmv']))} "
        "will be used for both. You can change it in the holding's details."
    )


def same_security_warnings(conn: sqlite3.Connection, instrument_id: int, isin: str) -> list[str]:
    """What the user should check before approving a link that isn't refused."""
    source, target = _load_pair(conn, instrument_id, isin)
    source_id, target_id = int(source["id"]), int(target["id"])
    target_isin = clean_isin(target["isin"])
    warnings: list[str] = []
    symbol, other = _symbol(source), _symbol(target)
    tranche = tranche_for_isin(target_isin)
    if tranche is not None:
        if tranche_for_symbol(source["ticker"]) is None:
            has = f"has the symbol {symbol}" if symbol else "has no symbol"
            warnings.append(
                f"{source['name']} {has}, so Chavanni can't confirm it is {tranche.nse_symbol} "
                f"({tranche.series_name}, matures {tranche.maturity_date.isoformat()}). Check the "
                "series before you approve."
            )
    elif not symbol or symbol != other:
        warnings.append(
            (
                f"Their symbols differ ({symbol} and {other}). "
                if symbol and other
                else "Your files have no shared symbol for these two, so Chavanni can't confirm "
                "the match. "
            )
            + "Compare the names, and for a bond its interest rate and maturity, before you approve."
        )
    _same, alike = _shared_trades(conn, source_id, target_id)
    if alike:
        warnings.append(
            f"Both holdings have a trade that looks alike: {_trade_words(alike)}. If it is one "
            "trade, delete one copy first, or its units may be counted twice."
        )
    if source["kind"] == "custom" and conn.execute(
        "SELECT 1 FROM ledger_events le WHERE le.instrument_id = ? AND le.event_type = 'VALUATION' "
        "AND NOT EXISTS (SELECT 1 FROM ledger_events rev "
        "WHERE rev.event_type = 'REVERSAL' AND rev.related_event_id = le.id)",
        (source_id,),
    ).fetchone():
        warnings.append(
            f"Values you typed for {source['name']} will also set the price of the units held "
            f"under {target_isin}. Check the value below."
        )
    if fmv_warning := _fmv_warning(conn, source, target):
        warnings.append(fmv_warning)
    return warnings


def describe_same_security(conn: sqlite3.Connection, instrument_id: int, isin: str) -> str:
    try:
        source, target = _load_pair(conn, instrument_id, isin)
    except CorporateActionNotFound:
        return f"Instrument #{instrument_id} is the same security as {isin}"
    return f"{source['name']} is the same security as {target['name']} ({clean_isin(target['isin'])})"


def same_security_options(conn: sqlite3.Connection, instrument_id: int) -> list[SameSecurityOption]:
    """Instruments with an ISIN and saved records that this one without an ISIN could be."""
    source = conn.execute("SELECT * FROM instruments WHERE id = ?", (instrument_id,)).fetchone()
    if source is None or clean_isin(source["isin"]) or source["kind"] not in LINKABLE_KINDS:
        return []
    symbol = _symbol(source)
    resolution = link_resolution(conn)
    # An ISIN change leaves its rows with the old instrument, so ask which holding they belong to.
    recorded = {
        resolution.survivor(int(row[0]))
        for row in conn.execute(
            "SELECT instrument_id FROM ledger_events UNION "
            "SELECT instrument_id FROM statement_snapshots"
        )
    }
    out: list[SameSecurityOption] = []
    for target in conn.execute(
        """
        SELECT * FROM instruments
        WHERE coalesce(trim(isin), '') != '' AND id NOT IN (
            SELECT old_instrument_id FROM instrument_links WHERE undone_at IS NULL
        )
        ORDER BY lower(name), id
        """
    ).fetchall():
        if int(target["id"]) in recorded and _pair_refusal(conn, source, target) is None:
            isin = str(clean_isin(target["isin"]))
            tranche = tranche_for_symbol(source["ticker"])
            out.append(
                SameSecurityOption(
                    isin=isin,
                    name=str(target["name"]),
                    symbol_matches=(tranche is not None and tranche.isin == isin)
                    or bool(symbol and symbol == _symbol(target)),
                )
            )
    return sorted(out, key=lambda option: not option.symbol_matches)


def same_security_links(conn: sqlite3.Connection, instrument_id: int) -> list[SameSecurityLink]:
    """The holdings without an ISIN that are read as this one."""
    group: tuple[Any, ...] = instrument_group_ids(conn, instrument_id)
    return [
        SameSecurityLink(int(row["id"]), str(row["name"]), row["ticker"])
        for row in conn.execute(
            f"""
            SELECT l.id, i.name, i.ticker
            FROM instrument_links l JOIN instruments i ON i.id = l.old_instrument_id
            WHERE l.undone_at IS NULL AND l.changed_on IS NULL
              AND l.new_instrument_id IN ({",".join("?" for _ in group)})
            ORDER BY l.id
            """,
            group,
        )
    ]
