"""Dividends announced in NSE's daily `bc*.csv` file: reading the amount, and storing the rows."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from chavanni.core.db.connect import write_tx

# NSE shortens these many ways: "DIV", "INTDIV", "INT DIV", "SPLDIV", "SPDV", "INTDV", and "NTDIV" by
# mistake. "DV" needs a word before it, as "DVR" is a kind of share.
_KIND = r"(?:INTERIM|INT|NT|FINAL|FIN|SPECIAL|SPL|SP|ANNUAL|ANN)"
_DIVIDEND = rf"(?:{_KIND}?[\s.-]*DIV(?:IDEND)?|{_KIND}\s*DV)"
_RUPEES = r"R[SE]\.?\s*(\d+(?:\.\d+)?)(?:\s*/-)?"
_PER_SHARE = r"(?:\s*PER\s*SH(?:ARE)?)?"

_IS_DIVIDEND_RE = re.compile(rf"(?<![A-Z]){_DIVIDEND}(?=[^A-Z]|R[SE]|SP|$)")
# One dividend with its own amount: "INTDIV - RS 3 PER SH".
_ONE_RE = re.compile(rf"{_DIVIDEND}[\s-]*{_RUPEES}{_PER_SHARE}")
# Two dividends named together, then an amount in rupees for each: "DIV/SPDV RS 8.35/RS 3.35".
# "DIV/SPDV - RS 2 & 1" isn't one of these: nothing says the 1 is in rupees.
_TWO_TOGETHER_RE = re.compile(
    rf"{_DIVIDEND}\s*/?\s*{_DIVIDEND}[\s-]*{_RUPEES}\s*[&/]\s*{_RUPEES}{_PER_SHARE}"
)
# "INTDIV- RS 9 SPLDV RS 18" has only a space between them, after the first amount.
_BETWEEN_DIVIDENDS_RE = re.compile(rf"(?:\s*[&/+,]\s*|(?<=[\dH])\s+)(?={_DIVIDEND})")


@dataclass(frozen=True, slots=True)
class DividendRow:
    symbol: str
    ex_date: date | None
    record_date: date | None
    raw_purpose: str


def is_dividend_purpose(purpose: str) -> bool:
    """True when NSE's words name a dividend, unless they give it only as a percentage."""
    text = purpose.upper()
    if _IS_DIVIDEND_RE.search(text) is None:
        return False
    return "%" not in text or re.search(_RUPEES, text) is not None


def dividend_per_share(purpose: str) -> Decimal | None:
    """The rupees per share NSE's words give, or None unless every part of them is clear.

    Two dividends in one row are added up only when each has its own amount in rupees. A row that also
    names a bonus, a split or anything else has no clear amount.
    """
    text = purpose.upper().strip()
    together = _TWO_TOGETHER_RE.fullmatch(text)
    if together is not None:
        amounts = [Decimal(together[1]), Decimal(together[2])]
    else:
        parts = [_ONE_RE.fullmatch(part) for part in _BETWEEN_DIVIDENDS_RE.split(text)]
        amounts = [Decimal(part[1]) for part in parts if part is not None]
        if len(amounts) != len(parts):
            return None
    return sum(amounts, Decimal(0)) if all(amounts) else None


def all_interim(purpose: str) -> bool:
    """Whether NSE calls every dividend in the row interim. Only those need no shareholder vote."""
    text = purpose.upper()
    kinds = re.findall(_DIVIDEND, text)
    return (
        bool(kinds)
        and all(kind.startswith(("INT", "NT")) for kind in kinds)
        and re.search("FIN|ANN|SP", text) is None
    )


def dividend_files_read(conn: sqlite3.Connection) -> set[str]:
    """The days whose daily file was read in full for dividends."""
    return {
        str(row["file_date"])
        for row in conn.execute("SELECT file_date FROM dividend_announcement_files")
    }


def _better_isin(new: str, saved: str) -> str:
    """SQL for whether the ISIN in row `new` should replace the one in row `saved`.

    The ISIN a holder had is the one just before the ex-date, as a split can change it before the
    dividend or on the same day. So the latest file before the ex-date wins, then the earliest after.
    """
    ex_date = f"COALESCE({saved}.ex_date, {saved}.record_date)"
    return f"""
        {new}.isin IS NOT NULL AND (
            {saved}.isin IS NULL
            OR CASE WHEN {new}.isin_file_date < {ex_date}
                THEN {saved}.isin_file_date >= {ex_date}
                    OR {new}.isin_file_date >= {saved}.isin_file_date
                ELSE {new}.isin_file_date < {saved}.isin_file_date
                    AND {saved}.isin_file_date >= {ex_date}
            END
        )
    """


