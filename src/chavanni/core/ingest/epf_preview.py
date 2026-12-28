"""What an EPFO passbook will add to the person's EPF balance, in words, before it is imported."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from collections import Counter
from decimal import Decimal

from chavanni.core.ingest.models import DiffEvent
from chavanni.core.ledger.epf_passbook import (
    OPENING,
    PASSBOOK_KEY,
    TRANSFER_IN,
    TRANSFER_OUT,
    PassbookRow,
    amounts_added,
    balance_before,
    passbook_detail,
    passbook_row,
)
from chavanni.core.number_format import format_inr

_ACTIVE = (
    "event_type != 'REVERSAL' AND NOT EXISTS (SELECT 1 FROM ledger_events rev "
    "WHERE rev.event_type = 'REVERSAL' AND rev.related_event_id = le.id)"
)


def account_has_uan(conn: sqlite3.Connection, account_id: int, uan: str) -> bool:
    """Whether a passbook of this UAN was already filed under the account."""
    return conn.execute(
        "SELECT 1 FROM ledger_events WHERE account_id = ? AND json_extract(detail, ?) = ? LIMIT 1",
        (account_id, f"$.{PASSBOOK_KEY}.uan", uan),
    ).fetchone() is not None


def passbook_preview(
    conn: sqlite3.Connection,
    book: dict[str, object],
    diffs: list[DiffEvent],
    account_id: int | None,
    pan: str | None,
) -> tuple[list[DiffEvent], list[str], list[str]]:
    """The rows with what each adds, then warnings, then routine notes."""
    warnings: list[str] = []
    notes: list[str] = []
    saved: list[PassbookRow] = []
    labels: dict[object, str] = {}
    printed = Counter(d.dedup_key for d in diffs)
    not_in_file: list[sqlite3.Row] = []
    for row in conn.execute(
        f"SELECT le.id, le.event_type, le.amount, le.detail, le.dedup_key FROM ledger_events le "
        f"WHERE le.account_id = ? AND {_ACTIVE} ORDER BY le.id",
        (account_id or 0,),
    ):
        detail = json.loads(row["detail"] or "{}")
        found = passbook_row(int(row["id"]), row["event_type"], Decimal(row["amount"]), detail)
        if found is None:
            continue
        saved.append(found)
        labels[found.key] = str(detail[PASSBOOK_KEY]["member_label"])
        if (found.member, found.fy) == (book["member"], book["fy"]):
            if printed[row["dedup_key"]] > 0:
                printed[row["dedup_key"]] -= 1
            else:
                not_in_file.append(row)
    new = [
        found
        for d in diffs
        if d.status == "new" and (found := passbook_row(("new", d.row_index), d.event_type, d.amount, d.event.detail))
    ]
    before, after = amounts_added(saved), amounts_added([*saved, *new])

    out: list[DiffEvent] = []
    for d in diffs:
        row = next((r for r in new if r.key == ("new", d.row_index)), None)
        detail = passbook_detail(d.event.detail) or {}
        if row is None or row.key not in after:
            out.append(d)
            continue
        adds, stated = after[row.key], format_inr(row.amount)
        source = detail.get("source_label") or "an earlier member ID"
        if row.role == OPENING and adds <= 0:
            reason = "Adds ₹0: passbooks already imported explain this balance."
        elif row.role == OPENING:
            reason = f"Adds {format_inr(adds)} of {stated} as an opening balance."
            if adds != row.amount or any(r.member == row.member for r in saved):
                explained = f"{format_inr(row.amount - adds)} of it is explained by passbooks already imported. "
            else:
                explained = ""
            warnings.append(
                f"{detail['member_label']} opens the year with {stated}. {explained}"
                f"The other {format_inr(adds)} has no passbook yet, so it is added as an opening balance: "
                "what you put in and what was interest isn't known. Import that member ID's earlier "
                "years to replace it."
            )
        elif row.role == TRANSFER_IN and adds <= 0:
            reason = f"Adds ₹0: this money is already counted under {source}."
        elif row.role == TRANSFER_IN:
            reason = f"Adds {format_inr(adds)} of {stated} as an opening balance."
            warnings.append(
                f"{format_inr(adds)} of the {stated} that came from {source} isn't in a passbook imported "
                "so far, so it is added as an opening balance. Import that member ID's passbooks to "
                "replace it."
            )
        elif row.role == TRANSFER_OUT:
            reason = "Adds ₹0: a transfer to another member ID of yours, not a withdrawal."
        else:
            reason = f"Adds {format_inr(adds)}, which the passbook doesn't list."
        out.append(dataclasses.replace(d, reason=reason))

    transfers = [r for r in new if r.role in (TRANSFER_IN, TRANSFER_OUT)]
    if transfers:
        notes.append(
            f"{len(transfers)} transfer{'s' if len(transfers) != 1 else ''} between member IDs "
            f"({format_inr(sum((r.amount for r in transfers), Decimal(0)))}) kept as printed. They are neither "
            "contributions nor withdrawals, so they don't change invested, returns or tax."
        )
    if any(r.role == TRANSFER_OUT for r in transfers):
        notes.append(
            "A transfer out stays in your EPF balance. If it was paid to your bank account instead, edit "
            "the row to a withdrawal after importing."
        )
    changed = {k: (v, after.get(k, v)) for k, v in before.items() if after.get(k, v) != v}
    for key, (was, now) in changed.items():
        notes.append(
            f"This file changes what a saved row of {labels[key]} adds: {format_inr(now)} instead of "
            f"{format_inr(was)}."
        )
    opening = next((r for r in (*new, *saved) if r.role == OPENING and (r.member, r.fy) == (book["member"], book["fy"])), None)
    known = balance_before(saved, str(book["member"]), int(str(book["fy"])))
    stated_opening = opening.amount if opening else Decimal(0)
    if known is not None and known > stated_opening:
        warnings.append(
            f"Saved rows of this member ID add up to {format_inr(known)} by the start of this year, but the "
            f"passbook opens with {format_inr(stated_opening)}. Check its earlier years."
        )
    if not_in_file:
        warnings.append(
            f"{len(not_in_file)} saved row{'s' if len(not_in_file) != 1 else ''} of this year "
            f"{'are' if len(not_in_file) != 1 else 'is'} not in this passbook any more: "
            + ", ".join(format_inr(Decimal(r["amount"])) for r in not_in_file)
            + ". They stay until you delete them."
        )
    if pan and (
        others := conn.execute(
            f"SELECT DISTINCT a.institution FROM ledger_events le JOIN accounts a ON a.id = le.account_id "
            f"JOIN instruments i ON i.id = le.instrument_id WHERE i.kind = 'epf' AND a.owner_pan = ? "
            f"AND a.status = 'active' AND a.id != ? AND {_ACTIVE}",
            (pan, account_id or 0),
        ).fetchall()
    ):
        warnings.append(
            f"This person has EPF in another account too ({', '.join(str(r[0]) for r in others)}). If it is the "
            "same money, delete one of them, or it is counted twice."
        )
    return out, warnings, notes
