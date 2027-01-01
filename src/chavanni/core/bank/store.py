"""Save bank statements: only new rows are added, and nothing saved is ever changed or dropped."""

from __future__ import annotations

import hashlib
import hmac
import sqlite3
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from chavanni.core.bank.friend_store import (
    FriendCash,
    cash_of,
    load_friend_cash,
    set_friend_cash,
    set_friend_row,
)
from chavanni.core.bank.insurance_store import (
    InsuranceAnswer,
    load_insurance,
    load_insurers,
    load_policy_parts,
    set_insurance,
    set_insurer,
    set_policy_part,
)
from chavanni.core.bank.narration import payee_key
from chavanni.core.bank.notes import Note, load_notes, set_note
from chavanni.core.bank.schema import (
    bank_schema_version,
    bump_revision,
    ensure_bank_schema,
    get_meta,
    has_table,
    now_text,
    set_meta,
)
from chavanni.core.bank.splits import Split, load_splits, set_split
from chavanni.core.bank.statement import BankRow, BankStatement, BankStatementError
from chavanni.core.db.connect import write_tx
from chavanni.core.log_redaction import mask_pans_in_filename

PERSON = "person"
HUF = "huf"
OTHER = "other"
SMALL_AMOUNT_KEY = "small_amount_limit"
NOT_RECURRING = "not_recurring"
# Answers about one that no longer shows in the bank.
PAYING = "paying"
ENDED = "ended"
# The version of the bank tables that added these answers. A read-only command can meet an older one.
_RECURRING_SINCE = 4


@dataclass(frozen=True, slots=True)
class BankAccount:
    id: int
    bank: str
    last4: str
    holder: str
    owner_kind: str
    # The person's `pan_id`; for a HUF or an unknown holder, a key of its own.
    owner_id: str
    owner_label: str

    @property
    def label(self) -> str:
        return f"{self.bank} ••{self.last4}"


@dataclass(frozen=True, slots=True)
class Coverage:
    account_id: int
    start: date
    end: date


@dataclass(slots=True)
class ImportPlan:
    """What saving a statement would do. `problems` stop it."""

    statement: BankStatement
    owner_kind: str
    owner_id: str
    owner_label: str
    known_account: bool
    new_rows: list[tuple[int, int, BankRow]]
    already_saved: int
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def number_hash(conn: sqlite3.Connection, bank: str, number: str) -> str:
    key = bytes.fromhex(get_meta(conn, "hash_key") or "")
    digits = number.lstrip("0")
    return hmac.new(key, f"{bank}:{digits}".encode(), hashlib.sha256).hexdigest()


def load_accounts(conn: sqlite3.Connection) -> list[BankAccount]:
    return [
        BankAccount(**dict(row))
        for row in conn.execute(
            "SELECT id, bank, last4, holder, owner_kind, owner_id, owner_label "
            "FROM bank_accounts ORDER BY id"
        )
    ]


def load_coverage(conn: sqlite3.Connection) -> list[Coverage]:
    """The days each account's statements cover, with touching periods joined."""
    joined: list[Coverage] = []
    for row in conn.execute(
        "SELECT account_id, period_from, period_to FROM bank_statements "
        "ORDER BY account_id, period_from, period_to"
    ):
        start, end = date.fromisoformat(row[1]), date.fromisoformat(row[2])
        last = joined[-1] if joined else None
        if last and last.account_id == row[0] and start <= last.end + timedelta(days=1):
            joined[-1] = Coverage(last.account_id, last.start, max(last.end, end))
        else:
            joined.append(Coverage(row[0], start, end))
    return joined


def covers(coverage: Iterable[Coverage], account_ids: Collection[int], start: date, end: date) -> bool:
    """Whether one of these accounts has statements for all of these days."""
    return any(c.account_id in account_ids and c.start <= start and end <= c.end for c in coverage)


def is_huf_pan(pan: str) -> bool:
    """The 4th letter of a PAN says what its holder is; H is a HUF."""
    return pan[3:4].upper() == "H"


