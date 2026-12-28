"""Bank payments that may have repaid a loan, for the person to confirm. Nothing is linked by itself."""

from __future__ import annotations

import re
from collections.abc import Collection
from decimal import Decimal, InvalidOperation

from chavanni.core.bank.book import BankBook, Txn
from chavanni.core.bank.categories import REVERSED
from chavanni.core.loans.owed import LoanTerms

_LOAN_WORDS = re.compile(r"\b(?:EMI|LOAN)\b", re.IGNORECASE)
# Words of a lender's name that many other companies share.
_COMMON = {"BANK", "LTD", "LIMITED", "HOUSING", "FINANCE", "HOME", "LOAN", "LOANS", "INDIA", "FROM"}
# An EMI is rounded differently by the lender and on its papers.
_EMI_SLACK = Decimal(1)


def possible_payments(
    book: BankBook, terms: LoanTerms, taken: Collection[int], text: str = ""
) -> list[Txn]:
    """Newest first. With `text`, those that say it, or are of that amount, instead of the likely ones."""
    wanted = text.strip().upper()
    words = {
        w for w in re.findall(r"[A-Z0-9]{4,}", terms.lender.upper()) if w not in _COMMON
    }

    def fits(t: Txn) -> bool:
        said = t.narration.upper()
        if wanted:
            return wanted in said or wanted in t.party.name.upper() or t.amount == _typed(wanted)
        if terms.lender_id is not None:
            return t.other_owner == terms.lender_id
        return bool(
            (terms.emi is not None and abs(t.amount - terms.emi) <= _EMI_SLACK)
            or _LOAN_WORDS.search(said)
            or any(w in said for w in words)
        )

    return [
        t
        for t in reversed(book.txns)
        if t.debit and t.posted >= terms.start and t.id not in taken and t.category != REVERSED and fits(t)
    ]


def _typed(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", "").lstrip("₹ "))
    except InvalidOperation:
        return None
