"""Money sent from a bank to a US broker, and back, by person and financial year.

The rupees are what left the bank, GST included (`BrokerDeposit.paid_inr`), less TCS when the record
gives it, as `ledger/us_account.py` counts them: TCS is income tax paid ahead.

An average rate is always all the rupees divided by all the dollars, never an average of rates. It
leaves out transfers whose dollars aren't known. Money sent back is counted on its own.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.by_year import Grouped, group_by_year
from chavanni.core.analytics.contributions import deposit_kinds
from chavanni.core.analytics.date_range import DateRange
from chavanni.core.bank import reconcile as rec
from chavanni.core.bank.shares import shares
from chavanni.core.broker_deposits import BrokerDeposit
from chavanni.core.ledger.models import ZERO


def _rate(rupees: Decimal, dollars: Decimal) -> Decimal | None:
    return rupees / dollars if dollars > ZERO else None


@dataclass(frozen=True, slots=True)
class Transfer:
    deposit: BrokerDeposit
    owner_pan: str | None
    # SIP, SIP by its pattern, or lump sum; None for money sent back.
    how: str | None
    # `Movement.key` in Reconcile, to find its bank payment by.
    key: str

    @property
    def rupees(self) -> Decimal:
        return self.deposit.paid_inr - (self.deposit.tcs_inr or ZERO)

    @property
    def before_gst(self) -> Decimal | None:
        gst = self.deposit.gst_inr
        return None if gst is None else self.rupees - gst

    @property
    def rate(self) -> Decimal | None:
        return _rate(self.rupees, self.deposit.usd or ZERO)

    @property
    def rate_before_gst(self) -> Decimal | None:
        return None if self.before_gst is None else _rate(self.before_gst, self.deposit.usd or ZERO)


@dataclass(slots=True)
class TransferSums:
    count: int = 0
    rupees: Decimal = ZERO
    dollars: Decimal = ZERO
    dollars_unknown: int = 0
    gst: Decimal = ZERO
    gst_unknown: int = 0
    tcs: Decimal = ZERO
    tcs_unknown: int = 0
    bank_fee: Decimal = ZERO
    bank_fee_unknown: int = 0
    # Only the transfers a rate can be worked out from.
    _rated_rupees: Decimal = ZERO
    _plain_rupees: Decimal = ZERO
    _plain_dollars: Decimal = ZERO

    def add(self, row: Transfer) -> None:
        d = row.deposit
        self.count += 1
        self.rupees += row.rupees
        for name, value in (("gst", d.gst_inr), ("tcs", d.tcs_inr), ("bank_fee", d.bank_fee_inr)):
            if value is None:
                setattr(self, f"{name}_unknown", getattr(self, f"{name}_unknown") + 1)
            else:
                setattr(self, name, getattr(self, name) + value)
        if d.usd is None:
            self.dollars_unknown += 1
            return
        self.dollars += d.usd
        self._rated_rupees += row.rupees
        if row.before_gst is not None:
            self._plain_rupees += row.before_gst
            self._plain_dollars += d.usd

    def known(self, name: str) -> Decimal | None:
        """The sum of `gst`, `tcs`, `bank_fee` or `dollars`; None when no transfer says."""
        return None if self.count == getattr(self, f"{name}_unknown") else getattr(self, name)

    @property
    def rate(self) -> Decimal | None:
        """Rupees paid for a dollar, GST included; of money sent back, rupees received for one."""
        return _rate(self._rated_rupees, self.dollars)

    @property
    def rate_before_gst(self) -> Decimal | None:
        """Over the transfers whose GST is known."""
        return _rate(self._plain_rupees, self._plain_dollars)


@dataclass(frozen=True, slots=True)
class UsTransfers:
    sent: Grouped[TransferSums]
    returned: Grouped[TransferSums]
    # Newest first, in both directions.
    rows: list[Transfer]
    # The day of the first transfer, also one before the days asked for.
    data_from: date | None


def us_transfers(
    deposits: Iterable[BrokerDeposit],
    pan_of: Mapping[str, str],
    days: DateRange,
    *,
    pan: str | None = None,
) -> UsTransfers:
    """`deposits` is the whole saved list: equal and regular transfers are told apart within it."""
    saved = list(deposits)
    sent = [d for d in saved if not d.is_withdrawal]
    how_of = {id(d): how for d, how in zip(sent, deposit_kinds(sent), strict=True)}
    mine = [
        Transfer(d, pan_of.get(d.owner_id), how_of.get(id(d)), key)
        for d, key in zip(saved, rec.deposit_keys(saved), strict=True)
        if pan is None or pan_of.get(d.owner_id) == pan
    ]
    rows = [t for t in mine if days.has(t.deposit.paid_on)]

    def grouped(withdrawals: bool) -> Grouped[TransferSums]:
        return group_by_year(
            [t for t in rows if t.deposit.is_withdrawal is withdrawals],
            TransferSums,
            day=lambda t: t.deposit.paid_on,
            owner=lambda t: t.owner_pan,
        )

    return UsTransfers(
        sent=grouped(False),
        returned=grouped(True),
        rows=sorted(rows, key=lambda t: t.deposit.paid_on, reverse=True),
        data_from=days.first(t.deposit.paid_on for t in mine),
    )


@dataclass(frozen=True, slots=True)
class BankSide:
    """The bank payment Reconcile matched with a transfer, or why there is none."""

    txn_id: int | None = None
    note: str = ""


def bank_sides(result: rec.Reconciliation) -> dict[str, BankSide]:
    """By `Transfer.key`. Equal payments of equal transfers are never told apart here either."""
    found: dict[str, BankSide] = {}
    for item in result.items:
        if item.status not in (rec.MATCHED, rec.MATCHED_FAMILY):
            found.update({m.key: BankSide(note=item.why) for m in item.movements})
            continue
        for share in shares(item):
            side = BankSide(share.payments[0].first.id)
            if share.one_of:
                side = BankSide(
                    note=f"One of {len(share.payments)} equal bank payments; nothing says which."
                )
            elif len(share.payments) > 1 or len(share.movements) > 1:
                side = BankSide(
                    share.payments[0].first.id,
                    "It was paid together with other payments or transfers.",
                )
            found.update({m.key: side for m in share.movements})
    return found
