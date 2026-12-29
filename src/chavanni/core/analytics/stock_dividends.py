"""Dividends on Indian or US shares and ETFs: before tax, tax withheld, and what arrived.

Averages divide everything paid in the days asked for by calendar months, with the months that had no
dividend. `months_counted` says how many. A year's average is twelve times a month's, so the year
under way counts as the months it has had; with fewer than twelve there is no yearly average.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from chavanni.core.analytics.by_year import Amount, Grouped, group_by_year
from chavanni.core.analytics.date_range import DateRange
from chavanni.core.clock import add_months
from chavanni.core.ledger.models import ZERO, Instrument, Ledger, LedgerEvent
from chavanni.core.tax.foreign import detail_decimal, payment_correction_request

# "1Y" starts on this day last year, so it touches thirteen calendar months but is twelve long.
_ROLLING_MONTHS = {"1M": 1, "6M": 6, "1Y": 12, "5Y": 60}
_TAX_KEY = "foreign_tax_withheld"
YEAR = 12


@dataclass(frozen=True, slots=True)
class Dividend:
    event: LedgerEvent
    owner_pan: str | None
    instrument: Instrument

    @property
    def day(self) -> date:
        return self.event.trade_date

    @property
    def reinvested(self) -> bool:
        return self.event.event_type == "DIVIDEND_REINVEST"

    @property
    def gross(self) -> tuple[Decimal, Decimal | None]:
        """In its own currency and in rupees."""
        return self.event.raw_amount, self._inr(self.event.amount)

    @property
    def tax(self) -> tuple[Decimal, Decimal | None] | None:
        """None when the record doesn't say, which isn't the same as nothing withheld."""
        native = detail_decimal(self.event.raw_detail.get(_TAX_KEY))
        if native is None:
            return None
        return native, self._inr(detail_decimal(self.event.detail.get(_TAX_KEY)))

    def _inr(self, value: Decimal | None) -> Decimal | None:
        return None if self.event.fx_missing_date is not None else value


@dataclass(slots=True)
class DividendSums:
    count: int = 0
    gross: Amount = field(default_factory=Amount)
    # Only of the payments whose record gives the tax, so on those `gross` = `tax` + `net`.
    tax: Amount = field(default_factory=Amount)
    net: Amount = field(default_factory=Amount)
    tax_unknown: int = 0
    tax_unknown_gross: Amount = field(default_factory=Amount)
    reinvested: int = 0

    def add(self, row: Dividend) -> None:
        native, inr = row.gross
        self.count += 1
        self.gross.add(native, inr)
        self.reinvested += row.reinvested
        if row.tax is None:
            self.tax_unknown += 1
            self.tax_unknown_gross.add(native, inr)
            return
        tax, tax_inr = row.tax
        self.tax.add(tax, tax_inr)
        self.net.add(native - tax, None if inr is None or tax_inr is None else inr - tax_inr)

    @property
    def tax_known(self) -> bool:
        return self.tax_unknown < self.count


@dataclass(frozen=True, slots=True)
class StockDividends:
    """One share, added up for everyone who holds it."""

    instrument: Instrument
    sums: DividendSums
    people: dict[str | None, DividendSums]
    # Of everything paid in the days asked for; None when an exchange rate is missing.
    share_pct: Decimal | None


@dataclass(frozen=True, slots=True)
class DividendReport:
    grouped: Grouped[DividendSums]
    # The first day of each month the averages cover, oldest first, also of those without a dividend.
    months: list[tuple[date, DividendSums]]
    # What the averages divide by; None when nothing was ever paid.
    months_counted: int | None
    # Largest first.
    stocks: list[StockDividends]
    # Every payment, newest first.
    rows: list[Dividend]
    # The one currency of every payment, else None.
    currency: str | None
    # Payments with no amount on record. They are in no figure.
    without_amount: int
    data_from: date | None


def months_counted(days: DateRange, first: date | None) -> int | None:
    """Calendar months from the first dividend, or the start of the range if later, to today.

    The month under way counts as one, and so does the month of the first dividend.
    """
    if first is None:
        return None
    start = max(first, days.start or first)
    touched = (days.end.year - start.year) * 12 + days.end.month - start.month + 1
    return min(touched, _ROLLING_MONTHS.get(days.period, touched))


def _dividends(ledger: Ledger, pan: str | None, bucket: str) -> list[Dividend]:
    found: list[Dividend] = []
    for ev in ledger.events:
        if ev.event_type not in ("DIVIDEND", "DIVIDEND_REINVEST"):
            continue
        account, inst = ledger.accounts.get(ev.account_id), ledger.instruments.get(ev.instrument_id)
        if (
            account is None or account.status == "superseded" or account.superseded_by is not None
            or (pan and account.owner_pan != pan)
            or inst is None or not inst.matches_bucket(bucket)
        ):
            continue
        found.append(Dividend(ev, account.owner_pan, inst))
    return found


def stock_dividends(
    ledger: Ledger, days: DateRange, *, bucket: str, pan: str | None = None
) -> DividendReport:
    every = _dividends(ledger, pan, bucket)
    paid = [d for d in every if payment_correction_request(d.event) is None]
    first = days.first(d.day for d in paid)
    rows = [d for d in paid if days.has(d.day)]
    counted = months_counted(days, first)

    months: dict[date, DividendSums] = {}
    if first is not None:
        month = max(first, days.start or first).replace(day=1)
        while month <= days.end:
            months[month] = DividendSums()
            month = add_months(month, 1)
    for d in rows:
        months[d.day.replace(day=1)].add(d)

    currencies = {d.event.raw_currency for d in rows}
    currency = currencies.pop() if len(currencies) == 1 else None
    grouped = group_by_year(
        rows, DividendSums, day=lambda d: d.day, owner=lambda d: d.owner_pan, last_day=days.end
    )
    return DividendReport(
        grouped=grouped,
        months=list(months.items()),
        months_counted=counted,
        stocks=_by_stock(rows, grouped.total, currency),
        rows=sorted(rows, key=lambda d: d.day, reverse=True),
        currency=currency,
        without_amount=sum(days.has(d.day) for d in every) - len(rows),
        data_from=first,
    )


def _by_stock(
    rows: list[Dividend], whole: DividendSums, currency: str | None
) -> list[StockDividends]:
    def size(sums: DividendSums) -> Decimal | None:
        """In the one currency of every payment, else in rupees."""
        return sums.gross.inr if currency is None else sums.gross.native

    everything = size(whole)
    held: dict[int, Instrument] = {}
    sums_of: dict[int, DividendSums] = {}
    people_of: dict[int, dict[str | None, DividendSums]] = {}
    for d in rows:
        sums_of.setdefault(d.instrument.id, DividendSums()).add(d)
        people_of.setdefault(d.instrument.id, {}).setdefault(d.owner_pan, DividendSums()).add(d)
        held.setdefault(d.instrument.id, d.instrument)
    found: list[StockDividends] = []
    for key, sums in sums_of.items():
        own = size(sums)
        share = own / everything * 100 if own is not None and everything else None
        found.append(StockDividends(held[key], sums, people_of[key], share))
    return sorted(
        found, key=lambda s: (size(s.sums) or ZERO, s.sums.gross.native), reverse=True
    )
