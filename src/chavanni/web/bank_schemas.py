"""What the Bank page's API sends and accepts. Kept apart from `schemas.py`, which upstream owns."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from chavanni.web.schemas import SqliteId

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


class BankAccountDto(BaseModel):
    id: int
    bank: str
    last4: str
    owner_id: str
    owner_label: str


class BankAccountLoopDto(BaseModel):
    account_id: int
    start: str
    end: str
    opening: str
    money_in: str
    money_out: str
    closing: str
    closes: bool


class BankCategoryDto(BaseModel):
    key: str
    label: str
    # in, out or both.
    direction: str


class BankFlowDto(BaseModel):
    money_in: str
    money_out: str
    net: str
    family_in: str
    family_out: str
    family_net: str
    unseen_in: str
    unseen_out: str
    reversed_in: str
    reversed_out: str
    balance_change: str
    count: int


class BankMonthDto(BaseModel):
    month: str
    money_in: str
    money_out: str


class BankCategoryTotalDto(BaseModel):
    category: str
    direction: Direction
    amount: str
    count: int


class BankFriendDto(BaseModel):
    name: str
    lent: str
    returned: str
    open_balance: str
    last_day: str
    confirmed: bool
    # Any one of their transactions: how to name them in a request.
    txn_id: int


class BankOverviewResponse(BaseModel):
    owners: list[BankOwnerDto]
    accounts: list[BankAccountDto]
    years: list[str]
    categories: list[BankCategoryDto]
    small_amount_limit: str
    totals: BankFlowDto
    months: list[BankMonthDto]
    by_category: list[BankCategoryTotalDto]
    loops: list[BankAccountLoopDto]
    friends: list[BankFriendDto]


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


class BankTransactionsResponse(BaseModel):
    rows: list[BankTransactionDto]
    total: int
    amount_in: str
    amount_out: str


class BankCategoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # null goes back to the automatic category.
    category: str | None
    apply_to_payee: bool = False


class BankLoanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: SqliteId
    is_loan: bool


class BankFamilyNameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: SqliteId
    owner_id: Annotated[str, Field(max_length=200)]


class BankSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    small_amount_limit: Annotated[Decimal, Field(ge=0, le=10_000_000, decimal_places=2)]


class BankDoneResponse(BaseModel):
    changed: int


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
    # How many items there are, when `items` is cut short.
    item_count: int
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


class BankFoundDto(BaseModel):
    how: Literal["exact", "all", "closest"]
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


class BankFindResponse(BaseModel):
    results: list[BankFoundDto]
    # How many fit for the chosen person, and how many more for everyone else.
    total: int
    elsewhere: int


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
    files: list[SourceFileDto]
    typed_by_hand: list[SourceTypedDto]
