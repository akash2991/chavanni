"""Which payment paid for which investment, inside one match.

The reconciliation keeps payments and records that no rule can tell apart as one item. Here each
payment gets only what is surely its own: by a reference both sides have, or an amount that only
one payment and one record have. Equal ones stay together, and nobody guesses which is which.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from chavanni.core.bank.reconcile import Item, Movement, Payment
from chavanni.core.ledger.models import ZERO


@dataclass(slots=True)
class Share:
    """Payments and the records they paid for, as small as the facts allow."""

    payments: list[Payment]
    movements: list[Movement]
    # As many equal payments as equal records: each paid for one of them.
    one_of: bool = False

    @property
    def txn_ids(self) -> list[int]:
        return [t.id for p in self.payments for t in p.txns]

    @property
    def amount(self) -> Decimal:
        """All that left, or reached, the bank, with taxes it took in rows of their own."""
        return sum((t.amount for p in self.payments for t in p.txns), ZERO)


def shares(item: Item) -> list[Share]:
    payments, movements = list(item.payments), list(item.movements)
    if len(payments) < 2 or len(movements) < 2:
        return [Share(payments, movements)]
    found: list[Share] = []
    for p in item.payments:
        same = [m for m in movements if m.refs & p.refs and _equal(p, m)]
        if len(same) == 1 and sum(bool(same[0].refs & q.refs) for q in item.payments) == 1:
            found.append(Share([p], same))
            payments.remove(p)
            movements.remove(same[0])
    by_amount: dict[Decimal, list[Movement]] = defaultdict(list)
    for m in movements:
        by_amount[m.amount].append(m)
    for amount, records in by_amount.items():
        paid = [p for p in payments if p.amount == amount]
        if len(paid) == len(records):
            found.append(Share(paid, records, one_of=len(paid) > 1))
            payments = [p for p in payments if p not in paid]
            movements = [m for m in movements if m not in records]
    if not payments and not movements:
        return found
    # What is left belongs together by its sum. With only one side left, no part was sure.
    return [*found, Share(payments, movements)] if payments and movements else [
        Share(list(item.payments), list(item.movements))
    ]


def _equal(p: Payment, m: Movement) -> bool:
    return bool({m.amount, *m.other_amounts} & set(p.amounts))
