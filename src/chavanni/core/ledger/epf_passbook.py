"""What the rows of EPFO member passbooks add to one person's EPF balance.

EPFO gives a person one UAN for life and a new member ID, with its own passbook, at each job. The
app keeps one EPF holding per UAN, so some passbook rows are the same rupees seen twice:

- each year opens with the balance the year before closed with;
- a transfer leaves the old member ID's passbook and arrives in the new one's.

Those rows are saved as the passbook prints them, and what each adds is worked out here every time
the ledger is read: the stated amount less what other rows already explain. So files can be
imported in any order, one at a time or again later, and undoing one needs no repair.
See docs/tax-rules.md#epf-passbook-rows.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from chavanni.core.ledger.models import Ledger, LedgerEvent

PASSBOOK_KEY = "epf_passbook"
ZERO = Decimal("0")

OPENING = "opening"
CONTRIBUTION = "contribution"
TRANSFER_IN = "transfer_in"
TRANSFER_OUT = "transfer_out"
INTEREST = "interest"
WITHDRAWAL = "withdrawal"
# Money the closing balance has but no row of the passbook explains.
UNLISTED = "unlisted"
# A transfer or withdrawal took more than the passbook's rows add up to. Contributions and transfers
# are always listed, so the rest is interest that EPFO paid but didn't print.
UNPRINTED_INTEREST = "unprinted_interest"

_EVENT_TYPE = {
    OPENING: "OPENING_LOT",
    CONTRIBUTION: "CONTRIBUTION",
    TRANSFER_IN: "TRANSFER_IN",
    TRANSFER_OUT: "TRANSFER_OUT",
    INTEREST: "INTEREST",
    WITHDRAWAL: "WITHDRAWAL",
    UNLISTED: "CONTRIBUTION",
    UNPRINTED_INTEREST: "INTEREST",
}


@dataclass(frozen=True, slots=True)
class PassbookRow:
    """One row of one member ID's passbook. `key` is the caller's own name for it."""

    key: object
    member: str
    fy: int
    role: str
    amount: Decimal
    # Transfers in: the member ID it came from, when the passbook says.
    source: str | None = None
    # Unlisted money: the closing balance it belongs to.
    closing: Decimal | None = None


def event_type_of(role: str) -> str:
    return _EVENT_TYPE[role]


def passbook_detail(detail: object) -> Mapping[str, Any] | None:
    found = detail.get(PASSBOOK_KEY) if isinstance(detail, Mapping) else None
    return found if isinstance(found, Mapping) else None


def passbook_row(key: object, event_type: str, amount: Decimal, detail: object) -> PassbookRow | None:
    """None for other rows, and for a passbook row whose type the user changed."""
    book = passbook_detail(detail)
    if book is None or _EVENT_TYPE.get(str(book.get("role"))) != event_type:
        return None
    closing = book.get("closing")
    return PassbookRow(
        key, str(book["member"]), int(book["fy"]), str(book["role"]), amount,
        str(book["source"]) if book.get("source") else None,
        Decimal(str(closing)) if closing is not None else None,
    )


def same_slot(a: object, b: object) -> bool:
    """Whether two rows state the same one figure of the same year, such as its interest.

    Any other two rows are separate entries: each passbook's rows add up to its printed totals.
    """
    one, two = passbook_detail(a), passbook_detail(b)
    if one is None or two is None:
        return one is two
    keys = ("member", "fy", "role")
    return one["role"] in (INTEREST, OPENING) and all(one[k] == two[k] for k in keys)


@dataclass(slots=True)
class _Book:
    """One member ID's passbooks on their own, by financial year."""

    balance: dict[int, Decimal]
    # What had come in by the end of each year, less withdrawals. It is still the person's,
    # wherever it was transferred.
    came_in: dict[int, Decimal]
    added: dict[object, Decimal]
    # (opening row, last earlier year with rows, what the earlier rows don't explain)
    openings: list[tuple[PassbookRow, int | None, Decimal]]