def find_owner(conn: sqlite3.Connection, statement: BankStatement) -> tuple[str, str, str]:
    """(kind, id, label) of whose account this is. A HUF is an owner of its own, never the person."""
    holder = " ".join(statement.holder.replace("(", " ").replace(")", " ").split())
    if statement.is_huf:
        name = " ".join(w for w in holder.split() if w != "HUF").title()
        huf_id = f"huf:{name.casefold()}"
        linked = conn.execute(
            "SELECT p.pan_id, p.label FROM bank_huf_links l JOIN pans p ON p.pan_id = l.pan_id "
            "WHERE l.huf_id = ?", (huf_id,)
        ).fetchone()
        return (HUF, str(linked[0]), str(linked[1])) if linked else (HUF, huf_id, f"{name} HUF")
    people = conn.execute("SELECT pan, pan_id, label FROM pans").fetchall()
    for pan, pan_id, label in people:
        if statement.holder_pan and pan == statement.holder_pan:
            return PERSON, str(pan_id), str(label)
    words = set(holder.split())
    matches = [p for p in people if not is_huf_pan(p[0]) and set(str(p[2]).upper().split()) <= words]
    if len(matches) == 1:
        return PERSON, str(matches[0][1]), str(matches[0][2])
    # A bank can misspell its customer: a name already said to be someone's is theirs here too.
    named = conn.execute(
        "SELECT p.pan, p.pan_id, p.label FROM bank_names n JOIN pans p ON p.pan_id = n.owner_id "
        "WHERE n.name = ?", (payee_key(holder),)
    ).fetchone()
    if named and not is_huf_pan(named[0]):
        return PERSON, str(named[1]), str(named[2])
    return OTHER, f"other:{holder.casefold()}", holder.title()


