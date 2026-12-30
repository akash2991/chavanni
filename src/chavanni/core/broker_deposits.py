"""Bank transfers to a US broker and back, saved as one list in the database.

The list is one `app_settings` row, so database backups include it. It isn't a setting: the Settings
API and the ledger archive only handle the keys they know. Nothing here writes ledger events.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from chavanni.core.clock import today_ist
from chavanni.core.db.connect import write_tx
from chavanni.core.log_redaction import mask_pans_in_label

BROKER_DEPOSITS_KEY = "broker_deposits"
_VERSION = 1

KIND_SIP = "sip"
KIND_LUMP_SUM = "lump_sum"

DIRECTION_IN = "in"
DIRECTION_OUT = "out"

_ROW_KEYS = (
    "date", "owner_label", "broker", "bank", "amount_inr", "gst_inr", "tcs_inr", "bank_fee_inr",
    "usd", "rate", "kind", "source_file",
)
# Written on saving, so that renaming a person doesn't lose their deposits. Never a PAN.
_OWNER_ID_KEY = "owner_id"
# Only a withdrawal has it, so lists saved before withdrawals existed stay as they were.
_DIRECTION_KEY = "direction"
_NUMBER_RE = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,8})?")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_MAX_PROBLEMS = 20
# HDFC Bank prints the amount of a forex deal without its GST, which it takes in rows of its own.
# Federal Bank's amount has the GST in it.
_GST_ON_TOP_BANK = "hdfc"


class BrokerDepositsError(ValueError):
    """What is wrong with a list of deposits. Messages never repeat an amount or a full PAN."""

    def __init__(self, problems: Iterable[str]) -> None:
        found = list(problems)
        more = len(found) - _MAX_PROBLEMS
        self.problems = tuple(found[:_MAX_PROBLEMS] + ([f"And {more} more."] if more > 0 else []))
        super().__init__(" ".join(self.problems))


@dataclass(frozen=True, slots=True)
class BrokerDeposit:
    """One transfer. A figure is None when the source leaves it blank: unknown, not 0.

    For a withdrawal, `usd` left the broker and `amount_inr` reached the bank.
    """

    paid_on: date
    # The person's opaque `pan_id`.
    owner_id: str
    owner_label: str
    broker: str
    bank: str | None
    # As the source gives it: everything paid, GST included, unless `gst_on_top`. For a withdrawal,
    # the rupees received.
    amount_inr: Decimal
    gst_inr: Decimal | None
    tcs_inr: Decimal | None
    bank_fee_inr: Decimal | None
    usd: Decimal | None
    rate: Decimal | None
    kind: str | None
    source_file: str | None
    direction: str = DIRECTION_IN

    @property
    def is_withdrawal(self) -> bool:
        return self.direction == DIRECTION_OUT

    @property
    def bank_sets_rupees(self) -> bool:
        """Whether this bank sells the dollars itself, so the broker's list has its rupees or an estimate."""
        return (self.bank or "").casefold().startswith(_GST_ON_TOP_BANK)

    @property
    def gst_on_top(self) -> bool:
        """Whether GST was paid on top of `amount_inr`, as HDFC Bank lists it.

        A row whose amount only agrees with its dollars and rate once GST is taken off has it inside.
        """
        if self.is_withdrawal or not self.bank_sets_rupees:
            return False
        if self.gst_inr is None or self.usd is None or self.rate is None:
            return True
        deal = self.usd * self.rate
        return abs(self.amount_inr - deal) <= abs(self.amount_inr - self.gst_inr - deal)

    @property
    def paid_inr(self) -> Decimal:
        """All that left the bank for a deposit, GST included as far as it is known."""
        return self.amount_inr + (self.gst_inr or Decimal(0)) if self.gst_on_top else self.amount_inr

    def same_transfer_key(self) -> tuple[object, ...]:
        """Equal for two records of one transfer, also when they come from different files."""
        return (
            self.paid_on, self.owner_id, self.broker.casefold(), (self.bank or "").casefold(),
            self.amount_inr, self.usd, self.direction,
        )

    def details(self) -> tuple[object, ...]:
        return (self.gst_inr, self.tcs_inr, self.bank_fee_inr, self.rate, self.kind)

    def to_json(self) -> dict[str, str | None]:
        def text(value: Decimal | None) -> str | None:
            return None if value is None else f"{value:f}"

        return {
            "date": self.paid_on.isoformat(),
            _OWNER_ID_KEY: self.owner_id,
            "owner_label": self.owner_label,
            "broker": self.broker,
            "bank": self.bank,
            "amount_inr": text(self.amount_inr),
            "gst_inr": text(self.gst_inr),
            "tcs_inr": text(self.tcs_inr),
            "bank_fee_inr": text(self.bank_fee_inr),
            "usd": text(self.usd),
            "rate": text(self.rate),
            "kind": self.kind,
            "source_file": self.source_file,
            **({_DIRECTION_KEY: self.direction} if self.is_withdrawal else {}),
        }


