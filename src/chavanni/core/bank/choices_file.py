"""Everything a person decided about bank data, in one file, so a rebuild from statements keeps it.

Statements bring back every payment, but not what was said about it. The file names each payment by
what the bank printed (bank, last four digits, date, amount, balance, reference) and each
investment record by its owner, date, amount and name, never by a database id: those are new after a
rebuild. An entry that fits nothing, or more than one thing, is reported and left out.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import split_fault
from chavanni.core.bank.family_rent import RentRuleError, checked_rule
from chavanni.core.bank.fund_choices import (
    FundChoiceError,
    checked_choice,
    checked_income,
    elss_moves_out,
    load_fund_choices,
    load_incomes,
    set_elss_moves_out,
    set_fund_choice,
    set_income,
)
from chavanni.core.bank.huf_links import HufLinkError, link_huf
from chavanni.core.bank.insurance import shape_fault
from chavanni.core.bank.insurance_claims import Claim, checked_claim, load_claims, save_claim
from chavanni.core.bank.insurance_papers import (
    FILE_KINDS,
    PaperError,
    PaperFile,
    entry_of,
    load_papers,
    read_paper,
    save_paper,
)
from chavanni.core.bank.insurance_store import (
    TYPES,
    HandPremium,
    InsuranceAnswer,
    InsuranceError,
    add_premium,
    checked_premium,
    load_insurance,
    load_insurers,
    load_policy_parts,
    load_premiums,
    set_insurance,
    set_insurer,
    set_policy_part,
)
from chavanni.core.bank.notes import NoteError, checked_note, load_notes, set_note
from chavanni.core.bank.reconcile import MATCHED, MATCHED_FAMILY, Movement, load_movements
from chavanni.core.bank.recurring import answer_fault
from chavanni.core.bank.review import note_suggestion
from chavanni.core.bank.schema import ensure_bank_schema, get_meta, now_text
from chavanni.core.bank.splits import (
    Split,
    SplitError,
    SplitPart,
    checked_split,
    load_splits,
    set_split,
)
from chavanni.core.bank.store import (
    SMALL_AMOUNT_KEY,
    RecurringAnswer,
    dismiss_loan,
    load_confirmed,
    load_recurring,
    load_rent_choices,
    load_rent_rules,
    payee_said,
    payment_said,
    save_links,
    set_choice,
    set_confirmed,
    set_family_name,
    set_payee_rules,
    set_recurring,
    set_rent_choice,
    set_rent_rule,
    set_small_amount,
)
from chavanni.core.bank.summary import load_snapshot
from chavanni.core.bank.todo import checked_state, load_todo, set_todo
from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.loans.entries import entries_of, number_of, text_in, text_of
from chavanni.core.loans.file import export_loans, find_payment, load_loan
from chavanni.core.loans.friends import export_friends, load_friend
from chavanni.core.loans.properties import export_properties, load_property, parts_come_to_less
from chavanni.core.loans.store import LoanError
from chavanni.core.pans import find_person

FORMAT = "chavanni-bank-choices"
VERSION = 1

CATEGORIES = "categories"
RULES = "payee_rules"
LINKS = "investment_links"
NOT_LOANS = "not_loans"
FAMILY_NAMES = "family_names"
HUF_PANS = "huf_pans"
LIMIT = "small_amount_limit"
# Added later: a file without them is read as having none.
RECURRING = "recurring"
LOANS = "loans"
PROPERTIES = "properties"
FRIENDS = "friends"
NOTES = "notes"
SPLITS = "splits"
TODO = "todo"
FUND_CHOICES = "fund_choices"
FAMILY_RENT = "family_rent"
RENT_RULES = "family_rent_rules"
INSURANCE = "insurance"
INSURERS = "insurers"
PREMIUMS = "insurance_premiums"
CLAIMS = "insurance_claims"
POLICIES = "insurance_policies"
PARTS = "insurance_policy_parts"
SAID_PAYMENTS = "confirmed_payments"
SAID_PAYEES = "confirmed_payees"

LABELS = {
    CATEGORIES: "Categories you chose", RULES: "Payee rules (loans included)",
    SAID_PAYMENTS: "Payments you confirmed", SAID_PAYEES: "Payees you confirmed",
    LINKS: "Investment links and rejected matches", NOT_LOANS: "Payees that aren't loans",
    FAMILY_NAMES: "Family names", HUF_PANS: "HUF PAN links", LIMIT: "Small-amount limit",
    RECURRING: "Payments that repeat, or don't",
    RENT_RULES: "Rules for rent within the family", FAMILY_RENT: "Family transfers that are rent, or aren't",
    INSURANCE: "What insurance payments are for", INSURERS: "What an insurer covers",
    PREMIUMS: "Premiums entered by hand", PARTS: "Premiums of separate policies",
    CLAIMS: "Claims on insurance", POLICIES: "What policy papers say",
    PROPERTIES: "Properties", LOANS: "Loans you owe", FRIENDS: "Loans to friends",
    NOTES: "Notes on payments", SPLITS: "Payments split into parts",
    TODO: "To do: done, put off, not needed and pinned",
    FUND_CHOICES: "Rebalance: the fund each group keeps",
}

Entry = dict[str, Any]
_SHA_RE = re.compile(r"[0-9a-f]{64}")


class ChoicesFileError(ValueError):
    """The file can't be read, in words for the person."""


@dataclass(frozen=True, slots=True)
class Unmatched:
    kind: str
    # The entry's place in its list, from 1. Its text isn't repeated: a terminal keeps what it prints.
    number: int
    about: str
    why: str


