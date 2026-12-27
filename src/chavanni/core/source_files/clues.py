"""Find one saved transaction in the file it came from, by its day, figures and codes.

Readers don't keep a row's number for every kind of file. A row must have the day and at least one
figure; the rows with the most in common win, and several equal ones are all named.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

_NUMBER_RE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w.]*\w)")
_WHOLE_NUMBER_RE = re.compile(r"[-+(]?\s*(?:₹|\$|Rs\.?|INR|USD)?\s*-?(\d[\d,]*(?:\.\d+)?)\s*\)?", re.I)


@dataclass(frozen=True, slots=True)
class Clues:
    day: date
    # Without signs; a file may show a sale either way.
    figures: tuple[Decimal, ...]
    # ISIN, symbol and trade number.
    codes: tuple[str, ...] = ()


def day_texts(day: date) -> tuple[str, ...]:
    """How files write a day. Month-first dates are left out: they could be another day."""
    return tuple(
        day.strftime(style).casefold()
        for style in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y", "%d %b %Y", "%d/%m/%y", "%d-%b-%y")
    )


def _decimal(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def row_score(row: Sequence[str | None], clues: Clues) -> int:
    """How many figures and codes a row shares with the transaction; 0 when it can't be the one."""
    cells = [c.strip() for c in row if c]
    days = day_texts(clues.day)
    if not any(c.casefold().startswith(days) for c in cells):
        return 0
    numbers = {_decimal(m[1]) for c in cells if (m := _WHOLE_NUMBER_RE.fullmatch(c))}
    figures = len(numbers.intersection(clues.figures))
    codes = {c.casefold() for c in cells}
    return figures and figures + sum(code.casefold() in codes for code in clues.codes)


def line_score(line: str, clues: Clues) -> int:
    """The same for a line of a PDF's text."""
    text = line.casefold()
    if not any(d in text for d in day_texts(clues.day)):
        return 0
    return len({_decimal(m[0]) for m in _NUMBER_RE.finditer(line)}.intersection(clues.figures))


def best(scores: Iterable[tuple[int, int]]) -> list[int]:
    """The numbers of the rows or pages with the highest score above 0."""
    found: list[int] = []
    top = 1
    for number, score in scores:
        if score > top:
            found, top = [number], score
        elif score == top:
            found.append(number)
    return found
