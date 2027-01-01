"""Every bank transaction with its category and why, worked out again whenever it is read.

Only facts and the person's own decisions are saved. Everything automatic is derived here, so it
can't go stale when an investment, a rule or another statement is added. The rules, in order: the
person's choice, their payee rule, money coming straight back, family transfer, matched investment,
what the bank or a public merchant's name says, and last the small-amount limit.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.friend_store import FriendCash, load_friend_cash, load_friend_rows
from chavanni.core.bank.narration import Party, payee_key, read_party, references
from chavanni.core.bank.notes import Note, load_notes
from chavanni.core.bank.pairing import pair_best
from chavanni.core.bank.people import FamilyNames, load_family
from chavanni.core.bank.providers import Provider, provider_in
from chavanni.core.bank.schema import get_meta
from chavanni.core.bank.splits import Split, SplitPart, load_splits
from chavanni.core.bank.store import (
    HUF,
    SMALL_AMOUNT_KEY,
    BankAccount,
    Coverage,
    RentRule,
    load_accounts,
    load_coverage,
    load_rent_choices,
    load_rent_rules,
)
from chavanni.core.clock import indian_fy
from chavanni.core.ledger.models import ZERO

FAMILY_WINDOW_DAYS = 4
REVERSAL_WINDOW_DAYS = 10
# A company that pays at least this much in this many months is taken as an employer.
SALARY_MIN_AMOUNT = Decimal("10000")
SALARY_MIN_MONTHS = 3


@dataclass(slots=True, eq=False)
class Txn:
    id: int
    account: BankAccount
    posted: date
    value_date: date | None
    narration: str
    reference: str
    debit: Decimal
    credit: Decimal
    balance: Decimal
    party: Party
    refs: frozenset[str]
    # Who an investment payment names, and the kinds of record it can match.
    provider: Provider | None
    category: str = cat.NEEDS_REVIEW
    # user, rule, or auto.
    source: str = "auto"
    reason: str = ""
    # Whose account is on the other side, for a family transfer.
    other_owner: str | None = None
    # The other side's transaction: of a family transfer, or of a reversed payment.
    pair_id: int | None = None
    # A transfer to or from another member that is rent for tax: still not income or spending here.
    family_rent: bool = False
    # What decided that: user, rule or text; "" when nothing says it is rent.
    rent_source: str = ""
    # When the person split it: each part as a payment of its own, with this one's id.
    parts: tuple[Txn, ...] = ()

    @property
    def counted(self) -> tuple[Txn, ...]:
        """What a figure by category counts: the parts of a split payment, never the whole beside them."""
        return self.parts or (self,)

    def part(self, *categories: str) -> Txn | None:
        """Of a split payment, the part filed under one of these. Any other payment is a part as a whole."""
        return next((p for p in self.parts if p.category in categories), None) if self.parts else self

    @property
    def channels(self) -> tuple[str, ...]:
        """Empty when the name alone doesn't make it an investment."""
        return self.provider.channels if self.provider and not self.provider.also_lends else ()

    @property
    def amount(self) -> Decimal:
        return self.debit or self.credit

    @property
    def moved(self) -> Decimal:
        """What reached the other side, without the bank's charge."""
        return self.amount - self.party.fee

    @property
    def direction(self) -> str:
        return cat.OUT if self.debit else cat.IN

    @property
    def day(self) -> date:
        """The day it counts for: year-end interest is posted on 1 April for the year before."""
        if self.value_date and indian_fy(self.value_date) < indian_fy(self.posted):
            return self.value_date
        return self.posted

    @property
    def fy(self) -> str:
        return indian_fy(self.day)


# A loan that went both ways is settled when less than this is left either way: people round, and send a
# rupee less to stay under a bank's limit.
FRIEND_SETTLED_WITHIN = Decimal(10)


@dataclass(slots=True)
class FriendBalance:
    payee: str
    name: str
    lent: Decimal
    # What the bank's rows show coming back; `cash` is on top of it.
    returned_bank: Decimal
    # None when only cash of an unknown day is known.
    last_day: date | None
    txn_ids: list[int]
    confirmed: bool
    # Why it is suggested, until it is confirmed.
    why: str = ""
    # Nothing but the person's word proves these.
    cash: tuple[FriendCash, ...] = ()

    @property
    def returned_cash(self) -> Decimal:
        return sum((c.amount for c in self.cash), ZERO)

    @property
    def returned(self) -> Decimal:
        return self.returned_bank + self.returned_cash

    @property
    def open_balance(self) -> Decimal:
        """What they still owe; negative when you owe them."""
        return self.lent - self.returned

    @property
    def settled(self) -> bool:
        return bool(self.lent and self.returned) and abs(self.open_balance) < FRIEND_SETTLED_WITHIN


