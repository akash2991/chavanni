"""Transfers between family members: who sent what to whom, and whose statement is missing."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import BankBook, Txn
from chavanni.core.bank.periods import Period
from chavanni.core.bank.store import covers
from chavanni.core.bank.summary import bank_name, month_runs
from chavanni.core.ledger.models import ZERO


@dataclass(slots=True)
class MissingSide:
    """Transfers whose other side isn't in any saved statement."""

    owner_id: str
    # Months, as YYYY-MM.
    start: str
    end: str
    count: int
    amount: Decimal
    # The banks the seen side names.
    banks: tuple[str, ...]
    # This person's saved statements cover those days, so it went through another account.
    other_account: bool


@dataclass(slots=True)
class FamilyFlow:
    """Everything one member sent another. None when nobody said who it was."""

    from_owner: str | None
    to_owner: str | None
    amount: Decimal = ZERO
    count: int = 0
    unseen_amount: Decimal = ZERO
    unseen_count: int = 0
    missing: list[MissingSide] = field(default_factory=list)


def family_flows(book: BankBook, period: Period, owner_id: str | None = None) -> list[FamilyFlow]:
    """Largest first. A transfer with both sides seen counts once, on the day it left."""
    flows: dict[tuple[str | None, str | None], FamilyFlow] = {}
    unseen: dict[tuple[str | None, str | None], list[Txn]] = defaultdict(list)
    for t in book.txns:
        if t.category != cat.FAMILY or not period.has(t.day) or (t.pair_id is not None and t.credit):
            continue
        ends = (t.account.owner_id, t.other_owner) if t.debit else (t.other_owner, t.account.owner_id)
        if owner_id and owner_id not in ends:
            continue
        flow = flows.setdefault(ends, FamilyFlow(*ends))
        flow.amount += t.amount
        flow.count += 1
        if t.pair_id is None:
            flow.unseen_amount += t.amount
            flow.unseen_count += 1
            unseen[ends].append(t)
    for ends, txns in unseen.items():
        flows[ends].missing = _missing(book, txns)
    return sorted(flows.values(), key=lambda f: (-f.amount, str(f.from_owner), str(f.to_owner)))


def _missing(book: BankBook, txns: list[Txn]) -> list[MissingSide]:
    by_side: dict[tuple[str, bool], list[Txn]] = defaultdict(list)
    for t in txns:
        if t.other_owner:
            ids = {a.id for a in book.accounts if a.owner_id == t.other_owner}
            by_side[(t.other_owner, covers(book.coverage, ids, t.posted, t.posted))].append(t)
    found = []
    for (owner, covered), rows in by_side.items():
        months: dict[str, tuple[int, Decimal]] = {}
        for t in rows:
            count, amount = months.get(f"{t.posted:%Y-%m}", (0, ZERO))
            months[f"{t.posted:%Y-%m}"] = (count + 1, amount + t.amount)
        for run in month_runs(months):
            banks = {
                bank_name(t.party.bank) for t in rows if run.start <= f"{t.posted:%Y-%m}" <= run.end
            } - {None}
            found.append(
                MissingSide(
                    owner, run.start, run.end, run.count, run.amount, tuple(sorted(b for b in banks if b)), covered
                )
            )
    return sorted(found, key=lambda m: (m.other_account, m.start))
