"""Loans that only the bank shows: money filed as borrowed, or as a loan repayment, that no saved loan has."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank.book import Txn, counted
from chavanni.core.ledger.models import ZERO
from chavanni.core.loans.owed import loan_payee


@dataclass(frozen=True, slots=True)
class BankLoan:
    """What one person borrowed from one lender and paid back. Oldest payment first."""

    txns: tuple[Txn, ...]

    @property
    def name(self) -> str:
        """"" when the bank names nobody. An EMI with only a number is of the bank's own loan."""
        first = self.txns[0]
        own = loan_payee(first.narration).startswith("EMI ")
        return first.party.name or (first.account.bank if own else "")

    @property
    def owner_label(self) -> str:
        return self.txns[0].account.owner_label

    @property
    def borrowed(self) -> Decimal | None:
        """None when it reached no account here: that isn't nothing."""
        return sum((t.credit for t in self.txns), ZERO) or None

    @property
    def repaid(self) -> Decimal:
        return sum((t.debit for t in self.txns), ZERO)

    @property
    def repaid_count(self) -> int:
        return sum(1 for t in self.txns if t.debit)

    @property
    def settled(self) -> bool:
        return self.borrowed is not None and self.repaid >= self.borrowed

    @property
    def first(self) -> date:
        return self.txns[0].posted

    @property
    def last(self) -> date:
        return self.txns[-1].posted


def loans_in_bank(txns: Iterable[Txn], linked: Collection[int]) -> list[BankLoan]:
    """Newest first. `linked` are the payments that a saved loan already counts."""
    by_lender: dict[tuple[str, str], list[Txn]] = defaultdict(list)
    for t in counted(txns):
        if t.category in (cat.BORROWED, cat.LOAN_REPAYMENT) and t.id not in linked:
            # One the bank names nobody on can't be put with another.
            by_lender[t.account.owner_id, loan_payee(t.narration) or f"#{t.id}"].append(t)
    # "SAMPLE BANK LOAN" is "SAMPLE BANK" with a word added.
    for owner, payee in sorted(by_lender):
        short = next((p for o, p in sorted(by_lender) if o == owner and payee.startswith(f"{p} ")), None)
        if short is not None:
            by_lender[owner, short] += by_lender.pop((owner, payee))
    found = [
        BankLoan(tuple(sorted(group, key=lambda t: (t.posted, t.id)))) for group in by_lender.values()
    ]
    return sorted(found, key=lambda one: (one.last, one.name), reverse=True)