@dataclass(slots=True)
class BankBook:
    txns: list[Txn] = field(default_factory=list)
    accounts: list[BankAccount] = field(default_factory=list)
    coverage: list[Coverage] = field(default_factory=list)
    family: FamilyNames = field(default_factory=FamilyNames)
    small_amount: Decimal = cat.DEFAULT_SMALL_AMOUNT
    dismissed: set[str] = field(default_factory=set)
    choices: dict[int, str] = field(default_factory=dict)
    rules: dict[tuple[str, str], str] = field(default_factory=dict)
    rent_choices: dict[int, bool] = field(default_factory=dict)
    rent_rules: list[RentRule] = field(default_factory=list)
    # Who the person said a payment was for, and what came back in cash.
    friend_rows: dict[int, str] = field(default_factory=dict)
    friend_cash: list[FriendCash] = field(default_factory=list)
    # What the person wrote about a payment.
    notes: dict[int, Note] = field(default_factory=dict)
    splits: dict[int, Split] = field(default_factory=dict)

    def by_id(self) -> dict[int, Txn]:
        return {t.id: t for t in self.txns}


def small_amount_limit(conn: sqlite3.Connection) -> Decimal:
    saved = get_meta(conn, SMALL_AMOUNT_KEY)
    return Decimal(saved) if saved else cat.DEFAULT_SMALL_AMOUNT


def load_book(conn: sqlite3.Connection) -> BankBook:
    """All transactions, oldest first, before categories. Needs the bank tables to exist."""
    accounts = load_accounts(conn)
    by_account = {a.id: a for a in accounts}
    book = BankBook(
        accounts=accounts,
        coverage=load_coverage(conn),
        family=load_family(conn, accounts),
        small_amount=small_amount_limit(conn),
        dismissed={str(r[0]) for r in conn.execute("SELECT payee FROM bank_dismissed_loans")},
        choices={int(r[0]): str(r[1]) for r in conn.execute("SELECT txn_id, category FROM bank_choices")},
        rules={
            (str(r[0]), str(r[1])): str(r[2])
            for r in conn.execute("SELECT payee, direction, category FROM bank_rules")
        },
        rent_choices=load_rent_choices(conn),
        rent_rules=load_rent_rules(conn),
        friend_rows=load_friend_rows(conn),
        friend_cash=load_friend_cash(conn),
        notes=load_notes(conn),
        splits=load_splits(conn),
    )
    for r in conn.execute(
        "SELECT id, account_id, txn_date, value_date, narration, reference, debit, credit, balance "
        "FROM bank_transactions ORDER BY txn_date, account_id, day_position, id"
    ):
        book.txns.append(
            Txn(
                id=r[0],
                account=by_account[r[1]],
                posted=date.fromisoformat(r[2]),
                value_date=date.fromisoformat(r[3]) if r[3] else None,
                narration=r[4],
                reference=r[5],
                debit=Decimal(r[6]),
                credit=Decimal(r[7]),
                balance=Decimal(r[8]),
                party=read_party(r[4]),
                refs=references(r[4], r[5]),
                provider=provider_in(r[4]),
            )
        )
    book.family.learn(t.party for t in book.txns)
    _find_reversals(book)
    _find_family_transfers(book)
    _find_family_rent(book)
    return book


def rule_payee(txn: Txn) -> str:
    """What a payee rule is saved under: the name, or the UPI address when there is no name."""
    return txn.party.payee or payee_key(txn.party.upi_id)


def categorize(book: BankBook, matched: Mapping[int, str]) -> None:
    """Fill in every transaction's category. `matched` has it for those paired with an investment."""
    employers = _employers(book)
    landlords = _landlords(book)
    for t in book.txns:
        t.category, t.source, t.reason = _category(book, t, matched, employers, landlords)
        t.parts = tuple(_part(t, p) for p in book.splits.get(t.id, ()))


def counted(txns: Iterable[Txn]) -> Iterator[Txn]:
    """Payments as figures by category count them (`Txn.counted`). Parts of one payment share its id."""
    for t in txns:
        yield from t.counted


