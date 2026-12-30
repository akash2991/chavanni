"""The five levels of confidence, and one rated thing.

A level is always worked out from evidence. Nobody types one in, so it falls again by itself when a
paper turns out to disagree. Two copies of one source are one source: a record made from the bank
statement can't prove the bank statement.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import IntEnum


class Level(IntEnum):
    UNKNOWN = 1
    ESTIMATED = 2
    INFERRED = 3
    DOCUMENTED = 4
    PROVEN = 5


LABELS = {
    Level.PROVEN: "Proven",
    Level.DOCUMENTED: "Documented",
    Level.INFERRED: "Inferred",
    Level.ESTIMATED: "Estimated",
    Level.UNKNOWN: "Unknown",
}
MEANINGS = {
    Level.PROVEN: "Two sources that don't depend on each other agree to the rupee, or you said what a payment was for.",
    Level.DOCUMENTED: "One official document says so, with nothing yet to check it against.",
    Level.INFERRED: "Worked out by a clear rule, such as a name in the bank's text.",
    Level.ESTIMATED: "A guess, an old price, or a figure typed in without a document.",
    Level.UNKNOWN: "Sources disagree, or nothing explains it.",
}

# Who can raise a level.
CLAUDE = "claude"
DOCUMENT = "document"
ANSWER = "answer"

NET_WORTH = "net_worth"
BANK = "bank"
FAMILY = "family"
INVESTMENTS = "investments"
US = "us"
TAX = "tax"
INSURANCE = "insurance"
RECURRING = "recurring"
AREAS = {
    NET_WORTH: "Net worth",
    BANK: "Bank payments",
    FAMILY: "Transfers between family",
    INVESTMENTS: "Investments against the bank",
    US: "Money sent to the US",
    TAX: "Tax returns",
    INSURANCE: "Insurance",
    RECURRING: "What repeats",
}
# Each payment is in one of these, once: together they are all the money that crossed the bank, and
# the records that should have. The others count money that is here already, in another way.
MONEY_MOVED = (BANK, FAMILY, INVESTMENTS, US)

AMOUNT = "Amount"
PURPOSE = "What it was for"
HELD = "Units and cost"
VALUE = "Value now"


@dataclass(frozen=True, slots=True)
class Step:
    """What would raise a level, and who can do it."""

    who: str
    text: str


@dataclass(frozen=True, slots=True)
class Part:
    """One thing that can be right or wrong by itself."""

    name: str
    level: Level
    reason: str
    # Only sources that don't depend on each other are named apart.
    sources: tuple[str, ...] = ()
    step: Step | None = None


@dataclass(frozen=True, slots=True)
class Rated:
    key: str
    area: str
    owner_id: str
    name: str
    # None when the figure itself isn't known.
    amount: Decimal | None
    parts: tuple[Part, ...]
    # Things that one answer or document settles have the same `fix`; `fix_name` says what they are.
    fix: str
    fix_name: str
    # Financial year; "" for what holds today.
    fy: str = ""
    day: str = ""
    link: str = ""
    txn_ids: tuple[int, ...] = ()
    # How far two sources are apart, when they disagree and both are known.
    difference: Decimal | None = None
    # `Movement.key` of the investment records in it.
    records: tuple[str, ...] = ()
    # The payee and direction that one answer can be given for, with the category it would confirm.
    payee: tuple[str, str, str] | None = None

    @property
    def stake(self) -> Decimal | None:
        """The rupees that could be wrong: all of them, unless it is known how far the sources are apart."""
        return self.difference if self.difference is not None else self.amount

    @property
    def lowest(self) -> Part:
        return min(self.parts, key=lambda p: p.level)

    @property
    def level(self) -> Level:
        return self.lowest.level

    def part(self, name: str) -> Part | None:
        return next((p for p in self.parts if p.name == name), None)
