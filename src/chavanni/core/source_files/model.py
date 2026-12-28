"""What a check of the source files found."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

VERIFIED = "verified"
DIFFERS = "differs"
ORIGINAL_MISSING = "original_missing"
ORIGINAL_CHANGED = "original_changed"
UNREADABLE = "unreadable"
NOT_RECHECKED = "not_rechecked"

BANK = "bank"
BROKER = "broker"
LEDGER = "ledger"
DEPOSITS = "deposits"
TAX = "tax"
INSURANCE = "insurance"

# How a value may be shown: amounts are masked in privacy mode, and the bank's text is hidden.
MONEY = "money"
TEXT = "text"
PRIVATE = "private"


@dataclass(frozen=True, slots=True)
class Compared:
    """One field, in the file and in the database. None when that side has no such row."""

    field: str
    file: str | None
    database: str | None
    show: str = TEXT


@dataclass(slots=True)
class Finding:
    # A sentence without amounts.
    text: str
    # The row's number in the file, when the reader knows it.
    row: int | None = None
    values: list[Compared] = field(default_factory=list)


@dataclass(slots=True)
class FileCheck:
    """One imported file. `differences` have no explanation; `explained` were your own changes."""

    kind: str
    file_name: str
    # Whose file it is, or which account; "" when the file covers several.
    owner: str
    source: str
    imported_at: str | None = None
    period_from: str | None = None
    period_to: str | None = None
    status: str = VERIFIED
    # Why it couldn't be checked in full.
    why: str = ""
    original_kept: bool = False
    # Rows read from the file now, and rows found in the database. None when not read.
    rows_in_file: int | None = None
    rows_saved: int = 0
    differences: list[Finding] = field(default_factory=list)
    explained: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # Opens the original (`refs.py`). None in a report saved before this was kept.
    file_id: str | None = None

    def differ(self, text: str, *values: Compared, row: int | None = None) -> None:
        self.differences.append(Finding(text, row, [v for v in values if v.file != v.database]))

    def settle(self) -> FileCheck:
        """A difference outranks everything: a file that can't be read may still show one."""
        if self.differences:
            self.status = DIFFERS
        return self


@dataclass(slots=True)
class TypedEntry:
    """Something in your data that no file backs."""

    day: str | None
    owner: str
    text: str
    amount: str | None = None


@dataclass(slots=True)
class SourceReport:
    checked_at: str
    # What the data was when it was checked, to say later whether it has changed since.
    state: str
    files: list[FileCheck]
    typed_by_hand: list[TypedEntry]


def plain(value: Decimal) -> str:
    """The shortest text of a number, so 5.50 and 5.5 are equal."""
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def day_text(value: date | None) -> str:
    return value.isoformat() if value else ""