def split_fault(t: Txn, *, matched: bool) -> str:
    """Why a payment can't be split, in words for a person; "" when it can."""
    if t.pair_id is not None:
        return "The other side of this payment is here too, so it can't be split."
    return "This payment is matched with an investment, so it can't be split." if matched else ""


def _part(t: Txn, p: SplitPart) -> Txn:
    return replace(
        t, debit=p.amount if t.debit else ZERO, credit=p.amount if t.credit else ZERO, category=p.category, parts=()
    )


def unexplained(book: BankBook) -> list[Txn]:
    """Payments that no choice, rule, name or bank wording says anything about."""
    employers, landlords = _employers(book), _landlords(book)
    return [t for t in book.txns if _recognised(book, t, {}, employers, landlords) is None]


def _category(
    book: BankBook, t: Txn, matched: Mapping[int, str], employers: set[str], landlords: set[str]
) -> tuple[str, str, str]:
    found = _recognised(book, t, matched, employers, landlords)
    if found is not None:
        return found
    if t.amount < book.small_amount:
        return (
            cat.MISC, "auto",
            f"Not recognised, and under ₹{book.small_amount:,f}",
        )
    return cat.NEEDS_REVIEW, "auto", "Not recognised"


def _recognised(
    book: BankBook, t: Txn, matched: Mapping[int, str], employers: set[str], landlords: set[str]
) -> tuple[str, str, str] | None:
    if t.id in book.splits:
        return cat.SPLIT, "user", "You split this payment"
    chosen = book.choices.get(t.id)
    if chosen:
        return chosen, "user", "You chose this"
    rule = book.rules.get((rule_payee(t), t.direction))
    if rule:
        return rule, "rule", "Your rule for this payee"
    if t.pair_id is not None and t.other_owner is None:
        return cat.REVERSED, "auto", "The same payment came back"
    if t.other_owner is not None:
        who = book.family.labels.get(t.other_owner, "the family")
        verb = "To" if t.debit else "From"
        if t.family_rent:
            who += ", as rent"
        if t.pair_id is not None:
            return cat.FAMILY, "auto", f"{verb} {who}: both sides found"
        return cat.FAMILY, "auto", f"{verb} {who}: other side not seen"
    if t.id in matched:
        return matched[t.id], "auto", "Matched with your investment records"
    if t.amount <= cat.TEST_PAYMENT_MAX:
        return cat.REVERSED, "auto", "Test payment"
    bank = cat.bank_rule(t.narration, t.direction)
    deposit_interest = t.channels == (cat.DEPOSITS,) and bank is not None and bank[0] == "interest"
    if (
        t.channels and t.channels != (cat.DIVIDENDS,)
        and not (bank and bank[0] == "tax") and not deposit_interest
    ):
        return (
            cat.INVESTMENTS if t.debit else cat.INVESTMENT_SOLD, "auto",
            "Paid to a broker, fund or clearing corporation" if t.debit
            else "Paid by a broker, fund or deposit",
        )
    if bank:
        return bank[0], "auto", bank[1]
    if t.credit and t.party.payee in employers and t.account.owner_kind != HUF:
        return cat.SALARY, "auto", "Paid regularly by the same company"
    merchant = cat.merchant_rule(t.party.name, t.party.upi_id, t.party.note, t.direction)
    if merchant:
        return merchant[0], "auto", merchant[1]
    if t.credit and (refund := cat.refund_rule(t.narration, t.party.upi_id)):
        return refund[0], "auto", refund[1]
    if t.debit and t.party.payee in landlords and t.amount >= book.small_amount:
        return "rent", "auto", "You pay this person rent"
    return None


def _employers(book: BankBook) -> set[str]:
    """Companies that pay a salary: they say so, or pay a large amount in several months."""
    months: dict[str, set[tuple[int, int]]] = defaultdict(set)
    found: set[str] = set()
    for t in book.txns:
        name = t.party.payee
        # Only a person earns a salary, never a HUF.
        if t.account.owner_kind == HUF or not t.credit or not name or t.channels:
            continue
        if not cat.is_company(name):
            continue
        rule = cat.merchant_rule(t.party.name, "", t.party.note, cat.IN)
        if rule and rule[0] == cat.SALARY:
            found.add(name)
        elif rule is None and t.credit >= SALARY_MIN_AMOUNT:
            months[name].add((t.posted.year, t.posted.month))
    return found | {name for name, seen in months.items() if len(seen) >= SALARY_MIN_MONTHS}


