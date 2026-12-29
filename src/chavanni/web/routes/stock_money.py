"""Money sent to a US broker, dividends on shares, and fees on trading them."""

from __future__ import annotations

import sqlite3
from decimal import Decimal

from fastapi import APIRouter, Query, Request

from chavanni.core.analytics.by_year import Amount, Grouped, partial_fy
from chavanni.core.analytics.contributions import SIP_PATTERN
from chavanni.core.analytics.date_range import date_range
from chavanni.core.analytics.stock_dividends import (
    YEAR,
    Dividend,
    DividendReport,
    DividendSums,
    StockDividends,
    stock_dividends,
)
from chavanni.core.analytics.trading_fees import FeeSide, FeeSums, trading_fees
from chavanni.core.analytics.us_transfers import (
    BankSide,
    Transfer,
    TransferSums,
    UsTransfers,
    bank_sides,
    us_transfers,
)
from chavanni.core.bank.schema import bank_schema_version, get_meta
from chavanni.core.bank.summary import BrokerCheck, broker_total
from chavanni.core.broker_deposits import BrokerDepositsError, load_broker_deposits
from chavanni.core.clock import current_fy_label, indian_fy, today_ist
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.models import Ledger
from chavanni.core.log_redaction import redact_text
from chavanni.core.pans import pan_id_for
from chavanni.core.rounding import to_paisa
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan
from chavanni.web.routes.bank import bank_snapshot
from chavanni.web.routes.common import (
    DbDep,
    PeriodQuery,
    get_config,
    get_ledger_cache,
    range_dto,
    table_stamp,
)
from chavanni.web.routes.contributions import _in_family_order, _owner_fields
from chavanni.web.stock_money_schemas import (
    BrokerChargesDto,
    BrokerTotalDto,
    DividendAverageDto,
    DividendMonthDto,
    DividendPaymentDto,
    DividendPersonDto,
    DividendStockDto,
    DividendSumsDto,
    DividendYearDto,
    FeePersonDto,
    FeeSideDto,
    FeeSumsDto,
    FeeYearDto,
    StockAmountDto,
    StockBucket,
    StockDividendsResponse,
    StockViewsResponse,
    TradingFeesResponse,
    UsTransferDto,
    UsTransferGroupDto,
    UsTransferKindDto,
    UsTransferPartDto,
    UsTransferPersonDto,
    UsTransfersResponse,
    UsTransferSumsDto,
    UsTransferYearDto,
)

router = APIRouter(tags=["portfolio"])


def _bank_revision(conn: sqlite3.Connection) -> str | None:
    return get_meta(conn, "revision") if bank_schema_version(conn) else None


# --- Money sent to the US account ------------------------------------------------------------


def _transfer_sums(s: TransferSums) -> UsTransferSumsDto:
    return UsTransferSumsDto(
        count=s.count,
        withdrawn=f"{to_paisa(s.withdrawn):.2f}",
        received=_s(s.received),
        received_unknown=s.received_unknown,
        dollars=_s(s.known("dollars")),
        dollars_unknown=s.dollars_unknown,
        rate=_s(s.rate, 4),
        rate_before_gst=_s(s.rate_before_gst, 4),
        gst=_s(s.known("gst")),
        gst_unknown=s.gst_unknown,
        tcs=_s(s.known("tcs")),
        tcs_unknown=s.tcs_unknown,
        bank_fee=_s(s.known("bank_fee")),
        bank_fee_unknown=s.bank_fee_unknown,
    )


def _transfer_people(
    ledger: Ledger, sums: dict[str | None, TransferSums]
) -> list[UsTransferPersonDto]:
    return [
        UsTransferPersonDto(**_owner_fields(ledger, p), sums=_transfer_sums(sums[p]))
        for p in _in_family_order(ledger, sums)
    ]


def _transfer_group(ledger: Ledger, g: Grouped[TransferSums]) -> UsTransferGroupDto:
    return UsTransferGroupDto(
        total=_transfer_sums(g.total),
        people=_transfer_people(ledger, g.people),
        years=[
            UsTransferYearDto(
                fy=y.fy, total=_transfer_sums(y.total), people=_transfer_people(ledger, y.people)
            )
            for y in g.years
        ],
    )


def _transfer_parts(ledger: Ledger, report: UsTransfers) -> list[UsTransferPartDto]:
    people = _in_family_order(ledger, report.sent.people)
    return [
        UsTransferPartDto(**_owner_fields(ledger, p), fy=y.fy, kind=k, sums=_transfer_sums(part))
        for y in reversed(report.sent.years)
        for p in people
        for k in report.kinds
        if (part := report.parts.get((y.fy, p, k)))
    ]


