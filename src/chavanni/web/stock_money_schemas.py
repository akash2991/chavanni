"""Money sent to a US broker, dividends and trading fees. Kept apart from `schemas.py`, which upstream owns."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from chavanni.web.schemas import RangeDto

StockBucket = Literal["us_stocks", "india_stocks"]


class StockAmountDto(BaseModel):
    """One amount in rupees and in the holdings' own currency."""

    inr: str | None = Field(description="Null when an exchange rate is missing.")
    native: str | None = Field(description="In the report's `currency`; null for rupee holdings.")


class PersonDto(BaseModel):
    pan_id: str | None
    label: str


class UsTransferSumsDto(BaseModel):
    count: int
    withdrawn: str = Field(description="All that left the bank, TCS and GST included. Money back: what reached it.")
    received: str | None = Field(
        description="`withdrawn` less TCS, GST and the bank's fee. Null when any transfer's isn't known."
    )
    received_unknown: int
    dollars: str | None = Field(description="Null when no transfer gives its dollars.")
    dollars_unknown: int
    rate: str | None = Field(
        description="Withdrawn less known TCS, divided by the dollars, over transfers whose dollars are known."
    )
    rate_before_gst: str | None = Field(description="The same without GST, over transfers whose GST is known.")
    gst: str | None
    gst_unknown: int
    tcs: str | None = Field(
        description="As recorded, or 0 when GST and the dollars at their rate make up the whole withdrawal."
    )
    tcs_unknown: int
    bank_fee: str | None
    bank_fee_unknown: int


class UsTransferPersonDto(PersonDto):
    sums: UsTransferSumsDto


class UsTransferYearDto(BaseModel):
    fy: str
    total: UsTransferSumsDto
    people: list[UsTransferPersonDto]


UsTransferKind = Literal["sip", "lump_sum"]


class UsTransferKindDto(BaseModel):
    kind: UsTransferKind
    total: UsTransferSumsDto
    people: list[UsTransferPersonDto]


class UsTransferPartDto(PersonDto):
    fy: str
    kind: UsTransferKind
    sums: UsTransferSumsDto


class UsTransferGroupDto(BaseModel):
    total: UsTransferSumsDto
    people: list[UsTransferPersonDto]
    years: list[UsTransferYearDto] = Field(
        description="Newest first, with the years in between that had no transfer."
    )


class UsTransferDto(PersonDto):
    direction: Literal["in", "out"] = Field(description="Into the broker, or back out of it.")
    day: str
    fy: str
    bank: str | None
    broker: str
    withdrawn: str
    tcs: str | None
    gst: str | None
    received: str | None
    dollars: str | None
    rate: str | None
    kind: UsTransferKind | None = Field(description="Null for money sent back.")
    estimated: bool = Field(
        description="Taken as a SIP for its equal amounts at regular dates, not because the record says so."
    )
    bank_txn_id: int | None = Field(description="The bank payment Reconcile matched with it.")
    bank_note: str | None = Field(description="Why there is none, or what else it paid for.")


class UsTransfersResponse(BaseModel):
    range: RangeDto
    partial_fy: str | None = Field(description="The year the range starts in the middle of.")
    current_fy: str
    sent: UsTransferGroupDto
    returned: UsTransferGroupDto
    kinds: list[UsTransferKindDto] = Field(description="Of money sent, SIP first.")
    parts: list[UsTransferPartDto] = Field(
        description="Money sent by year (oldest first), person and kind: what the other sums are made of."
    )
    transfers: list[UsTransferDto] = Field(description="Newest first.")
    errors: list[str] = Field(description="What is wrong with the saved list. Then nothing is shown.")


class DividendSumsDto(BaseModel):
    count: int
    gross: StockAmountDto = Field(description="Before tax.")
    tax: StockAmountDto | None = Field(description="Tax withheld; null when no payment's record says.")
    net: StockAmountDto | None = Field(
        description="What arrived, of the payments whose tax is on record."
    )
    tax_unknown: int
    tax_unknown_gross: StockAmountDto = Field(
        description="Before tax, of the payments whose tax isn't on record. They are in neither `tax` nor `net`."
    )
    reinvested: int = Field(description="Payments that bought more shares instead of arriving as cash.")