def _landlords(book: BankBook) -> set[str]:
    """Payees whose payments you called rent more than once."""
    rent: dict[str, int] = defaultdict(int)
    for t in book.txns:
        rule = cat.merchant_rule(t.party.name, "", t.party.note, cat.OUT) if t.debit else None
        if rule and rule[0] == "rent" and t.party.payee:
            rent[t.party.payee] += 1
    return {payee for payee, count in rent.items() if count > 1}


def _bank_number(t: Txn) -> tuple[str, str] | None:
    """A mandate's text is the same every month, but the bank numbers each payment under it."""
    number = t.reference.strip().lstrip("0")
    return (t.narration, number) if not t.refs and len(number) >= 9 else None


def _find_reversals(book: BankBook) -> None:
    """A payment that came back into the same account with the same reference."""
    out = [t for t in book.txns if t.debit and (t.refs or _bank_number(t))]
    back = [t for t in book.txns if t.credit and (t.refs or _bank_number(t))]

    def rank(a: Txn, b: Txn) -> tuple[int, ...] | None:
        days = (b.posted - a.posted).days
        if (
            a.account.id != b.account.id or a.amount != b.amount
            or not 0 <= days <= REVERSAL_WINDOW_DAYS
            or not (a.refs & b.refs or (_bank_number(a) and _bank_number(a) == _bank_number(b)))
        ):
            return None
        return (days,)

    _pair(out, back, rank)


def _find_family_transfers(book: BankBook) -> None:
    """Money from one family account to another, by the names, accounts and references printed.

    A side whose own statement is missing still counts as a family transfer, without a pair.
    """
    family = book.family
    named: dict[int, str | None] = {}
    for t in book.txns:
        if t.pair_id is None and not t.channels:
            named[t.id] = family.owner_of(t.party)
    out = [t for t in book.txns if t.debit and t.id in named]
    into = [t for t in book.txns if t.credit and t.id in named]

    def rank(a: Txn, b: Txn) -> tuple[int, ...] | None:
        days = (b.posted - a.posted).days
        if a.account.id == b.account.id or a.moved != b.amount or abs(days) > FAMILY_WINDOW_DAYS:
            return None
        same_reference = bool(a.refs & b.refs)
        # A name on one side must be the other account's owner; an unnamed side can't object.
        agree = [
            (named[t.id] == o.account.owner_id) if named[t.id] or t.party.payee else None
            for t, o in ((a, b), (b, a))
        ]
        if not same_reference and (False in agree or True not in agree):
            return None
        return (0 if same_reference else 1, -agree.count(True), abs(days))

    _pair(out, into, rank)
    for t in book.txns:
        if t.id not in named:
            continue
        if t.pair_id is None and named[t.id]:
            t.other_owner = named[t.id]
    by_id = book.by_id()
    for t in book.txns:
        if t.id in named and t.pair_id is not None:
            t.other_owner = by_id[t.pair_id].account.owner_id


def family_ends(t: Txn) -> tuple[str, str] | None:
    """(who paid, who received) of a transfer between two members; None for anything else."""
    if t.other_owner is None or t.other_owner == t.account.owner_id:
        return None
    return (t.account.owner_id, t.other_owner) if t.debit else (t.other_owner, t.account.owner_id)


def _find_family_rent(book: BankBook) -> None:
    """Which transfers are rent for tax: the person's choice, their rule, then the word on a payment."""
    by_id = book.by_id()
    for t in book.txns:
        ends = family_ends(t)
        if ends is None:
            continue
        # Both sides are judged by the same facts, so they always agree. The payer's comes first.
        sides = [t] if t.pair_id is None else sorted((t, by_id[t.pair_id]), key=lambda s: not s.debit)
        paid = sides[0]
        chosen = next((book.rent_choices[s.id] for s in sides if s.id in book.rent_choices), None)
        if chosen is not None:
            t.family_rent, t.rent_source = chosen, "user"
        elif paid.amount <= cat.TEST_PAYMENT_MAX:
            continue
        elif any(r.fits(*ends, paid.posted, (paid.amount, paid.moved)) for r in book.rent_rules):
            t.family_rent, t.rent_source = True, "rule"
        elif any(cat.says_rent(s.narration) for s in sides):
            t.family_rent, t.rent_source = True, "text"


