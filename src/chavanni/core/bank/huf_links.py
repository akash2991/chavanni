"""Give a HUF's bank accounts to the PAN added for it, when a person says they are the same.

Before that a HUF with a bank account is an owner of its own (`huf:<name>`), as a PAN is never made
up. Linking changes only whose rows they are: the accounts stay marked as a HUF's, so family
matching still keeps a HUF apart from the person of the same name.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from chavanni.core.bank.narration import payee_key
from chavanni.core.bank.schema import (
    bank_schema_version,
    bump_revision,
    ensure_bank_schema,
    now_text,
)
from chavanni.core.bank.store import HUF, OTHER, is_huf_pan
from chavanni.core.db.connect import write_tx


class HufLinkError(ValueError):
    """Why a link can't be made or undone, in words for the person."""


@dataclass(frozen=True, slots=True)
class PanChoice:
    pan_id: str
    label: str


@dataclass(slots=True)
class UnlinkedOwner:
    """An account holder without a PAN here; for a HUF, with the PANs that may be its own."""

    id: str
    label: str
    is_huf: bool
    matches: list[PanChoice] = field(default_factory=list)


def _words(name: str) -> set[str]:
    return set(payee_key(name).split()) - {"HUF"}


def unlinked_owners(conn: sqlite3.Connection) -> list[UnlinkedOwner]:
    if bank_schema_version(conn) == 0:
        return []
    ensure_bank_schema(conn)
    linked = {r[0] for r in conn.execute("SELECT pan_id FROM bank_huf_links")}
    hufs = [
        PanChoice(str(r[1]), str(r[2]))
        for r in conn.execute("SELECT pan, pan_id, label FROM pans ORDER BY label")
        if is_huf_pan(r[0]) and r[1] not in linked
    ]
    return [
        UnlinkedOwner(
            r[0], r[1], r[2] == HUF,
            # Only offered, never linked: the label may be the HUF's first name alone.
            [p for p in hufs if _words(p.label) and _words(p.label) <= _words(r[1])] if r[2] == HUF else [],
        )
        for r in conn.execute(
            "SELECT owner_id, min(owner_label), owner_kind FROM bank_accounts "
            "WHERE owner_kind IN (?, ?) AND owner_id NOT IN (SELECT pan_id FROM pans) "
            "GROUP BY owner_id ORDER BY 2", (HUF, OTHER),
        )
    ]


def linked_hufs(conn: sqlite3.Connection) -> dict[str, str]:
    """`pan_id` to the HUF's name on its bank statements."""
    if bank_schema_version(conn) == 0:
        return {}
    ensure_bank_schema(conn)
    return {r[0]: r[1] for r in conn.execute("SELECT pan_id, huf_label FROM bank_huf_links")}


def link_huf(conn: sqlite3.Connection, huf_id: str, pan_id: str) -> None:
    """Move everything saved for the HUF to the person, in one transaction."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        huf = conn.execute(
            "SELECT owner_label FROM bank_accounts WHERE owner_id = ? AND owner_kind = ? ORDER BY id",
            (huf_id, HUF),
        ).fetchone()
        person = conn.execute("SELECT pan, label FROM pans WHERE pan_id = ?", (pan_id,)).fetchone()
        if huf is None or person is None or huf_id == pan_id:
            raise HufLinkError("This HUF or PAN isn't there any more. Reload the page.")
        if not is_huf_pan(person[0]):
            raise HufLinkError("This PAN isn't a HUF's: the 4th letter of a HUF's PAN is H.")
        if conn.execute("SELECT 1 FROM bank_huf_links WHERE pan_id = ?", (pan_id,)).fetchone():
            raise HufLinkError("This PAN is already linked to another HUF. Undo that first.")
        names = [r[0] for r in conn.execute("SELECT name FROM bank_names WHERE owner_id = ?", (pan_id,))]
        conn.execute(
            "INSERT INTO bank_huf_links (huf_id, huf_label, pan_id, own_names, created_at) "
            "VALUES (?, ?, ?, ?, ?)", (huf_id, huf[0], pan_id, json.dumps(names), now_text()),
        )
        conn.execute(
            "UPDATE bank_accounts SET owner_id = ?, owner_label = ? WHERE owner_id = ? AND owner_kind = ?",
            (pan_id, person[1], huf_id, HUF),
        )
        conn.execute("UPDATE bank_names SET owner_id = ? WHERE owner_id = ?", (pan_id, huf_id))
        _move_rent_rules(conn, huf_id, pan_id)
        bump_revision(conn)


def _move_rent_rules(conn: sqlite3.Connection, old_id: str, new_id: str) -> None:
    for column in ("payer_id", "receiver_id"):
        conn.execute(
            f"UPDATE OR REPLACE bank_family_rent_rules SET {column} = ? WHERE {column} = ?", (new_id, old_id)
        )


def unlink_huf(conn: sqlite3.Connection, pan_id: str) -> None:
    """Undo `link_huf`. Accounts, names and rent rules added since then go to the HUF too: they are its own."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        link = conn.execute(
            "SELECT huf_id, huf_label, own_names FROM bank_huf_links WHERE pan_id = ?", (pan_id,)
        ).fetchone()
        if link is None:
            raise HufLinkError("This PAN isn't linked to a HUF's bank accounts.")
        conn.execute(
            "UPDATE bank_accounts SET owner_id = ?, owner_label = ? WHERE owner_id = ? AND owner_kind = ?",
            (link[0], link[1], pan_id, HUF),
        )
        own = set(json.loads(link[2]))
        conn.executemany(
            "UPDATE bank_names SET owner_id = ? WHERE name = ?",
            [
                (link[0], r[0])
                for r in conn.execute("SELECT name FROM bank_names WHERE owner_id = ?", (pan_id,)).fetchall()
                if r[0] not in own
            ],
        )
        _move_rent_rules(conn, pan_id, link[0])
        conn.execute("DELETE FROM bank_huf_links WHERE pan_id = ?", (pan_id,))
        bump_revision(conn)
