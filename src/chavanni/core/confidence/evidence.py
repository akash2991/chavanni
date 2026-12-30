"""What each record was made from: whether it can prove a bank payment, or only repeats it."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import Txn
from chavanni.core.bank.narration import payee_key
from chavanni.core.bank.reconcile import Item, deposit_keys, ledger_movements
from chavanni.core.broker_deposits import BrokerDepositsError, load_broker_deposits
from chavanni.core.clock import indian_fy
from chavanni.core.ledger.models import ZERO, Ledger, LedgerEvent
from chavanni.core.tax_docs.model import AIS, FORM_26AS, OFFICIAL_KINDS, financial_year
from chavanni.core.tax_docs.store import SavedDocument

BANK_STATEMENT = "Bank statement"
OWN_RECORD = "Your own record"
TAX_PAPER = "Tax papers"
# Tax is taken off in whole rupees.
_ROUNDING = Decimal(1)
_SALARY_SECTION = "Section 192"
_NAME_MIN = 4
_CUT_NAME_MIN = 10

# Files that a fund registrar, a depository, a broker or the provident fund made. A record of any
# other kind was typed in, or put into Chavanni's own CSV: it may have been copied from the bank.
_OFFICIAL = {
    "epfo_passbook": "EPF passbook",
    "zerodha_tradebook": "Broker's trade list",
    "column_mapping": "Broker's trade list",
    "ibkr_activity_csv": "Broker's trade list",
    "cdsl_dpc9": "Depository statement",
    "cas_cdsl": "Depository statement",
    "cas_mfcentral": "Fund statement",
}


def official_source(source_kind: str) -> str | None:
    """The document a ledger record came from; None when nothing says that it came from one."""
    if found := _OFFICIAL.get(source_kind):
        return found
    return "Fund statement" if source_kind.startswith("cas_") else None


@dataclass(frozen=True, slots=True)
class Origin:
    """Where one investment record came from."""

    name: str
    # Someone other than the bank wrote it down.
    independent: bool
    # Its rupees are its own, not the app's estimate of what the bank would charge.
    exact_rupees: bool = True


@dataclass(slots=True)
class Records:
    """Every investment record, by `Movement.key`, and the ledger event of each."""

    origins: dict[str, Origin] = field(default_factory=dict)
    events: dict[int, str] = field(default_factory=dict)

    def origin(self, key: str) -> Origin:
        return self.origins.get(key) or Origin(OWN_RECORD, independent=False)


def load_records(conn: sqlite3.Connection, ledger: Ledger, items: Iterable[Item]) -> Records:
    found = Records()
    for ev, movement in ledger_movements(ledger):
        found.events[ev.id] = movement.key
        found.origins[movement.key] = _event_origin(ev)
    try:
        deposits = load_broker_deposits(conn)
    except BrokerDepositsError:
        deposits = ()  # Reconcile says so; without them there is nothing to rate.
    for d, key in zip(deposits, deposit_keys(deposits), strict=True):
        # The app sees what its partner bank took. A bank that prices the dollars itself also sets the
        # rupees, so the app's own figure is that bank's, or an estimate.
        found.origins[key] = Origin(
            f"{d.broker} list" if d.source_file else OWN_RECORD, d.source_file is not None, not d.bank_sets_rupees
        )
    for item in items:
        for m in item.movements:
            if m.key.startswith("br:"):
                found.origins[m.key] = Origin("Broker's funds statement", independent=True)
    return found


def _event_origin(ev: LedgerEvent) -> Origin:
    name = official_source(ev.source_kind)
    return Origin(name or OWN_RECORD, name is not None)


# What the bank itself did, in its own words. A payee's name or note is the payer's word instead.
_BANK_ACTS = frozenset({
    "Tax the bank deducted", "Interest from the bank", "Deposit paid out", "Fixed or recurring deposit",
    "Bank charge", "Cash", "Cash paid in", "Credit card bill",
})
# Only the tax department sends or takes these, and the bank prints it as the other side.
_TAX_DEPARTMENT = frozenset({"Tax payment", "Income tax refund"})


def bank_says(t: Txn) -> bool:
    """Whether the bank's own wording, and not a name in it, gives this payment its category."""
    rule = cat.bank_rule(t.narration, t.direction)
    if rule is None or rule[0] != t.category:
        return False
    return rule[1] in _TAX_DEPARTMENT or (rule[1] in _BANK_ACTS and not t.party.payee and not t.party.upi_id)