def _pair(out: list[Txn], back: list[Txn], rank) -> None:  # noqa: ANN001 -- see pair_best
    by_amount: dict[Decimal, list[int]] = defaultdict(list)
    for j, t in enumerate(back):
        by_amount[t.amount].append(j)

    def twin(t: Txn) -> tuple[object, ...]:
        return (t.account.id, t.posted, t.amount, t.party.payee, t.refs)

    for lefts, rights in pair_best(
        out, back, rank, twin_left=twin, twin_right=twin,
        near=lambda t: by_amount[t.amount] + (by_amount[t.moved] if t.party.fee else []),
    ):
        for i, j in zip(lefts, rights, strict=True):
            out[i].pair_id, back[j].pair_id = back[j].id, out[i].id


# --- Friends ---------------------------------------------------------------------------------

# Money back counts as a returned loan from this share of what was lent.
LOAN_RETURN_MIN_SHARE = Decimal("0.5")
LOAN_RETURN_MAX_SHARE = Decimal("1.1")
_LOAN_WORDS = ("LOAN", "BORROW", "LEND", "LENT")


def loan_friend(book: BankBook, t: Txn) -> str:
    """Whose loan a payment is part of: who the person said, or else who the bank names. "" for nobody."""
    said = book.friend_rows.get(t.id)
    return payee_key(said) if said else rule_payee(t)


def friend_balances(book: BankBook) -> list[FriendBalance]:
    """Open balances of confirmed friends, and people who look like one, for the person to confirm."""
    by_friend: dict[str, list[Txn]] = defaultdict(list)
    cash: dict[str, list[FriendCash]] = defaultdict(list)
    for t in counted(book.txns):
        if friend := loan_friend(book, t):
            by_friend[friend].append(t)
    for c in book.friend_cash:
        cash[payee_key(c.friend)].append(c)
    found: list[FriendBalance] = []
    for friend in dict.fromkeys((*by_friend, *cash)):
        txns = by_friend.get(friend, [])
        confirmed = [t for t in txns if t.category in cat.FRIEND_LOANS]
        if confirmed or friend in cash:
            found.append(_balance(book, friend, confirmed, cash.get(friend, ())))
        elif friend not in book.dismissed and (why := _looks_like_a_loan(book, txns)):
            found.append(_balance(book, friend, txns, why=why))
    return sorted(found, key=lambda f: (not f.confirmed, -abs(f.open_balance), f.payee))


def unnamed_loans(book: BankBook) -> list[Txn]:
    """Money lent or returned that counts for no friend yet, as the bank names nobody. Newest first."""
    return [t for t in counted(reversed(book.txns)) if t.category in cat.FRIEND_LOANS and not loan_friend(book, t)]


def _looks_like_a_loan(book: BankBook, txns: list[Txn]) -> str:
    """Why it does, or "" when it doesn't."""
    if any(t.category not in (cat.NEEDS_REVIEW, cat.MISC, cat.OTHER_IN) for t in txns):
        return ""
    if cat.is_company(txns[0].party.name):
        return ""
    lent = sum((t.debit for t in txns), ZERO)
    back = sum((t.credit for t in txns), ZERO)
    if max(lent, back) < book.small_amount:
        return ""
    if any(w in t.party.note.upper() for t in txns for w in _LOAN_WORDS):
        return "A note on one of the payments says loan."
    first, second = (lent, back) if txns[0].debit else (back, lent)
    if first * LOAN_RETURN_MIN_SHARE <= second <= first * LOAN_RETURN_MAX_SHARE:
        return "Half or more of the money came back." if txns[0].debit else "You paid back half or more of it."
    return ""


def _balance(
    book: BankBook, friend: str, txns: Sequence[Txn], cash: Sequence[FriendCash] = (), *, why: str = ""
) -> FriendBalance:
    # The bank's spelling of the name, or else the person's.
    own = [t.party.name or friend for t in txns if t.id not in book.friend_rows]
    given = [book.friend_rows[t.id] for t in txns if t.id in book.friend_rows] + [c.friend for c in cash]
    days = [t.posted for t in txns] + [c.paid_on for c in cash if c.paid_on]
    return FriendBalance(
        payee=friend,
        name=(own or given)[-1],
        lent=sum((t.debit for t in txns), ZERO),
        returned_bank=sum((t.credit for t in txns), ZERO),
        last_day=max(days, default=None),
        txn_ids=[t.id for t in txns],
        confirmed=not why,
        why=why,
        cash=tuple(cash),
    )
