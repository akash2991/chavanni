"""How sure each part of net worth is: holdings, bank balances and loans, for each person."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.bank_worth import bank_in_net_worth
from chavanni.core.analytics.loan_worth import loan_name
from chavanni.core.bank.money import unsure_balances, untold_transfers
from chavanni.core.bank.summary import BankSnapshot
from chavanni.core.confidence.evidence import BANK_STATEMENT, OWN_RECORD, official_source
from chavanni.core.confidence.levels import (
    AMOUNT,
    CLAUDE,
    DOCUMENT,
    HELD,
    NET_WORTH,
    PURPOSE,
    VALUE,
    Level,
    Part,
    Rated,
    Step,
)
from chavanni.core.ledger import quality as q
from chavanni.core.ledger.asset_types import PROPERTY
from chavanni.core.ledger.engine import ACQUISITION_EVENTS, compute_holdings, compute_reconcile
from chavanni.core.ledger.models import ZERO, HoldingSummary, Ledger, LedgerEvent, ReplayResult
from chavanni.core.loans.owed import CLOSED, STATEMENT, Loan, LoanPart

# What the figures' own checks find. The rest of their codes are about tax, or about returns.
_HELD_CODES = {
    q.COST_UNKNOWN: Level.UNKNOWN,
    q.UNITS_MISMATCH: Level.UNKNOWN,
    q.POSSIBLE_DOUBLE_COUNT: Level.UNKNOWN,
    q.EARLIER_SALES_MISSING: Level.UNKNOWN,
    q.UNRECORDED_US_SPLIT: Level.UNKNOWN,
    q.US_WALLET_INCOMPLETE: Level.UNKNOWN,
    q.PROVIDENT_INVESTED_UNKNOWN: Level.ESTIMATED,
}
_VALUE_CODES = {
    q.PRICE_MISSING: Level.UNKNOWN,
    q.FX_RATE_MISSING: Level.UNKNOWN,
    q.PROPERTY_NOT_VALUED: Level.ESTIMATED,
    q.PRICE_STALE: Level.ESTIMATED,
    q.CUSTOM_PRICE_OLD: Level.ESTIMATED,
    q.FD_BALANCE_ESTIMATED: Level.ESTIMATED,
    q.SGB_PRICE_ESTIMATED: Level.ESTIMATED,
}
# These checks are in the levels, so the page doesn't list them again. A missing exchange rate is
# also listed by itself: each missing day has its own link to where it is entered.
RATED_CHECKS = tuple(c for c in (*_HELD_CODES, *_VALUE_CODES) if c != q.FX_RATE_MISSING)
# What settles a figure that the checks doubt. The others can be looked up.
_PAPERS = {
    q.PROPERTY_NOT_VALUED: "The sale deed, or a valuation",
    q.CUSTOM_PRICE_OLD: "The manager's newest statement",
    q.FD_BALANCE_ESTIMATED: "The bank's list of deposits, with today's value",
    q.PROVIDENT_INVESTED_UNKNOWN: "The newest passbook",
}
ONE = Decimal(1)
_ADDS = ACQUISITION_EVENTS | {"CONTRIBUTION"}


@dataclass(slots=True)
class WorthInputs:
    """Everything net worth is rated from."""

    ledger: Ledger
    replay: ReplayResult
    bank: BankSnapshot | None
    # Ids of bank accounts whose statements don't add up.
    broken_accounts: Collection[int]
    # `Movement.key` of each ledger event that has a bank side, and the rated payment of each key.
    event_keys: Mapping[int, str]
    paid: Mapping[str, Rated]
    today: date
    staleness: Mapping[str, int]


def rate_net_worth(given: WorthInputs) -> list[Rated]:
    out = [r for pan in given.ledger.pans for r in _holdings(given, pan)]
    out += _cash(given)
    for loan in given.ledger.loans:
        out += _loan(given.ledger, loan, given.today)
    return out


# --- Holdings --------------------------------------------------------------------------------


def _holdings(given: WorthInputs, pan: str) -> Iterator[Rated]:
    ledger = given.ledger
    owner_id = ledger.pans[pan].pan_id
    added: dict[int, list[LedgerEvent]] = defaultdict(list)
    for ev in ledger.events:
        account = ledger.accounts.get(ev.account_id)
        if ev.event_type in _ADDS and account is not None and account.owner_pan == pan:
            added[ev.instrument_id].append(ev)
    checks = compute_reconcile(ledger, pan=pan)
    for h in compute_holdings(ledger, given.replay, pan=pan):
        found = q.holding_quality(
            ledger, h, replay=given.replay, reconcile_rows=checks, pan=pan, staleness_days=given.staleness
        )
        # One list from the bank has all of its deposits.
        fix = h.name.split(" ••")[0] if h.kind == "fixed_deposit" else str(h.instrument_id)
        yield Rated(
            key=f"holding-{h.instrument_id}-{owner_id}", area=NET_WORTH, owner_id=owner_id, name=h.name,
            amount=h.market_value, parts=(_held(given, h, added[h.instrument_id], found), _value(given, h, found)),
            fix=f"holding:{fix}", fix_name=fix if h.kind == "fixed_deposit" else h.name,
            link=f"/holdings?instrument={h.instrument_id}",
        )


def _worst(found: q.Quality, codes: Mapping[str, Level], name: str) -> Part | None:
    """The lowest level that the figures' own checks give this part."""
    hits = [(codes[r.code], r) for r in found.reasons if r.code in codes]
    if not hits:
        return None
    level, reason = min(hits, key=lambda hit: hit[0])
    paper = _PAPERS.get(reason.code)
    step = Step(DOCUMENT, paper) if paper else Step(CLAUDE, reason.link_label or "Open the holding and fix it")
    labels = dict.fromkeys(q.reason_label(r.code) for _, r in sorted(hits, key=lambda hit: hit[0]))
    return Part(name, level, " ".join(f"{label}." for label in labels), (), step)


