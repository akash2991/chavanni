"""Bank money in the figures of Summary: the total, the asset types, the chart and what to know."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.bank.money import BankMoney, bank_in_scope, bank_total, joined_on
from chavanni.core.ledger.models import ZERO, Ledger
from chavanni.core.ledger.quality import (
    BANK_BALANCE_OLD,
    BANK_BALANCE_UNKNOWN,
    QualityReason,
    make_reason,
)
from chavanni.core.log_redaction import redact_text
from chavanni.core.rounding import to_paisa
from chavanni.core.settings import source_staleness_limit

_LIMIT = "bank_statement"


@dataclass(frozen=True, slots=True)
class BankInNetWorth:
    accounts: tuple[BankMoney, ...]
    # Ids of those whose newest statement is older than the limit.
    old_ids: frozenset[int]
    value: Decimal | None

    @property
    def old_value(self) -> Decimal | None:
        """The part of `value` from old statements. None when all are recent."""
        return bank_total(b for b in self.accounts if b.account.id in self.old_ids)

    def starts(self, first: date, last: date) -> list[tuple[date, list[str]]]:
        """Where the chart steps because an account's statements begin, not because of a gain."""
        return joined_on(self.accounts, first, last)

    def gaps(self, first: date, last: date) -> list[tuple[date, date, str]]:
        """Days on the chart where an account keeps an earlier balance, as no statement covers them."""
        return sorted(
            (start, end, b.account.label)
            for b in self.accounts
            for start, end in b.gaps
            if start <= last and end >= first
        )


def bank_in_net_worth(
    ledger: Ledger,
    *,
    today: date,
    staleness: Mapping[str, int],
    pan: str | None = None,
    bucket: str | None = None,
) -> BankInNetWorth:
    accounts = bank_in_scope(ledger, pan=pan, bucket=bucket)
    limit = source_staleness_limit(_LIMIT, staleness)
    return BankInNetWorth(
        tuple(accounts),
        frozenset(b.account.id for b in accounts if b.is_old(today, limit)),
        bank_total(accounts),
    )


def _whose(money: BankMoney) -> str:
    # Without the account's digits, which privacy mode hides and this text can't.
    return f"{redact_text(money.account.owner_label)}'s {money.account.bank}"


def bank_reasons(bank: BankInNetWorth) -> list[QualityReason]:
    old = [b for b in bank.accounts if b.account.id in bank.old_ids]
    unknown = [b for b in bank.accounts if b.balance is None]
    out = []
    if unknown:
        names = ", ".join(_whose(b) for b in unknown)
        out.append(make_reason(BANK_BALANCE_UNKNOWN, count=len(unknown), detail=f"{names}."))
    if old:
        names = ", ".join(f"{_whose(b)} on {b.as_of:%-d %b %Y}" for b in old)
        out.append(
            make_reason(BANK_BALANCE_OLD, count=len(old), value=bank.old_value, detail=f"{names}.")
        )
    return out


def bank_payload(bank: BankInNetWorth) -> dict[str, object]:
    """For assistants: printed balances, in net worth but not in invested, gain, XIRR or TWR."""

    def money(value: Decimal | None) -> str | None:
        return None if value is None else f"{to_paisa(value):.2f}"

    return {
        "bank_value": money(bank.value),
        "bank_value_from_old_statements": money(bank.old_value),
        "bank_accounts": [
            {
                "owner": redact_text(b.account.owner_label),
                "account": b.account.label,
                "balance": money(b.balance),
                "as_of": b.as_of.isoformat() if b.as_of is not None else None,
                "old": b.account.id in bank.old_ids,
            }
            for b in bank.accounts
        ],
    }


def shares_with_bank(
    values: Sequence[Decimal | None], bank_value: Decimal | None
) -> tuple[list[Decimal | None], Decimal | None]:
    """Each part's share of the total with the bank's, and the bank's own, in percent.

    None for a part without a value, and for all of them when the total isn't more than 0.
    """
    total = sum((v for v in values if v is not None), ZERO) + (bank_value or ZERO)

    def share(value: Decimal | None) -> Decimal | None:
        return value / total * 100 if value is not None and total > ZERO else None

    return [share(v) for v in values], share(bank_value)
