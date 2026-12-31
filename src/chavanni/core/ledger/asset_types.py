"""What a custom asset is, when its owner says so: a property, an ESOP, a PMS or cash in
hand. Kept in its metadata. A deposit can be a property too: money lent to a builder at a fixed return."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Mapping

from chavanni.core.ledger.cash import FIXED_DEPOSIT_KIND

ASSET_TYPE_KEY = "asset_type"
# Who runs a PMS account, as its owner names them.
MANAGER_KEY = "pms_manager"
MANAGER_MAX = 80
PROPERTY = "property"
ESOP = "esop"
PMS = "pms"
CASH = "cash"
ASSET_TYPE_LABELS = {PROPERTY: "Property", ESOP: "ESOPs", PMS: "PMS", CASH: "Cash in hand"}


def _choices(kind: str) -> Collection[str]:
    if kind == "custom":
        return ASSET_TYPE_LABELS
    return (PROPERTY,) if kind == FIXED_DEPOSIT_KIND else ()


def asset_type_of(kind: str, metadata: object) -> str | None:
    """None too for saved metadata that isn't an object."""
    saved = metadata.get(ASSET_TYPE_KEY) if isinstance(metadata, Mapping) else None
    return saved if isinstance(saved, str) and saved in _choices(kind) else None


def manager_of(kind: str, metadata: Mapping[str, object]) -> str | None:
    """The company that runs a PMS account. None when nobody has named it."""
    if asset_type_of(kind, metadata) != PMS:
        return None
    saved = metadata.get(MANAGER_KEY)
    return saved if isinstance(saved, str) and saved else None


def clean_asset_type(raw: str | None, kind: str) -> str | None:
    """The answer from a form. Raises ValueError for one that doesn't fit."""
    text = str(raw or "").strip().lower()
    if not text:
        return None
    if text not in ASSET_TYPE_LABELS:
        raise ValueError(f"Unknown asset type '{raw}'. Use one of: {', '.join(ASSET_TYPE_LABELS)}.")
    if text not in _choices(kind):
        raise ValueError(
            "A fixed deposit can only be marked as a property."
            if kind == FIXED_DEPOSIT_KIND
            else "An asset type is only for custom assets."
        )
    return text


def _saved(conn: sqlite3.Connection, instrument_id: int) -> tuple[str, dict[str, object]]:
    row = conn.execute("SELECT kind, metadata FROM instruments WHERE id = ?", (instrument_id,)).fetchone()
    if row is None:
        raise LookupError("This asset isn't in your records.")
    metadata = json.loads(row["metadata"] or "{}")
    return str(row["kind"]), metadata if isinstance(metadata, dict) else {}


def _store(conn: sqlite3.Connection, instrument_id: int, metadata: Mapping[str, object]) -> None:
    conn.execute(
        "UPDATE instruments SET metadata = ? WHERE id = ?",
        (json.dumps(metadata, sort_keys=True), instrument_id),
    )


def save_asset_type(conn: sqlite3.Connection, instrument_id: int, asset_type: str) -> None:
    """Mark a saved custom asset. One already marked as something else is left alone, with an error."""
    kind, metadata = _saved(conn, instrument_id)
    saved = asset_type_of(kind, metadata)
    if saved == asset_type:
        return
    if saved is not None:
        raise ValueError(
            f"An asset with this name is already saved under {ASSET_TYPE_LABELS[saved]}. Use another name."
        )
    _store(conn, instrument_id, {**metadata, ASSET_TYPE_KEY: asset_type})


def change_asset_type(
    conn: sqlite3.Connection, instrument_id: int, asset_type: str | None, manager: str | None = None
) -> None:
    """Say what a saved custom asset or deposit is, whatever it was before. None makes it a plain one."""
    kind, metadata = _saved(conn, instrument_id)
    if not _choices(kind):
        raise ValueError("An asset type is only for custom assets.")
    chosen = clean_asset_type(asset_type, kind)
    name = " ".join((manager or "").split())
    if name and chosen != PMS:
        raise ValueError("Only a PMS has a portfolio manager.")
    if len(name) > MANAGER_MAX:
        raise ValueError(f"The manager's name can't be longer than {MANAGER_MAX} letters.")
    kept = {k: v for k, v in metadata.items() if k not in (ASSET_TYPE_KEY, MANAGER_KEY)}
    if chosen:
        kept[ASSET_TYPE_KEY] = chosen
    if name:
        kept[MANAGER_KEY] = name
    _store(conn, instrument_id, kept)