@dataclass(frozen=True, slots=True)
class SaveResult:
    added: int
    already_saved: int
    total: int
    # Transfers already saved with another GST, TCS, fee, rate or kind. The saved ones were kept.
    differing: tuple[str, ...]


def load_broker_deposits(conn: sqlite3.Connection) -> tuple[BrokerDeposit, ...]:
    """Every saved deposit and withdrawal, oldest first; empty when none were ever saved.

    Raises BrokerDepositsError when any part of the list is wrong: a total that silently skipped a
    row would be wrong too.
    """
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = ?", (BROKER_DEPOSITS_KEY,)
    ).fetchone()
    if row is None:
        return ()
    try:
        saved = json.loads(row[0])
    except json.JSONDecodeError as exc:
        raise BrokerDepositsError(["The saved list isn't valid JSON."]) from exc
    if not isinstance(saved, dict) or not isinstance(saved.get("deposits"), list):
        raise BrokerDepositsError(["The saved list has no deposits in it."])
    if saved.get("version") != _VERSION:
        raise BrokerDepositsError(["The saved list was made by another version of Chavanni."])
    return _read_rows(conn, saved["deposits"])


def save_broker_deposits(  # noqa: V103 -- called by the owner's own import script
    conn: sqlite3.Connection, rows: Iterable[Mapping[str, object]]
) -> SaveResult:
    """Add deposits and withdrawals to the saved list, all or none, in one transaction.

    A row with `"direction": "out"` is a withdrawal; without it, a row is a deposit.

    Saving the same rows again adds nothing. Equal rows of one `source_file` are separate transfers
    and all stay; an equal row in another file is the same transfer seen twice.
    """
    with write_tx(conn):
        saved = load_broker_deposits(conn)
        new = _read_rows(conn, list(rows))
        saved_by_key: dict[tuple[object, ...], list[BrokerDeposit]] = defaultdict(list)
        for d in saved:
            saved_by_key[d.same_transfer_key()].append(d)
        by_key_and_file: dict[tuple[object, ...], dict[str | None, list[BrokerDeposit]]] = (
            defaultdict(lambda: defaultdict(list))
        )
        for d in new:
            by_key_and_file[d.same_transfer_key()][d.source_file].append(d)

        added: list[BrokerDeposit] = []
        differing: list[str] = []
        for key, files in by_key_and_file.items():
            known = list(saved_by_key[key])
            for group in files.values():
                # Pair rows with the same details first, so only a real difference is reported.
                left = Counter(d.details() for d in known)
                unmatched = []
                for d in group:
                    if left[d.details()] > 0:
                        left[d.details()] -= 1
                    else:
                        unmatched.append(d)
                room = max(0, len(group) - len(known))
                extra, changed = unmatched[:room], unmatched[room:]
                known += extra
                added += extra
                differing += [
                    f"{d.paid_on.isoformat()}, {mask_pans_in_label(d.owner_label)}, {d.broker}"
                    for d in changed
                ]
        merged = sorted((*saved, *added), key=lambda d: d.paid_on)
        if added:
            conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (
                    BROKER_DEPOSITS_KEY,
                    json.dumps({"version": _VERSION, "deposits": [d.to_json() for d in merged]}),
                    datetime.now(UTC).isoformat(),
                ),
            )
    return SaveResult(
        added=len(added),
        already_saved=len(new) - len(added),
        total=len(merged),
        differing=tuple(differing),
    )


