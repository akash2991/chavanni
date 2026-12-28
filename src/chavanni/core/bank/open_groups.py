"""What is left to sort out in Reconcile, as things to do rather than as payments.

A deposit that isn't in the ledger leaves one open payment for every instalment, and a fund that is
missing leaves one a month. Each is one thing to fix, so its items are one group. Items that need
nothing, such as a US deposit whose dollars agree, are grouped too, so that they stay visible.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from chavanni.core.bank import categories as cat
from chavanni.core.bank import reconcile as rec
from chavanni.core.bank.narration import deposit_numbers
from chavanni.core.bank.providers import house_paid
from chavanni.core.ledger.models import ZERO

# Why a group is open.
NOT_IN_RECORDS = "not_in_records"
SEVERAL_FIT = "several_fit"
OTHER_PAYER = "other_payer"
NO_BANK_PAYMENT = "no_bank_payment"
AMOUNT_DIFFERS = "amount_differs"
# Nothing to do.
EXCHANGE_RATE = "exchange_rate"
TINY_CREDIT = "tiny_credit"
SETTLED = (EXCHANGE_RATE, TINY_CREDIT)


@dataclass(slots=True)
class OpenGroup:
    """Open items with one cause and one fix."""

    id: str
    cause: str
    provider: str
    # A fund house, or the end of a deposit's number; "" when the bank names neither.
    name: str
    items: list[rec.Item] = field(default_factory=list)

    @property
    def needs_attention(self) -> bool:
        return self.cause not in SETTLED

    @property
    def owner_ids(self) -> list[str]:
        return list(dict.fromkeys(i.owner_id for i in self.items))

    @property
    def start(self) -> date:
        return min(i.day for i in self.items)

    @property
    def end(self) -> date:
        return max(i.day for i in self.items)

    def total(self, direction: str) -> Decimal | None:
        """The money out or in: the bank's where it shows any, else what the records say."""
        mine = [i for i in self.items if i.direction == direction]
        paid = [i for i in mine if i.payments]
        if not mine:
            return None
        return sum((i.banked for i in paid), ZERO) if paid else sum((i.recorded for i in mine), ZERO)


def _cause(item: rec.Item) -> str | None:
    if item.status == rec.NOT_CHECKABLE:
        return None
    if item.status in (rec.MATCHED, rec.MATCHED_FAMILY):
        if not item.difference:
            return None
        return EXCHANGE_RATE if item.same_dollars else AMOUNT_DIFFERS
    if item.tiny_credit:
        return TINY_CREDIT
    if item.near:
        return AMOUNT_DIFFERS
    if item.status == rec.AMBIGUOUS:
        return OTHER_PAYER if item.another_payer else SEVERAL_FIT
    return NO_BANK_PAYMENT if item.status == rec.NO_PAYMENT else NOT_IN_RECORDS


def _same_thing(item: rec.Item, cause: str) -> tuple[tuple[object, ...], str]:
    """What items of one group share, and the group's name."""
    if cause in SETTLED:
        return (item.owner_id,), ""
    if cause == AMOUNT_DIFFERS:
        # A record and the payment that nearly fits it are one thing to look at.
        keys = [m.key for m in item.movements] or item.candidate_movements
        return (keys[0],), ""
    if cause == OTHER_PAYER:
        return (item.direction, item.amount), ""
    if cause == NOT_IN_RECORDS:
        text = item.payments[0].first.narration
        if item.channel == cat.DEPOSITS:
            numbers = sorted(deposit_numbers(text))
            return (item.owner_id, *numbers), f"••{numbers[0][-4:]}" if numbers else ""
        if item.channel != cat.MUTUAL_FUNDS:
            return (item.owner_id,), ""
        if house := house_paid(text):
            return (item.owner_id, item.direction, house), house
    return (item.owner_id, item.direction, item.amount), ""


def open_groups(items: Iterable[rec.Item]) -> list[OpenGroup]:
    """Largest first; what needs nothing comes last."""
    groups: dict[str, OpenGroup] = {}
    for item in items:
        cause = _cause(item)
        if cause is None:
            continue
        same, name = _same_thing(item, cause)
        text = "\x1f".join(str(part) for part in (cause, item.provider, *same))
        key = hashlib.sha256(text.encode()).hexdigest()[:16]
        groups.setdefault(key, OpenGroup(key, cause, item.provider, name)).items.append(item)
    for group in groups.values():
        group.items.sort(key=lambda i: i.day, reverse=True)
    return sorted(
        groups.values(),
        key=lambda g: (
            not g.needs_attention, -max(g.total(cat.OUT) or ZERO, g.total(cat.IN) or ZERO), g.id,
        ),
    )


@dataclass(slots=True)
class Standing:
    """How far one person's investments and bank payments are checked."""

    matched: int = 0
    matched_amount: Decimal = ZERO
    # Groups, not payments.
    to_look_at: int = 0
    unchecked: int = 0
    unchecked_amount: Decimal = ZERO


def standings(items: Iterable[rec.Item], groups: Iterable[OpenGroup]) -> Mapping[str, Standing]:
    """By person. "" is everyone, where a group that two people share counts once."""
    found: dict[str, Standing] = defaultdict(Standing)
    for item in items:
        for one in (found[""], found[item.owner_id]):
            if item.status in (rec.MATCHED, rec.MATCHED_FAMILY) and not item.needs_attention:
                one.matched += 1
                one.matched_amount += item.amount
            elif item.status == rec.NOT_CHECKABLE:
                one.unchecked += 1
                one.unchecked_amount += item.amount
    for group in groups:
        if group.needs_attention:
            for owner in ("", *group.owner_ids):
                found[owner].to_look_at += 1
    return found