def _canonical(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01')):f}"


RowKey = tuple[str, str, str, str, int]


def row_keys(statement: BankStatement) -> dict[RowKey, BankRow]:
    """Each row by what makes it the same payment as a saved one, in the file's order.

    Not the narration: banks shorten it differently from one download to the next. The balance and
    the count tell apart two equal payments on one day.
    """
    seen: Counter[tuple[str, ...]] = Counter()
    keyed: dict[RowKey, BankRow] = {}
    for row in statement.rows:
        key = (row.date.isoformat(), _canonical(row.debit), _canonical(row.credit), _canonical(row.balance))
        keyed[(*key, seen[key])] = row
        seen[key] += 1
    return keyed


def plan_import(conn: sqlite3.Connection, statement: BankStatement) -> ImportPlan:
    """Compare a checked statement with what is saved. Needs the bank tables to exist."""
    kind, owner_id, label = find_owner(conn, statement)
    found = conn.execute(
        "SELECT id, owner_kind, owner_id, owner_label FROM bank_accounts WHERE number_hash = ?",
        (number_hash(conn, statement.bank, statement.account_number),),
    ).fetchone()
    if found is not None:
        kind, owner_id, label = found[1], found[2], found[3]
    account_id = found[0] if found else None

    positions: Counter[date] = Counter()
    in_file: dict[RowKey, tuple[int, int, BankRow]] = {}
    for key, row in row_keys(statement).items():
        in_file[key] = (positions[row.date], key[-1], row)
        positions[row.date] += 1

    saved = {
        tuple(r)
        for r in conn.execute(
            "SELECT txn_date, debit, credit, balance, occurrence FROM bank_transactions "
            "WHERE account_id = ?",
            (account_id,),
        )
    }
    posted_late = {
        tuple(r)
        for r in conn.execute(
            "SELECT txn_date, debit, credit, balance, occurrence FROM bank_transactions "
            "WHERE account_id = ? AND value_date < ?",
            (account_id, statement.period_from.isoformat()),
        )
    }
    plan = ImportPlan(
        statement=statement,
        owner_kind=kind,
        owner_id=owner_id,
        owner_label=label,
        known_account=account_id is not None,
        new_rows=[item for key, item in in_file.items() if key not in saved],
        already_saved=sum(1 for key in in_file if key in saved),
    )
    if statement.ignored_cells:
        plan.notes.append("Extra columns that aren't the bank's own were ignored.")
    if not statement.summary:
        plan.notes.append(
            "The bank prints no totals in this file, so only the balance of each row was checked."
        )
    if account_id is not None:
        _check_against_saved(conn, account_id, statement, saved - set(in_file) - posted_late, plan)
    return plan


def _check_against_saved(
    conn: sqlite3.Connection,
    account_id: int,
    statement: BankStatement,
    only_saved: set[tuple[object, ...]],
    plan: ImportPlan,
) -> None:
    start, end = statement.period_from.isoformat(), statement.period_to.isoformat()
    covered = [
        (c.start.isoformat(), c.end.isoformat())
        for c in load_coverage(conn) if c.account_id == account_id
    ]
    # The last day of either file may have been cut short by when it was downloaded.
    missing = [k for k in only_saved if start <= str(k[0]) < end]
    if missing:
        plan.problems.append(
            f"{len(missing)} saved transactions for these dates aren't in this file. One of the two "
            "files was changed, or this one is incomplete."
        )
    clash = [
        r for _, _, r in plan.new_rows
        if any(
            a <= (min(r.value_date, r.date) if r.value_date else r.date).isoformat() < b
            for a, b in covered
        )
    ]
    if clash:
        plan.problems.append(
            f"{len(clash)} transactions in this file are for dates that are already saved without "
            "them. One of the two files was changed."
        )
    before = conn.execute(
        "SELECT period_to, closing FROM bank_statements WHERE account_id = ? AND period_to < ? "
        "ORDER BY period_to DESC LIMIT 1",
        (account_id, start),
    ).fetchone()
    after = conn.execute(
        "SELECT period_from, opening FROM bank_statements WHERE account_id = ? AND period_from > ? "
        "ORDER BY period_from LIMIT 1",
        (account_id, end),
    ).fetchone()
    for other, mine, day, touching in (
        (before, statement.opening, "ends", statement.period_from - timedelta(days=1)),
        (after, statement.closing, "starts", statement.period_to + timedelta(days=1)),
    ):
        if other is None:
            continue
        when = date.fromisoformat(other[0])
        if when != touching:
            plan.notes.append(
                f"There is a gap: the nearest saved statement {day} on {when:%d %b %Y}."
            )
        elif Decimal(other[1]) != mine:
            plan.problems.append(
                f"The balance doesn't carry over from the saved statement that {day} on "
                f"{when:%d %b %Y}."
            )


def save_statement(
    conn: sqlite3.Connection, statement: BankStatement, *, raw: bytes, filename: str
) -> ImportPlan:
    """Save a statement in one transaction. Raises BankStatementError when a check fails."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        plan = plan_import(conn, statement)
        if plan.problems:
            raise BankStatementError(plan.problems)
        hashed = number_hash(conn, statement.bank, statement.account_number)
        now = now_text()
        conn.execute(
            "INSERT OR IGNORE INTO bank_accounts "
            "(bank, number_hash, last4, holder, owner_kind, owner_id, owner_label, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                statement.bank, hashed, statement.account_number[-4:], statement.holder,
                plan.owner_kind, plan.owner_id, plan.owner_label, now,
            ),
        )
        account_id = conn.execute(
            "SELECT id FROM bank_accounts WHERE number_hash = ?", (hashed,)
        ).fetchone()[0]
        digest = hashlib.sha256(raw).hexdigest()
        if known := conn.execute(
            "SELECT id FROM bank_statements WHERE account_id = ? AND file_sha256 = ?",
            (account_id, digest),
        ).fetchone():
            fill_source_rows(conn, known[0], statement)
            return plan
        statement_id = conn.execute(
            "INSERT INTO bank_statements (account_id, file_sha256, file_name, period_from, "
            "period_to, opening, closing, row_count, added_count, imported_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                account_id, digest, mask_pans_in_filename(filename),
                statement.period_from.isoformat(), statement.period_to.isoformat(),
                _canonical(statement.opening), _canonical(statement.closing),
                len(statement.rows), len(plan.new_rows), now,
            ),
        ).lastrowid
        conn.executemany(
            "INSERT INTO bank_transactions (account_id, statement_id, txn_date, day_position, "
            "value_date, narration, reference, debit, credit, balance, occurrence, source_row) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    account_id, statement_id, r.date.isoformat(), position,
                    r.value_date.isoformat() if r.value_date else None, r.narration, r.reference,
                    _canonical(r.debit), _canonical(r.credit), _canonical(r.balance), occurrence,
                    r.line,
                )
                for position, occurrence, r in plan.new_rows
            ],
        )
        bump_revision(conn)
    return plan


def fill_source_rows(
    conn: sqlite3.Connection, statement_id: int, statement: BankStatement
) -> int:
    """Give rows saved before row numbers were kept their number in the file that added them.

    Inside the caller's transaction. Returns how many were found; one without exactly the saved
    figures and text in the file is left as it is.
    """
    in_file = row_keys(statement)
    found = []
    for r in conn.execute(
        "SELECT txn_date, debit, credit, balance, occurrence, id, narration, reference "
        "FROM bank_transactions WHERE statement_id = ? AND source_row IS NULL",
        (statement_id,),
    ):
        row = in_file.get(tuple(r)[:5])
        if row is not None and (row.narration, row.reference) == (r["narration"], r["reference"]):
            found.append((row.line, r["id"]))
    conn.executemany("UPDATE bank_transactions SET source_row = ? WHERE id = ?", found)
    return len(found)


def set_family_name(conn: sqlite3.Connection, name: str, owner_id: str | None) -> None:
    """Remember that a name in a narration is this family member, as when a surname differs."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        if owner_id is None:
            conn.execute("DELETE FROM bank_names WHERE name = ?", (payee_key(name),))
        else:
            conn.execute(
                "INSERT INTO bank_names (name, owner_id, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET owner_id = excluded.owner_id",
                (payee_key(name), owner_id, now_text()),
            )
        bump_revision(conn)


def set_choice(conn: sqlite3.Connection, txn_id: int, category: str | None) -> None:
    """The person's own category for one transaction; None goes back to the automatic one."""
    with write_tx(conn):
        if category is None:
            conn.execute("DELETE FROM bank_choices WHERE txn_id = ?", (txn_id,))
        else:
            conn.execute(
                "INSERT INTO bank_choices (txn_id, category, chosen_at) VALUES (?, ?, ?) "
                "ON CONFLICT(txn_id) DO UPDATE SET category = excluded.category, "
                "chosen_at = excluded.chosen_at",
                (txn_id, category, now_text()),
            )
        bump_revision(conn)


def set_payee_rules(
    conn: sqlite3.Connection, payee: str, by_direction: dict[str, str | None]
) -> None:
    """The category for everything to or from a payee; None removes the rule."""
    with write_tx(conn):
        conn.executemany(
            "DELETE FROM bank_rules WHERE payee = ? AND direction = ?",
            [(payee, d) for d, c in by_direction.items() if c is None],
        )
        conn.executemany(
            "INSERT INTO bank_rules (payee, direction, category, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(payee, direction) DO UPDATE SET category = excluded.category",
            [(payee, d, c, now_text()) for d, c in by_direction.items() if c is not None],
        )
        bump_revision(conn)


# ("payment", its id) or ("payee", its direction and name).
Confirmed = tuple[str, str]


def payment_said(txn_id: int) -> Confirmed:
    return "payment", str(txn_id)


def payee_said(payee: str, direction: str) -> Confirmed:
    return "payee", f"{direction}:{payee}"


def load_confirmed(conn: sqlite3.Connection) -> dict[Confirmed, str]:
    """The categories that the person gave themself. A choice or a rule alone doesn't say who made it."""
    if not has_table(conn, "bank_confirmed"):
        return {}
    return {(r[0], r[1]): r[2] for r in conn.execute("SELECT kind, thing, category FROM bank_confirmed ORDER BY 1, 2")}


def set_confirmed(conn: sqlite3.Connection, said: Mapping[Confirmed, str | None]) -> None:
    """Only for the person's own answers, never for what an assistant worked out. None takes one back."""
    with write_tx(conn):
        conn.executemany(
            "DELETE FROM bank_confirmed WHERE kind = ? AND thing = ?", [key for key, c in said.items() if c is None]
        )
        conn.executemany(
            "INSERT INTO bank_confirmed (kind, thing, category, said_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (kind, thing) DO UPDATE SET category = excluded.category, said_at = excluded.said_at",
            [(*key, c, now_text()) for key, c in said.items() if c is not None],
        )
        bump_revision(conn)


def dismiss_loan(conn: sqlite3.Connection, payee: str, dismissed: bool = True) -> None:
    """Never suggest this payee as a loan again; or, when undone, do."""
    with write_tx(conn):
        if dismissed:
            conn.execute(
                "INSERT OR IGNORE INTO bank_dismissed_loans (payee, created_at) VALUES (?, ?)",
                (payee, now_text()),
            )
        else:
            conn.execute("DELETE FROM bank_dismissed_loans WHERE payee = ?", (payee,))
        bump_revision(conn)


@dataclass(frozen=True, slots=True)
class RecurringAnswer:
    # A group of `recurring_payees.py`, or NOT_RECURRING.
    kind: str
    # A key of `recurring.EVERY`, or "" with NOT_RECURRING.
    every: str = ""
    # For one that no longer shows in the bank: PAYING or ENDED. Holds until it shows again.
    unseen: str = ""
    # With PAYING, what was last paid and in which month (2026-01), where the person said.
    amount: Decimal | None = None
    paid_month: str = ""
    # Not part of the answer: two that say the same are equal.
    chosen_at: str = field(default="", compare=False)


def load_recurring(conn: sqlite3.Connection) -> dict[int, RecurringAnswer]:
    if bank_schema_version(conn) < _RECURRING_SINCE:
        return {}
    columns = {str(r[1]) for r in conn.execute("PRAGMA table_info(bank_recurring)")}
    more = "unseen, amount, paid_month" if "unseen" in columns else "'', NULL, NULL"
    return {
        int(r[0]): RecurringAnswer(
            str(r[1]), str(r[2]), str(r[4]), None if r[5] is None else Decimal(r[5]), str(r[6] or ""), str(r[3])
        )
        for r in conn.execute(f"SELECT txn_id, kind, every, chosen_at, {more} FROM bank_recurring ORDER BY txn_id")
    }


def set_recurring(conn: sqlite3.Connection, txn_id: int, answer: RecurringAnswer | None) -> None:
    """Whether the series this payment is part of repeats; None goes back to working it out."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        if answer is None:
            conn.execute("DELETE FROM bank_recurring WHERE txn_id = ?", (txn_id,))
        else:
            conn.execute(
                "INSERT OR REPLACE INTO bank_recurring (txn_id, kind, every, chosen_at, unseen, amount, paid_month) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    txn_id, answer.kind, answer.every, now_text(), answer.unseen,
                    None if answer.amount is None else str(answer.amount), answer.paid_month or None,
                ),
            )
        bump_revision(conn)


# Who pays, who receives, and the first day.
RentRuleKey = tuple[str, str, date]


@dataclass(frozen=True, slots=True)
class RentRule:
    """Transfers from one family member to another that are rent for tax. Both days are included."""

    payer: str
    receiver: str
    start: date
    end: date | None = None
    # Only payments of exactly this much; None takes any amount.
    amount: Decimal | None = None

    @property
    def key(self) -> RentRuleKey:
        return self.payer, self.receiver, self.start

    def fits(self, payer: str, receiver: str, day: date, amounts: Collection[Decimal]) -> bool:
        return (
            (payer, receiver) == (self.payer, self.receiver)
            and self.start <= day and (self.end is None or day <= self.end)
            and (self.amount is None or self.amount in amounts)
        )


def load_rent_choices(conn: sqlite3.Connection) -> dict[int, bool]:
    if not has_table(conn, "bank_family_rent"):
        return {}
    return {
        int(r[0]): bool(r[1])
        for r in conn.execute("SELECT txn_id, is_rent FROM bank_family_rent ORDER BY txn_id")
    }


def load_rent_rules(conn: sqlite3.Connection) -> list[RentRule]:
    if not has_table(conn, "bank_family_rent_rules"):
        return []
    return [
        RentRule(
            str(r[0]), str(r[1]), date.fromisoformat(r[2]), date.fromisoformat(r[3]) if r[3] else None,
            None if r[4] is None else Decimal(r[4]),
        )
        for r in conn.execute(
            "SELECT payer_id, receiver_id, start_date, end_date, amount FROM bank_family_rent_rules "
            "ORDER BY payer_id, receiver_id, start_date"
        )
    ]


def set_rent_choice(conn: sqlite3.Connection, txn_id: int, is_rent: bool | None) -> None:
    """Whether one family transfer is rent for tax; None goes back to the rules and the bank's text."""
    with write_tx(conn):
        if is_rent is None:
            conn.execute("DELETE FROM bank_family_rent WHERE txn_id = ?", (txn_id,))
        else:
            conn.execute(
                "INSERT INTO bank_family_rent (txn_id, is_rent, chosen_at) VALUES (?, ?, ?) "
                "ON CONFLICT(txn_id) DO UPDATE SET is_rent = excluded.is_rent, chosen_at = excluded.chosen_at",
                (txn_id, int(is_rent), now_text()),
            )
        bump_revision(conn)


def set_rent_rule(conn: sqlite3.Connection, key: RentRuleKey, rule: RentRule | None) -> None:
    """Save the rule of this key, in place of one that is there; None removes it."""
    payer, receiver, start = key
    with write_tx(conn):
        conn.execute(
            "DELETE FROM bank_family_rent_rules WHERE payer_id = ? AND receiver_id = ? AND start_date = ?",
            (payer, receiver, start.isoformat()),
        )
        if rule is not None:
            conn.execute(
                "INSERT INTO bank_family_rent_rules "
                "(payer_id, receiver_id, start_date, end_date, amount, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    payer, receiver, start.isoformat(), rule.end and rule.end.isoformat(),
                    None if rule.amount is None else _canonical(rule.amount), now_text(),
                ),
            )
        bump_revision(conn)