def employers_by_year(documents: Iterable[SavedDocument]) -> Mapping[tuple[str, str], frozenset[str]]:
    """(owner, financial year) -> who paid them a salary, by the department's papers."""
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for d in documents:
        for f in d.doc.figures:
            salary = f.code == "salary_gross" or (f.code == "tax_deducted" and f.label.strip() == _SALARY_SECTION)
            if d.doc.kind in OFFICIAL_KINDS and salary and f.source:
                found[(d.owner.id, financial_year(d.doc.assessment_year))].add(payee_key(f.source))
    return {key: frozenset(names) for key, names in found.items()}


def is_employer(t: Txn, employers: Mapping[tuple[str, str], frozenset[str]]) -> bool:
    """Whether the tax papers list this payer's salary for that year; one for March may come in April."""
    name = t.party.payee
    if len(name) < _NAME_MIN:
        return False
    years = {t.fy, indian_fy(t.day - timedelta(days=30))}
    listed = {e for fy in years for e in employers.get((t.account.owner_id, fy), ())}
    # Banks cut a long name short.
    return any(e == name or (e.startswith(name) and len(name) >= _CUT_NAME_MIN) for e in listed)


def tds_by_year(documents: Iterable[SavedDocument]) -> Mapping[tuple[str, str], list[Decimal]]:
    """(owner, financial year) -> the tax each payer of interest took off, by the department's papers."""
    found: dict[tuple[str, str], dict[str, Decimal]] = defaultdict(dict)
    for d in documents:
        if d.doc.kind not in (AIS, FORM_26AS):
            continue
        totals: dict[str, Decimal] = defaultdict(Decimal)
        for f in d.doc.figures:
            if f.detail and f.tds and f.code in ("interest_deposits", "tax_deducted"):
                totals[f"{f.code} {f.source}"] += f.tds
        year = found[(d.owner.id, financial_year(d.doc.assessment_year))]
        year.update({f"{d.id} {name}": amount for name, amount in totals.items()})
    return {key: list(by_payer.values()) for key, by_payer in found.items()}


def taken_off(item: Item) -> Decimal:
    """What a deposit's record has more than reached the bank, also when the record itself calls it tax."""
    return item.difference or item.recorded - item.banked


def tds_explained(items: Iterable[Item], tds: Mapping[tuple[str, str], list[Decimal]]) -> set[int]:
    """`id` of each deposit whose missing rupees are the tax its payer took off, by the tax papers.

    The papers have one figure for a year, so either one deposit's difference is that figure, or all
    of the person's differences of that year come to it.
    """
    by_year: dict[tuple[str, str], list[Item]] = defaultdict(list)
    for i in items:
        if i.channel == cat.DEPOSITS and i.direction == cat.IN and i.movements and i.payments and taken_off(i) > ZERO:
            by_year[(i.owner_id, i.fy)].append(i)
    explained: set[int] = set()
    for key, short in by_year.items():
        known = tds.get(key, [])
        for group in ([i] for i in short):
            if _is_one_of(group, known):
                explained.update(id(i) for i in group)
        if _is_one_of(short, known):
            explained.update(id(i) for i in short)
    return explained


def _is_one_of(items: list[Item], known: Iterable[Decimal]) -> bool:
    total = sum((taken_off(i) for i in items), ZERO)
    return any(abs(total - amount) <= _ROUNDING * len(items) for amount in known)