@dataclass(slots=True)
class Restored:
    saved: Counter[str] = field(default_factory=Counter)
    already: Counter[str] = field(default_factory=Counter)
    # Different answers here that the file's replace; also counted in `saved`.
    replaced: Counter[str] = field(default_factory=Counter)
    unmatched: list[Unmatched] = field(default_factory=list)
    # Worth knowing about what was saved.
    notes: list[str] = field(default_factory=list)

    def note(self, kind: str, before: object, now: object) -> bool:
        """Count one entry. True when it has to be saved."""
        if before == now:
            self.already[kind] += 1
            return False
        self.saved[kind] += 1
        self.replaced[kind] += before is not None
        return True

    def miss(self, kind: str, number: int, why: str, about: str = "") -> None:
        self.unmatched.append(Unmatched(kind, number, about, why))


class _DryRun(Exception):  # noqa: N818 -- not an error: it leaves the transaction so nothing is kept
    pass


@contextmanager
def dry_run_unless(keep: bool, conn: sqlite3.Connection) -> Iterator[None]:
    """One transaction with the bank tables there. Without `keep` all of it is taken back, the making
    or upgrading of those tables too."""
    try:
        with write_tx(conn):
            ensure_bank_schema(conn)
            yield
            if not keep:
                raise _DryRun
    except _DryRun:
        pass  # On purpose; the caller has what it asked for.


# --- What names a thing ----------------------------------------------------------------------


def _numbered[T](things: Iterable[tuple[T, Entry]], by: tuple[str, ...]) -> list[tuple[T, Entry]]:
    """Adds `nth`, from 0, to things that print the same."""
    seen: Counter[str] = Counter()
    found = []
    for thing, entry in things:
        key = _key(entry, by)
        found.append((thing, {**entry, "nth": seen[key]}))
        seen[key] += 1
    return found


def _key(entry: Mapping[str, Any], by: tuple[str, ...]) -> str:
    return json.dumps([entry.get(name) for name in by], sort_keys=True)


_PAYMENT = ("bank", "last4", "date", "direction", "amount", "balance")
_RECORD = ("kind", "owner", "date", "direction", "amount", "name")


def payment_entries(conn: sqlite3.Connection) -> list[tuple[int, Entry]]:
    rows = conn.execute(
        "SELECT t.id, a.bank, a.last4, t.txn_date, t.debit, t.credit, t.balance, t.reference "
        "FROM bank_transactions t JOIN bank_accounts a ON a.id = t.account_id "
        "ORDER BY a.id, t.txn_date, t.occurrence, t.day_position"
    )
    return _numbered(
        (
            (
                r["id"],
                {
                    "bank": r["bank"], "last4": r["last4"], "date": r["txn_date"],
                    "direction": cat.OUT if Decimal(r["debit"]) else cat.IN,
                    "amount": r["debit"] if Decimal(r["debit"]) else r["credit"],
                    "balance": r["balance"], "reference": r["reference"],
                },
            )
            for r in rows
        ),
        _PAYMENT,
    )


def _people(conn: sqlite3.Connection) -> dict[str, Entry]:
    """Each PAN's id to its label and last four characters."""
    return {
        str(r[1]): {"label": r[2], "pan_ending": str(r[0])[-4:]}
        for r in conn.execute("SELECT pan, pan_id, label FROM pans")
    }


def _records(conn: sqlite3.Connection) -> list[tuple[Movement, Entry]]:
    people = _people(conn)
    movements, _ = load_movements(conn, load_ledger(conn))
    return _numbered(
        (
            (
                m,
                {
                    "kind": m.channel, "owner": people.get(m.owner_id, {"id": m.owner_id}),
                    "date": m.day.isoformat(), "direction": m.direction, "amount": f"{m.amount:.2f}",
                    "name": m.name,
                },
            )
            for m in movements
        ),
        _RECORD,
    )


# --- Write -----------------------------------------------------------------------------------


def export_choices(conn: sqlite3.Connection) -> Entry:
    """The whole file, as JSON takes it. Changes nothing, not even the version of the tables."""
    with dry_run_unless(False, conn):
        found = _choices(conn)
    return found