@dataclass(slots=True)
class Decisions:
    """What a person said, by what they said it about. None takes an answer back."""

    choices: dict[int, str | None] = field(default_factory=dict)
    # (payee, direction) to a category.
    rules: dict[tuple[str, str], str | None] = field(default_factory=dict)
    # A payee's name to a family member.
    names: dict[str, str | None] = field(default_factory=dict)
    dismissed: dict[str, bool] = field(default_factory=dict)
    recurring: dict[int, RecurringAnswer | None] = field(default_factory=dict)
    # Whether a family transfer is rent for tax.
    rent: dict[int, bool | None] = field(default_factory=dict)
    rent_rules: dict[RentRuleKey, RentRule | None] = field(default_factory=dict)
    insurance: dict[int, InsuranceAnswer | None] = field(default_factory=dict)
    # An insurer's name to what everything with it insures.
    insurers: dict[str, str | None] = field(default_factory=dict)
    # Premiums told apart, to the policy each is of.
    policy_parts: dict[int, str | None] = field(default_factory=dict)
    # Payments to the friend each was really for.
    friend_rows: dict[int, str | None] = field(default_factory=dict)
    # A friend's name to all the cash that came back from them.
    friend_cash: dict[str, Sequence[FriendCash]] = field(default_factory=dict)
    notes: dict[int, Note | None] = field(default_factory=dict)
    splits: dict[int, Split | None] = field(default_factory=dict)
    # Categories the person gave in their own words, by `payment_said` or `payee_said`.
    confirmed: dict[Confirmed, str | None] = field(default_factory=dict)


