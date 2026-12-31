"""Reads the fields of a loans file, with what is wrong in words for the person."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from chavanni.core.loans.store import LoanError

Entry = dict[str, Any]


def text_of(entry: Entry, name: str) -> str:
    value = entry.get(name)
    if not isinstance(value, str) or not value.strip():
        raise LoanError(f"“{name}” is missing.")
    return value.strip()


def text_in(entry: Entry, name: str) -> str:
    """Like `text_of`, but it can be empty."""
    value = entry.get(name)
    if not isinstance(value, str):
        raise LoanError(f"“{name}” is missing.")
    return value


def day_of(entry: Entry, name: str) -> date:
    try:
        return date.fromisoformat(str(entry.get(name)))
    except ValueError as exc:
        raise LoanError(f"“{name}” isn't a date such as 2026-04-30.") from exc


def number_of(entry: Entry, name: str) -> Decimal:
    value = entry.get(name)
    # A JSON number with decimals is read as a binary float, which can't hold every amount.
    if not isinstance(value, str | int) or isinstance(value, bool):
        raise LoanError(f'“{name}” must be a number in quotes, such as "1500000.50".')
    try:
        return Decimal(str(value).replace(",", ""))
    except InvalidOperation as exc:
        raise LoanError(f"“{name}” isn't a number.") from exc


def flag_of(entry: Entry, name: str, default: bool) -> bool:
    value = entry.get(name, default)
    if not isinstance(value, bool):
        raise LoanError(f"“{name}” must be true or false.")
    return value


def list_of(entry: Entry, name: str) -> list[Any]:
    value = entry.get(name) or []
    if not isinstance(value, list):
        raise LoanError(f"“{name}” must be a list.")
    return value


def entries_of(entry: Entry, name: str) -> list[Entry]:
    value = list_of(entry, name)
    if not all(isinstance(e, dict) for e in value):
        raise LoanError(f"“{name}” is damaged.")
    return value
