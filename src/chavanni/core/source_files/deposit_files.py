"""The files that saved US broker deposits came from.

A deposit names its file and nothing else, so the file is found by that name and then proved by its
content: every deposit saved from it must be a row in it. Which original it is, is kept in
`bank_meta`, by a key that says nothing about the file's name or owner.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Sequence

from chavanni.core.bank.schema import bank_schema_version, get_meta, set_meta
from chavanni.core.broker_deposits import BrokerDeposit, BrokerDepositsError, load_broker_deposits
from chavanni.core.db.connect import write_tx
from chavanni.core.ingest.models import IngestionError
from chavanni.core.source_files.clues import Clues, row_score
from chavanni.core.source_files.sheets import read_sheets

DEPOSIT_ORIGINALS_KEY = "deposit_originals"

# Owner, broker and file name.
Group = tuple[str, str, str]


def deposit_groups(conn: sqlite3.Connection) -> dict[Group, list[BrokerDeposit]]:
    """The saved deposits of each file; empty when the saved list can't be read."""
    groups: dict[Group, list[BrokerDeposit]] = defaultdict(list)
    try:
        for d in load_broker_deposits(conn):
            if d.source_file:
                groups[(d.owner_id, d.broker, d.source_file)].append(d)
    except BrokerDepositsError:
        return {}
    return dict(groups)


def deposit_key(conn: sqlite3.Connection, group: Group) -> str:
    """A name for the file that can be in a URL. The bank tables must exist."""
    secret = bytes.fromhex(get_meta(conn, "hash_key") or "")
    return hmac.new(secret, "\0".join(group).encode(), hashlib.sha256).hexdigest()[:32]


def kept_deposit_files(conn: sqlite3.Connection) -> dict[str, str]:
    """SHA-256 of the original, by `deposit_key`."""
    if not bank_schema_version(conn):
        return {}
    return dict(json.loads(get_meta(conn, DEPOSIT_ORIGINALS_KEY) or "{}"))


def remember_deposit_file(conn: sqlite3.Connection, group: Group, sha: str) -> None:
    with write_tx(conn):
        kept = kept_deposit_files(conn) | {deposit_key(conn, group): sha}
        set_meta(conn, DEPOSIT_ORIGINALS_KEY, json.dumps(kept))


def same_name(one: str, other: str) -> bool:
    # macOS may spell an accented letter in two code points.
    return unicodedata.normalize("NFC", one) == unicodedata.normalize("NFC", other)


def has_deposits(raw: bytes, deposits: Sequence[BrokerDeposit]) -> bool:
    """Whether each deposit is a row of its own, with its day and its dollars (or its rupees)."""
    try:
        rows = [row for sheet in read_sheets(raw).sheets for row in sheet.rows]
    except IngestionError:
        return False
    for d in deposits:
        clues = Clues(d.paid_on, (d.usd if d.usd is not None else d.amount_inr,))
        found = next((i for i, row in enumerate(rows) if row_score(row, clues)), None)
        if found is None:
            return False
        rows.pop(found)
    return bool(deposits)