def _transfer_dto(ledger: Ledger, t: Transfer, side: BankSide) -> UsTransferDto:
    d = t.deposit
    return UsTransferDto(
        **_owner_fields(ledger, t.owner_pan),
        direction="out" if d.is_withdrawal else "in",
        day=d.paid_on.isoformat(),
        fy=indian_fy(d.paid_on),
        bank=redact_text(d.bank) if d.bank else None,
        broker=redact_text(d.broker),
        withdrawn=f"{to_paisa(t.withdrawn):.2f}",
        tcs=_s(t.tcs),
        gst=_s(d.gst_inr),
        received=_s(t.received),
        dollars=_s(d.usd),
        rate=_s(t.rate, 4),
        kind=t.kind,
        estimated=t.how == SIP_PATTERN,
        bank_txn_id=side.txn_id,
        bank_note=redact_text(side.note) or None,
    )


@router.get("/api/us-transfers", response_model=UsTransfersResponse)
def get_us_transfers(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    period: PeriodQuery = "ALL",
) -> UsTransfersResponse:
    """Money sent from a bank to a US broker by financial year and person, and money sent back."""
    require_full_session(request, conn, get_config(request))
    ledger_cache = get_ledger_cache(request)
    pan = _scope_pan(conn, pan_id)
    ledger = ledger_cache.get()
    days = date_range(period, today_ist())

    def key_fn():
        return ("us-transfers", pan, days, _bank_revision(conn), table_stamp(conn, ("app_settings",)))

    def build() -> UsTransfersResponse:
        errors: tuple[str, ...] = ()
        try:
            saved = load_broker_deposits(conn)
        except BrokerDepositsError as exc:
            saved, errors = (), exc.problems
        pan_of = {str(info.pan_id): info.pan for info in ledger.pans.values()}
        report = us_transfers(saved, pan_of, days, pan=pan)
        snapshot = bank_snapshot(ledger_cache, conn) if report.rows else None
        sides = bank_sides(snapshot.reconciliation) if snapshot else {}
        nothing = BankSide(note="No bank statement has been imported.")
        return UsTransfersResponse(
            range=range_dto(days, report.data_from),
            partial_fy=partial_fy(days, report.data_from),
            current_fy=current_fy_label(),
            sent=_transfer_group(ledger, report.sent),
            returned=_transfer_group(ledger, report.returned),
            kinds=[
                UsTransferKindDto(
                    kind=kind, total=_transfer_sums(k.total), people=_transfer_people(ledger, k.people)
                )
                for kind, k in report.kinds.items()
            ],
            parts=_transfer_parts(ledger, report),
            transfers=[_transfer_dto(ledger, t, sides.get(t.key, nothing)) for t in report.rows],
            errors=[redact_text(e) for e in errors],
        )

    return ledger_cache.derived(ledger, key_fn(), build, key_check=key_fn)


# --- Dividends -------------------------------------------------------------------------------


def _amount(a: Amount, currency: str | None, over: Decimal = Decimal(1)) -> StockAmountDto:
    foreign = currency is not None and currency != "INR"
    return StockAmountDto(
        inr=None if a.inr is None else _s(a.inr / over),
        native=_s(a.native / over) if foreign else None,
    )


def _pair(pair: tuple[Decimal, Decimal | None], currency: str | None) -> StockAmountDto:
    one = Amount()
    one.add(*pair)
    return _amount(one, currency)


def _dividend_sums(s: DividendSums, currency: str | None) -> DividendSumsDto:
    return DividendSumsDto(
        count=s.count,
        gross=_amount(s.gross, currency),
        tax=_amount(s.tax, currency) if s.tax_known else None,
        net=_amount(s.net, currency) if s.tax_known else None,
        tax_unknown=s.tax_unknown,
        tax_unknown_gross=_amount(s.tax_unknown_gross, currency),
        reinvested=s.reinvested,
    )


def _average(s: DividendSums, report: DividendReport, per: int = 1) -> DividendAverageDto | None:
    """What `per` months bring on average; None when the days counted are fewer than that."""
    if report.months_counted is None or report.months_counted < per:
        return None
    over = Decimal(report.months_counted) / per
    return DividendAverageDto(
        gross=_amount(s.gross, report.currency, over),
        tax=_amount(s.tax, report.currency, over) if s.tax_known else None,
        net=_amount(s.net, report.currency, over) if s.tax_known else None,
    )


