"""What a custom asset is, when its owner says so: a property or an ESOP. Kept in its metadata."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping

ASSET_TYPE_KEY = "asset_type"
PROPERTY = "property"
ESOP = "esop"
ASSET_TYPE_LABELS = {PROPERTY: "Property", ESOP: "ESOPs"}


def asset_type_of(kind: str, metadata: Mapping[str, object]) -> str | None:
    saved = metadata.get(ASSET_TYPE_KEY)
    return saved if kind == "custom" and isinstance(saved, str) and saved in ASSET_TYPE_LABELS else None


def clean_asset_type(raw: str | None, kind: str) -> str | None:
    """The answer from a form. Raises ValueError for one that doesn't fit."""
    text = str(raw or "").strip().lower()
    if not text:
        return None
    if text not in ASSET_TYPE_LABELS:
        raise ValueError(f"Unknown asset type '{raw}'. Use one of: {', '.join(ASSET_TYPE_LABELS)}.")
    if kind != "custom":
        raise ValueError("An asset type is only for custom assets.")
    return text


def save_asset_type(conn: sqlite3.Connection, instrument_id: int, asset_type: str) -> None:
    """Mark a saved custom asset. One already marked as something else is left alone, with an error."""
    row = conn.execute("SELECT kind, metadata FROM instruments WHERE id = ?", (instrument_id,)).fetchone()
    metadata = json.loads(row["metadata"] or "{}")
    saved = asset_type_of(row["kind"], metadata)
    if saved == asset_type:
        return
    if saved is not None:
        raise ValueError(
            f"An asset with this name is already saved under {ASSET_TYPE_LABELS[saved]}. Use another name."
        )
    metadata[ASSET_TYPE_KEY] = asset_type
    conn.execute(
        "UPDATE instruments SET metadata = ? WHERE id = ?",
        (json.dumps(metadata, sort_keys=True), instrument_id),
    )
