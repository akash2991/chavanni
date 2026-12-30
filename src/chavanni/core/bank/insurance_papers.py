"""What policy papers say: premiums, cover, key facts and a review, each with its document and page.

A person, or an assistant they use, reads the papers outside Chavanni and writes one JSON file per policy
(docs/cli-and-mcp.md). Nothing here reads or judges a document. Full policy numbers, PANs and Aadhaar
numbers are refused, so none is ever saved.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import PurePosixPath
from typing import Any

from chavanni.core.bank.insurance_store import ONCE, PREMIUM_EVERY, TYPES
from chavanni.core.bank.schema import bump_revision, ensure_bank_schema, has_table, now_text
from chavanni.core.clock import add_months
from chavanni.core.db.connect import write_tx
from chavanni.core.loans.entries import Entry, day_of, entries_of, number_of, text_of
from chavanni.core.log_redaction import mask_pans_in_text

FORMAT = "chavanni-insurance-policy"
VERSION = 1

# Where the facts come from: the policy itself, an agent's proposal, the insurer's general wording, or the family's notes.
POLICY = "policy"
NOTES = "notes"
SOURCES = (POLICY, "proposal", "wording", NOTES)
FILE_KINDS = ("schedule", "terms", "renewal", "receipt", "proposal", "other")
AMOUNT_FACTS = ("sum_insured", "death_cover", "maturity_sum", "bonus")
MATURITY_DATE = "maturity_date"
DATE_FACTS = (MATURITY_DATE, "renewal_date")
TEXT_FACTS = (
    "covered", "waiting_period", "room_rent", "co_pay", "deductible", "no_claim_bonus", "nominee", "add_ons",
    "claim_rules", "note",
)
_MONTHS = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "yearly": 12}
_MAX_AMOUNT = Decimal("1e12")
# Dates and years are the only long runs of digits that a text may have, and the public code of a product.
_ALLOWED_RE = re.compile(r"\b\d{4}-\d\d-\d\d\b|\b(?:19|20)\d\d\b|\b[A-Z]{3,10}\d{5}V\d{6}\b")
_LONG_DIGITS_RE = re.compile(r"\d(?:[ -]?\d){7,}")
_LONG_WORD_RE = re.compile(r"[A-Za-z0-9/-]{9,}")


class PaperError(ValueError):
    """What is wrong with a file, in words for the person. It never repeats what the file says."""


@dataclass(frozen=True, slots=True)
class PaperPremium:
    amount: Decimal | None
    every: str
    first_due: date | None
    last_due: date | None

    def dues(self, until: date) -> list[date]:
        """Every day one was due, up to `until`; none when the first isn't known."""
        if self.first_due is None:
            return []
        if self.every == ONCE:
            return [self.first_due] if self.first_due <= until else []
        end, found, n = min(until, self.last_due or until), [], 0
        while (due := add_months(self.first_due, n * _MONTHS[self.every])) <= end:
            found.append(due)
            n += 1
        return found

    def next_due(self, today: date) -> date | None:
        if self.first_due is None or self.every == ONCE:
            return None
        past = self.dues(today)
        due = add_months(self.first_due, len(past) * _MONTHS[self.every])
        return None if self.last_due and due > self.last_due else due

    def last(self) -> date | None:
        """The day the last one of all is due, where the papers say."""
        if self.every == ONCE:
            return self.first_due
        return (self.dues(self.last_due) or [self.last_due])[-1] if self.last_due else None

    def early(self) -> timedelta:
        """How long before its day a premium can be paid and still be that one."""
        return timedelta(days=min(45, _MONTHS.get(self.every, 12) * 30 // 4))


@dataclass(frozen=True, slots=True)
class Point:
    """A sentence, or a fact's value, and where the papers say it."""

    text: str
    document: str | None = None
    page: int | None = None


@dataclass(frozen=True, slots=True)
class Fact:
    key: str
    value: Point


@dataclass(frozen=True, slots=True)
class Cover:
    name: str
    start: date | None
    end: date | None
    sum_insured: Decimal | None
    document: str | None = None
    page: int | None = None


@dataclass(frozen=True, slots=True)
class Review:
    day: date
    by: str
    covers: tuple[Point, ...]
    watch: tuple[Point, ...]
    alternatives: tuple[Point, ...]


@dataclass(frozen=True, slots=True)
class PaperFile:
    name: str
    kind: str
    sha256: str
    id: int = 0


@dataclass(frozen=True, slots=True)
class Paper:
    # The person insured, who needn't be the one who pays.
    owner_id: str
    type: str
    insurer: str
    name: str
    last4: str
    source: str
    premium: PaperPremium | None
    covers: tuple[Cover, ...]
    facts: tuple[Fact, ...]
    review: Review | None
    # Bank payments of this policy, in and out, whoever paid.
    payments: tuple[int, ...] = ()
    files: tuple[PaperFile, ...] = ()
    id: int = 0
    # Others it covers, like parents. Its cost counts only for `owner_id`.
    also_covers: tuple[str, ...] = ()

    @property
    def matures(self) -> date | None:
        return next((date.fromisoformat(f.value.text) for f in self.facts if f.key == MATURITY_DATE), None)


# --- Read a file -----------------------------------------------------------------------------


def file_name(path: str) -> str:
    """The name a document is known by, with any long number in it cut to its end."""
    name = PurePosixPath(path.replace("\\", "/")).name
    return re.sub(r"\d{8,}", lambda m: f"••{m[0][-4:]}", mask_pans_in_text(name))


def _clean(value: object, what: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PaperError(f"{what} is missing.")
    text = " ".join(value.split())
    if len(text) > limit:
        raise PaperError(f"{what} is longer than {limit} characters.")
    left = _ALLOWED_RE.sub("", text)
    words = _LONG_WORD_RE.findall(left)
    if (
        _LONG_DIGITS_RE.search(left) or mask_pans_in_text(text) != text
        or any(sum(c.isdigit() for c in w) >= 8 for w in words)
    ):
        raise PaperError(f"{what} has what looks like a policy, PAN or Aadhaar number. Write at most its last 4 characters.")
    return text


def _one_of(entry: Entry, name: str, allowed: Sequence[str]) -> str:
    value = text_of(entry, name)
    if value not in allowed:
        raise PaperError(f"“{name}” must be one of: {', '.join(allowed)}.")
    return value


def _amount(entry: Entry, name: str) -> Decimal | None:
    if entry.get(name) is None:
        return None
    value = number_of(entry, name)
    if not value.is_finite() or not 0 < value <= _MAX_AMOUNT:
        raise PaperError(f"“{name}” isn't a possible amount.")
    return value.quantize(Decimal("0.01"))


def _day(entry: Entry, name: str) -> date | None:
    return None if entry.get(name) is None else day_of(entry, name)


def _place(entry: Entry, what: str, files: Iterable[str]) -> tuple[str | None, int | None]:
    """The document and page, where given. The document must be one of the policy's own."""
    document, page = entry.get("document"), entry.get("page")
    if document is None:
        if page is not None:
            raise PaperError(f"{what} has a page but no document.")
        return None, None
    if not isinstance(document, str) or file_name(document) not in files:
        raise PaperError(f"{what} names a document that isn't in “documents”.")
    if page is not None and (not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= 10_000):
        raise PaperError(f"{what} has a page that isn't a number from 1.")
    return file_name(document), page


def _points(entry: Entry, name: str, files: Iterable[str]) -> tuple[Point, ...]:
    return tuple(
        Point(_clean(e.get("text"), what := f"“{name}” {n}", 1000), *_place(e, what, files))
        for n, e in enumerate(entries_of(entry, name), 1)
    )


def _fact(entry: Entry, number: int, files: Iterable[str]) -> Fact:
    what = f"Fact {number}"
    key = _one_of(entry, "key", (*AMOUNT_FACTS, *DATE_FACTS, *TEXT_FACTS))
    if key in AMOUNT_FACTS:
        amount = _amount(entry, "value")
        if amount is None:
            raise PaperError(f"{what} has no value.")
        value = f"{amount:.2f}"
    else:
        value = day_of(entry, "value").isoformat() if key in DATE_FACTS else _clean(entry.get("value"), what, 1000)
    return Fact(key, Point(value, *_place(entry, what, files)))


def _premium(entry: object) -> PaperPremium | None:
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise PaperError("“premium” is damaged.")
    found = PaperPremium(
        _amount(entry, "amount"), _one_of(entry, "every", PREMIUM_EVERY), _day(entry, "first_due"), _day(entry, "last_due")
    )
    if found.first_due and found.last_due and found.last_due < found.first_due:
        raise PaperError("The last premium is due before the first.")
    return found


def _review(entry: object, files: Iterable[str]) -> Review | None:
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise PaperError("“review” is damaged.")
    return Review(
        day_of(entry, "date"), _clean(entry.get("by"), "Who read it", 80),
        _points(entry, "covers", files), _points(entry, "watch", files), _points(entry, "alternatives", files),
    )


def read_paper(entry: Entry, owner_id: str, files: Sequence[PaperFile]) -> Paper:
    """The file's policy without its payments. Raises PaperError, or the ValueError of a field.

    `also_covers` must hold ids here; a file has names, which `import_policy` looks up.
    """
    if entry.get("format") != FORMAT:
        raise PaperError("This isn't a file about an insurance policy.")
    if entry.get("version") != VERSION:
        raise PaperError("Another version of Chavanni wrote this file, in a form this one can't read.")
    last4 = entry.get("last4") or ""
    if not isinstance(last4, str) or not re.fullmatch(r"[A-Za-z0-9]{0,4}", last4):
        raise PaperError("“last4” is at most the last 4 characters of the policy number.")
    names = [f.name for f in files]
    if len(set(names)) != len(names):
        raise PaperError("Two documents have the same name.")
    also = entry.get("also_covers") or []
    if not isinstance(also, list) or not all(isinstance(i, str) and i for i in also):
        raise PaperError("“also_covers” is a list of people.")
    covers = []
    for n, e in enumerate(entries_of(entry, "covers"), 1):
        what = f"Cover {n}"
        start, end = _day(e, "start"), _day(e, "end")
        if start and end and end < start:
            raise PaperError(f"{what} ends before it starts.")
        covers.append(Cover(_clean(e.get("name"), what, 80), start, end, _amount(e, "sum_insured"), *_place(e, what, names)))
    return Paper(
        owner_id, _one_of(entry, "type", TYPES), _clean(entry.get("insurer"), "The insurer", 80),
        _clean(entry.get("name"), "The policy's name", 120), last4.upper(), _one_of(entry, "source", SOURCES),
        _premium(entry.get("premium")), tuple(covers),
        tuple(_fact(e, n, names) for n, e in enumerate(entries_of(entry, "facts"), 1)),
        _review(entry.get("review"), names), files=tuple(files),
        also_covers=tuple(sorted(set(also) - {owner_id})),
    )


# --- Write one -------------------------------------------------------------------------------


def _text(amount: Decimal | None) -> str | None:
    return None if amount is None else f"{amount:.2f}"


def _iso(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


def entry_of(paper: Paper) -> Entry:
    """The policy as a file says it, without the person, payments and documents."""

    def points(found: Iterable[Point]) -> list[Entry]:
        return [{"text": p.text, "document": p.document, "page": p.page} for p in found]

    premium, review = paper.premium, paper.review
    return {
        "format": FORMAT, "version": VERSION, "type": paper.type, "insurer": paper.insurer, "name": paper.name,
        "last4": paper.last4, "source": paper.source, "also_covers": list(paper.also_covers),
        "premium": premium and {
            "amount": _text(premium.amount), "every": premium.every, "first_due": _iso(premium.first_due),
            "last_due": _iso(premium.last_due),
        },
        "covers": [
            {
                "name": c.name, "start": _iso(c.start), "end": _iso(c.end), "sum_insured": _text(c.sum_insured),
                "document": c.document, "page": c.page,
            }
            for c in paper.covers
        ],
        "facts": [
            {"key": f.key, "value": f.value.text, "document": f.value.document, "page": f.value.page} for f in paper.facts
        ],
        "review": review and {
            "date": review.day.isoformat(), "by": review.by, "covers": points(review.covers),
            "watch": points(review.watch), "alternatives": points(review.alternatives),
        },
    }


# --- Saved ones ------------------------------------------------------------------------------


def load_papers(conn: sqlite3.Connection) -> list[Paper]:
    """A read-only command can meet tables from before these."""
    if not has_table(conn, "bank_policies"):
        return []
    files: dict[int, list[PaperFile]] = {}
    for r in conn.execute("SELECT id, policy_id, file_name, kind, sha256 FROM bank_policy_files ORDER BY id"):
        files.setdefault(r[1], []).append(PaperFile(r[2], r[3], r[4], r[0]))
    payments: dict[int, list[int]] = {}
    for policy_id, txn_id in conn.execute("SELECT policy_id, txn_id FROM bank_policy_payments ORDER BY txn_id"):
        payments.setdefault(policy_id, []).append(txn_id)
    found = []
    for r in conn.execute("SELECT id, owner_id, details FROM bank_policies ORDER BY id"):
        details: dict[str, Any] = json.loads(r["details"])
        paper = read_paper(details, r["owner_id"], files.get(r["id"], []))
        found.append(replace(paper, id=r["id"], payments=tuple(payments.get(r["id"], ()))))
    return found


def same_policy(a: Paper, b: Paper) -> bool:
    return (a.owner_id, a.insurer.casefold(), a.name.casefold(), a.last4) == (
        b.owner_id, b.insurer.casefold(), b.name.casefold(), b.last4
    )


def save_paper(conn: sqlite3.Connection, paper: Paper) -> str:
    """Add it, or replace the same policy's. Returns "new", "changed" or "same"."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        papers = load_papers(conn)
        old = next((p for p in papers if same_policy(p, paper)), None)
        if any(set(p.payments) & set(paper.payments) for p in papers if p is not old):
            raise PaperError("One of its payments already belongs to another policy.")
        if old and _content(old) == _content(paper):
            return "same"
        details = json.dumps(entry_of(paper), ensure_ascii=False)
        if old:
            remove_paper(conn, old.id)
        policy_id = conn.execute(
            "INSERT INTO bank_policies (id, owner_id, details, imported_at) VALUES (?, ?, ?, ?)",
            (old and old.id, paper.owner_id, details, now_text()),
        ).lastrowid
        conn.executemany(
            "INSERT INTO bank_policy_payments (txn_id, policy_id) VALUES (?, ?)", [(t, policy_id) for t in paper.payments]
        )
        conn.executemany(
            "INSERT INTO bank_policy_files (policy_id, file_name, kind, sha256) VALUES (?, ?, ?, ?)",
            [(policy_id, f.name, f.kind, f.sha256) for f in paper.files],
        )
        bump_revision(conn)
    return "changed" if old else "new"


def _content(paper: Paper) -> tuple[object, ...]:
    return entry_of(paper), sorted(paper.payments), [(f.name, f.kind, f.sha256) for f in paper.files]


def remove_paper(conn: sqlite3.Connection, policy_id: int) -> bool:
    """Forget what the papers said. The saved originals and the bank payments stay."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        conn.execute("DELETE FROM bank_policy_payments WHERE policy_id = ?", (policy_id,))
        conn.execute("DELETE FROM bank_policy_files WHERE policy_id = ?", (policy_id,))
        gone = conn.execute("DELETE FROM bank_policies WHERE id = ?", (policy_id,)).rowcount > 0
        bump_revision(conn)
    return gone