_LISTED_AGAIN_BETTER_ISIN = _better_isin("excluded", "dividend_announcements")
_UNDATED_BETTER_ISIN = _better_isin("undated", "dated")
_SAME_BUT_DATED = """
    dated.symbol = undated.symbol AND dated.raw_purpose = undated.raw_purpose
    AND dated.record_date = undated.record_date AND dated.ex_date IS NOT NULL
    AND undated.ex_date IS NULL
"""


def store_dividend_rows(
    conn: sqlite3.Connection,
    rows: Iterable[DividendRow],
    *,
    file_date: date,
    isins: Mapping[str, frozenset[str]],
    source_file: str,
    source_url: str,
    read_in_full: bool,
) -> int:
    """Save one daily file's dividends. Files can come in any order.

    `isins` has the ISINs each symbol had that day. A file that wasn't `read_in_full` isn't noted as
    read, as a dividend missing from it may still be on. Returns how many dividends it lists.
    """
    day = file_date.isoformat()
    # NSE repeats a dividend for each series of the share, such as EQ and BE.
    # A dict, not a set, so they are saved in NSE's order.
    unique = dict.fromkeys(
        (row.symbol, row.raw_purpose.upper(), row.ex_date, row.record_date) for row in rows
    )
    with write_tx(conn):
        for symbol, purpose, ex_date, record_date in unique:
            amount = dividend_per_share(purpose)
            found = isins.get(symbol, frozenset())
            isin = next(iter(found)) if len(found) == 1 else None
            conn.execute(
                f"""
                INSERT INTO dividend_announcements (
                    symbol, isin, isin_file_date, ex_date, record_date, raw_purpose,
                    amount_per_share, first_file_date, last_file_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (symbol, raw_purpose, COALESCE(ex_date, 'record ' || record_date))
                DO UPDATE SET
                    isin = CASE WHEN {_LISTED_AGAIN_BETTER_ISIN}
                        THEN excluded.isin ELSE isin END,
                    isin_file_date = CASE WHEN {_LISTED_AGAIN_BETTER_ISIN}
                        THEN excluded.isin_file_date ELSE isin_file_date END,
                    record_date = CASE WHEN excluded.last_file_date >= last_file_date
                        THEN COALESCE(excluded.record_date, record_date)
                        ELSE COALESCE(record_date, excluded.record_date) END,
                    amount_per_share = excluded.amount_per_share,
                    first_file_date = min(first_file_date, excluded.first_file_date),
                    last_file_date = max(last_file_date, excluded.last_file_date)
                """,
                (
                    symbol,
                    isin,
                    day if isin else None,
                    ex_date.isoformat() if ex_date else None,
                    record_date.isoformat() if record_date else None,
                    purpose,
                    str(amount) if amount is not None else None,
                    day,
                    day,
                ),
            )
        # Once a file gives the ex-date, the row that had only the record date is the same dividend.
        conn.execute(
            f"""
            UPDATE dividend_announcements AS dated SET
                first_file_date = min(dated.first_file_date, undated.first_file_date),
                last_file_date = max(dated.last_file_date, undated.last_file_date),
                isin = CASE WHEN {_UNDATED_BETTER_ISIN} THEN undated.isin ELSE dated.isin END,
                isin_file_date = CASE WHEN {_UNDATED_BETTER_ISIN}
                    THEN undated.isin_file_date ELSE dated.isin_file_date END
            FROM dividend_announcements AS undated WHERE {_SAME_BUT_DATED}
            """
        )
        conn.execute(
            f"""
            DELETE FROM dividend_announcements AS undated
            WHERE EXISTS (SELECT 1 FROM dividend_announcements AS dated WHERE {_SAME_BUT_DATED})
            """
        )
        if read_in_full:
            conn.execute(
                "INSERT OR REPLACE INTO dividend_announcement_files "
                "(file_date, source_file, source_url, fetched_at) VALUES (?, ?, ?, ?)",
                (day, source_file, source_url, datetime.now(UTC).isoformat()),
            )
    return len({(symbol, purpose, ex or record) for symbol, purpose, ex, record in unique})
