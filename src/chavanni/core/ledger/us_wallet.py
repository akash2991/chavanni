"""Dollar cash at each person's US broker, worked out from saved transfers and the ledger's trades.

Balance = deposits + sales + dividends less tax withheld + interest - purchases - fees - withdrawals.
Nothing here is stored: `load_ledger` builds the wallets again with every ledger, from the saved list
in `core/broker_deposits.py` and the live rows of the broker's accounts, always in dollars.

A wallet that its own records don't explain (a missing deposit or withdrawal) keeps its figures and
says what is wrong, but isn't counted in net worth: the balance would be a guess.
"""

from __future__ import annotations

import zlib
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from chavanni.core.broker_deposits import BrokerDeposit
from chavanni.core.ledger.models import (
    ZERO,
    Account,
    Instrument,
    Ledger,
    LedgerEvent,
    PanInfo,
    classify_asset_label,
    normalize_currency,
)
from chavanni.core.ledger.quality import (
    US_WALLET_INCOMPLETE,
    QualityReason,
    acquisition_facts,
    is_bonus_credit,
    make_reason,
)
from chavanni.core.rsu import employee_cost_basis

DEPOSIT = "deposit"
WITHDRAWAL = "withdrawal"
BUY = "buy"
SELL = "sell"
DIVIDEND = "dividend"
INTEREST = "interest"

# Brokers round each row to the cent, so a balance can end up a few cents under zero.
SHORT_BY_ROUNDING = Decimal("0.05")
# Above any row id in the database, and small enough for JavaScript to hold exactly.
_FIRST_ID = 9_000_000_000_000
EVENT_KINDS = {
    "BUY": BUY, "SELL": SELL, "REDEMPTION": SELL, "DIVIDEND": DIVIDEND, "INTEREST": INTEREST,
}
_TRADED_KINDS = frozenset({"equity", "etf", "mutual_fund"})


@dataclass(frozen=True, slots=True)
class WalletEntry:
    """One movement of dollars. `amount` is what it changed: more than 0 is money in."""

    day: date
    kind: str
    # The share or fund; None for a transfer.
    name: str | None
    # None when the record gives no amount. The balance then goes on without it.
    amount: Decimal | None
    fees: Decimal
    tax_withheld: Decimal
    balance: Decimal
    event_id: int | None
    # Of a transfer: what left the bank less TCS, or what reached it. See `us_account.py`.
    rupees: Decimal | None = None


@dataclass(frozen=True, slots=True)
class WalletTotals:
    """What the balance is made of. Fees and withheld tax are apart from what they were taken from."""

    deposited: Decimal = ZERO
    sold: Decimal = ZERO
    # After the tax withheld.
    dividends: Decimal = ZERO
    tax_withheld: Decimal = ZERO
    interest: Decimal = ZERO
    bought: Decimal = ZERO
    fees: Decimal = ZERO
    withdrawn: Decimal = ZERO


@dataclass(frozen=True, slots=True)
class ReplacedCash:
    """Dollar cash entered by hand at the same broker, which the wallet stands for now."""

    instrument_id: int
    name: str


@dataclass(frozen=True, slots=True)
class UsWallet:
    owner_pan: str
    broker: str
    # The holding it shows as; the same for everyone at this broker.
    instrument_id: int
    account_ids: tuple[int, ...]
    totals: WalletTotals
    # Oldest first.
    entries: tuple[WalletEntry, ...]
    # Why the balance can't be relied on. Never contains an amount.
    problems: tuple[str, ...]
    replaced: tuple[ReplacedCash, ...] = ()

    @property
    def balance(self) -> Decimal:
        return self.entries[-1].balance

    @property
    def last_day(self) -> date:
        return self.entries[-1].day

    @property
    def counted(self) -> bool:
        """Whether net worth includes it."""
        return not self.problems


def _broker_key(name: str) -> str:
    return " ".join(name.split()).casefold()


def wallet_instrument(wallet: UsWallet) -> Instrument:
    """The holding a wallet shows as. It is only in memory: the database has no such row."""
    return Instrument(
        id=wallet.instrument_id,
        kind="custom",
        isin=None,
        amfi_code=None,
        ticker=None,
        exchange=None,
        # "cash" puts it in the Cash row of the asset allocation.
        name=f"{wallet.broker} US wallet cash",
        amc=None,
        category=None,
        sub_category=None,
        plan_type=None,
        option_type=None,
        sector=None,
        market_cap=None,
        ter=None,
        currency="USD",
    )


