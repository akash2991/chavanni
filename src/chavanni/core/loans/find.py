"""Bank payments that may be part of a loan, for the person to confirm. Nothing is linked by itself."""

from __future__ import annotations

import re
from collections.abc import Collection
from decimal import Decimal, InvalidOperation

from chavanni.core.bank.book import BankBook, Txn, loan_friend, unnamed_loans
from chavanni.core.bank.categories import (
    BORROWED,
    FAMILY,
    FRIEND_LOANS,
    LOAN_REPAYMENT,
    REVERSED,
)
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
            return _says(t, wanted)
        if t.credit:
            return t.category == BORROWED or t.amount == terms.amount
        if terms.lender_id is not None:
            return t.other_owner == terms.lender_id
        return bool(
            (terms.emi is not None and abs(t.amount - terms.emi) <= _EMI_SLACK)
            or _LOAN_WORDS.search(said)
            or any(w in said for w in words)
        )

    return [
        t
        for whole in reversed(book.txns)
        # Of a split payment, the part that is a loan's.
        for t in (whole.part(BORROWED, LOAN_REPAYMENT),)
        # Borrowed money can come in before the day the loan is said to begin.
        if t is not None and (t.credit or terms.start is None or t.posted >= terms.start) and t.id not in taken and t.category != REVERSED and fits(t)
    ]


def possible_friend_payments(book: BankBook, friend: str, text: str = "") -> list[Txn]:
    """Payments either way that may be part of a loan to this friend, newest first.

    Without `text`, only those of a loan that name nobody.
    """
    wanted = text.strip().upper()
    if not wanted:
        return unnamed_loans(book)
    return [
        t for whole in reversed(book.txns) for t in (whole.part(*FRIEND_LOANS),)
        if t is not None and t.category not in (FAMILY, REVERSED) and _says(t, wanted)
        and not (t.category in FRIEND_LOANS and loan_friend(book, t) == friend)
    ]


def _says(t: Txn, wanted: str) -> bool:
    return wanted in t.narration.upper() or wanted in t.party.name.upper() or t.amount == _typed(wanted)


def _typed(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", "").lstrip("₹ "))
    except InvalidOperation:
        return None