class DividendAverageDto(BaseModel):
    gross: StockAmountDto
    tax: StockAmountDto | None
    net: StockAmountDto | None


class DividendMonthDto(BaseModel):
    month: str = Field(description="YYYY-MM.")
    sums: DividendSumsDto


class DividendYearDto(BaseModel):
    fy: str
    sums: DividendSumsDto


class DividendPaymentDto(PersonDto):
    event_id: int
    day: str
    fy: str
    instrument_id: int
    name: str
    gross: StockAmountDto
    tax: StockAmountDto | None
    net: StockAmountDto | None
    reinvested: bool


class DividendPersonDto(PersonDto):
    sums: DividendSumsDto


class DividendStockDto(BaseModel):
    instrument_id: int
    name: str
    share_pct: str | None = Field(
        description="Of everything paid in the range. Null when an exchange rate is missing."
    )
    sums: DividendSumsDto
    people: list[DividendPersonDto]


class StockDividendsResponse(BaseModel):
    range: RangeDto
    partial_fy: str | None
    current_fy: str
    currency: str | None = Field(description="What `native` amounts are in; null for rupee holdings.")
    total: DividendSumsDto
    months_counted: int | None = Field(
        description=(
            "What the averages divide by: calendar months from the first dividend, or the start of the "
            "range if later, to today, with those that had none."
        )
    )
    average_month: DividendAverageDto | None
    average_year: DividendAverageDto | None = Field(
        description="Twelve times a month's. Null with fewer than twelve months."
    )
    months: list[DividendMonthDto] = Field(description="Oldest first.")
    years: list[DividendYearDto] = Field(description="Newest first.")
    people: list[DividendPersonDto]
    stocks: list[DividendStockDto] = Field(description="Added up across people, largest first.")
    payments: list[DividendPaymentDto] = Field(description="Newest first.")
    without_amount: int = Field(description="Payments with no amount on record. They are in no figure.")


class FeeSideDto(BaseModel):
    trades: int
    traded: StockAmountDto | None = Field(description="Before fees; null when no trade has an amount.")
    amount_unknown: int
    fees: StockAmountDto | None = Field(description="Null when no trade's fee is on record.")
    fees_unknown: int
    pct: str | None = Field(
        description="The known fees as a percentage of the amount of just those trades."
    )


class FeeSumsDto(BaseModel):
    buys: FeeSideDto
    sales: FeeSideDto
    total: FeeSideDto


class FeePersonDto(PersonDto):
    sums: FeeSumsDto


class FeeYearDto(BaseModel):
    fy: str
    total: FeeSumsDto
    people: list[FeePersonDto]


class BrokerChargesDto(PersonDto):
    """From a broker's funds statement, for all of its days. They can't be split by year."""

    broker: str
    period_from: str
    period_to: str
    trade_charges: str | None = Field(
        description=(
            "Taxes and charges on trades: what the broker settled less the trades on record. Null "
            "when the two may not hold the same trades."
        )
    )
    other_charges: str = Field(
        description="Charges booked on their own, such as account fees, less what was given back."
    )


class BrokerTotalDto(BaseModel):
    period_from: str = Field(description="The first day of any of the statements.")
    period_to: str
    trade_charges: str | None = Field(description="Null when anyone's isn't known.")
    other_charges: str


class TradingFeesResponse(BaseModel):
    range: RangeDto
    partial_fy: str | None
    current_fy: str
    currency: str | None
    total: FeeSumsDto
    people: list[FeePersonDto]
    years: list[FeeYearDto] = Field(description="Newest first.")
    broker_charges: list[BrokerChargesDto]
    broker_total: BrokerTotalDto | None = Field(
        description="Those of everyone in view added up; null when no funds statement was imported."
    )


class StockViewsResponse(BaseModel):
    """Which views of a stocks tab have anything to show, whatever range is chosen there."""

    sent: bool = Field(description="Transfers to or from a US broker, or a US wallet.")
    dividends: bool
    fees: bool = Field(description="Trades, or a broker's funds statement.")