def _choices(conn: sqlite3.Connection) -> Entry:
    payments, people = dict(payment_entries(conn)), _people(conn)
    links = conn.execute(
        "SELECT txn_id, movement, link_group, state FROM bank_links ORDER BY link_group, txn_id, movement"
    ).fetchall()
    records = {m.key: entry for m, entry in _records(conn)} if links else {}
    said = load_confirmed(conn)
    groups: dict[tuple[str, str], list[Entry]] = defaultdict(list)
    for txn_id, key, group, state in links:
        # A record that is gone now can only be named by its key, which its own file gives it again.
        groups[(group, state)].append({"payment": payments[txn_id], "record": records.get(key, {"key": key})})
    hufs = conn.execute("SELECT huf_id, pan_id, own_names FROM bank_huf_links ORDER BY huf_id").fetchall()
    own_names = {(r["pan_id"], name) for r in hufs for name in json.loads(r["own_names"])}
    return {
        "format": FORMAT,
        "version": VERSION,
        "saved_at": now_text(),
        CATEGORIES: [
            {"payment": payments[r[0]], "category": r[1]}
            for r in conn.execute("SELECT txn_id, category FROM bank_choices ORDER BY txn_id")
        ],
        RULES: [
            {"payee": r[0], "direction": r[1], "category": r[2]}
            for r in conn.execute("SELECT payee, direction, category FROM bank_rules ORDER BY payee, direction")
        ],
        SAID_PAYMENTS: [
            {"payment": payments[int(thing)], "category": c} for (kind, thing), c in said.items() if kind == "payment"
        ],
        SAID_PAYEES: [
            {"payee": thing.partition(":")[2], "direction": thing.partition(":")[0], "category": c}
            for (kind, thing), c in said.items() if kind == "payee"
        ],
        LINKS: [{"linked": state == "linked", "pairs": pairs} for (_, state), pairs in groups.items()],
        NOT_LOANS: [
            {"payee": r[0]} for r in conn.execute("SELECT payee FROM bank_dismissed_loans ORDER BY payee")
        ],
        FAMILY_NAMES: [
            {
                "name": r[0], "owner": people.get(r[1], {"id": r[1]}),
                # Undoing a HUF's link gives back only the names added after it.
                "before_huf_link": (r[1], r[0]) in own_names,
            }
            for r in conn.execute("SELECT name, owner_id FROM bank_names ORDER BY name")
        ],
        HUF_PANS: [
            {"huf": r["huf_id"], "owner": people.get(r["pan_id"], {"id": r["pan_id"]})} for r in hufs
        ],
        LIMIT: get_meta(conn, SMALL_AMOUNT_KEY),
        PROPERTIES: export_properties(conn, people),
        RECURRING: [
            {"payment": payments[txn_id], "kind": a.kind, "every": a.every} | _unseen(a)
            # The newest answer about a series counts, so the order is kept.
            for txn_id, a in sorted(load_recurring(conn).items(), key=lambda r: (r[1].chosen_at, r[0]))
        ],
        RENT_RULES: [
            {
                "payer": people.get(r.payer, {"id": r.payer}), "receiver": people.get(r.receiver, {"id": r.receiver}),
                "start": r.start.isoformat(), "end": r.end and r.end.isoformat(),
                "amount": None if r.amount is None else f"{r.amount:.2f}",
            }
            for r in load_rent_rules(conn)
        ],
        FAMILY_RENT: [
            {"payment": payments[txn_id], "rent": is_rent} for txn_id, is_rent in load_rent_choices(conn).items()
        ],
        INSURANCE: [
            {"payment": payments[txn_id], "type": a.type, "kind": a.kind}
            # The newest answer about a policy counts, so the order is kept.
            for txn_id, a in sorted(load_insurance(conn).items(), key=lambda r: (r[1].chosen_at, r[0]))
        ],
        INSURERS: [{"payee": payee, "type": kind} for payee, kind in load_insurers(conn).items()],
        PARTS: [{"payment": payments[i], "part": part} for i, part in load_policy_parts(conn).items()],
        PREMIUMS: [
            {
                "owner": people.get(p.owner_id, {"id": p.owner_id}), "type": p.type, "insurer": p.insurer,
                "amount": f"{p.amount:.2f}", "date": p.paid_on.isoformat(), "every": p.every, "last4": p.last4,
            }
            for p in load_premiums(conn)
        ],
        CLAIMS: [
            {
                "owner": people.get(c.owner_id, {"id": c.owner_id}), "type": c.type, "insurer": c.insurer,
                "about": c.about, "date": c.made_on.isoformat(), "status": c.status,
                "amount": None if c.amount is None else f"{c.amount:.2f}", "payments": [payments[i] for i in c.payments],
            }
            for c in reversed(load_claims(conn))
        ],
        POLICIES: [
            {
                "owner": people.get(p.owner_id, {"id": p.owner_id}), "policy": {
                    **entry_of(p), "also_covers": [people.get(i, {"id": i}) for i in p.also_covers],
                },
                "payments": [payments[i] for i in p.payments],
                # The files are in the backups' `imports/`, by this hash.
                "documents": [{"file": f.name, "kind": f.kind, "sha256": f.sha256} for f in p.files],
            }
            for p in load_papers(conn)
        ],
        LOANS: export_loans(conn, payments, people),
        FRIENDS: export_friends(conn, payments),
        NOTES: [
            {"payment": payments[i], "note": note.text, "written_on": note.written_on.isoformat()}
            for i, note in load_notes(conn).items()
        ],
        SPLITS: [
            {
                "payment": payments[i],
                "parts": [{"category": p.category, "amount": f"{p.amount:.2f}", "note": p.note} for p in split],
            }
            for i, split in load_splits(conn).items()
        ],
        TODO: [
            {"key": key, "state": said.state, "until": said.until and said.until.isoformat(), "pinned": said.pinned}
            for key, said in load_todo(conn).items()
        ],
        FUND_CHOICES: [
            # Only said when it is off: on is what a file without it means.
            *([] if elss_moves_out(conn) else [{"move_elss_out": False}]),
            *(
                {"group": key, "keep": said.keep, "fund": said.fund, "new_name": said.new_name, "label": said.label}
                for key, said in load_fund_choices(conn).items()
            ),
            # A person's id is made anew by a rebuild, so they are named as elsewhere in this file.
            *(
                {
                    "income_of": people[person]["label"], "income": said.kind, "amount": None if said.amount is None else str(said.amount),
                    # Only said when it differs: a file without it means the same as this year.
                    **({} if said.next_amount is None else {"next_amount": str(said.next_amount)}),
                }
                for person, said in load_incomes(conn).items()
                if person in people
            ),
        ],
    }


# --- Read ------------------------------------------------------------------------------------


def read_choices(raw: bytes) -> Entry:
    """Check the file's shape. What it says is only ever compared, or saved as text."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ChoicesFileError("This isn't a file of bank choices: it can't be read as JSON.") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ChoicesFileError("This isn't a file of bank choices.")
    if data.get("version") != VERSION:
        raise ChoicesFileError("Another version of Chavanni wrote this file, in a form this one can't read.")
    later = (
        RECURRING, LOANS, PROPERTIES, FAMILY_RENT, RENT_RULES, INSURANCE, INSURERS, PREMIUMS, PARTS, CLAIMS,
        POLICIES, SAID_PAYMENTS, SAID_PAYEES, FRIENDS, NOTES, SPLITS, TODO, FUND_CHOICES,
    )
    for name in later:
        data.setdefault(name, [])
    for name in (CATEGORIES, RULES, LINKS, NOT_LOANS, FAMILY_NAMES, HUF_PANS, *later):
        entries = data.get(name)
        if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
            raise ChoicesFileError(f"The list “{name}” is missing from the file or damaged.")
    return data


class _Finder[T]:
    """Finds the one thing an entry names."""

    def __init__(self, things: Iterable[tuple[T, Entry]], by: tuple[str, ...]) -> None:
        self.by = by
        self.things: dict[str, list[tuple[T, Entry]]] = defaultdict(list)
        for thing, entry in things:
            self.things[_key(entry, by)].append((thing, entry))

    def find(self, entry: Mapping[str, Any]) -> tuple[T | None, str]:
        """The thing, or None and why there isn't exactly one."""
        fits = self.things.get(_key(entry, self.by), [])
        if not fits:
            return None, "nothing here has the same details"
        # Banks print a reference differently in another download, so it only decides between several.
        same = [t for t in fits if t[1].get("reference") == entry.get("reference")] or fits
        if len(same) > 1:
            same = [t for t in same if t[1]["nth"] == entry.get("nth")]
        return (same[0][0], "") if len(same) == 1 else (None, "more than one here has the same details")


