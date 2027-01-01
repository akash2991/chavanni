"""Requests and responses of the Loans page. Amounts are decimal text."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from chavanni.web.bank_schemas import BankFriendDto, Direction, PaymentAboutDto
from chavanni.web.schemas import LoansInNetWorthDto, SqliteId

Amount = Annotated[Decimal, Field(ge=0, le=Decimal("1e13"), decimal_places=2)]
Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=4)]
LoanKind = Literal["home", "car", "personal", "family", "other"]


class LoanBorrowerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pan_id: Annotated[str, Field(max_length=200)]
    share: Percent


class LoanRateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    since: date
    rate: Percent


class LoanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: Annotated[str, Field(max_length=120)] = Field(default="", description='What it was for, such as "TV".')
    lender: Annotated[str, Field(max_length=120)] = Field(default="", description="Empty isn't known.")
    lender_id: Annotated[str, Field(max_length=200)] | None = Field(
        default=None, description="The lender's `pan_id`, when a family member lent it."
    )
    kind: LoanKind
    amount: Amount | None = Field(default=None, description="Null isn't known yet.")
    start_date: date | None = Field(default=None, description="Only a finished loan can be without one.")
    borrowers: Annotated[list[LoanBorrowerRequest], Field(min_length=1, max_length=20)] = Field(
        description="Their shares add up to 100."
    )
    co_borrowers: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=20)] = Field(
        default=[], description="The `pan_id` of others on the loan's papers, which don't say their share."
    )
    rates: Annotated[list[LoanRateRequest], Field(max_length=600)] = Field(
        default=[], description="A floating rate: each from the day it began, instead of `rate`."
    )
    monthly_rest: bool = Field(
        default=False, description="Each EMI pays the interest of the month before: its opening principal x rate / 12."
    )
    rate: Percent | None = Field(
        default=None, description="Percent a year. 0 is a loan without interest; null isn't known."
    )
    term_months: int | None = None
    emi: Amount | None = None
    property_id: SqliteId | None = Field(default=None, description="The property's `instrument_id`.")
    note: Annotated[str, Field(max_length=1000)] = ""
    closed: bool = Field(default=False, description="Finished, even when the day isn't known.")
    start_about: Annotated[str, Field(max_length=10)] = Field(
        default="", description="A month such as 2025-04, or a day, when `start_date` is only known roughly."
    )
    store: Annotated[str, Field(max_length=120)] = Field(default="", description="Where it was bought.")
    price: Amount | None = None
    down_payment: Amount | None = None
    down_payment_certain: bool = True
    all_payments: bool = Field(default=False, description="The linked bank payments are all that was ever paid.")
    closed_on: date | None = None


class LoanBalanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: date
    balance: Amount | None = Field(description="Null removes the balance of that day.")


class LoanPaymentsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_ids: Annotated[list[SqliteId], Field(min_length=1, max_length=1000)]
    linked: bool
    always: bool = Field(
        default=False,
        description="Everything the borrowers pay this payee, past and future, not only these payments.",
    )


class LoanSavedResponse(BaseModel):
    id: int


class LoanPersonDto(BaseModel):
    pan_id: str
    label: str


class LoanBorrowerDto(LoanPersonDto):
    share: str = Field(description="Percent of the loan.")


class LoanBalanceDto(BaseModel):
    as_of: str
    balance: str


class LoanRateDto(BaseModel):
    since: str
    rate: str


class LoanYearDto(BaseModel):
    """What one year's payments are, or are planned to be. Planned is at today's rate and EMI."""

    year: int
    interest: str
    principal: str
    planned_interest: str
    planned_principal: str


class LoanRepaymentDto(BaseModel):
    principal_repaid: str | None = Field(description="Null when a payment can be missing.")
    principal_pct: str | None = Field(description="`principal_repaid` as a part of the amount borrowed.")
    interest_paid: str | None = Field(description="So far. Null when a payment can be missing.")
    ends_on: str | None = Field(description="The end of the last month with interest, at today's rate and EMI.")
    first_ends_on: str | None = Field(description="What it was when the loan began.")
    months_later: int | None = Field(description="From `first_ends_on` to `ends_on`. Negative is earlier.")
    years: list[LoanYearDto]


class LoanDto(BaseModel):
    id: int
    name: str
    purpose: str | None = Field(description="What the money was for. Null when nobody said.")
    lender: str | None = Field(description="Null isn't known.")
    lender_id: str | None
    kind: LoanKind
    amount: str | None = Field(description="Null when it isn't known yet.")
    start_date: str | None = Field(description="Null isn't known, for a finished loan.")
    borrowers: list[LoanBorrowerDto]
    co_borrowers: list[LoanPersonDto] = Field(description="On the loan's papers too, without a known share.")
    rate: str | None = Field(description="Today's, percent a year.")
    rates: list[LoanRateDto] = Field(description="Of a floating rate, oldest first. Empty for one rate.")
    monthly_rest: bool
    term_months: int | None
    emi: str | None
    ends_on: str | None = Field(description="The day it closed, by `repayment`, or by its term. Null isn't known.")
    repayment: LoanRepaymentDto | None = Field(description="Null without interest, or when it isn't known.")
    property_id: int | None
    note: str
    closed: bool
    closed_on: str | None = Field(description="Null while it is open, and for a finished loan when it isn't known.")
    balances: list[LoanBalanceDto]
    owed: str | None = Field(
        description="By all borrowers together. Null when no statement says it: net worth leaves the loan out."
    )
    owed_here: str | None = Field(description="The part this person owes, or is owed; all of it for the family.")
    lent_here: bool = Field(description="True when this person is the lender.")
    in_family: bool = Field(description="One member lent it to another, so the family's total leaves it out.")
    owed_as_of: str | None
    how: Literal["statement", "worked_out", "repaid", "borrowed", "closed", "unknown"]
    estimated: bool
    explanation: str | None = Field(description="Why it is an estimate. Null when it isn't.")
    paid_pct: str | None = Field(description="`paid` as a part of `paid` and `owed` together.")
    paid: str = Field(description="Everything paid back, interest included: bank payments, and what the person said.")
    paid_count: int
    said_count: int = Field(description="How many of `paid_count` no bank row shows: only the person's word.")
    start_about: str | None = Field(description="An approximate month or day, when `start_date` is null.")
    store: str | None
    price: str | None
    down_payment: str | None
    down_payment_certain: bool
    all_payments: bool = Field(description="The person said that the linked payments are all there were.")
    paid_in_all: str | None = Field(description="For a finished loan. Null isn't known.")
    paid_in_all_complete: bool = Field(description="False when some payments can be missing from `paid_in_all`.")
    interest_paid: str | None = Field(description="`paid_in_all` less `amount`. Null unless both are fully known.")
    paid_in_all_from: Literal["bank", "emi"] | None = Field(
        description="bank: the payments of `paid_count`. emi: the EMI for every month of the term."
    )
    received: str | None = Field(description="Linked bank payments the borrowed money came in by. Null without one.")
    received_count: int
    last_paid_on: str | None


class BankLoanDto(BaseModel):
    """Money filed as borrowed or as a loan repayment that no saved loan has."""

    name: str = Field(description="Empty when the bank names nobody.")
    owner_label: str
    borrowed: str | None = Field(description="Null when it reached no bank account here.")
    repaid: str
    settled: bool = Field(description="All that was borrowed was paid back. Otherwise what is owed isn't known.")
    paid_pct: str | None
    repaid_count: int
    first_day: str
    last_day: str


class PropertyPartDto(BaseModel):
    day: str | None
    amount: str
    paid_by: str | None
    in_family: bool = Field(description="False when `paid_by` is someone outside the family.")


class PropertyCostDto(PropertyPartDto):
    kind: str


class PropertyDetailsDto(BaseModel):
    """What the loans file said about the whole property."""

    price: str
    owners: list[LoanBorrowerDto]
    parts: list[PropertyPartDto]
    paid: str = Field(description="All parts together; less than `price` when it isn't all paid.")
    costs: list[PropertyCostDto]
    costs_total: str


class PropertyOwnersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owners: Annotated[list[LoanBorrowerRequest], Field(min_length=1, max_length=20)] = Field(
        description="Their shares add up to 100."
    )


class PropertyValueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: date
    value: Amount = Field(description="Of the whole property, for all its owners.")


class LoanPropertyDto(BaseModel):
    """A property with what this scope owes on the loans linked to it."""

    instrument_id: int
    name: str
    value: str | None
    value_date: str | None
    at_purchase_price: bool = Field(description="The value is what was paid, not one entered later.")
    owed: str | None = Field(description="Null when no loan is linked.")
    equity: str | None = Field(description="`value` less `owed`.")
    details: PropertyDetailsDto | None = Field(description="Null when it wasn't loaded from a file.")


class FriendPaymentDto(BaseModel):
    txn_id: int
    day: str
    direction: Direction
    account: str
    owner_label: str
    payee: str
    amount: str
    said: bool = Field(description="The person said who it was for; the bank names somebody else, or nobody.")
    about: PaymentAboutDto


class FriendPaymentsResponse(BaseModel):
    linked: list[FriendPaymentDto] = Field(description="Newest first.")
    found: list[FriendPaymentDto]
    found_count: int


class FriendPaymentsRequest(BaseModel):
    """Whose loan these payments are part of: `friend_id`, a `name`, or neither to take them off."""

    model_config = ConfigDict(extra="forbid")

    txn_ids: Annotated[list[SqliteId], Field(min_length=1, max_length=1000)]
    friend_id: Annotated[str, Field(max_length=40)] | None = None
    name: Annotated[str, Field(max_length=120)] | None = None


class FriendCashRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: Annotated[Decimal, Field(gt=0, lt=Decimal("1e13"), decimal_places=2)]
    paid_on: date | None = Field(default=None, description="Null when the day isn't known.")
    note: Annotated[str, Field(max_length=1000)] = ""


class LoansResponse(BaseModel):
    """`net_worth` is `total_assets` less `loans`, as `/api/overview` gives them."""

    as_of: str
    total_assets: str | None
    loans_total: LoansInNetWorthDto | None
    net_worth: str | None
    loans: list[LoanDto]
    from_bank: list[BankLoanDto]
    friends: list[BankFriendDto] = Field(description="Money lent to people outside the family.")
    unnamed: list[FriendPaymentDto] = Field(description="Lent or returned, but the bank doesn't say who it was.")
    properties: list[LoanPropertyDto]
    people: list[LoanPersonDto]


class LoanPaymentDto(BaseModel):
    txn_id: int
    day: str
    account: str
    owner_label: str
    payee: str
    amount: str
    direction: Direction = Field(description="in: money that was borrowed. out: a payment that repaid it.")
    can_always: bool = Field(description="The bank says who was paid, so all to this payee can be linked.")
    payee_count: int = Field(description="Payments in this list to the same payee.")
    by_payee: bool = Field(default=False, description="Linked because every payment to this payee is.")


class SaidPaymentRequest(BaseModel):
    """Paid back by card or in cash, which no bank row shows."""

    model_config = ConfigDict(extra="forbid")

    amount: Annotated[Decimal, Field(gt=0, lt=Decimal("1e13"), decimal_places=2)]
    paid_on: date | None = Field(default=None, description="Null when the day isn't known.")
    note: Annotated[str, Field(max_length=1000)] = ""


class SaidPaymentDto(BaseModel):
    id: int
    amount: str
    paid_on: str | None
    note: str


class LoanPaymentsResponse(BaseModel):
    has_bank: bool
    said: list[SaidPaymentDto] = Field(description="Paid back in a way no bank row shows, by the person's word.")
    linked: list[LoanPaymentDto]
    found: list[LoanPaymentDto] = Field(description="Not linked yet. At most 100, newest first.")
    found_count: int
