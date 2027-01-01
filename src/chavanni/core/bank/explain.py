"""Why was this payment made? The answer in plain words, and where the row came from.

It only words what the book and the reconciliation already decided; it never matches anything
itself. When nothing explains a payment it says so, and what would.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank import reconcile as rec
from chavanni.core.bank.book import Txn, friend_balances
from chavanni.core.bank.search import Hit
from chavanni.core.bank.shares import Share, shares
from chavanni.core.bank.summary import BankSnapshot
from chavanni.core.broker_deposits import BrokerDepositsError, load_broker_deposits
from chavanni.core.ledger.models import Ledger, LedgerEvent
from chavanni.core.number_format import format_inr
from chavanni.core.rounding import to_paisa
from chavanni.core.source_files.deposit_files import deposit_key

# What a person can do next, and the screen that does it.
CHOOSE_CATEGORY = "category"
LINK = "link"
ADD_STATEMENT = "statement"

_METHODS = {
    "upi": "UPI", "neft": "NEFT", "imps": "IMPS", "rtgs": "RTGS", "transfer": "Bank transfer",
    "ach": "Automatic debit or credit (NACH)",
}
_UNRECOGNISED = "Not recognised"


@dataclass(frozen=True, slots=True)
class PaidFor:
    """One investment record on the other side of a payment."""

    name: str
    day: date
    amount: Decimal
    units: Decimal | None = None
    usd: Decimal | None = None
    instrument_id: int | None = None


@dataclass(frozen=True, slots=True)
class Todo:
    action: str
    text: str


@dataclass(slots=True)
class Answer:
    # False when nothing explains it yet.
    found: bool
    title: str
    detail: str = ""
    paid_for: list[PaidFor] = field(default_factory=list)
    todo: list[Todo] = field(default_factory=list)
    # The payments and records this one can't be told apart from, itself included.
    share: Share | None = None


@dataclass(frozen=True, slots=True)
class Source:
    file_name: str
    period_from: str | None = None
    period_to: str | None = None
    row: int | None = None
    # Opens the original (`source_files/refs.py`).
    file_id: str | None = None


def method(t: Txn) -> str | None:
    """How it was paid, when the bank's text says so."""
    if "CHQ" in t.narration.upper() or "CHEQUE" in t.narration.upper():
        return "Cheque"
    return _METHODS.get(t.party.how)