def _held(given: WorthInputs, h: HoldingSummary, added: list[LedgerEvent], found: q.Quality) -> Part:
    if low := _worst(found, _HELD_CODES, HELD):
        return low
    if h.us_wallet:
        return Part(
            HELD, Level.INFERRED, "Worked out from every deposit, trade and dividend.", ("Broker's lists",),
            Step(DOCUMENT, "The broker's statement of the cash balance"),
        )
    if not added and not h.cash_in_hand and h.kind in ("equity", "etf", "mutual_fund"):
        return Part(
            HELD, Level.INFERRED, "Worked out from what a company did with another share held.", ("Company notices",),
            Step(DOCUMENT, "A depository statement that lists it"),
        )
    if h.cash_in_hand or not added:
        return Part(HELD, Level.ESTIMATED, "Typed in, without a document.", (OWN_RECORD,), Step(DOCUMENT, "A statement"))
    names = {official_source(ev.source_kind) for ev in added}
    payments = [given.paid.get(given.event_keys.get(ev.id, "")) for ev in added]
    seen = [r.part(AMOUNT) for r in payments if r is not None and r.txn_ids]
    if None not in names:
        source = ", ".join(sorted(n for n in names if n))
        proven = [
            r for r in payments if r is not None and r.txn_ids
            and all(p.level >= (Level.PROVEN if p.name == AMOUNT else Level.DOCUMENTED) for p in r.parts)
        ]
        if len(proven) == len(added):
            return Part(
                HELD, Level.PROVEN, "Every purchase agrees with a bank payment to the rupee.", (source, BANK_STATEMENT)
            )
        some = f" The bank proves {len(proven)} of {len(added)} purchases." if proven else ""
        return Part(
            HELD, Level.DOCUMENTED, f"{source} shows it.{some}", (source,),
            Step(DOCUMENT, "The bank statements, or a depository statement, for the other purchases"),
        )
    if len(seen) == len(added) and all(p is not None and p.level >= Level.DOCUMENTED for p in seen):
        return Part(
            HELD, Level.DOCUMENTED, "The bank statement shows the money going in. The record itself was typed in.",
            (BANK_STATEMENT,), Step(DOCUMENT, "The deposit's advice, or the manager's statement"),
        )
    return Part(
        HELD, Level.ESTIMATED, "Typed in, and not every payment for it is found in the bank.", (OWN_RECORD,),
        Step(DOCUMENT, "The sale deed" if _is_property(given, h) else "The advice, certificate or statement for it"),
    )


def _is_property(given: WorthInputs, h: HoldingSummary) -> bool:
    inst = given.ledger.instruments.get(h.instrument_id)
    return inst is not None and inst.asset_type == PROPERTY