def _read_book(rows: Iterable[PassbookRow]) -> _Book:
    years: dict[int, dict[str, list[PassbookRow]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        years[row.fy][row.role].append(row)
    book = _Book({}, {}, {}, [])
    balance = sent = ZERO
    before: int | None = None
    for fy, of in sorted(years.items()):
        for row in of[OPENING]:
            missing = max(ZERO, row.amount - balance)
            book.openings.append((row, before, missing))
            balance += missing
        balance += sum((r.amount for role in (CONTRIBUTION, TRANSFER_IN, INTEREST) for r in of[role]), ZERO)
        balance -= sum((r.amount for role in (WITHDRAWAL, TRANSFER_OUT) for r in of[role]), ZERO)
        sent += sum((r.amount for r in of[TRANSFER_OUT]), ZERO)
        for row in of[UNPRINTED_INTEREST]:
            book.added[row.key] = min(row.amount, max(ZERO, -balance))
            balance += book.added[row.key]
        for row in of[UNLISTED]:
            book.added[row.key] = min(row.amount, max(ZERO, (row.closing or ZERO) - balance))
            balance += book.added[row.key]
        book.balance[fy], book.came_in[fy] = balance, balance + sent
        before = fy
    return book


def printed_day(book: Mapping[str, Any], day: date) -> date:
    """The date beside a row in the PDF: openings and interest are printed with the 31 March they run to."""
    if book["role"] == OPENING:
        return date(int(book["fy"]), 3, 31)
    return date(int(book["fy"]) + 1, 3, 31) if book["role"] == INTEREST else day


def balance_before(rows: Iterable[PassbookRow], member: str, fy: int) -> Decimal | None:
    """What a member ID's saved rows add up to when a year begins; None without earlier rows."""
    earlier = _read_book(r for r in rows if r.member == member and r.fy < fy).balance
    return earlier[max(earlier)] if earlier else None


def amounts_added(rows: Iterable[PassbookRow]) -> dict[object, Decimal]:
    """What each opening, transfer, unlisted and unprinted-interest row adds to one UAN's balance."""
    by_member: dict[str, list[PassbookRow]] = defaultdict(list)
    for row in rows:
        by_member[row.member].append(row)
    books = {member: _read_book(own) for member, own in by_member.items()}
    added = {key: amount for book in books.values() for key, amount in book.added.items()}
    came_in = {member: book.came_in for member, book in books.items()}
    openings = [o for book in books.values() for o in book.openings]
    outs = [r for own in by_member.values() for r in own if r.role == TRANSFER_OUT]
    ins = [r for own in by_member.values() for r in own if r.role == TRANSFER_IN]

    # How much of each member ID's money has been seen arriving elsewhere.
    claimed: dict[str, Decimal] = defaultdict(Decimal)

    def still_there(member: str, fy: int) -> Decimal:
        upto = [y for y in came_in.get(member, {}) if y <= fy]
        return max(ZERO, came_in[member][max(upto)] - claimed[member]) if upto else ZERO

    def claim_transfers_out(row: PassbookRow, wanted: Decimal, first: int | None, last: int) -> Decimal:
        got = ZERO
        for member in sorted({o.member for o in outs if o.member != row.member}):
            left = sum((o.amount for o in outs if o.member == member and o.fy <= last), ZERO)
            if first is not None and not any(o.member == member and first <= o.fy <= last for o in outs):
                continue
            part = min(wanted - got, max(ZERO, left - claimed[member]), still_there(member, last))
            claimed[member] += part
            got += part
        return got

    # Transfers that name where they came from go first: they are facts, the rest is matching.
    for row in sorted(ins, key=lambda r: (r.source is None, r.fy)):
        if row.source is not None:
            part = min(row.amount, still_there(row.source, row.fy))
            claimed[row.source] += part
        else:
            part = claim_transfers_out(row, row.amount, None, row.fy)
        added[row.key] = row.amount - part
    for row, last_seen, missing in sorted(openings, key=lambda o: o[0].fy):
        added[row.key] = missing - claim_transfers_out(row, missing, last_seen, row.fy - 1)
    for row in outs:
        added[row.key] = ZERO
    return added


def apply_passbook_rows(ledger: Ledger) -> None:
    """Replace each stated passbook amount with what it adds.

    A transfer that adds nothing leaves `events` but stays in the list of transactions, as its
    passbook shows it. Money that arrived from a passbook that isn't imported is an opening balance.
    """
    books: dict[tuple[int, int], list[PassbookRow]] = defaultdict(list)
    for ev in ledger.events:
        if PASSBOOK_KEY in ev.detail and (row := passbook_row(ev.id, ev.event_type, ev.amount, ev.detail)):
            books[(ev.account_id, ev.instrument_id)].append(row)
    if not books:
        return
    added: dict[object, Decimal] = {}
    for rows in books.values():
        added.update(amounts_added(rows))
    events: list[LedgerEvent] = []
    moved: dict[int, LedgerEvent] = {}
    for ev in ledger.events:
        amount = added.get(ev.id)
        if amount is None:
            events.append(ev)
            continue
        if ev.event_type in ("TRANSFER_IN", "TRANSFER_OUT"):
            moved[ev.id] = ev
        if amount <= ZERO:
            continue
        if amount == ev.amount and ev.event_type != "TRANSFER_IN":
            events.append(ev)
            continue
        opening = ev.event_type in ("TRANSFER_IN", "OPENING_LOT")
        # Part of an amount has no known split; without one it counts as the person's own share.
        detail = {k: v for k, v in ev.detail.items() if k not in ("employee_amount", "employer_amount")}
        events.append(
            replace(
                ev,
                event_type="OPENING_LOT" if opening else ev.event_type,
                quantity=Decimal(1) if opening else ev.quantity,
                price=amount if opening else ev.price,
                amount=amount,
                detail=detail,
            )
        )
    ledger.events = events
    ledger.moved_rows = {**ledger.moved_rows, **moved}
