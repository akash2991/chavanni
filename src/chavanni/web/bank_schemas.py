"""What the Bank page's API sends and accepts. Kept apart from `schemas.py`, which upstream owns."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from chavanni.core.bank.notes import MOST_LETTERS
from chavanni.core.bank.splits import MOST_PARTS
from chavanni.web.schemas import RangeDto, SqliteId

Direction = Literal["in", "out"]
ItemStatus = Literal[
    "matched", "matched_family", "ambiguous", "no_payment", "no_investment", "not_checkable"
]


class BankOwnerDto(BaseModel):
    id: str
    label: str
    # person, huf or other.
    kind: str
    has_account: bool


class BankHufPanDto(BaseModel):
    pan_id: str
    label: str


class BankOtherOwnerDto(BaseModel):
    id: str
    label: str
    is_huf: bool
    # PANs that may be this HUF's, for the person to confirm.
    matches: list[BankHufPanDto]


class BankOtherOwnersResponse(BaseModel):
    others: list[BankOtherOwnerDto]
    # PANs linked to a HUF's accounts, with the HUF's name on its statements.
    linked: list[BankHufPanDto]


class BankHufLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    huf_id: str = Field(max_length=200)
    pan_id: str = Field(max_length=32)


class BankHufUndoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pan_id: str = Field(max_length=32)


class BankGapDto(BaseModel):
    start: str
    end: str
    # Up to now, rather than between two statements.
    latest: bool


class BankStatementDto(BaseModel):
    # Opens the original.
    file_id: str
    file_name: str
    start: str
    end: str


class BankAccountLoopDto(BaseModel):
    """One unbroken run of statements."""

    start: str
    end: str
    opening: str
    money_in: str
    money_out: str
    closing: str
    closes: bool
    # What the closing balance has that the transactions don't explain.
    difference: str


class BankBalancePointDto(BaseModel):
    as_of: str
    value: str


class BankAccountDto(BaseModel):
    id: int
    bank: str
    last4: str
    owner_id: str
    owner_label: str
    loops: list[BankAccountLoopDto]
    gaps: list[BankGapDto]
    # Newest first.
    statements: list[BankStatementDto]


class BankCategoryDto(BaseModel):
    key: str
    label: str
    # in, out or both.
    direction: str


class BankFlowDto(BaseModel):
    """`income` and `spending` leave out investments, property, loans, what insurers paid, family transfers
    and payments that came back.

    income + sold + insurance_in + borrowed - spending - invested - property_paid - repaid + family_net
    + reversed_in - reversed_out
    = balance_change.
    """

    income: str
    spending: str
    left_over: str
    sold: str
    invested: str
    property_paid: str
    insurance_in: str = Field(description="Claims, maturity money and premiums that insurers paid back.")
    borrowed: str = Field(description="Money a friend or a lender lent.")
    repaid: str = Field(description="Loans paid back, EMIs with their interest.")
    # Income and spending with investments.
    money_in: str
    money_out: str
    family_in: str
    family_out: str
    family_net: str
    reversed_in: str
    reversed_out: str
    balance_change: str
    count: int


class BankPeriodDto(BaseModel):
    # Null when everything is chosen.
    start: str | None
    end: str | None
    # Accounts whose statements don't cover all of it.
    missing: list[str]


class BankComparisonDto(BaseModel):
    """The days the changes are worked out from: these, less the ones before."""

    start: str
    end: str
    before_start: str
    before_end: str
    income_change: str
    spending_change: str
    # Accounts without statements for both.
    left_out: list[str]


class BankMonthDto(BaseModel):
    month: str
    # Null when no statement covers the month.
    income: str | None
    spending: str | None
    # Accounts with no statement for all of it.
    missing: list[str]


class BankCategoryTotalDto(BaseModel):
    category: str
    direction: Direction
    group: Literal["spending", "income", "investments", "moved"]
    amount: str
    count: int
    # A percentage of all income or spending.
    share: str | None
    # Null when there is nothing to compare with.
    change: str | None


class FriendCashDto(BaseModel):
    id: int
    amount: str
    paid_on: str | None = Field(description="Null when the day isn't known.")
    note: str


class BankFriendDto(BaseModel):
    id: str = Field(description="Names the friend in a request, as long as the spelling of the name stays.")
    name: str
    lent: str
    returned: str = Field(description="By bank and in cash.")
    returned_bank: str
    returned_cash: str = Field(description="Only the person's word proves it. No balance or net worth has it.")
    cash: list[FriendCashDto]
    open_balance: str
    settled: bool = Field(description="Money went both ways and all of it came back, or all but a few rupees.")
    returned_pct: str | None = Field(description="`returned` as a part of `lent`, 100 at most.")
    cash_pct: str | None = Field(description="The part of `returned_pct` that came back in cash.")
    last_day: str | None
    confirmed: bool
    # Why it is suggested; "" once confirmed.
    why: str
    # Any one of their transactions; null with only cash.
    txn_id: int | None


class BankMissingSideDto(BaseModel):
    owner_label: str
    start: str
    end: str
    count: int
    amount: str
    banks: list[str]
    # Their saved statements cover those days, so another account of theirs was used.
    other_account: bool


class BankFamilyFlowDto(BaseModel):
    # Null when nobody said who it was.
    from_label: str | None
    to_label: str | None
    amount: str
    count: int
    unseen_amount: str
    unseen_count: int
    missing: list[BankMissingSideDto]


class BankOverviewResponse(BaseModel):
    owners: list[BankOwnerDto]
    accounts: list[BankAccountDto]
    years: list[str]
    categories: list[BankCategoryDto]
    small_amount_limit: str
    period: BankPeriodDto
    totals: BankFlowDto
    comparison: BankComparisonDto | None
    by_category: list[BankCategoryTotalDto]
    friends: list[str] = Field(description="People with a loan from you, to choose from.")
    loans_to_confirm: int = Field(description="Payees who may be friends with a loan, as Loans suggests.")
    family: list[BankFamilyFlowDto]
    # Payments without a category in every month, for the person chosen.
    review_count: int


class BankMonthsResponse(BaseModel):
    range: RangeDto
    months: list[BankMonthDto]


class BankBalanceTrendsResponse(BaseModel):
    range: RangeDto
    trends: dict[str, list[BankBalancePointDto]] = Field(
        description="By account id: up to 60 days. Empty when no statement covers the period."
    )


class BankFamilyRentDto(BaseModel):
    """Whether a transfer between two family members is rent for tax."""

    is_rent: bool
    # Null when nothing says it is rent.
    source: Literal["user", "rule", "text"] | None
    payer_id: str
    payer_label: str
    receiver_id: str
    receiver_label: str


class BankSuggestionDto(BaseModel):
    category: str
    label: str
    why: str


class PaymentAboutDto(BaseModel):
    """What the person said about a payment, or can say, that the bank's row doesn't."""

    note: str | None
    # The day the note was written; null without one.
    written_on: str | None
    # What the note says the payment is, when its category is another one. Only an offer.
    suggestion: BankSuggestionDto | None
    # Whose loan it is part of. Null when it isn't one, or the bank names nobody and the person didn't either.
    friend: str | None
    friend_said: bool
    # Whether to ask whose it is: it is part of a loan to a friend, or its note says so.
    asks_friend: bool


class BankPartDto(BaseModel):
    category: str
    label: str
    amount: str
    note: str


class BankTransactionDto(BaseModel):
    id: int
    day: str
    account_id: int
    owner_label: str
    payee: str
    narration: str
    direction: Direction
    amount: str
    balance: str
    category: str
    source: Literal["user", "rule", "auto"]
    reason: str
    # Whether "apply to all from this payee" can work: the bank named someone.
    has_payee: bool
    payee_count: int
    # Null when it isn't an investment.
    matched: bool | None
    # Null when it isn't a transfer between two family members.
    family_rent: BankFamilyRentDto | None
    about: PaymentAboutDto
    parts: list[BankPartDto] = Field(description="Of a split payment, whose own category is then `split`.")
    can_split: bool


class BankTransactionsResponse(BaseModel):
    """With a category chosen, `amount_in` and `amount_out` have only that part of a split payment."""

    rows: list[BankTransactionDto]
    total: int
    amount_in: str
    amount_out: str


class BankReviewLineDto(BaseModel):
    id: int
    day: str
    account_id: int
    amount: str
    narration: str
    about: PaymentAboutDto


class BankAlsoDto(BaseModel):
    category: str
    count: int


class BankReviewGroupDto(BaseModel):
    payee: str
    has_payee: bool
    direction: Direction
    amount: str
    # Newest first.
    payments: list[BankReviewLineDto]
    # Other payments with this payee, which a rule would change too, by their category now.
    also: list[BankAlsoDto]
    suggestion: BankSuggestionDto | None


class BankReviewResponse(BaseModel):
    count: int
    amount: str
    group_count: int
    # Largest total first.
    groups: list[BankReviewGroupDto]


class BankDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_ids: Annotated[list[SqliteId], Field(min_length=1, max_length=1000)]
    # null goes back to the automatic category.
    category: Annotated[str, Field(max_length=40)] | None = None
    # A family member instead: everything to and from this payee is then a family transfer.
    member: Annotated[str, Field(max_length=200)] | None = None
    # Also for every other payment, past and future, one way with this payee.
    always: bool = False


class PaymentNoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: SqliteId
    # Empty takes it away.
    note: Annotated[str, Field(max_length=MOST_LETTERS)]
    # Who a loan's payment was really for; empty goes back to who the bank names. Null leaves it.
    friend: Annotated[str, Field(max_length=120)] | None = None


class SplitPartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Annotated[str, Field(max_length=40)]
    amount: Annotated[Decimal, Field(gt=0, lt=Decimal("1e13"), decimal_places=2)]
    note: Annotated[str, Field(max_length=MOST_LETTERS)] = ""


class PaymentSplitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: SqliteId
    parts: Annotated[list[SplitPartRequest], Field(max_length=MOST_PARTS)] = Field(
        description="Together exactly the payment's amount. Empty takes the split away."
    )


class BankUndoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, Field(max_length=100)]


class BankLoanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: SqliteId
    is_loan: bool


class BankSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    small_amount_limit: Annotated[Decimal, Field(ge=0, le=10_000_000, decimal_places=2)]


class BankDoneResponse(BaseModel):
    changed: int
    # Takes it back, until the app restarts. Null when it can't be.
    undo: str | None = None


class BankMovementDto(BaseModel):
    key: str
    day: str
    name: str
    amount: str
    usd: str | None


class BankPaymentDto(BaseModel):
    txn_id: int
    day: str
    account: str
    owner_label: str
    text: str
    amount: str
    extra: str | None


class BankItemDto(BaseModel):
    status: ItemStatus
    provider: str
    owner_id: str
    owner_label: str
    direction: Direction
    day: str
    fy: str
    recorded: str | None
    banked: str | None
    difference: str
    source: Literal["user", "auto"]
    why: str
    movements: list[BankMovementDto]
    payments: list[BankPaymentDto]
    candidate_payments: list[BankPaymentDto]
    candidate_movements: list[BankMovementDto]


class BankProviderLoopDto(BaseModel):
    owner_id: str
    owner_label: str
    fy: str
    provider: str
    direction: Direction
    recorded: str
    banked: str
    bank_extra: str
    difference: str
    checkable_pct: str | None
    counts: dict[str, int]
    amounts: dict[str, str]
    state: Literal["closed", "open", "partly_checked"]


class BankProviderDto(BaseModel):
    name: str
    matched: int
    open: int
    not_checkable: int
    state: Literal["closed", "open", "partly_checked"]


class BankOpenGroupDto(BaseModel):
    """Open items with one cause and one fix, such as every instalment of a deposit not in the ledger."""

    id: str
    cause: Literal[
        "not_in_records", "several_fit", "other_payer", "no_bank_payment", "amount_differs",
        "exchange_rate", "tiny_credit",
    ]
    needs_attention: bool
    provider: str
    # A fund house, or the end of a deposit's number; "" when the bank names neither.
    name: str
    owner_ids: list[str]
    owner_labels: list[str]
    count: int
    money_out: str | None
    money_in: str | None
    start: str
    end: str


class BankStandingDto(BaseModel):
    """How far one person's investments and bank payments are checked."""

    matched: int
    matched_amount: str
    # Groups, not payments.
    to_look_at: int
    unchecked: int
    unchecked_amount: str