def _value(given: WorthInputs, h: HoldingSummary, found: q.Quality) -> Part:
    if low := _worst(found, _VALUE_CODES, VALUE):
        return low
    if h.market_value is None:
        return Part(VALUE, Level.UNKNOWN, "It has no value yet.", (), Step(DOCUMENT, "A statement with its value"))
    if h.us_wallet:
        return Part(VALUE, Level.DOCUMENTED, "Its dollars at the day's published exchange rate.", ("Exchange rate",))
    if h.kind in ("epf", "ppf"):
        return Part(
            VALUE, Level.DOCUMENTED, "The passbook's balance.", ("Passbook",), Step(DOCUMENT, "The newest passbook")
        )
    if h.kind == "fixed_deposit":
        return Part(
            VALUE, Level.INFERRED, "What was put in, with the interest recorded so far. The bank may hold more.",
            (OWN_RECORD,), Step(DOCUMENT, "The bank's list of deposits, with today's value"),
        )
    if h.price_source in (None, "custom", "manual", "user", "ledger"):
        paper = "The sale deed, or a valuation" if _is_property(given, h) else "The manager's newest statement"
        return Part(VALUE, Level.ESTIMATED, "A value typed in, without a document.", (OWN_RECORD,), Step(DOCUMENT, paper))
    return Part(
        VALUE, Level.DOCUMENTED, "The latest published price.", ("Price list",),
        Step(CLAUDE, "Compare with a second price list"),
    )


# --- Bank balances ---------------------------------------------------------------------------


def _cash(given: WorthInputs) -> Iterator[Rated]:
    accounts = bank_in_net_worth(given.ledger, today=given.today, staleness=given.staleness)
    moved = {
        b.account.id
        for u in (unsure_balances(untold_transfers(given.bank.book, accounts.accounts)) if given.bank else ())
        for b in u.accounts
    }
    for b in accounts.accounts:
        newest = Step(DOCUMENT, f"{b.account.owner_label}'s newest {b.account.bank} statement")
        if b.balance is None:
            part = Part(VALUE, Level.UNKNOWN, "No statement shows its balance.", (), newest)
        elif b.account.id in given.broken_accounts:
            part = Part(
                VALUE, Level.UNKNOWN, "Its statements don't add up.", (BANK_STATEMENT,),
                Step(CLAUDE, f"Import the statements of {b.account.label} again"),
            )
        elif b.account.id in moved:
            part = Part(
                VALUE, Level.ESTIMATED, "An old balance: other statements show money moving here since.",
                (BANK_STATEMENT,), newest,
            )
        elif b.account.id in accounts.old_ids:
            part = Part(VALUE, Level.ESTIMATED, "The balance of an old statement.", (BANK_STATEMENT,), newest)
        else:
            part = Part(VALUE, Level.DOCUMENTED, "The bank statement's closing balance.", (BANK_STATEMENT,), newest)
        yield Rated(
            key=f"account-{b.account.id}", area=NET_WORTH, owner_id=b.account.owner_id, name=b.account.label,
            amount=b.balance, parts=(part,), fix=f"account:{b.account.id}", fix_name=b.account.label, link="/bank",
        )


# --- Loans -----------------------------------------------------------------------------------


def _loan(ledger: Ledger, loan: Loan, day: date) -> Iterator[Rated]:
    name = loan_name(LoanPart(loan, owes=ONE, lent=ZERO))
    owed = loan.owed(day)
    if owed is not None and owed.how == CLOSED:
        return
    paper = Step(DOCUMENT, f"The loan statement or agreement from {loan.terms.lender or 'the lender'}")
    if owed is None:
        amount = Part(AMOUNT, Level.UNKNOWN, "How much is owed isn't known, so net worth leaves it out.", (), paper)
    else:
        how = "A balance typed in" if owed.how == STATEMENT else "Worked out from an amount typed in"
        amount = Part(AMOUNT, Level.ESTIMATED, f"{how}, without the lender's paper.", (OWN_RECORD,), paper)
    ids = {info.pan_id for info in ledger.pans.values()}
    borrowers = [(owner, share) for owner, share in loan.terms.borrowers if owner in ids]
    if not borrowers:
        parts = (amount, Part(PURPOSE, Level.UNKNOWN, "Who owes it isn't known.", (), paper))
        borrowers = [("", None)]
    else:
        parts = (amount,)
    for owner, share in borrowers:
        whole = None if owed is None else owed.amount
        yield Rated(
            key=f"loan-{loan.id}-{owner}", area=NET_WORTH, owner_id=owner, name=name,
            amount=whole if whole is None or share is None else whole * share / 100, parts=parts,
            fix=f"loan:{loan.id}", fix_name=name, link="/loans",
        )
