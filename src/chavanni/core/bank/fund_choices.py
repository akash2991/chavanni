"""Which fund a person keeps of a group of funds that hold much the same shares.

The groups themselves are worked out each time (`core/analytics/fund_moves.py`); only the person's
answer is saved here, under the key of the group. The app never makes this choice.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation

from chavanni.core.bank.schema import ensure_bank_schema, get_meta, has_table, now_text, set_meta
from chavanni.core.db.connect import write_tx

KEEPS = ("fund", "new", "all")
# An ISIN, or what stands for one where a fund has none (`fund_key`).
KEY_RE = re.compile(r"[A-Z0-9]{12}|amfi-[0-9]{1,12}|id-[0-9]{1,12}")
NAME_MAX = 80
# Whether tax-saving (ELSS) money leaves for a fund without a lock-in as it unlocks. On until the person says no.
_ELSS_OUT = "fund_moves_elss_out"
_PAN_SHAPE = re.compile(r"[a-z]{5}[0-9]{4}[a-z]", re.IGNORECASE)


class FundChoiceError(ValueError):
    """What was given can't be saved, in words for the person."""


@dataclass(frozen=True, slots=True)
class FundChoice:
    # `fund`: the fund held under the key `fund`; `new`: a fund not held, named `new_name`;
    # `all`: every fund of the group stays. None: nothing chosen yet.
    keep: str | None = None
    fund: str | None = None
    new_name: str = ""
    # The person's own name for the group. Empty: the name the facts give it.
    label: str = ""


def _text(value: str | None, what: str) -> str:
    clean = " ".join((value or "").split())
    if len(clean) > NAME_MAX:
        raise FundChoiceError(f"{what} can be {NAME_MAX} letters at most.")
    if _PAN_SHAPE.search(clean):
        raise FundChoiceError(f"{what} must not contain a PAN.")
    return clean


def checked_choice(
    group: str, keep: str | None, fund: str | None, new_name: str | None, label: str | None
) -> FundChoice:
    if not KEY_RE.fullmatch(group):
        raise FundChoiceError("The group isn't one this page makes.")
    if keep is not None and keep not in KEEPS:
        raise FundChoiceError("Keep one fund held, a new fund, or all of them.")
    if keep == "fund":
        if fund is None or not KEY_RE.fullmatch(fund):
            raise FundChoiceError("Choose which fund to keep.")
    elif fund is not None:
        raise FundChoiceError("Only a fund that is held can be named as the one kept.")
    name = _text(new_name, "The fund's name")
    if keep == "new" and not name:
        raise FundChoiceError("Type the name of the new fund.")
    return FundChoice(keep, fund, name if keep == "new" else "", _text(label, "The group's name"))


def load_fund_choices(conn: sqlite3.Connection) -> dict[str, FundChoice]:
    if not has_table(conn, "bank_fund_choices"):
        return {}
    return {
        str(r[0]): FundChoice(r[1], r[2], str(r[3]), str(r[4]))
        for r in conn.execute(
            "SELECT group_key, keep, fund, new_name, label FROM bank_fund_choices ORDER BY group_key"
        )
    }


def set_fund_choice(conn: sqlite3.Connection, group: str, said: FundChoice) -> None:
    """`said` as `checked_choice` returned it. Nothing chosen and no name keeps no entry."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        if said == FundChoice():
            conn.execute("DELETE FROM bank_fund_choices WHERE group_key = ?", (group,))
            return
        conn.execute(
            "INSERT INTO bank_fund_choices (group_key, keep, fund, new_name, label, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(group_key) DO UPDATE SET keep = excluded.keep, "
            "fund = excluded.fund, new_name = excluded.new_name, label = excluded.label, "
            "updated_at = excluded.updated_at",
            (group, said.keep, said.fund, said.new_name, said.label, now_text()),
        )


def elss_moves_out(conn: sqlite3.Connection) -> bool:
    return not has_table(conn, "bank_meta") or get_meta(conn, _ELSS_OUT) != "0"


def set_elss_moves_out(conn: sqlite3.Connection, on: bool) -> None:
    ensure_bank_schema(conn)
    with write_tx(conn):
        set_meta(conn, _ELSS_OUT, "1" if on else "0")


INCOME_KINDS = ("unknown", "above", "amount")
_INCOME_MAX = Decimal("1000000000")


@dataclass(frozen=True, slots=True)
class Income:
    """A person's income of the year besides capital gains, as far as they said.

    `above`: well over the rebate line, so no rebate is at stake. `amount`: this many rupees.
    `next_amount`: rupees from the next 1 April. None: the same as this year.
    """

    kind: str = "unknown"
    amount: Decimal | None = None
    next_amount: Decimal | None = None

    def next_year(self) -> Income:
        """What holds from the next 1 April."""
        return Income(self.kind, self.amount) if self.next_amount is None else Income("amount", self.next_amount)


def _rupees(amount: object) -> Decimal:
    try:
        rupees = Decimal(str(amount).replace(",", "").strip())
    except InvalidOperation as exc:
        raise FundChoiceError("Type the income as a number of rupees.") from exc
    if not rupees.is_finite() or rupees < 0 or rupees > _INCOME_MAX:
        raise FundChoiceError("Type the income as a number of rupees.")
    return rupees.quantize(Decimal(1))


def checked_income(kind: str, amount: object, next_amount: object = None) -> Income:
    """`next_amount` empty or None: the same from the next 1 April as this year."""
    if kind not in INCOME_KINDS:
        raise FundChoiceError("Income is not known, above the line, or an amount.")
    later = None if next_amount is None or not str(next_amount).strip() else _rupees(next_amount)
    return Income(kind, _rupees(amount) if kind == "amount" else None, later)


def load_incomes(conn: sqlite3.Connection) -> dict[str, Income]:
    """By the person's opaque id."""
    if not has_table(conn, "bank_fund_incomes"):
        return {}
    found = {
        str(r[0]): Income(str(r[1]), None if r[2] is None else Decimal(r[2]))
        for r in conn.execute("SELECT person, kind, amount FROM bank_fund_incomes ORDER BY person")
    }
    # A database last opened by an earlier version has no table for next year yet.
    if has_table(conn, "bank_fund_next_incomes"):
        for person, amount in conn.execute("SELECT person, amount FROM bank_fund_next_incomes ORDER BY person"):
            found[str(person)] = replace(found.get(str(person), Income()), next_amount=Decimal(amount))
    return dict(sorted(found.items()))


def set_income(conn: sqlite3.Connection, person: str, said: Income) -> None:
    """`said` as `checked_income` returned it. Not known keeps no entry."""
    ensure_bank_schema(conn)
    with write_tx(conn):
        if said.next_amount is None:
            conn.execute("DELETE FROM bank_fund_next_incomes WHERE person = ?", (person,))
        else:
            conn.execute(
                "INSERT INTO bank_fund_next_incomes (person, amount, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(person) DO UPDATE SET amount = excluded.amount, updated_at = excluded.updated_at",
                (person, str(said.next_amount), now_text()),
            )
        if said.kind == "unknown":
            conn.execute("DELETE FROM bank_fund_incomes WHERE person = ?", (person,))
            return
        conn.execute(
            "INSERT INTO bank_fund_incomes (person, kind, amount, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(person) DO UPDATE SET kind = excluded.kind, amount = excluded.amount, "
            "updated_at = excluded.updated_at",
            (person, said.kind, None if said.amount is None else str(said.amount), now_text()),
        )