class BankPersonStandingDto(BankStandingDto):
    owner_id: str
    owner_label: str


class BankMissingStatementDto(BaseModel):
    owner_label: str
    kind: Literal["bank", "broker"]
    start: str
    end: str
    # Banks this person is known to use, or the broker's name.
    sources: list[str]
    count: int
    amount: str


class BankBrokerFundsDto(BaseModel):
    owner_label: str
    broker: str
    period_from: str
    period_to: str
    opening: str
    paid_in: str
    paid_out: str
    purchases: str
    sales: str
    charges: str
    closing: str
    closes: bool
    # Bought less sold: as the broker settled it, and in your records. The gap is mostly the
    # taxes and charges on trades, which a tradebook doesn't list.
    settled: str
    traded: str | None
    trade_gap: str | None


class BankFamilyLoopDto(BaseModel):
    """Transfers between family accounts: with both sides seen, and with one."""

    both_sides_count: int
    both_sides_amount: str
    one_side_count: int
    one_side_amount: str


class BankReconcileResponse(BaseModel):
    has_statements: bool
    # Whose items there are, and for which financial years, whatever is chosen.
    owners: list[BankOwnerDto]
    years: list[str]
    providers: list[BankProviderDto]
    loops: list[BankProviderLoopDto]
    items: list[BankItemDto]
    # How many items there are, when `items` is one page of them.
    item_count: int
    # What is left to sort out, largest first; then what needs nothing.
    groups: list[BankOpenGroupDto]
    total: BankStandingDto
    people: list[BankPersonStandingDto]
    missing: list[BankMissingStatementDto]
    broker_funds: list[BankBrokerFundsDto]
    family: BankFamilyLoopDto
    problems: list[str]


class BankLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_ids: Annotated[list[SqliteId], Field(min_length=1, max_length=50)]
    movements: Annotated[
        list[Annotated[str, Field(pattern=r"^(?:ev|us|br):[0-9a-f]{24}$")]],
        Field(min_length=1, max_length=50),
    ]
    linked: bool


class BankImportFileDto(BaseModel):
    """One file's checks. `token` is set only when it can be saved."""

    file_name: str
    token: str | None
    kind: Literal["bank", "broker"] | None
    bank: str | None = None
    last4: str | None = None
    owner_label: str | None = None
    period_from: date | None = None
    period_to: date | None = None
    opening: str | None = None
    money_in: str | None = None
    money_out: str | None = None
    closing: str | None = None
    row_count: int = 0
    new_count: int = 0
    already_saved: int = 0
    # A broker's file doesn't say whose it is, so a person must.
    needs_owner: bool = False
    notes: list[str] = Field(default_factory=list)
    problems: list[str] = Field(default_factory=list)


class BankImportPreviewResponse(BaseModel):
    files: list[BankImportFileDto]


class BankImportChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, Field(max_length=100)]
    owner_id: Annotated[str, Field(max_length=200)] | None = None


class BankImportCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    files: Annotated[list[BankImportChoice], Field(min_length=1, max_length=20)]