def decide(conn: sqlite3.Connection, new: Decisions) -> Decisions:
    """Save them all in one transaction. Returns what was there before: deciding that undoes this."""
    with write_tx(conn):
        choices = dict(conn.execute("SELECT txn_id, category FROM bank_choices").fetchall())
        rules = {(r[0], r[1]): r[2] for r in conn.execute("SELECT payee, direction, category FROM bank_rules")}
        names = dict(conn.execute("SELECT name, owner_id FROM bank_names").fetchall())
        dismissed = {r[0] for r in conn.execute("SELECT payee FROM bank_dismissed_loans")}
        recurring = load_recurring(conn)
        rent, rent_rules = load_rent_choices(conn), {r.key: r for r in load_rent_rules(conn)}
        insurance, insurers = load_insurance(conn), load_insurers(conn)
        parts, confirmed = load_policy_parts(conn), load_confirmed(conn)
        friends = dict(conn.execute("SELECT txn_id, friend FROM bank_friend_rows").fetchall())
        cash, notes, splits = load_friend_cash(conn), load_notes(conn), load_splits(conn)
        before = Decisions(
            {k: choices.get(k) for k in new.choices}, {k: rules.get(k) for k in new.rules},
            {k: names.get(k) for k in new.names}, {k: k in dismissed for k in new.dismissed},
            {k: recurring.get(k) for k in new.recurring},
            {k: rent.get(k) for k in new.rent}, {k: rent_rules.get(k) for k in new.rent_rules},
            {k: insurance.get(k) for k in new.insurance}, {k: insurers.get(k) for k in new.insurers},
            {k: parts.get(k) for k in new.policy_parts},
            {k: friends.get(k) for k in new.friend_rows}, {k: cash_of(cash, k) for k in new.friend_cash},
            {k: notes.get(k) for k in new.notes}, {k: splits.get(k) for k in new.splits},
            {k: confirmed.get(k) for k in new.confirmed},
        )
        for txn_id, category in new.choices.items():
            set_choice(conn, txn_id, category)
        for (payee, direction), category in new.rules.items():
            set_payee_rules(conn, payee, {direction: category})
        for name, owner_id in new.names.items():
            set_family_name(conn, name, owner_id)
        for payee, hide in new.dismissed.items():
            dismiss_loan(conn, payee, hide)
        for txn_id, answer in new.recurring.items():
            set_recurring(conn, txn_id, answer)
        for txn_id, is_rent in new.rent.items():
            set_rent_choice(conn, txn_id, is_rent)
        for key, rule in new.rent_rules.items():
            set_rent_rule(conn, key, rule)
        for txn_id, said in new.insurance.items():
            set_insurance(conn, txn_id, said)
        for payee, kind in new.insurers.items():
            set_insurer(conn, payee, kind)
        for txn_id, part in new.policy_parts.items():
            set_policy_part(conn, txn_id, part)
        for txn_id, friend in new.friend_rows.items():
            set_friend_row(conn, txn_id, friend)
        for friend, returned in new.friend_cash.items():
            set_friend_cash(conn, friend, returned)
        for txn_id, note in new.notes.items():
            set_note(conn, txn_id, note)
        for txn_id, split in new.splits.items():
            set_split(conn, txn_id, split)
        set_confirmed(conn, new.confirmed)
    return before


def set_small_amount(conn: sqlite3.Connection, limit: Decimal) -> None:
    with write_tx(conn):
        set_meta(conn, SMALL_AMOUNT_KEY, _canonical(limit))
        bump_revision(conn)


def save_links(
    conn: sqlite3.Connection, pairs: Iterable[tuple[int, str]], *, group: str, linked: bool
) -> None:
    """Link bank rows to investment records by hand, or remember that they don't belong together."""
    with write_tx(conn):
        conn.executemany(
            "INSERT INTO bank_links (txn_id, movement, link_group, state, created_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(txn_id, movement) DO UPDATE SET "
            "link_group = excluded.link_group, state = excluded.state",
            [(t, m, group, "linked" if linked else "rejected", now_text()) for t, m in pairs],
        )
        bump_revision(conn)
