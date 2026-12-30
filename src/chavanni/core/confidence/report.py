"""Everything rated together: how much money is at each level, and what to look at first.

No rupee is counted twice inside a total. Net worth counts what is held or owed today, once for each
person's part. Money moved counts each bank payment once: with its investment record, with its other
side in the family, or alone. The two are never added, because a payment for a fund is in both. Tax,
insurance and what repeats look at the same payments in another way, so they have only their own bars.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from chavanni.core.bank.insurance import find_payments, load_said, work_out
from chavanni.core.bank.insurance_papers import NOTES
from chavanni.core.bank.schema import bank_schema_version
from chavanni.core.bank.summary import BankSnapshot, account_loops, load_snapshot
from chavanni.core.clock import today_ist
from chavanni.core.confidence.evidence import Records, employers_by_year, load_records, tds_by_year
from chavanni.core.confidence.levels import AREAS, MONEY_MOVED, NET_WORTH, Level, Part, Rated
from chavanni.core.confidence.papers import rate_insurance, rate_recurring, rate_year, tax_payments
from chavanni.core.confidence.payments import Evidence, rate_payments
from chavanni.core.confidence.store import said_by_payment
from chavanni.core.confidence.worth import WorthInputs, rate_net_worth
from chavanni.core.ledger.engine import load_ledger, replay_lots
from chavanni.core.ledger.models import ZERO, Ledger, ReplayResult
from chavanni.core.tax_docs.compare import compare_year, own_figures
from chavanni.core.tax_docs.returns import tax_years
from chavanni.core.tax_docs.store import SavedDocument, load_documents


def rate_everything(
    conn: sqlite3.Connection,
    ledger: Ledger,
    replay: ReplayResult,
    bank: BankSnapshot | None,
    documents: list[SavedDocument],
    *,
    today: date,
    staleness: Mapping[str, int],
) -> list[Rated]:
    payments: list[Rated] = []
    rest: list[Rated] = []
    records, broken = Records(), set()
    if bank is not None:
        records = load_records(conn, ledger, bank.reconciliation.items)
        said_about, confirmed = load_said(conn), said_by_payment(conn, bank.book)
        by_id = bank.book.by_id()
        payments = rate_payments(conn, bank, Evidence(
            records, confirmed,
            {
                txn_id: p.premium.amount if p.premium and by_id[txn_id].debit else None
                for p in said_about.papers if p.source != NOTES for txn_id in p.payments if txn_id in by_id
            },
            tax_payments(documents), tds_by_year(documents), employers_by_year(documents),
        ))
        broken = {x.account.id for x in account_loops(conn, bank.book) if not x.closes}
        found = find_payments(conn, bank.book, today)
        rest += rate_insurance(work_out(bank.book, found, said_about, today))
        rest += rate_recurring(found, confirmed)
    pans = {info.pan_id: pan for pan, info in ledger.pans.items()}
    for year in tax_years(documents):
        own = own_figures(
            ledger, replay, bank, owner_id=year.owner.id, pan=pans.get(year.owner.id),
            assessment_year=year.assessment_year,
        )
        rest += rate_year(year, compare_year(year, documents, own))
    paid = {key: r for r in payments for key in r.records}
    worth = rate_net_worth(WorthInputs(ledger, replay, bank, broken, records.events, paid, today, staleness))
    return [*worth, *payments, *rest]


def rate_now(conn: sqlite3.Connection, staleness: Mapping[str, int]) -> tuple[list[Rated], dict[str, str]]:
    """The same from nothing but the database, for the command line; and everyone's id and name."""
    today = today_ist()
    ledger = load_ledger(conn, as_of=today)
    bank = load_snapshot(conn, ledger) if bank_schema_version(conn) else None
    documents = load_documents(conn)
    rated = rate_everything(
        conn, ledger, replay_lots(ledger), bank, documents, today=today, staleness=staleness
    )
    return rated, people_names(conn, bank, rated)


def people_names(conn: sqlite3.Connection, bank: BankSnapshot | None, rated: Iterable[Rated]) -> dict[str, str]:
    """Everyone with a PAN here, then whoever only a bank statement or a tax paper names."""
    names = {str(r[0]): str(r[1]) for r in conn.execute("SELECT pan_id, label FROM pans ORDER BY rowid")}
    others = bank.book.family.labels if bank else {}
    for r in rated:
        names.setdefault(r.owner_id, others.get(r.owner_id, "Another person"))
    return names