class Explainer:
    def __init__(self, conn: sqlite3.Connection, ledger: Ledger, snapshot: BankSnapshot) -> None:
        self.conn = conn
        self.ledger = ledger
        self.snapshot = snapshot
        self.by_id = snapshot.book.by_id()
        self.items: dict[int, rec.Item] = {
            t.id: i for i in snapshot.reconciliation.items for p in i.payments for t in p.txns
        }
        self.labels = {c.key: c.label for c in cat.CATEGORIES}

    def owner(self, owner_id: str | None) -> str:
        names = {a.owner_id: a.owner_label for a in self.snapshot.book.accounts}
        names.update(self.snapshot.book.family.labels)
        return names.get(owner_id or "", "a family member")

    # --- Why ---

    def answer(self, hit: Hit) -> Answer:
        if hit.txn is not None:
            return self._payment(hit.txn)
        assert hit.item is not None and hit.movement is not None
        return self._record(hit.item, hit.movement)

    def _payment(self, t: Txn) -> Answer:
        item = self.items.get(t.id)
        if item is not None and item.status in (rec.MATCHED, rec.MATCHED_FAMILY):
            return self._investment(t, item)
        if t.parts:
            names = " and ".join(f"{self.labels[p.category]}, {format_inr(p.amount, 2)}" for p in t.parts)
            return Answer(True, f"Split into {len(t.parts)} parts", f"You said what each part is: {names}.")
        if t.category == cat.FAMILY:
            return self._family(t)
        if t.category == cat.REVERSED:
            return self._reversed(t)
        if t.category in cat.FRIEND_LOANS:
            return self._loan(t)
        if t.category == cat.LOAN_REPAYMENT:
            return Answer(True, self.labels[t.category], f"{t.reason}. How much of it is interest isn't known from the bank.")
        if item is not None:
            return self._unmatched(t, item)
        if t.category == cat.NEEDS_REVIEW or (t.source == "auto" and t.reason.startswith(_UNRECOGNISED)):
            return self._unknown(t)
        return Answer(True, self.labels.get(t.category, t.category), t.reason + ".")

    def _investment(self, t: Txn, item: rec.Item) -> Answer:
        owner = self.owner(item.owner_id)
        share = next(s for s in shares(item) if t.id in s.txn_ids)
        count = len(share.movements)
        these = "this investment" if count == 1 else f"these {count} investments"
        what = f"Paid for {these}" if t.debit else f"Money from {these}"
        if item.channel == cat.BROKER:
            what = f"Money added to {item.provider}" if t.debit else f"Money withdrawn from {item.provider}"
        elif item.channel == cat.US:
            what = f"Deposit to {item.provider}" if t.debit else f"Withdrawal from {item.provider}"
        elif item.channel == cat.DIVIDENDS:
            what = "Dividend"
        elif item.channel == cat.DEPOSITS:
            what = "Put into this deposit" if t.debit else "Money from this deposit"
        detail = [
            "You linked them." if item.source == "user" else "The amount and dates agree with your records."
        ]
        if item.status == rec.MATCHED_FAMILY:
            detail.append(f"It is {owner}'s investment, paid from another member's account.")
        if share.one_of:
            what = f"Paid for one of {these}" if t.debit else f"Money from one of {these}"
            detail.append(f"{count} payments are equal, and nothing says which belongs to which.")
        elif len(share.txn_ids) > 1:
            detail.append(f"{len(share.txn_ids)} bank payments together belong to {'it' if count == 1 else 'them'}.")
        return Answer(
            True, what, " ".join(detail), [self._paid_for(m) for m in share.movements],
            share=share if len(share.txn_ids) > 1 else None,
        )

    def _paid_for(self, m: rec.Movement) -> PaidFor:
        events = self._events_of(m)
        units = {e.quantity for e in events}
        # Money held as an amount has no units to show.
        plain = m.channel == cat.MUTUAL_FUNDS and len(units) == 1
        ids = {e.instrument_id for e in events}
        return PaidFor(
            m.name, m.day, m.amount, units.pop() if plain else None, m.usd,
            ids.pop() if len(ids) == 1 else None,
        )

    def _events_of(self, m: rec.Movement) -> list[LedgerEvent]:
        """The transactions behind a record; equal ones on one day can't be told apart."""
        if m.channel in (cat.US, cat.BROKER):
            return []
        kinds = {
            cat.DIVIDENDS: ("DIVIDEND",),
        }.get(m.channel, ("BUY",) if m.direction == cat.OUT else ("SELL",))
        found = []
        for ev in self.ledger.events:
            if ev.trade_date != m.day or ev.event_type not in kinds:
                continue
            inst = self.ledger.instruments.get(ev.instrument_id)
            account = self.ledger.accounts.get(ev.account_id)
            pan = self.ledger.pans.get(account.owner_pan) if account and account.owner_pan else None
            if inst is None or inst.name != m.name or pan is None or str(pan.pan_id) != m.owner_id:
                continue
            if m.amount in {to_paisa(ev.amount), to_paisa(ev.amount + ev.fees), to_paisa(ev.amount - ev.fees)}:
                found.append(ev)
        return found

    def _family(self, t: Txn) -> Answer:
        who = self.owner(t.other_owner)
        title = f"Moved to {who}" if t.debit else f"Moved from {who}"
        pair = self.by_id.get(t.pair_id or 0)
        if pair is not None:
            verb = "It reached" if t.debit else "It left"
            return Answer(
                True, title,
                f"{verb} {self.owner(pair.account.owner_id)}'s {pair.account.label} on "
                f"{pair.posted:%d %b %Y}. It isn't spending or income for the family.",
            )
        if t.other_owner is None:
            return Answer(True, "Transfer within the family", t.reason + ".")
        return Answer(
            True, title, f"{t.reason}.",
            todo=[Todo(ADD_STATEMENT, f"Add {who}'s bank statement for {t.posted:%b %Y} to see the other side.")],
        )

    def _reversed(self, t: Txn) -> Answer:
        pair = self.by_id.get(t.pair_id or 0)
        if pair is None:
            return Answer(True, self.labels[cat.REVERSED], t.reason + ".")
        if t.debit:
            return Answer(True, "This payment came back", f"The same amount returned on {pair.posted:%d %b %Y}.")
        return Answer(True, "A payment that came back", f"It was first paid on {pair.posted:%d %b %Y}.")

    def _loan(self, t: Txn) -> Answer:
        title = self.labels.get(t.category, t.category)
        for f in friend_balances(self.snapshot.book):
            if t.id in f.txn_ids:
                open_now = f.open_balance
                state = (
                    "Nothing is left to return." if not open_now
                    else f"That is {format_inr(abs(open_now), 2)} {'less' if open_now > 0 else 'more'}, so it counts as settled."
                    if f.settled
                    else f"{format_inr(open_now, 2)} is still to come back." if open_now > 0
                    else f"You owe {format_inr(-open_now, 2)}."
                )
                said = f" You said it is part of the loan to {f.name}." if t.id in self.snapshot.book.friend_rows else ""
                cash = f", {format_inr(f.returned_cash, 2)} of it in cash as you said" if f.cash else ""
                return Answer(
                    True, title,
                    f"{t.reason}.{said} In all, {format_inr(f.lent, 2)} was lent and "
                    f"{format_inr(f.returned, 2)} came back{cash}. {state}",
                )
        return Answer(True, title, f"{t.reason}. The bank doesn't name anyone. Say who it was for in Loans.")

    def _unmatched(self, t: Txn, item: rec.Item) -> Answer:
        todo = [Todo(LINK, "Link it to an investment, or see what is open, in Reconcile.")]
        if item.status == rec.NOT_CHECKABLE:
            todo = [
                Todo(ADD_STATEMENT, f"Add {self.owner(item.owner_id)}'s {item.provider} funds statement for {t.posted:%b %Y}.")
            ]
        return Answer(
            False, "It looks like an investment, but no record is matched with it",
            f"{t.reason}. {item.why}".strip(), todo=todo,
        )

    def _unknown(self, t: Txn) -> Answer:
        todo = [Todo(CHOOSE_CATEGORY, "Choose a category if you know what it was for.")]
        linkable = any(
            t.id in i.candidate_txns for i in self.snapshot.reconciliation.items
        )
        todo.append(
            Todo(
                LINK, "An investment record has this amount near this date. Link it in Reconcile."
                if linkable else "If it paid for an investment, link it in Reconcile.",
            )
        )
        todo.append(
            Todo(ADD_STATEMENT, "If it went to or came from another account of yours, add that account's statement.")
        )
        return Answer(False, "No reason found yet", f"{t.reason}.", todo=todo)

    def _record(self, item: rec.Item, m: rec.Movement) -> Answer:
        who = self.owner(m.owner_id)
        title = "No bank payment is matched with this record"
        paid = [self._paid_for(m)]
        if item.status != rec.NOT_CHECKABLE:
            return Answer(False, title, item.why, paid, [Todo(LINK, "Link its bank payment in Reconcile.")])
        before, after = rec.WINDOWS.get((m.channel, m.direction), (5, 5))
        start, end = m.day - timedelta(days=before), m.day + timedelta(days=after)
        return Answer(
            False, title, item.why, paid,
            [Todo(ADD_STATEMENT, f"Missing: {who}'s bank statement for {start:%d %b %Y} to {end:%d %b %Y}.")],
        )

    # --- Where from ---

    def source(self, hit: Hit) -> Source | None:
        if hit.txn is not None:
            row = self.conn.execute(
                "SELECT s.file_name, s.period_from, s.period_to, t.source_row FROM bank_transactions t "
                "JOIN bank_statements s ON s.id = t.statement_id WHERE t.id = ?",
                (hit.txn.id,),
            ).fetchone()
            return Source(*row, file_id=f"txn-{hit.txn.id}") if row else None
        m = hit.movement
        if m is None:
            return None
        if m.channel == cat.BROKER:
            return self._broker_source(m)
        if m.channel == cat.US:
            return self._deposit_source(m)
        events = self._events_of(m)
        files = {e.import_file_id for e in events}
        if len(files) != 1 or (file_id := files.pop()) is None:
            return None
        row = self.conn.execute("SELECT filename FROM import_files WHERE id = ?", (file_id,)).fetchone()
        opens = f"event-{events[0].id}" if len(events) == 1 else f"import-{file_id}"
        return Source(row[0], file_id=opens) if row else None

    def _broker_source(self, m: rec.Movement) -> Source | None:
        rows = [
            r for r in self.conn.execute(
                "SELECT id, source_file, source_row, amount FROM bank_broker_transfers "
                "WHERE owner_id = ? AND broker = ? AND paid_on = ? AND direction = ?",
                (m.owner_id, m.provider, m.day.isoformat(), "in" if m.direction == cat.OUT else "out"),
            )
            if Decimal(r["amount"]) == m.amount
        ]
        if len({r["source_file"] for r in rows}) != 1:
            return None
        one = rows[0]
        return Source(
            one["source_file"], row=one["source_row"] if len(rows) == 1 else None, file_id=f"transfer-{one['id']}"
        )

    def _deposit_source(self, m: rec.Movement) -> Source | None:
        try:
            deposits = load_broker_deposits(self.conn)
        except BrokerDepositsError:
            return None
        files = {
            (d.owner_id, d.broker, d.source_file) for d in deposits
            if d.source_file and (d.owner_id, d.paid_on, to_paisa(d.amount_inr), d.usd) == (m.owner_id, m.day, m.amount, m.usd)
        }
        if len(files) != 1:
            return None
        group = files.pop()
        return Source(group[2], file_id=f"deposits-{deposit_key(self.conn, group)}")