def _read_rows(conn: sqlite3.Connection, rows: list[object]) -> tuple[BrokerDeposit, ...]:
    ids_by_label: dict[str, list[str]] = defaultdict(list)
    owner_ids: set[str] = set()
    for pan_id, label in conn.execute("SELECT pan_id, label FROM pans"):
        owner_ids.add(str(pan_id))
        ids_by_label[str(label).strip().casefold()].append(str(pan_id))
    today = today_ist()
    deposits: list[BrokerDeposit] = []
    problems: list[str] = []
    for number, row in enumerate(rows, 1):
        found: list[str] = []
        deposit = _read_row(row, owner_ids, ids_by_label, today, found)
        problems += [f"Deposit {number}: {p}" for p in found]
        if deposit is not None:
            deposits.append(deposit)
    if problems:
        raise BrokerDepositsError(problems)
    return tuple(deposits)


def _read_row(
    row: object,
    owner_ids: set[str],
    ids_by_label: Mapping[str, list[str]],
    today: date,
    problems: list[str],
) -> BrokerDeposit | None:
    """One deposit; or None, with everything that is wrong added to `problems`."""
    if not isinstance(row, Mapping):
        problems.append("it must have named fields.")
        return None
    missing = [k for k in _ROW_KEYS if k not in row]
    if missing:
        problems.append(f"{', '.join(missing)} missing. Use null for what isn't known.")
    if set(row) - {*_ROW_KEYS, _OWNER_ID_KEY, _DIRECTION_KEY}:
        problems.append("it has fields that Chavanni doesn't know.")
    if problems:
        return None

    def words(key: str, *, needed: bool) -> str | None:
        value = row[key]
        if value is None and not needed:
            return None
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{key} must be text{'' if needed else ', or null when not known'}.")
            return None
        return value.strip()

    def number(key: str, *, zero: bool = False) -> Decimal | None:
        value = row[key]
        if value is None and key != "amount_inr":
            return None
        text = f"{value:f}" if isinstance(value, Decimal) else value
        if not isinstance(text, str) or not _NUMBER_RE.fullmatch(text):
            hint = "" if key == "amount_inr" else ", or null when not known"
            problems.append(f'{key} must be a decimal as text, such as "5000.50"{hint}.')
            return None
        amount = Decimal(text)
        if amount == 0 and not zero:
            problems.append(f"{key} must be more than 0.")
        return amount

    paid_on = _read_date(row["date"])
    if paid_on is None:
        problems.append("date must be a real date written as YYYY-MM-DD.")
    elif paid_on > today:
        problems.append("date is in the future.")

    label = words("owner_label", needed=True)
    owner_id = row.get(_OWNER_ID_KEY)
    if owner_id not in owner_ids:
        matches = ids_by_label.get(label.casefold(), []) if label else []
        owner_id = matches[0] if len(matches) == 1 else None
        if label and not matches:
            problems.append(f"no family member is called “{mask_pans_in_label(label)}”.")
        elif len(matches) > 1:
            problems.append(
                f"more than one family member is called “{mask_pans_in_label(label)}”."
            )

    broker = words("broker", needed=True)
    bank = words("bank", needed=False)
    amount = number("amount_inr")
    gst = number("gst_inr", zero=True)
    tcs = number("tcs_inr", zero=True)
    bank_fee = number("bank_fee_inr", zero=True)
    usd = number("usd")
    rate = number("rate")
    if amount is not None and gst is not None and gst >= amount > 0:
        problems.append("gst_inr must be less than amount_inr, which includes it.")
    kind = words("kind", needed=False)
    if kind not in (None, KIND_SIP, KIND_LUMP_SUM):
        problems.append(f"kind must be {KIND_SIP}, {KIND_LUMP_SUM} or null.")
    source_file = words("source_file", needed=False)
    direction = row.get(_DIRECTION_KEY)
    if direction not in (None, DIRECTION_IN, DIRECTION_OUT):
        problems.append(f"{_DIRECTION_KEY} must be {DIRECTION_IN}, {DIRECTION_OUT} or null.")
    elif direction == DIRECTION_OUT and kind is not None:
        problems.append("kind must be null for a withdrawal.")

    if problems or paid_on is None or owner_id is None or not label or not broker or amount is None:
        return None
    return BrokerDeposit(
        paid_on=paid_on,
        owner_id=str(owner_id),
        owner_label=label,
        broker=broker,
        bank=bank,
        amount_inr=amount,
        gst_inr=gst,
        tcs_inr=tcs,
        bank_fee_inr=bank_fee,
        usd=usd,
        rate=rate,
        kind=kind,
        source_file=source_file,
        direction=DIRECTION_OUT if direction == DIRECTION_OUT else DIRECTION_IN,
    )


def _read_date(value: object) -> date | None:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None  # such as 30 February: the caller says so