def _payment(ledger: Ledger, d: Dividend, currency: str | None) -> DividendPaymentDto:
    one = DividendSums()
    one.add(d)
    return DividendPaymentDto(
        **_owner_fields(ledger, d.owner_pan),
        event_id=d.event.id,
        day=d.day.isoformat(),
        fy=indian_fy(d.day),
        instrument_id=d.instrument.id,
        name=redact_text(d.instrument.display_name),
        gross=_pair(d.gross, currency),
        tax=_pair(d.tax, currency) if d.tax else None,
        net=_amount(one.net, currency) if d.tax else None,
        reinvested=d.reinvested,
    )


def _dividend_people(
    ledger: Ledger, people: dict[str | None, DividendSums], currency: str | None
) -> list[DividendPersonDto]:
    return [
        DividendPersonDto(**_owner_fields(ledger, p), sums=_dividend_sums(people[p], currency))
        for p in _in_family_order(ledger, people)
    ]


def _stock_dto(ledger: Ledger, s: StockDividends, currency: str | None) -> DividendStockDto:
    return DividendStockDto(
        instrument_id=s.instrument.id,
        name=redact_text(s.instrument.display_name),
        share_pct=_s(s.share_pct),
        sums=_dividend_sums(s.sums, currency),
        people=_dividend_people(ledger, s.people, currency),
    )


@router.get("/api/stock-dividends", response_model=StockDividendsResponse)
def get_stock_dividends(
    request: Request,
    conn: DbDep,
    bucket: StockBucket,
    pan_id: str | None = Query(default=None),
    period: PeriodQuery = "ALL",
) -> StockDividendsResponse:
    """Dividends on Indian or US shares and ETFs, by month, year, person and share, with averages."""
    require_full_session(request, conn, get_config(request))
    ledger_cache = get_ledger_cache(request)
    pan = _scope_pan(conn, pan_id)
    ledger = ledger_cache.get()
    days = date_range(period, today_ist())

    def build() -> StockDividendsResponse:
        report = stock_dividends(ledger, days, bucket=bucket, pan=pan)
        grouped, currency = report.grouped, report.currency
        return StockDividendsResponse(
            range=range_dto(days, report.data_from),
            partial_fy=partial_fy(days, report.data_from),
            current_fy=current_fy_label(),
            currency=None if currency == "INR" else currency,
            total=_dividend_sums(grouped.total, currency),
            months_counted=report.months_counted,
            average_month=_average(grouped.total, report),
            average_year=_average(grouped.total, report, YEAR),
            months=[
                DividendMonthDto(month=f"{m:%Y-%m}", sums=_dividend_sums(s, currency))
                for m, s in report.months
            ],
            years=[
                DividendYearDto(fy=y.fy, sums=_dividend_sums(y.total, currency))
                for y in grouped.years
            ],
            people=_dividend_people(ledger, grouped.people, currency),
            stocks=[_stock_dto(ledger, s, currency) for s in report.stocks],
            payments=[_payment(ledger, d, currency) for d in report.rows],
            without_amount=report.without_amount,
        )

    return ledger_cache.derived(ledger, ("stock-dividends", pan, bucket, days), build)


# --- Fees ------------------------------------------------------------------------------------


def _fee_side(s: FeeSide, currency: str | None) -> FeeSideDto:
    pct = s.pct(currency)
    return FeeSideDto(
        trades=s.trades,
        traded=_amount(s.traded, currency) if s.amount_unknown < s.trades else None,
        amount_unknown=s.amount_unknown,
        fees=_amount(s.fees, currency) if s.fees_known else None,
        fees_unknown=s.fees_unknown,
        pct=None if pct is None else f"{pct:.2f}",
    )


def _fee_sums(s: FeeSums, currency: str | None) -> FeeSumsDto:
    return FeeSumsDto(
        buys=_fee_side(s.buys, currency),
        sales=_fee_side(s.sales, currency),
        total=_fee_side(s.total, currency),
    )


def _fee_people(
    ledger: Ledger, people: dict[str | None, FeeSums], currency: str | None
) -> list[FeePersonDto]:
    return [
        FeePersonDto(**_owner_fields(ledger, p), sums=_fee_sums(people[p], currency))
        for p in _in_family_order(ledger, people)
    ]


def _broker_checks(
    cache: LedgerCache, conn: sqlite3.Connection, pan: str | None
) -> list[BrokerCheck]:
    snapshot = bank_snapshot(cache, conn)
    owner = pan_id_for(cache.get(), pan)
    return [
        c for c in (snapshot.broker_checks if snapshot else ())
        if owner is None or c.owner_id == owner
    ]