def _find_owner(conn: sqlite3.Connection, owner: object) -> str | None:
    if not isinstance(owner, dict):
        return None
    if isinstance(own_id := owner.get("id"), str):
        known = conn.execute("SELECT 1 FROM bank_accounts WHERE owner_id = ?", (own_id,)).fetchone()
        return own_id if known else None
    people = _people(conn)
    fits = [i for i, p in people.items() if p["pan_ending"] == owner.get("pan_ending")]
    if len(fits) > 1:
        fits = [i for i in fits if people[i]["label"] == owner.get("label")]
    return fits[0] if len(fits) == 1 else None


def restore_choices(conn: sqlite3.Connection, data: Entry, *, apply: bool) -> Restored:
    """Save every entry that fits exactly one thing here, all in one transaction.

    The file's answer replaces a different one; answers it doesn't mention stay. Without `apply` the
    same is done and then taken back, so the report is what would really happen.
    """
    done = Restored()
    with dry_run_unless(apply, conn):
        # HUFs early: a link changes whose accounts, names and records the rest is about.
        _names(conn, data, done, before_huf_link=True)
        _huf_pans(conn, data, done)
        _names(conn, data, done, before_huf_link=False)
        _rules(conn, data, done)
        _not_loans(conn, data, done)
        _limit(conn, data, done)
        payments = _Finder(payment_entries(conn), _PAYMENT)
        _categories(conn, data, done, payments)
        _confirmed(conn, data, done, payments)
        _splits(conn, data, done, payments)
        _recurring(conn, data, done, payments)
        _rent_rules(conn, data, done)
        _family_rent(conn, data, done, payments)
        _insurance(conn, data, done, payments)
        _policy_parts(conn, data, done, payments)
        _notes(conn, data, done, payments)
        _premiums(conn, data, done)
        _claims(conn, data, done, payments)
        _papers(conn, data, done, payments)
        if data[LINKS]:
            _links(conn, data, done, payments)
        _loans(conn, data[PROPERTIES], data[LOANS], data[FRIENDS], done)
        _todo(conn, data, done)
        _fund_choices(conn, data, done)
    return done


def _todo(conn: sqlite3.Connection, data: Entry, done: Restored) -> None:
    saved = load_todo(conn)
    for n, e in enumerate(data[TODO], 1):
        key, until = e.get("key"), e.get("until")
        try:
            # A day that has passed is kept as written: the row is open again either way.
            said = checked_state(
                str(key), str(e.get("state")), None if until is None else date.fromisoformat(str(until)),
                e.get("pinned") is True, date.min,
            )
        except ValueError:
            done.miss(TODO, n, "the entry is damaged")
            continue
        if done.note(TODO, saved.get(str(key)), said):
            set_todo(conn, str(key), said)


def _fund_choices(conn: sqlite3.Connection, data: Entry, done: Restored) -> None:
    saved = load_fund_choices(conn)
    for n, e in enumerate(data[FUND_CHOICES], 1):
        if "move_elss_out" in e:
            on = e["move_elss_out"] is not False
            if done.note(FUND_CHOICES, elss_moves_out(conn), on):
                set_elss_moves_out(conn, on)
            continue
        if "income_of" in e:
            try:
                person = find_person(conn, str(e["income_of"]))[1]
                income = checked_income(str(e.get("income")), e.get("amount"), e.get("next_amount"))
            except ValueError:
                done.miss(FUND_CHOICES, n, "nobody here has that name, or the entry is damaged")
                continue
            if done.note(FUND_CHOICES, load_incomes(conn).get(person), income):
                set_income(conn, person, income)
            continue
        key, fund = e.get("group"), e.get("fund")
        try:
            said = checked_choice(
                str(key), None if e.get("keep") is None else str(e["keep"]), None if fund is None else str(fund),
                str(e.get("new_name") or ""), str(e.get("label") or ""),
            )
        except FundChoiceError:
            done.miss(FUND_CHOICES, n, "the entry is damaged")
            continue
        if done.note(FUND_CHOICES, saved.get(str(key)), said):
            set_fund_choice(conn, str(key), said)


def restore_loans(
    conn: sqlite3.Connection, properties: list[Entry], loans: list[Entry], friends: list[Entry], *, apply: bool
) -> Restored:
    """Only properties and loans, such as those of a file written by hand."""
    done = Restored()
    with dry_run_unless(apply, conn):
        _loans(conn, properties, loans, friends, done)
    return done