@dataclass(frozen=True, slots=True)
class _Move:
    """A movement before the running balance is known."""

    day: date
    kind: str
    name: str | None
    # Before fees and withheld tax; None when not known.
    gross: Decimal | None
    fees: Decimal = ZERO
    tax_withheld: Decimal = ZERO
    event_id: int | None = None
    rupees: Decimal | None = None

    @property
    def amount(self) -> Decimal | None:
        if self.gross is None:
            return None
        gross = -self.gross if self.kind in (BUY, WITHDRAWAL) else self.gross
        return gross - self.fees - self.tax_withheld

    def order(self) -> tuple[object, ...]:
        # No file gives the time of day, so on one date money in counts before money out.
        amount = self.amount
        return (self.day, amount is None or amount < ZERO, self.event_id is not None, self.event_id or 0)


def paid_in_cash(ev: LedgerEvent) -> bool:
    """Whether a BUY took cash from the broker: not a bonus, a merger, or stock paid from salary."""
    return not (
        is_bonus_credit(ev.detail)
        or ev.detail.get("merger")
        or employee_cost_basis(ev.event_type, ev.detail) is not None
    )


def _event_move(ev: LedgerEvent, inst: Instrument) -> _Move | None:
    """How a dollar row moved the broker's cash; None when it didn't.

    Vests, transfers, bonuses, splits, opening balances and reinvested dividends have event types of
    their own or are marked, and a stock-plan purchase was paid from salary.
    """
    kind = EVENT_KINDS.get(ev.event_type)
    if kind is None or inst.effective_kind not in _TRADED_KINDS:
        return None
    gross: Decimal | None = abs(ev.amount)
    if kind == BUY:
        if not paid_in_cash(ev):
            return None
        if not acquisition_facts(ev.event_type, ev.detail, ev.amount).cost_known:
            gross = None
    elif gross == ZERO:
        gross = None
    tax: Decimal = ZERO
    raw_tax = ev.detail.get("foreign_tax_withheld") if kind == DIVIDEND else None
    if raw_tax not in (None, ""):
        try:
            tax = Decimal(str(raw_tax))
        except InvalidOperation:
            gross = None  # Without the tax, what was received isn't known either.
    return _Move(
        day=ev.trade_date,
        kind=kind,
        name=inst.name,
        gross=gross,
        fees=ev.fees,
        tax_withheld=tax,
        event_id=ev.id,
    )


def wallet_totals(entries: Iterable[WalletEntry]) -> WalletTotals:
    """What these movements add up to, for all of a wallet or some of its days."""
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    fees = tax = ZERO
    for entry in entries:
        if entry.amount is None:
            continue
        # Before fees and withheld tax, whichever way the money went.
        sums[entry.kind] += abs(entry.amount + entry.fees + entry.tax_withheld)
        fees += entry.fees
        tax += entry.tax_withheld
    return WalletTotals(
        deposited=sums[DEPOSIT],
        sold=sums[SELL],
        dividends=sums[DIVIDEND] - tax,
        tax_withheld=tax,
        interest=sums[INTEREST],
        bought=sums[BUY],
        fees=fees,
        withdrawn=sums[WITHDRAWAL],
    )


def _problems(broker: str, has_account: bool, entries: Iterable[WalletEntry]) -> tuple[str, ...]:
    out: list[str] = []
    if not has_account:
        out.append(
            f"No account of this person is at “{broker}”, so its purchases, sales and dividends "
            "aren't counted. The broker's name in the saved deposits must match the account's."
        )
    rows = list(entries)
    unknown = [e for e in rows if e.amount is None]
    if unknown:
        many = len(unknown) != 1
        out.append(
            f"{len(unknown)} {'entries have' if many else 'entry has'} no known dollar amount and "
            f"{'are' if many else 'is'} left out, the first on {unknown[0].day.isoformat()}."
        )
    short = next((e for e in rows if e.balance < -SHORT_BY_ROUNDING), None)
    if short is not None:
        out.append(
            f"The balance falls below zero on {short.day.isoformat()}, so a deposit up to that day "
            "is missing from the saved list, or a withdrawal or purchase is wrong."
        )
    return tuple(out)


