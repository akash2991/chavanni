"""Find a payment from whatever a person copies out of a statement.

A reference, a whole line, a name, an amount, a date, words from a note, or a mix. Rows that fit all of it come newest
first, then rows that have it only inside a longer number; without either, the closest ones. Investment records that have no
bank payment are searched the same way.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from chavanni.core.bank import categories as cat
from chavanni.core.bank import reconcile as rec
from chavanni.core.bank.book import Txn
from chavanni.core.bank.splits import Split
from chavanni.core.bank.summary import BankSnapshot
from chavanni.core.ledger.models import ZERO

EXACT = "exact"
ALL_WORDS = "all"
# Only inside a longer number, as 1500 is in many references.
PART = "part"
CLOSEST = "closest"

MAX_SEARCH_LENGTH = 1000
# A shorter piece of a reference would be found in almost every row.
_MIN_REFERENCE_PIECE = 4
_MIN_REFERENCE = 6
# A closest row must fit at least this share of what was typed.
_MIN_SHARE = 0.5

_MONTHS = {
    name: i
    for i, name in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_EDGE, _END = r"(?<![\w/.-])", r"(?![\w/-])"
_DATE_RES = (
    ("ymd", re.compile(rf"{_EDGE}(\d{{4}})-(\d{{1,2}})-(\d{{1,2}}){_END}")),
    ("dmy", re.compile(rf"{_EDGE}(\d{{1,2}})[/.-](\d{{1,2}})[/.-](\d{{4}}|\d{{2}}){_END}")),
    ("dMy", re.compile(rf"{_EDGE}(\d{{1,2}})(?:st|nd|rd|th)?[\s-]*{_MONTH}(?:[\s,-]*(\d{{4}}|\d{{2}}(?!\d)))?{_END}", re.I)),
    ("My", re.compile(rf"{_EDGE}{_MONTH}[\s,-]*(\d{{4}}){_END}", re.I)),
)
_UNITS = {"lakh": 5, "lakhs": 5, "lac": 5, "lacs": 5, "l": 5, "crore": 7, "crores": 7, "cr": 7, "k": 3}
_NUMBER = r"(\d+(?:,\d+)*(?:\.\d+)?)"
_AMOUNT_RES = (
    re.compile(rf"(?:₹|\brs\.?|\binr\b)\s*{_NUMBER}(?:\s*(lakhs?|lacs?|crores?|cr|l|k)\b)?(?:/-)?", re.I),
    re.compile(rf"(?<![\w.,-]){_NUMBER}\s*(lakhs?|lacs?|crores?|cr|k)\b", re.I),
    re.compile(r"(?<![\w.,-])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+\.\d{1,2})()(?![\w-])"),
)
_SMALL_WORDS = {"a", "at", "by", "for", "from", "i", "in", "inr", "is", "of", "on", "paid", "rs", "the", "to", "was", "why"}


def squeeze(text: str) -> str:
    """Only letters and digits, in capitals, without zeros in front: how references are compared."""
    return re.sub(r"[^A-Z0-9]", "", text.upper()).lstrip("0")


@dataclass(frozen=True, slots=True)
class Term:
    # date, amount or word.
    kind: str
    raw: str
    day: int | None = None
    month: int | None = None
    year: int | None = None
    amount: Decimal | None = None
    weight: int = 1


@dataclass(slots=True)
class Record:
    """What one row can be found by."""

    amounts: set[Decimal]
    days: set[date]
    refs: set[str]
    text: str
    # The bank's own text, squeezed: a pasted line may break in other places.
    line: str = ""
    squeezed: str = field(init=False)
    words: set[str] = field(init=False)

    def __post_init__(self) -> None:
        self.squeezed = re.sub(r"[^A-Z0-9]", "", self.text.upper())
        self.words = set(re.findall(r"[A-Z0-9]+", self.text.upper()))


@dataclass(frozen=True, slots=True)
class Hit:
    how: str
    share: float
    how_well: int
    day: date
    # A bank row, or an investment record without one and where it stands.
    txn: Txn | None = None
    item: rec.Item | None = None
    movement: rec.Movement | None = None
    # When only some parts of a split payment fit, what they come to.
    parts_fit: Decimal | None = None

    @property
    def counted(self) -> Decimal:
        """What the totals of a search have of it."""
        if self.parts_fit is not None:
            return self.parts_fit
        return self.txn.amount if self.txn else ZERO

    @property
    def owner_id(self) -> str:
        return self.txn.account.owner_id if self.txn else self.movement.owner_id if self.movement else ""


# --- Reading what was typed ------------------------------------------------------------------


def read_terms(typed: str) -> list[Term]:
    """Dates first, then amounts, then every other word."""
    rest = typed
    terms: list[Term] = []

    def take(match: re.Match[str], term: Term | None) -> str:
        if term is None:
            return match[0]
        terms.append(term)
        return " "

    for style, pattern in _DATE_RES:
        rest = pattern.sub(lambda m, style=style: take(m, _date_term(style, m)), rest)
    for pattern in _AMOUNT_RES:
        rest = pattern.sub(lambda m: take(m, _amount_term(m)), rest)
    words = re.findall(r"[^\W_]+", rest)
    useful = [w for w in words if w.casefold() not in _SMALL_WORDS]
    if not useful and not terms:
        useful = words
    terms += [
        Term("word", w, amount=Decimal(w) if w.isdecimal() and w.isascii() and len(w) <= 12 else None,
             weight=3 if sum(c.isdigit() for c in w) >= _MIN_REFERENCE else 1)
        for w in useful
    ]
    return terms


def _date_term(style: str, m: re.Match[str]) -> Term | None:
    day: int | None
    if style == "ymd":
        year, month, day = int(m[1]), int(m[2]), int(m[3])
    elif style == "dmy":
        day, month, year = int(m[1]), int(m[2]), int(m[3])
    elif style == "dMy":
        day, month = int(m[1]), _MONTHS[m[2][:3].lower()]
        year = int(m[3]) if m[3] else None
    else:
        day, month, year = None, _MONTHS[m[1][:3].lower()], int(m[2])
    if year is not None and year < 100:
        year += 2000
    try:
        date(year or 2024, month, day or 1)
    except ValueError:
        return None
    return Term("date", m[0], day, month, year, weight=2)


def _amount_term(m: re.Match[str]) -> Term | None:
    try:
        amount = Decimal(m[1].replace(",", "")).scaleb(_UNITS.get((m[2] or "").lower(), 0))
    except InvalidOperation:
        return None
    return Term("amount", m[0], amount=amount, weight=2)


# --- Does a row fit? -------------------------------------------------------------------------


_NO, _WITHIN, _WHOLE = 0, 1, 2


def _fits(term: Term, r: Record) -> int:
    """`_WITHIN` when it is only part of a longer number: 1500 is also inside many references."""
    if term.kind == "date" and any(
        (term.day in (None, d.day)) and term.month == d.month and term.year in (None, d.year)
        for d in r.days
    ):
        return _WHOLE
    if term.amount is not None and any(
        # Typed without paise, it also means the amount with them.
        a == term.amount or ("." not in term.raw and int(a) == term.amount) for a in r.amounts
    ):
        return _WHOLE
    raw = re.sub(r"[^A-Z0-9]", "", term.raw.upper())
    piece = squeeze(raw)
    if not piece:
        return _NO
    if any(c.isdigit() for c in piece):
        # Never across two numbers printed side by side.
        if any(piece == w.lstrip("0") for w in (*r.words, *r.refs)):
            return _WHOLE
        parts = [p for p in (raw, piece) if len(p) >= _MIN_REFERENCE_PIECE]
        return _WITHIN if any(p in w for p in parts for w in (*r.words, *r.refs)) else _NO
    if len(piece) >= _MIN_REFERENCE_PIECE:
        return _WHOLE if piece in r.squeezed else _NO
    return _WHOLE if any(w.startswith(piece) for w in r.words) else _NO


def _judge(whole: str, terms: list[Term], r: Record) -> tuple[str, float, int] | None:
    """How a row fits, the share of what was typed that it fits, and how well."""
    fits = [_fits(t, r) for t in terms]
    every = ALL_WORDS if _WITHIN not in fits else PART
    how_well = sum(fits)
    total = sum(t.weight for t in terms)
    share = sum(t.weight for t, fit in zip(terms, fits, strict=True) if fit) / total if total else 0.0
    if len(r.line) >= 12 and r.line in whole:
        # The same line can come every month: a date or amount pasted with it decides.
        return EXACT, share, how_well
    digits = sum(c.isdigit() for c in whole)
    if len(whole) >= _MIN_REFERENCE and digits * 2 >= len(whole):
        if whole in r.refs:
            return EXACT, 1.0, how_well
        if any(whole in ref for ref in r.refs):
            return PART, 1.0, how_well
    if any(
        t.kind == "word" and t.weight == 3 and squeeze(t.raw) in r.refs for t in terms
    ):
        return EXACT, share, how_well
    if len(whole) >= 12 and whole in r.line:
        return ALL_WORDS, 1.0, how_well
    if share == 1:
        return every, 1.0, how_well
    return (CLOSEST, share, how_well) if share >= _MIN_SHARE and len(terms) > 1 else None


def _txn_record(
    t: Txn, items: Iterable[rec.Item], labels: dict[str, str], note: str, parts: Split = ()
) -> Record:
    """`parts` are those of a split payment to look at: each fits by its own amount, category and note too."""
    moves = [m for i in items for m in i.movements]
    in_line = {
        squeeze(w) for w in re.findall(r"[A-Za-z0-9]+", t.narration)
        if sum(c.isdigit() for c in w) >= 9
    }
    return Record(
        amounts={t.amount, *(p.amount for p in parts)},
        # The record may be dated a day or two from the payment.
        days={t.posted, *([t.value_date] if t.value_date else []), *(m.day for m in moves)},
        refs={*t.refs, *in_line, squeeze(t.reference)} - {""},
        text=" ".join(
            (
                t.narration, t.reference, t.account.bank, t.account.owner_label, labels.get(t.category, ""),
                *(f"{m.name} {m.provider}" for m in moves), t.provider.name if t.provider else "", note,
                *(f"{labels[p.category]} {p.note}" for p in parts),
            )
        ),
        line=squeeze(t.narration),
    )


def _movement_record(m: rec.Movement, owner: str) -> Record:
    return Record(
        {m.amount, *m.other_amounts}, {m.day}, set(m.refs), f"{m.name} {m.provider} {owner} investment",
    )


def items_by_txn(snapshot: BankSnapshot) -> dict[int, list[rec.Item]]:
    found: dict[int, list[rec.Item]] = {}
    for item in snapshot.reconciliation.items:
        for p in item.payments:
            for t in p.txns:
                found.setdefault(t.id, []).append(item)
    return found


def search(snapshot: BankSnapshot, typed: str) -> list[Hit]:
    """The rows that fit, best first and newest first among equals."""
    typed = typed[:MAX_SEARCH_LENGTH]
    terms, whole = read_terms(typed), squeeze(typed)
    if not terms:
        return []
    labels = {c.key: c.label for c in cat.CATEGORIES}
    by_txn = items_by_txn(snapshot)
    hits: list[Hit] = []
    notes = snapshot.book.notes
    for t in snapshot.book.txns:
        note = notes[t.id].text if t.id in notes else ""
        parts, items = snapshot.book.splits.get(t.id, ()), by_txn.get(t.id, ())
        if fit := _judge(whole, terms, _txn_record(t, items, labels, note, parts)):
            alone = [p for p in parts if _judge(whole, terms, _txn_record(t, items, labels, note, (p,))) == fit]
            fitting = sum((p.amount for p in alone), ZERO) if 0 < len(alone) < len(parts) else None
            hits.append(Hit(*fit, t.posted, txn=t, parts_fit=fitting))
    owners = snapshot.book.family.labels
    for item in snapshot.reconciliation.items:
        if item.payments:
            continue
        for m in item.movements:
            if fit := _judge(whole, terms, _movement_record(m, owners.get(m.owner_id, ""))):
                hits.append(Hit(*fit, m.day, item=item, movement=m))
    exact = [h for h in hits if h.how == EXACT]
    # A pasted line may hold a phone number that other payments share: the row that fits it all wins.
    exact = [h for h in exact if h.share == 1] or exact
    best = exact + [h for h in hits if h.how in (ALL_WORDS, PART)]
    if not best:
        top = max(((h.share, h.how_well) for h in hits), default=None)
        best = [h for h in hits if (h.share, h.how_well) == top]
    best.sort(key=lambda h: (h.day, h.txn.id if h.txn else 0), reverse=True)
    return sorted(best, key=lambda h: h.how == PART)


# --- What to point at ------------------------------------------------------------------------

_AROUND = 14
_LONGEST = 90


def matched_text(text: str, typed: str) -> list[tuple[str, bool]]:
    """The part of a bank's text, or of a note, that was typed, with a little around it: (piece, whether it fits)."""
    terms = [t for t in read_terms(typed[:MAX_SEARCH_LENGTH]) if t.kind != "date"]
    pieces = {squeeze(typed), *(squeeze(t.raw) for t in terms)}
    spans: list[tuple[int, int]] = []
    for piece in sorted(pieces - {""}, key=len, reverse=True):
        # The bank may print spaces or dashes inside it, and zeros in front.
        letters = r"[^A-Za-z0-9]*".join(piece)
        whole = r"(?<![A-Za-z0-9])" if len(piece) < _MIN_REFERENCE_PIECE else ""
        for m in re.finditer(whole + letters, text, re.IGNORECASE):
            if not any(m.start() < end and start < m.end() for start, end in spans):
                spans.append(m.span())
    if not spans:
        return []
    spans.sort()
    start = max(0, spans[0][0] - _AROUND)
    end = min(len(text), start + _LONGEST)
    found: list[tuple[str, bool]] = []
    at, dots = start, "…" if start else ""
    for first, last in spans:
        if first >= end:
            break
        found += [(dots + text[at:first], False), (text[first:min(last, end)], True)]
        at, dots = min(last, end), ""
    found.append((text[at:end] + ("…" if end < len(text) else ""), False))
    return [(piece, hit) for piece, hit in found if piece]