def _loans(
    conn: sqlite3.Connection, properties: list[Entry], entries: list[Entry], friends: list[Entry], done: Restored
) -> None:
    def person(named: object) -> str | None:
        if not isinstance(named, str):
            return _find_owner(conn, named)
        try:
            return find_person(conn, named)[1]
        except ValueError:
            return None

    # First, as a loan can name one.
    for n, e in enumerate(properties, 1):
        try:
            before, now = load_property(conn, e, person)
        except LoanError as exc:
            done.miss(PROPERTIES, n, str(exc).removesuffix("."))
            continue
        done.note(PROPERTIES, before, now)
        if parts_come_to_less(now):
            done.notes.append(f"{LABELS[PROPERTIES]}, entry {n}: its parts come to less than the price, so only "
                              "the part paid counts.")
    payments = payment_entries(conn) if entries or friends else []
    for n, e in enumerate(entries, 1):
        try:
            before, now, missed = load_loan(conn, e, payments, person)
        except LoanError as exc:
            missed = [str(exc)]
        else:
            done.note(LOANS, before, now)
        for why in missed:
            done.miss(LOANS, n, why.removesuffix("."))
    taken: set[int] = set()
    for n, e in enumerate(friends, 1):
        try:
            before, now, missed = load_friend(conn, e, payments, taken)
        except LoanError as exc:
            missed = [str(exc)]
        if not missed:
            done.note(FRIENDS, before, now)
        for why in missed:
            done.miss(FRIENDS, n, why.removesuffix("."))


def _names(conn: sqlite3.Connection, data: Entry, done: Restored, *, before_huf_link: bool) -> None:
    for n, e in enumerate(data[FAMILY_NAMES], 1):
        if bool(e.get("before_huf_link")) != before_huf_link:
            continue
        name, owner = e.get("name"), _find_owner(conn, e.get("owner"))
        if not isinstance(name, str) or not name or owner is None:
            done.miss(FAMILY_NAMES, n, "this family member isn't here")
            continue
        found = conn.execute("SELECT owner_id FROM bank_names WHERE name = ?", (name,)).fetchone()
        if done.note(FAMILY_NAMES, found and found[0], owner):
            set_family_name(conn, name, owner)


def _huf_pans(conn: sqlite3.Connection, data: Entry, done: Restored) -> None:
    for n, e in enumerate(data[HUF_PANS], 1):
        huf, owner = e.get("huf"), _find_owner(conn, e.get("owner"))
        if not isinstance(huf, str) or owner is None:
            done.miss(HUF_PANS, n, "this HUF's PAN isn't added here")
            continue
        found = conn.execute("SELECT pan_id FROM bank_huf_links WHERE huf_id = ?", (huf,)).fetchone()
        if found and found[0] == owner:
            done.already[HUF_PANS] += 1
            continue
        try:
            link_huf(conn, huf, owner)
        except HufLinkError as exc:
            done.miss(HUF_PANS, n, str(exc))
            continue
        done.saved[HUF_PANS] += 1


def _payee_answers(data: Entry, kind: str, done: Restored) -> Iterator[tuple[str, str, str]]:
    """(payee, direction, category) of each entry that isn't damaged."""
    for n, e in enumerate(data[kind], 1):
        payee, direction, category = e.get("payee"), e.get("direction"), e.get("category")
        if not isinstance(payee, str) or not payee or direction not in (cat.IN, cat.OUT):
            done.miss(kind, n, "the entry is damaged")
        elif not isinstance(category, str) or not cat.fits(category, direction):
            done.miss(kind, n, "this version has no such category")
        else:
            yield payee, direction, category


def _rules(conn: sqlite3.Connection, data: Entry, done: Restored) -> None:
    for payee, direction, category in _payee_answers(data, RULES, done):
        found = conn.execute(
            "SELECT category FROM bank_rules WHERE payee = ? AND direction = ?", (payee, direction)
        ).fetchone()
        if done.note(RULES, found and found[0], category):
            set_payee_rules(conn, payee, {direction: category})


def _not_loans(conn: sqlite3.Connection, data: Entry, done: Restored) -> None:
    for n, e in enumerate(data[NOT_LOANS], 1):
        payee = e.get("payee")
        if not isinstance(payee, str) or not payee:
            done.miss(NOT_LOANS, n, "the entry is damaged")
            continue
        found = conn.execute("SELECT 1 FROM bank_dismissed_loans WHERE payee = ?", (payee,)).fetchone()
        if done.note(NOT_LOANS, found and True, True):
            dismiss_loan(conn, payee)


def _limit(conn: sqlite3.Connection, data: Entry, done: Restored) -> None:
    if (value := data.get(LIMIT)) is None:
        return
    try:
        limit = Decimal(str(value))
    except InvalidOperation:
        limit = Decimal("NaN")
    if not limit.is_finite() or limit < 0:
        done.miss(LIMIT, 1, "this isn't an amount")
        return
    saved = get_meta(conn, SMALL_AMOUNT_KEY)
    if done.note(LIMIT, None if saved is None else Decimal(saved), limit):
        set_small_amount(conn, limit)


def _about(payment: Mapping[str, Any]) -> str:
    """Enough to find it on the bank's statement, without its amount or text."""
    return f"{payment.get('bank')} ••{payment.get('last4')}, {payment.get('date')}"


def _part(entry: object, name: str) -> Entry:
    """A part of an entry; empty when it is missing or damaged, so that nothing fits it."""
    found = entry.get(name) if isinstance(entry, dict) else None
    return found if isinstance(found, dict) else {}


def _payment_answers(
    data: Entry, kind: str, done: Restored, payments: _Finder[int]
) -> Iterator[tuple[int, str]]:
    """(payment, category) of each entry that fits one payment here."""
    for n, e in enumerate(data[kind], 1):
        payment, category = _part(e, "payment"), e.get("category")
        txn_id, why = payments.find(payment)
        if txn_id is None:
            done.miss(kind, n, why, _about(payment))
        elif not isinstance(category, str) or not cat.fits(category, payment["direction"]):
            done.miss(kind, n, "this version has no such category", _about(payment))
        else:
            yield txn_id, category