class BankImportCommitResponse(BaseModel):
    added: int
    already_saved: int
    problems: list[str]


# --- Find a transaction ----------------------------------------------------------------------


class BankFindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Sent in the body, never the URL: a payment reference is personal.
    text: str = Field(max_length=1000)
    owner: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=100, ge=1, le=500)


class BankPaidForDto(BaseModel):
    name: str
    day: str
    amount: str
    units: str | None
    usd: str | None
    # Opens the holding.
    instrument_id: int | None


class BankTodoDto(BaseModel):
    action: Literal["category", "link", "statement"]
    text: str


class BankSourceDto(BaseModel):
    file_name: str
    period_from: str | None
    period_to: str | None
    # The row's number in that file; null when it isn't known.
    row: int | None
    # Opens the original.
    file_id: str | None


class BankShareDto(BaseModel):
    """Payments that belong together: to the same records, or each to one of them."""

    id: str
    payments: int
    amount: str
    investments: int
    # Equal payments for as many equal records: nothing says which is which.
    one_of: bool


class BankExplainedDto(BaseModel):
    day: str
    direction: Direction
    amount: str
    owner_label: str
    # The bank account, or the provider of a record that has no bank row.
    account: str
    payee: str
    method: str | None
    # The bank's text and reference in full, but for PANs. Null for a record without a bank row.
    narration: str | None
    reference: str | None
    explained: bool
    title: str
    detail: str
    paid_for: list[BankPaidForDto]
    todo: list[BankTodoDto]
    source: BankSourceDto | None
    # Null for a record without a bank row: it has no category to change.
    transaction: BankTransactionDto | None
    share: BankShareDto | None