@dataclass(slots=True)
class Tally:
    """How many things and rupees are at each level."""

    counts: dict[Level, int] = field(default_factory=lambda: dict.fromkeys(Level, 0))
    amounts: dict[Level, Decimal] = field(default_factory=lambda: dict.fromkeys(Level, ZERO))
    # Things whose amount nobody knows. They are in `counts`, and in no sum.
    without_amount: int = 0

    def add(self, r: Rated) -> None:
        self.counts[r.level] += 1
        if r.amount is None:
            self.without_amount += 1
        else:
            self.amounts[r.level] += abs(r.amount)

    @property
    def total(self) -> Decimal:
        return sum(self.amounts.values(), ZERO)

    def share(self, *levels: Level) -> Decimal | None:
        """The part of the money at these levels, in percent. None without any money."""
        return sum((self.amounts[x] for x in levels), ZERO) / self.total * 100 if self.total else None

    @property
    def sure(self) -> Decimal | None:
        return self.share(Level.PROVEN, Level.DOCUMENTED)

    @property
    def unsure(self) -> Decimal | None:
        return self.share(Level.ESTIMATED, Level.UNKNOWN)


def tally(rated: Iterable[Rated]) -> Tally:
    out = Tally()
    for r in rated:
        out.add(r)
    return out


def by_area(rated: Iterable[Rated]) -> dict[str, Tally]:
    out: dict[str, Tally] = {}
    for r in rated:
        out.setdefault(r.area, Tally()).add(r)
    return {area: out[area] for area in AREAS if area in out}


def held_now(rated: Iterable[Rated]) -> Tally:
    return tally(r for r in rated if r.area == NET_WORTH)


def money_moved(rated: Iterable[Rated]) -> Tally:
    return tally(r for r in rated if r.area in MONEY_MOVED)


def in_scope(
    rated: Iterable[Rated], owner_id: str | None = None, start: date | None = None, end: date | None = None
) -> list[Rated]:
    """One person's, and of some days. What holds today has no day, so dates never leave it out.

    A tax year is in when any of its days are.
    """
    def fits(r: Rated) -> bool:
        if owner_id is not None and r.owner_id != owner_id:
            return False
        if r.day:
            day = date.fromisoformat(r.day)
            return (start is None or day >= start) and (end is None or day <= end)
        if r.fy:
            first = int(r.fy[:4])
            return (start is None or date(first + 1, 3, 31) >= start) and (end is None or date(first, 4, 1) <= end)
        return True

    return [r for r in rated if fits(r)]


@dataclass(slots=True)
class Work:
    """Everything at one level that one answer, document or check would settle."""

    key: str
    area: str
    level: Level
    name: str
    items: list[Rated]

    @property
    def lowest(self) -> Part:
        """The part that holds most of the money back."""
        weight: dict[Part, Decimal] = {}
        for r in self.items:
            weight[r.lowest] = weight.get(r.lowest, ZERO) + abs(r.stake or ZERO)
        return max(weight, key=lambda p: weight[p])

    @property
    def amount(self) -> Decimal | None:
        known = [abs(r.amount) for r in self.items if r.amount is not None]
        return sum(known, ZERO) if known else None

    @property
    def stake(self) -> Decimal | None:
        """What could be wrong in it; see `Rated.stake`."""
        known = [abs(r.stake) for r in self.items if r.stake is not None]
        return sum(known, ZERO) if known else None

    @property
    def without_amount(self) -> int:
        return sum(r.amount is None for r in self.items)


def worklist(rated: Iterable[Rated], below: int = 4) -> list[Work]:
    """What to settle first: guesses and conflicts before what a rule worked out, then by the rupees
    that could be wrong.

    What repeats weighs a year of it, as `Rated.amount` already says. Something whose amount isn't
    known at all can hide anything, so it comes first.
    """
    groups: dict[tuple[str, str, Level], Work] = {}
    for r in rated:
        if r.level < below:
            groups.setdefault((r.area, r.fix, r.level), Work(r.fix, r.area, r.level, r.fix_name, [])).items.append(r)
    return sorted(
        groups.values(),
        key=lambda w: (w.level > Level.ESTIMATED, w.stake is not None, -(w.stake or ZERO), w.area, w.key, w.level),
    )


def day_totals(rated: Iterable[Rated]) -> dict[tuple[str, str, int], tuple[int, Decimal]]:
    """What `store.save_day` keeps."""
    out: dict[tuple[str, str, int], tuple[int, Decimal]] = {}
    for r in rated:
        key = (r.owner_id, r.area, int(r.level))
        count, amount = out.get(key, (0, ZERO))
        out[key] = (count + 1, amount + abs(r.amount or ZERO))
    return out