def build_us_wallets(
    deposits: Iterable[BrokerDeposit],
    events: Iterable[LedgerEvent],
    *,
    pans: Mapping[str, PanInfo],
    accounts: Mapping[int, Account],
    instruments: Mapping[int, Instrument],
    as_of: date,
) -> tuple[UsWallet, ...]:
    """One wallet per person and broker with saved transfers up to `as_of`.

    `events` are the live rows as recorded, in dollars. Accounts at one broker share a wallet: a
    transfer doesn't say which of them it went to.
    """
    pan_of = {info.pan_id: info.pan for info in pans.values()}
    names: dict[tuple[str, str], str] = {}
    moves: dict[tuple[str, str], list[_Move]] = defaultdict(list)
    for d in deposits:
        if d.paid_on > as_of:
            continue
        key = (pan_of[d.owner_id], _broker_key(d.broker))
        names.setdefault(key, d.broker)
        moves[key].append(
            _Move(
                d.paid_on,
                WITHDRAWAL if d.is_withdrawal else DEPOSIT,
                None,
                d.usd,
                rupees=d.amount_inr if d.is_withdrawal else d.amount_inr - (d.tcs_inr or ZERO),
            )
        )
    if not moves:
        return ()

    at_broker: dict[tuple[str, str], list[int]] = defaultdict(list)
    key_of: dict[int, tuple[str, str]] = {}
    for acc in accounts.values():
        if acc.owner_pan is None or acc.status == "superseded" or acc.superseded_by is not None:
            continue
        key = (acc.owner_pan, _broker_key(acc.institution or ""))
        if key in moves:
            at_broker[key].append(acc.id)
            key_of[acc.id] = key
    by_hand: dict[tuple[str, str], dict[int, ReplacedCash]] = defaultdict(dict)
    for ev in events:
        found = key_of.get(ev.account_id)
        inst = instruments.get(ev.instrument_id)
        if found is None or inst is None or normalize_currency(inst.currency) != "USD":
            continue
        if _is_cash(inst):
            by_hand[found][inst.id] = ReplacedCash(inst.id, inst.name)
        elif (move := _event_move(ev, inst)) is not None:
            moves[found].append(move)

    wallets: list[UsWallet] = []
    for key, rows in sorted(moves.items()):
        owner, broker_key = key
        rows.sort(key=_Move.order)
        balance = ZERO
        entries: list[WalletEntry] = []
        for m in rows:
            balance += m.amount or ZERO
            entries.append(
                WalletEntry(
                    m.day, m.kind, m.name, m.amount, m.fees, m.tax_withheld, balance, m.event_id,
                    m.rupees,
                )
            )
        problems = _problems(names[key], key in at_broker, entries)
        wallets.append(
            UsWallet(
                owner_pan=owner,
                broker=names[key],
                instrument_id=_FIRST_ID + zlib.crc32(broker_key.encode()),
                account_ids=tuple(sorted(at_broker.get(key, ()))),
                totals=wallet_totals(entries),
                entries=tuple(entries),
                problems=problems,
                # Until the wallet can be relied on, the figure the person typed is the better one.
                replaced=() if problems else tuple(by_hand[key].values()),
            )
        )
    return tuple(wallets)


def _is_cash(inst: Instrument) -> bool:
    return classify_asset_label(inst.effective_kind, "other", name=inst.name, currency="USD") == "Cash"


def replaced_cash_rows(
    wallets: Iterable[UsWallet], events: Iterable[LedgerEvent]
) -> dict[int, LedgerEvent]:
    """The rows of cash entered by hand that a wallet stands for, by id. They must not count too."""
    replaced = {
        (account_id, cash.instrument_id)
        for w in wallets
        for cash in w.replaced
        for account_id in w.account_ids
    }
    return {ev.id: ev for ev in events if (ev.account_id, ev.instrument_id) in replaced}


def wallets_in_scope(
    ledger: Ledger, *, pan: str | None = None, bucket: str | None = None
) -> list[UsWallet]:
    return [
        w
        for w in ledger.us_wallets
        if (pan is None or w.owner_pan == pan)
        and ledger.instruments[w.instrument_id].matches_bucket(bucket)
    ]


def us_wallet_reasons(
    ledger: Ledger, *, pan: str | None = None, bucket: str | None = None
) -> list[QualityReason]:
    """Why net worth is incomplete: a wallet that isn't counted, or a list that can't be read."""
    left_out = sum(not w.counted for w in wallets_in_scope(ledger, pan=pan, bucket=bucket))
    if ledger.us_wallet_errors and bucket in (None, "all", "cash"):
        left_out += 1
    return [make_reason(US_WALLET_INCOMPLETE, count=left_out)] if left_out else []