class BankTextPieceDto(BaseModel):
    text: str
    hit: bool


class BankFoundDto(BankExplainedDto):
    # part: only inside a longer number.
    how: Literal["exact", "all", "part", "closest"]
    # The part of the bank's text, or of the note, that was typed; empty when it was found by something else.
    matched_text: list[BankTextPieceDto]


class BankSamePayeeDto(BaseModel):
    """Every bank row found is one way with one payee, and can be filed in one go."""

    payee: str
    direction: Direction
    txn_ids: list[int]


class BankFindResponse(BaseModel):
    results: list[BankFoundDto]
    # How many fit for the chosen person, and how many more for everyone else.
    total: int
    elsewhere: int
    # Bank rows among all that were found; the rest are investment records without a payment.
    bank_rows: int
    amount_in: str
    amount_out: str
    same_payee: BankSamePayeeDto | None


# --- Source files ----------------------------------------------------------------------------


class SourceComparedDto(BaseModel):
    field: str
    file: str | None
    database: str | None
    # money is masked in privacy mode, private is hidden.
    show: Literal["money", "text", "private"]


class SourceFindingDto(BaseModel):
    text: str
    row: int | None
    values: list[SourceComparedDto]


class SourceFileDto(BaseModel):
    kind: Literal["bank", "broker", "ledger", "deposits"]
    file_name: str
    owner: str
    source: str
    imported_at: str | None
    period_from: str | None
    period_to: str | None
    status: Literal[
        "verified", "differs", "original_missing", "original_changed", "unreadable", "not_rechecked"
    ]
    why: str
    original_kept: bool
    rows_in_file: int | None
    rows_saved: int
    differences: list[SourceFindingDto]
    explained: list[SourceFindingDto]
    notes: list[str]
    # Opens the original; null in a report saved before this was kept.
    file_id: str | None


class SavedFileDto(BaseModel):
    """A file that data came from, checked or not, and also when its import was undone."""

    kind: Literal["bank", "broker", "ledger", "deposits", "tax", "insurance"]
    # The same as in `files`; opens the original. A ledger file's is `import-` and the import's id.
    file_id: str
    file_name: str
    # "" when the file doesn't say whose it is.
    owner: str
    source: str
    # Null when that isn't known.
    imported_at: str | None
    period_from: str | None
    period_to: str | None


class SourceTypedDto(BaseModel):
    day: str | None
    owner: str
    text: str
    amount: str | None


class SourceFilesResponse(BaseModel):
    # Null when no check was ever run.
    checked_at: str | None
    # Data was added or changed after that check.
    changed_since: bool
    keeps_originals: bool
    # What the last check read.
    files: list[SourceFileDto]
    # Every file there is now.
    saved: list[SavedFileDto]
    typed_by_hand: list[SourceTypedDto]