def _broker_total_dto(checks: list[BrokerCheck]) -> BrokerTotalDto | None:
    total = broker_total(checks)
    return total and BrokerTotalDto(
        period_from=total.period_from.isoformat(),
        period_to=total.period_to.isoformat(),
        trade_charges=_s(total.trade_charges),
        other_charges=f"{to_paisa(total.other_charges):.2f}",
    )


def _charges_dto(ledger: Ledger, pan: str | None, check: BrokerCheck) -> BrokerChargesDto:
    return BrokerChargesDto(
        **_owner_fields(ledger, pan),
        broker=redact_text(check.funds.broker),
        period_from=check.funds.period_from.isoformat(),
        period_to=check.funds.period_to.isoformat(),
        trade_charges=_s(check.trade_charges),
        other_charges=f"{to_paisa(check.funds.charges):.2f}",
    )


@router.get("/api/trading-fees", response_model=TradingFeesResponse)
def get_trading_fees(
    request: Request,
    conn: DbDep,
    bucket: StockBucket,
    pan_id: str | None = Query(default=None),
    period: PeriodQuery = "ALL",
) -> TradingFeesResponse:
    """Fees on buying and selling Indian or US shares and ETFs, by financial year and person."""
    require_full_session(request, conn, get_config(request))
    ledger_cache = get_ledger_cache(request)
    pan = _scope_pan(conn, pan_id)
    ledger = ledger_cache.get()
    days = date_range(period, today_ist())
    indian = bucket == "india_stocks"

    def key_fn():
        return ("trading-fees", pan, bucket, days, _bank_revision(conn) if indian else None)

    def build() -> TradingFeesResponse:
        report = trading_fees(ledger, days, bucket=bucket, pan=pan)
        grouped, currency = report.grouped, report.currency
        # The statements read are Indian brokers', in rupees.
        checks = _broker_checks(ledger_cache, conn, pan) if indian else []
        pan_of = {str(info.pan_id): info.pan for info in ledger.pans.values()}
        return TradingFeesResponse(
            range=range_dto(days, report.data_from),
            partial_fy=partial_fy(days, report.data_from),
            current_fy=current_fy_label(),
            currency=None if currency == "INR" else currency,
            total=_fee_sums(grouped.total, currency),
            people=_fee_people(ledger, grouped.people, currency),
            years=[
                FeeYearDto(
                    fy=y.fy, total=_fee_sums(y.total, currency),
                    people=_fee_people(ledger, y.people, currency),
                )
                for y in grouped.years
            ],
            broker_charges=[_charges_dto(ledger, pan_of.get(c.owner_id), c) for c in checks],
            broker_total=_broker_total_dto(checks),
        )

    return ledger_cache.derived(ledger, key_fn(), build, key_check=key_fn)


# --- What there is to show -------------------------------------------------------------------


@router.get("/api/stock-views", response_model=StockViewsResponse)
def get_stock_views(
    request: Request,
    conn: DbDep,
    bucket: StockBucket,
    pan_id: str | None = Query(default=None),
) -> StockViewsResponse:
    """Which views of the US stocks or India stocks tab have anything to show."""
    require_full_session(request, conn, get_config(request))
    ledger_cache = get_ledger_cache(request)
    pan = _scope_pan(conn, pan_id)
    ledger = ledger_cache.get()
    days = date_range("ALL", today_ist())
    foreign = bucket == "us_stocks"

    def key_fn():
        return (
            "stock-views", pan, bucket, days, _bank_revision(conn),
            table_stamp(conn, ("app_settings",)),
        )

    def sent() -> bool:
        owner = pan_id_for(ledger, pan)
        try:
            saved = load_broker_deposits(conn)
        except BrokerDepositsError:
            # The view says what is wrong with the list.
            return True
        return any(owner is None or d.owner_id == owner for d in saved) or any(
            pan is None or w.owner_pan == pan for w in ledger.us_wallets
        )

    def build() -> StockViewsResponse:
        dividends = stock_dividends(ledger, days, bucket=bucket, pan=pan)
        fees = trading_fees(ledger, days, bucket=bucket, pan=pan)
        return StockViewsResponse(
            sent=foreign and sent(),
            dividends=dividends.data_from is not None or dividends.without_amount > 0,
            fees=fees.data_from is not None
            or (not foreign and bool(_broker_checks(ledger_cache, conn, pan))),
        )

    return ledger_cache.derived(ledger, key_fn(), build, key_check=key_fn)