def _categories(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    for txn_id, category in _payment_answers(data, CATEGORIES, done, payments):
        found = conn.execute("SELECT category FROM bank_choices WHERE txn_id = ?", (txn_id,)).fetchone()
        if done.note(CATEGORIES, found and found[0], category):
            set_choice(conn, txn_id, category)


def _confirmed(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    said = load_confirmed(conn)
    found = [
        (SAID_PAYMENTS, payment_said(i), c) for i, c in _payment_answers(data, SAID_PAYMENTS, done, payments)
    ] + [
        (SAID_PAYEES, payee_said(p, d), c) for p, d, c in _payee_answers(data, SAID_PAYEES, done)
    ]
    for kind, key, category in found:
        if done.note(kind, said.get(key), category):
            set_confirmed(conn, {key: category})


def _unseen(answer: RecurringAnswer) -> Entry:
    """Only there when it was said, as in files from before it could be."""
    if not answer.unseen:
        return {}
    amount = None if answer.amount is None else str(answer.amount)
    return {"unseen": answer.unseen, "amount": amount, "paid_month": answer.paid_month}


def _recurring_answer(e: Entry) -> RecurringAnswer | None:
    texts = [e.get(k) or "" for k in ("kind", "every", "unseen", "paid_month")]
    if not all(isinstance(t, str) for t in (*texts, e.get("amount") or "")):
        return None
    try:
        amount = Decimal(e["amount"]) if e.get("amount") else None
    except InvalidOperation:
        return None
    kind, every, unseen, month = texts
    return RecurringAnswer(kind, every, unseen, amount, month)


def _recurring(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    saved = load_recurring(conn)
    for n, e in enumerate(data[RECURRING], 1):
        payment, answer = _part(e, "payment"), _recurring_answer(e)
        txn_id, why = payments.find(payment)
        if txn_id is None:
            done.miss(RECURRING, n, why, _about(payment))
        elif payment["direction"] != cat.OUT or answer is None or answer_fault(answer, today_ist()):
            done.miss(RECURRING, n, "this version has no such answer", _about(payment))
        elif done.note(RECURRING, saved.get(txn_id), answer):
            set_recurring(conn, txn_id, answer)


def _rent_rules(conn: sqlite3.Connection, data: Entry, done: Restored) -> None:
    for n, e in enumerate(data[RENT_RULES], 1):
        payer, receiver = _find_owner(conn, e.get("payer")), _find_owner(conn, e.get("receiver"))
        if payer is None or receiver is None:
            done.miss(RENT_RULES, n, "this family member isn't here")
            continue
        try:
            rule = checked_rule(
                payer, receiver, date.fromisoformat(e["start"]), date.fromisoformat(e["end"]) if e.get("end") else None,
                None if e.get("amount") is None else Decimal(str(e["amount"])),
            )
        except RentRuleError as exc:
            done.miss(RENT_RULES, n, str(exc).removesuffix("."))
        except (KeyError, TypeError, ValueError, InvalidOperation):
            done.miss(RENT_RULES, n, "the entry is damaged")
        else:
            saved = {r.key: r for r in load_rent_rules(conn)}
            if done.note(RENT_RULES, saved.get(rule.key), rule):
                set_rent_rule(conn, rule.key, rule)


def _family_rent(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    saved = load_rent_choices(conn)
    for n, e in enumerate(data[FAMILY_RENT], 1):
        payment, is_rent = _part(e, "payment"), e.get("rent")
        txn_id, why = payments.find(payment)
        if txn_id is None:
            done.miss(FAMILY_RENT, n, why, _about(payment))
        elif not isinstance(is_rent, bool):
            done.miss(FAMILY_RENT, n, "the entry is damaged", _about(payment))
        elif done.note(FAMILY_RENT, saved.get(txn_id), is_rent):
            set_rent_choice(conn, txn_id, is_rent)


def _insurance(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    saved, insurers = load_insurance(conn), load_insurers(conn)
    for n, e in enumerate(data[INSURANCE], 1):
        payment, kind, received = _part(e, "payment"), e.get("type"), e.get("kind")
        txn_id, why = payments.find(payment)
        if txn_id is None:
            done.miss(INSURANCE, n, why, _about(payment))
            continue
        if not isinstance(kind, str) or not isinstance(received, str) or not (kind or received):
            done.miss(INSURANCE, n, "the entry is damaged", _about(payment))
            continue
        answer = InsuranceAnswer(kind, received)
        if fault := shape_fault(payment["direction"], answer):
            done.miss(INSURANCE, n, fault.removesuffix("."), _about(payment))
        elif done.note(INSURANCE, saved.get(txn_id), answer):
            set_insurance(conn, txn_id, answer)
    for n, e in enumerate(data[INSURERS], 1):
        payee, kind = e.get("payee"), e.get("type")
        if not isinstance(payee, str) or not payee or kind not in TYPES:
            done.miss(INSURERS, n, "the entry is damaged")
        elif done.note(INSURERS, insurers.get(payee), kind):
            set_insurer(conn, payee, kind)


def _policy_parts(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    saved = load_policy_parts(conn)
    for n, e in enumerate(data[PARTS], 1):
        payment, part = _part(e, "payment"), e.get("part")
        txn_id, why = payments.find(payment)
        if txn_id is None:
            done.miss(PARTS, n, why, _about(payment))
        elif not isinstance(part, str) or not part or payment["direction"] != cat.OUT:
            done.miss(PARTS, n, "the entry is damaged", _about(payment))
        elif done.note(PARTS, saved.get(txn_id), part):
            set_policy_part(conn, txn_id, part)


def _notes(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    saved = load_notes(conn)
    for n, e in enumerate(data[NOTES], 1):
        payment = _part(e, "payment")
        txn_id, why = payments.find(payment)
        if txn_id is None:
            done.miss(NOTES, n, why, _about(payment))
            continue
        try:
            note = checked_note(e["note"], date.fromisoformat(e["written_on"]))
        except NoteError as exc:
            done.miss(NOTES, n, str(exc).removesuffix("."), _about(payment))
        except (KeyError, TypeError, ValueError, AttributeError):
            done.miss(NOTES, n, "the entry is damaged", _about(payment))
        else:
            if done.note(NOTES, saved.get(txn_id), note):
                set_note(conn, txn_id, note)


def _splits(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    saved = load_splits(conn)
    for n, e in enumerate(data[SPLITS], 1):
        payment = _part(e, "payment")
        txn_id, why = payments.find(payment)
        if txn_id is None:
            done.miss(SPLITS, n, why, _about(payment))
            continue
        try:
            split = _read_split(e, payment, ())
        except (LoanError, SplitError) as exc:
            done.miss(SPLITS, n, str(exc).removesuffix("."), _about(payment))
        else:
            if done.note(SPLITS, saved.get(txn_id), split):
                set_split(conn, txn_id, split)


def _read_split(e: Entry, payment: Entry, saved: Split) -> Split:
    parts = [
        SplitPart(text_of(p, "category"), number_of(p, "amount"), text_in(p, "note") if p.get("note") else "")
        for p in entries_of(e, "parts")
    ]
    return checked_split(parts, Decimal(payment["amount"]), payment["direction"], saved)


def _by_hand(payments: list[tuple[int, Entry]], kind: str, entries: list[Entry], done: Restored) -> Iterator[tuple[int, int, Entry]]:
    """(the entry's place, its payment, the entry) of each that names one payment nothing before it did.

    A payment is named by its date and amount, with more only when several fit.
    """
    given: dict[int, int] = {}
    for n, e in enumerate(entries, 1):
        try:
            txn_id = find_payment(payments, e, None)
        except LoanError as exc:
            done.miss(kind, n, str(exc).removesuffix("."))
            continue
        if txn_id in given:
            done.miss(kind, n, f"entry {given[txn_id]} is about the same payment")
            continue
        given[txn_id] = n
        yield n, txn_id, e


# What a file written by hand can say about single payments.
BY_HAND = (CATEGORIES, SPLITS, NOTES)


def load_by_hand(conn: sqlite3.Connection, data: Mapping[str, list[Entry]], *, apply: bool) -> Restored:
    """Categories, splits and notes from a file written by hand or by an agent, as the person's word.

    A split without parts is taken away, and so is an empty note. A payment matched with an
    investment, or with its other side here, can't be split.
    """
    done = Restored()
    with dry_run_unless(apply, conn):
        payments = payment_entries(conn)
        _categories_by_hand(conn, payments, data.get(CATEGORIES, []), done)
        _splits_by_hand(conn, payments, data.get(SPLITS, []), done)
        _notes_by_hand(conn, payments, data.get(NOTES, []), done)
    return done


def _categories_by_hand(
    conn: sqlite3.Connection, payments: list[tuple[int, Entry]], entries: list[Entry], done: Restored
) -> None:
    printed, said, splits = dict(payments), load_confirmed(conn), load_splits(conn)
    chosen = dict(conn.execute("SELECT txn_id, category FROM bank_choices").fetchall())
    for n, txn_id, e in _by_hand(payments, CATEGORIES, entries, done):
        category, key = e.get("category"), payment_said(txn_id)
        if not isinstance(category, str) or not cat.fits(category, printed[txn_id]["direction"]):
            done.miss(CATEGORIES, n, "this version has no such category for money that way")
            continue
        if txn_id in splits:
            done.miss(CATEGORIES, n, "this payment is split, so its parts have the categories")
            continue
        before = chosen.get(txn_id)
        # A category chosen before that wasn't yet kept as the person's word is saved as one.
        if done.note(CATEGORIES, None if before == category != said.get(key) else before, category):
            set_choice(conn, txn_id, category)
            set_confirmed(conn, {key: category})


def _splits_by_hand(
    conn: sqlite3.Connection, payments: list[tuple[int, Entry]], entries: list[Entry], done: Restored
) -> None:
    if not entries:
        return
    printed, saved = dict(payments), load_splits(conn)
    snapshot = load_snapshot(conn, load_ledger(conn))
    txns = snapshot.book.by_id()
    matched = {
        t.id for i in snapshot.reconciliation.items if i.status in (MATCHED, MATCHED_FAMILY)
        for p in i.payments for t in p.txns
    }
    for n, txn_id, e in _by_hand(payments, SPLITS, entries, done):
        try:
            split = _read_split(e, printed[txn_id], saved.get(txn_id, ())) if entries_of(e, "parts") else None
        except (LoanError, SplitError) as exc:
            done.miss(SPLITS, n, str(exc).removesuffix("."))
            continue
        if split and txn_id not in saved and (fault := split_fault(txns[txn_id], matched=txn_id in matched)):
            done.miss(SPLITS, n, fault.removesuffix("."))
        elif done.note(SPLITS, saved.get(txn_id), split):
            set_split(conn, txn_id, split)


def _notes_by_hand(
    conn: sqlite3.Connection, payments: list[tuple[int, Entry]], entries: list[Entry], done: Restored
) -> None:
    """Saves each note and says what it leads to."""
    saved = load_notes(conn)
    given: dict[int, int] = {}
    for n, txn_id, e in _by_hand(payments, NOTES, entries, done):
        try:
            note = checked_note(text_in(e, "note"), today_ist(), saved.get(txn_id))
        except (LoanError, NoteError) as exc:
            done.miss(NOTES, n, str(exc).removesuffix("."))
            continue
        given[txn_id] = n
        if done.note(NOTES, saved.get(txn_id), note):
            set_note(conn, txn_id, note)
    if given:
        book = load_snapshot(conn, load_ledger(conn)).book
        for t in book.txns:
            if t.id in given and (offer := note_suggestion(book, t)):
                done.notes.append(
                    f"{LABELS[NOTES]}, entry {given[t.id]}: it reads as “{cat.BY_KEY[offer.category].label}”. "
                    "Nothing is filed until you choose that in Bank."
                )


def _premiums(conn: sqlite3.Connection, data: Entry, done: Restored) -> None:
    saved = Counter(load_premiums(conn))
    for n, e in enumerate(data[PREMIUMS], 1):
        owner = _find_owner(conn, e.get("owner"))
        if owner is None:
            done.miss(PREMIUMS, n, "this family member isn't here")
            continue
        try:
            premium = checked_premium(
                HandPremium(
                    owner, e["type"], e["insurer"], Decimal(e["amount"]), date.fromisoformat(e["date"]), e["every"],
                    e.get("last4") or "",
                ),
                today_ist(),
            )
        except InsuranceError as exc:
            done.miss(PREMIUMS, n, str(exc).removesuffix("."))
        except (KeyError, TypeError, ValueError, AttributeError, InvalidOperation):
            done.miss(PREMIUMS, n, "the entry is damaged")
        else:
            # Two that are the same are two premiums, so each one here answers for one in the file.
            if saved[premium]:
                saved[premium] -= 1
                done.already[PREMIUMS] += 1
            else:
                add_premium(conn, premium)
                done.saved[PREMIUMS] += 1


def _claims(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    saved = Counter(load_claims(conn))
    for n, e in enumerate(data[CLAIMS], 1):
        owner = _find_owner(conn, e.get("owner"))
        if owner is None:
            done.miss(CLAIMS, n, "this family member isn't here")
            continue
        try:
            found = [payments.find(p) for p in e["payments"]]
            # Without them the claim would look unanswered, so it waits for its statement.
            if why := next((why for txn_id, why in found if txn_id is None), ""):
                done.miss(CLAIMS, n, f"one of its payments: {why}")
                continue
            claim = checked_claim(
                Claim(
                    owner, e["type"], e["insurer"], e["about"], date.fromisoformat(e["date"]),
                    None if e["amount"] is None else Decimal(e["amount"]), e["status"],
                    tuple(txn_id for txn_id, _ in found if txn_id is not None),
                ),
                today_ist(),
            )
            if saved[claim]:
                saved[claim] -= 1
                done.already[CLAIMS] += 1
            else:
                save_claim(conn, claim)
                done.saved[CLAIMS] += 1
        except InsuranceError as exc:
            done.miss(CLAIMS, n, str(exc).removesuffix("."))
        except (KeyError, TypeError, ValueError, AttributeError, InvalidOperation):
            done.miss(CLAIMS, n, "the entry is damaged")


def _papers(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    for n, e in enumerate(data[POLICIES], 1):
        owner = _find_owner(conn, e.get("owner"))
        if owner is None:
            done.miss(POLICIES, n, "this family member isn't here")
            continue
        try:
            found = [payments.find(p) for p in e["payments"]]
            if why := next((why for txn_id, why in found if txn_id is None), ""):
                done.miss(POLICIES, n, f"one of its payments: {why}")
                continue
            files = [PaperFile(f["file"], f["kind"], f["sha256"]) for f in e["documents"]]
            if not all(isinstance(f.name, str) and f.kind in FILE_KINDS and _SHA_RE.fullmatch(f.sha256) for f in files):
                raise KeyError
            also = [_find_owner(conn, who) for who in e["policy"].get("also_covers", [])]
            if None in also:
                done.miss(POLICIES, n, "someone it covers isn't here")
                continue
            paper = read_paper({**e["policy"], "also_covers": also}, owner, files)
            state = save_paper(conn, replace(paper, payments=tuple(i for i, _ in found if i is not None)))
        except (KeyError, TypeError, AttributeError):
            done.miss(POLICIES, n, "the entry is damaged")
        except (PaperError, LoanError) as exc:
            done.miss(POLICIES, n, str(exc).removesuffix("."))
        else:
            if state == "same":
                done.already[POLICIES] += 1
            else:
                done.saved[POLICIES] += 1
                done.replaced[POLICIES] += state == "changed"


def _links(conn: sqlite3.Connection, data: Entry, done: Restored, payments: _Finder[int]) -> None:
    movements = _records(conn)
    records = _Finder(((m.key, entry) for m, entry in movements), _RECORD)
    keys = {m.key for m, _ in movements}
    people = _people(conn)

    def record(entry: Entry) -> str | None:
        if "key" in entry:
            return entry["key"] if entry["key"] in keys else None
        owner = _find_owner(conn, entry.get("owner"))
        # The label may have changed since; the owner found is who it means.
        return records.find({**entry, "owner": people.get(owner or "", entry.get("owner"))})[0]

    for n, e in enumerate(data[LINKS], 1):
        pairs, linked = e.get("pairs"), e.get("linked") is True
        found: list[tuple[int, str]] = []
        lost = not isinstance(pairs, list) or not pairs
        if lost:
            done.miss(LINKS, n, "the entry is damaged")
        for pair in pairs if isinstance(pairs, list) else []:
            payment = _part(pair, "payment")
            txn_id, why = payments.find(payment)
            key = record(_part(pair, "record"))
            if txn_id is not None and key is not None:
                found.append((txn_id, key))
                continue
            lost = True
            done.miss(
                LINKS, n, why or "its investment record isn't here, or more than one is the same", _about(payment)
            )
        # Part of a link would match the wrong amounts, so it is all or nothing.
        if not found or (linked and lost):
            continue
        if done.note(LINKS, _saved_state(conn, found), "linked" if linked else "rejected"):
            save_links(conn, found, group=secrets.token_hex(8), linked=linked)


def _saved_state(conn: sqlite3.Connection, pairs: list[tuple[int, str]]) -> str | None:
    """How these pairs are saved now: the state when all are in one group, "mixed", or None."""
    rows = [
        conn.execute("SELECT state, link_group FROM bank_links WHERE txn_id = ? AND movement = ?", p).fetchone()
        for p in pairs
    ]
    known = {tuple(r) for r in rows if r}
    if not known:
        return None
    return next(iter(known))[0] if len(known) == 1 and all(rows) else "mixed"


def count_entries(data: Entry) -> dict[str, int]:
    return {
        kind: len(value) if isinstance(value := data.get(kind), list) else int(value is not None)
        for kind in LABELS
    }
