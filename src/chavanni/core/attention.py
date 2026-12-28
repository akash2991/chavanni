"""What needs someone to act: figures with something missing, old sources, and money that doesn't
match. Items waiting for an answer in the Inbox aren't here; the Inbox counts those itself."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.risk_notes import RiskNote
from chavanni.core.bank.categories import NEEDS_REVIEW
from chavanni.core.bank.open_groups import open_groups, standings
from chavanni.core.bank.periods import gaps
from chavanni.core.bank.summary import BankSnapshot, account_loops
from chavanni.core.ledger.cash import FIXED_DEPOSIT_KIND, is_summary_deposit
from chavanni.core.ledger.fixed_deposits import deposit_terms
from chavanni.core.ledger.models import ZERO, HoldingSummary, Ledger, ReplayResult

MATURES_WITHIN_DAYS = 90


@dataclass(frozen=True, slots=True)
class AttentionItem:
    key: str
    text: str
    link_label: str
    link_path: str
    detail: str | None = None
    amount: Decimal | None = None
    # Set for one of the overview's notes, which can be dismissed or snoozed.
    note_key: str | None = None


def is_action(note: RiskNote) -> bool:
    """A note about data that doesn't match. The others are only worth knowing."""
    return note.link_path.startswith("/reconcile")


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def figure_items(
    *, no_price: int, no_rate: int, no_cost: int, stale: Iterable[tuple[str, str]], notes: Iterable[RiskNote]
) -> list[AttentionItem]:
    """What the figures on Summary are missing. `stale` has each old source's kind and name."""
    items = []

    def add(key: str, text: str, label: str, path: str, names: Iterable[str] = ()) -> None:
        items.append(AttentionItem(key, text, label, path, ", ".join(names) or None))

    if no_price > 0:
        held = _count(no_price, "holding has", "holdings have")
        add("price", f"{held} no price, so net worth leaves them out", "Fix prices", "/health")
    if no_rate > 0:
        held = _count(no_rate, "holding needs", "holdings need")
        add("rate", f"{held} an exchange rate", "Add the rate", "/health")
    if no_cost > 0:
        held = _count(no_cost, "holding has", "holdings have")
        add("cost", f"{held} no known cost, so gain leaves them out", "Add costs", "/health")
    old = list(stale)
    if feeds := [name for kind, name in old if kind.startswith("sync-")]:
        add("feeds", "Prices are out of date", "Open sync", "/settings?tab=system", feeds)
    if files := [name for kind, name in old if not kind.startswith("sync-")]:
        add("statements", "Statements are out of date", "Open Import & export", "/files?tab=import", files)
    items += [
        AttentionItem(n.note_key, n.title, n.link_label, n.link_path, n.body, note_key=n.note_key)
        for n in notes
        if is_action(n)
    ]
    return items


def wallet_items(ledger: Ledger, pan: str | None) -> list[AttentionItem]:
    items = [
        AttentionItem(
            f"us-wallet-{w.instrument_id}-{ledger.pans[w.owner_pan].pan_id}",
            f"The US wallet of {ledger.pans[w.owner_pan].label} isn't complete, so net worth leaves it out",
            "Open US stocks", "/holdings?bucket=us_stocks", " ".join(w.problems) or None,
        )
        for w in ledger.us_wallets
        if not w.counted and pan in (None, w.owner_pan)
    ]
    if ledger.us_wallet_errors:
        items.append(
            AttentionItem(
                "us-deposits", "The saved list of deposits to US brokers can't be read",
                "Open US stocks", "/holdings?bucket=us_stocks", " ".join(ledger.us_wallet_errors),
            )
        )
    return items


def bank_items(
    conn: sqlite3.Connection, snapshot: BankSnapshot, today: date, owner_id: str | None
) -> list[AttentionItem]:
    items = []
    book = snapshot.book
    scoped = [i for i in snapshot.reconciliation.items if owner_id in (None, i.owner_id)]
    if to_look_at := standings(scoped, open_groups(scoped))[""].to_look_at:
        things = _count(to_look_at, "thing doesn't", "things don't")
        text = f"{things} match between your bank and investments"
        items.append(AttentionItem("bank", text, "See them", "/reconcile?view=bank"))
    accounts = [a for a in book.accounts if owner_id in (None, a.owner_id)]
    ids = {a.id for a in accounts}
    broken = {x.account.label for x in account_loops(conn, book) if x.account.id in ids and not x.closes}
    if broken:
        text = f"The balances of {_count(len(broken), 'bank account', 'bank accounts')} don't add up"
        items.append(AttentionItem("bank-balances", text, "Open Bank", "/bank", ", ".join(sorted(broken))))
    short = [
        a.label for a in accounts
        if gaps([c for c in book.coverage if c.account_id == a.id], today)
    ]
    if short:
        text = f"{_count(len(short), 'bank account is', 'bank accounts are')} missing statements"
        items.append(AttentionItem("bank-statements", text, "See which dates", "/bank", ", ".join(short)))
    if unsorted := sum(t.category == NEEDS_REVIEW and t.account.id in ids for t in book.txns):
        text = f"{_count(unsorted, 'bank payment has', 'bank payments have')} no category"
        items.append(AttentionItem("bank-categories", text, "Choose categories", "/bank"))
    return items


def deposit_items(
    ledger: Ledger, replay: ReplayResult, holdings: Sequence[HoldingSummary], pan: str | None
) -> tuple[list[AttentionItem], int]:
    """Fixed deposits due soon, soonest first, and how many have no maturity date saved."""
    names = {h.instrument_id: h.name for h in holdings if h.kind == FIXED_DEPOSIT_KIND}
    due: list[tuple[int, AttentionItem]] = []
    undated = 0
    for (account_id, instrument_id), state in replay.cash_balances.items():
        if instrument_id not in names or state.balance <= ZERO or pan not in (None, state.owner_pan):
            continue
        inst = ledger.instruments[instrument_id]
        summary = is_summary_deposit(inst.kind, inst.metadata)
        terms = state.fd_summary_terms if summary else deposit_terms(inst.metadata)
        if not terms.get("maturity_date"):
            undated += 1
            continue
        matures = date.fromisoformat(terms["maturity_date"])
        days = (matures - ledger.as_of).days
        if days > MATURES_WITHIN_DAYS:
            continue
        day = f"{matures.day} {matures:%b %Y}"
        when = (
            f"matured on {day}" if days < 0
            else "matures today" if days == 0
            else f"matures on {day}, in {_count(days, 'day', 'days')}"
        )
        # What the bank says it will pay, or today's balance when that isn't known.
        projected = terms.get("projected_maturity_value")
        due.append((days, AttentionItem(
            f"fd-{instrument_id}-{account_id}", f"{names[instrument_id]} {when}", "Open deposit",
            f"/holdings?instrument={instrument_id}", amount=Decimal(projected) if projected else state.balance,
        )))
    return [item for _days, item in sorted(due, key=lambda d: d[0])], undated

