"""Bank statements: import, money in and out, and the reconciliation with investments."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile

from chavanni.core.analytics.date_range import date_range
from chavanni.core.bank import categories as cat
from chavanni.core.bank import intake, store
from chavanni.core.bank import reconcile as rec
from chavanni.core.bank.book import (
    BankBook,
    FriendBalance,
    Txn,
    family_ends,
    friend_balances,
    loan_friend,
    rule_payee,
    split_fault,
)
from chavanni.core.bank.broker_funds import BrokerFunds
from chavanni.core.bank.display import masked
from chavanni.core.bank.explain import Explainer, method
from chavanni.core.bank.family import family_flows
from chavanni.core.bank.huf_links import (
    HufLinkError,
    link_huf,
    linked_hufs,
    unlink_huf,
    unlinked_owners,
)
from chavanni.core.bank.open_groups import OpenGroup, Standing, open_groups, standings
from chavanni.core.bank.periods import (
    PATTERN,
    Comparison,
    Period,
    PeriodError,
    compare,
    gaps,
    month_start,
    months_covered,
    read_period,
)
from chavanni.core.bank.review import Suggestion, note_suggestion, review_groups
from chavanni.core.bank.schema import (
    bank_schema_version,
    ensure_bank_schema,
    get_meta,
)
from chavanni.core.bank.search import EXACT, Hit, items_by_txn, matched_text, search
from chavanni.core.bank.statement import BankStatementError
from chavanni.core.bank.summary import (
    BankSnapshot,
    BankSummary,
    Flow,
    account_loops,
    balance_trend,
    category_lines,
    load_snapshot,
    missing_statements,
    provider_loops,
    provider_totals,
    summarize,
)
from chavanni.core.clock import today_ist
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.models import ZERO
from chavanni.core.log_redaction import mask_pans_in_filename, redact_text
from chavanni.core.number_format import format_units
from chavanni.core.rounding import to_paisa
from chavanni.web.auth import require_full_session
from chavanni.web.bank_schemas import (
    BankAccountDto,
    BankAccountLoopDto,
    BankAlsoDto,
    BankBalancePointDto,
    BankBalanceTrendsResponse,
    BankBrokerFundsDto,
    BankCategoryDto,
    BankCategoryTotalDto,
    BankComparisonDto,
    BankDecisionRequest,
    BankDoneResponse,
    BankExplainedDto,
    BankFamilyFlowDto,
    BankFamilyLoopDto,
    BankFamilyRentDto,
    BankFindRequest,
    BankFindResponse,
    BankFlowDto,
    BankFoundDto,
    BankFriendDto,
    BankGapDto,
    BankHufLinkRequest,
    BankHufPanDto,
    BankHufUndoRequest,
    BankImportCommitRequest,
    BankImportCommitResponse,
    BankImportFileDto,
    BankImportPreviewResponse,
    BankItemDto,
    BankLinkRequest,
    BankLoanRequest,
    BankMissingSideDto,
    BankMissingStatementDto,
    BankMonthDto,
    BankMonthsResponse,
    BankMovementDto,
    BankOpenGroupDto,
    BankOtherOwnerDto,
    BankOtherOwnersResponse,
    BankOverviewResponse,
    BankOwnerDto,
    BankPaidForDto,
    BankPartDto,
    BankPaymentDto,
    BankPeriodDto,
    BankPersonStandingDto,
    BankProviderDto,
    BankProviderLoopDto,
    BankReconcileResponse,
    BankReviewGroupDto,
    BankReviewLineDto,
    BankReviewResponse,
    BankSamePayeeDto,
    BankSettingsRequest,
    BankShareDto,
    BankSourceDto,
    BankStandingDto,
    BankStatementDto,
    BankSuggestionDto,
    BankTextPieceDto,
    BankTodoDto,
    BankTransactionDto,
    BankTransactionsResponse,
    BankUndoRequest,
    Direction,
    FriendCashDto,
    PaymentAboutDto,
)
from chavanni.web.routes.common import (
    DbDep,
    PeriodQuery,
    get_config,
    get_ledger_cache,
    range_dto,
    table_stamp,
    track_import,
)
from chavanni.web.schemas import SqliteId

router = APIRouter(tags=["bank"])

_MAX_FILES = 20
_PREVIEW_LIFETIME = timedelta(minutes=30)
_MAX_PREVIEWS = 64
_MAX_ITEMS = 500


class _Preview:
    __slots__ = ("raw", "filename", "parsed", "made_at", "db_path")

    def __init__(
        self, raw: bytes, filename: str, parsed: intake.Statement, db_path: str
    ) -> None:
        self.raw = raw
        self.filename = filename
        self.parsed = parsed
        self.made_at = datetime.now(UTC)
        self.db_path = db_path


_PREVIEWS: dict[str, _Preview] = {}
_PREVIEWS_LOCK = Lock()


def _text(value: Decimal) -> str:
    return f"{to_paisa(value):.2f}"


def _snapshot(request: Request, conn: sqlite3.Connection) -> BankSnapshot | None:
    return bank_snapshot(get_ledger_cache(request), conn)


def bank_snapshot(cache: LedgerCache, conn: sqlite3.Connection) -> BankSnapshot | None:
    """Everything worked out from the saved rows; None when no statement was ever imported."""
    if bank_schema_version(conn) == 0:
        return None
    ensure_bank_schema(conn)
    ledger = cache.get()

    def key():
        return ("bank", get_meta(conn, "revision"), table_stamp(conn, ("app_settings",)))

    return cache.derived(ledger, key(), lambda: load_snapshot(conn, ledger), key_check=key)


def _need_snapshot(request: Request, conn: sqlite3.Connection) -> BankSnapshot:
    snapshot = _snapshot(request, conn)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="No bank statement has been imported yet.")
    return snapshot


def _flow_dto(flow: Flow) -> BankFlowDto:
    names = (name for name in BankFlowDto.model_fields if name != "count")
    return BankFlowDto(count=flow.count, **{n: _text(getattr(flow, n)) for n in names})


def friend_id(f: FriendBalance) -> str:
    """Names a friend without their name, which can be a UPI address with a phone number."""
    return hashlib.sha256(f.payee.encode()).hexdigest()[:16]


def _friend_dto(f: FriendBalance) -> BankFriendDto:
    def pct(part: Decimal) -> Decimal:
        return min(part / f.lent, Decimal(1)) * 100

    return BankFriendDto(
        id=friend_id(f),
        name=masked(f.name),
        lent=_text(f.lent),
        returned=_text(f.returned),
        returned_bank=_text(f.returned_bank),
        returned_cash=_text(f.returned_cash),
        cash=[
            FriendCashDto(
                id=c.id, amount=_text(c.amount), paid_on=c.paid_on and c.paid_on.isoformat(), note=masked(c.note)
            )
            for c in f.cash
        ],
        open_balance=_text(f.open_balance),
        settled=f.settled,
        returned_pct=f"{pct(f.returned):.1f}" if f.lent else None,
        cash_pct=f"{pct(f.returned) - pct(f.returned_bank):.1f}" if f.lent else None,
        last_day=f.last_day and f.last_day.isoformat(),
        confirmed=f.confirmed,
        why=f.why,
        txn_id=f.txn_ids[-1] if f.txn_ids else None,
    )


OwnerQuery = Annotated[str | None, Query(max_length=200)]
FyQuery = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")]
DaysQuery = Annotated[str, Query(pattern=PATTERN)]


def _accounts_of(book: BankBook, owner: str | None) -> list[store.BankAccount]:
    return [a for a in book.accounts if not owner or a.owner_id == owner]


def _period(book: BankBook, owner: str | None, key: str) -> Period:
    try:
        return read_period(key, _accounts_of(book, owner), book.coverage, today_ist())
    except PeriodError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/bank/other-owners", response_model=BankOtherOwnersResponse)
def list_other_bank_owners(request: Request, conn: DbDep) -> BankOtherOwnersResponse:
    """Account holders without a PAN here, such as a HUF, and the HUFs whose PAN is linked."""
    require_full_session(request, conn, get_config(request))
    return BankOtherOwnersResponse(
        others=[
            BankOtherOwnerDto(
                id=o.id, label=masked(o.label), is_huf=o.is_huf,
                matches=[BankHufPanDto(pan_id=p.pan_id, label=masked(p.label)) for p in o.matches],
            )
            for o in unlinked_owners(conn)
        ],
        linked=[BankHufPanDto(pan_id=p, label=masked(n)) for p, n in linked_hufs(conn).items()],
    )


@router.post("/api/bank/huf-links", response_model=BankDoneResponse)
def link_bank_huf(body: BankHufLinkRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Give a HUF's bank accounts to the PAN the person says is its own."""
    require_full_session(request, conn, get_config(request))
    try:
        link_huf(conn, body.huf_id, body.pan_id)
    except HufLinkError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return BankDoneResponse(changed=1)


@router.post("/api/bank/huf-links/undo", response_model=BankDoneResponse)
def undo_bank_huf_link(body: BankHufUndoRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    require_full_session(request, conn, get_config(request))
    try:
        unlink_huf(conn, body.pan_id)
    except HufLinkError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return BankDoneResponse(changed=1)


@router.get("/api/bank/overview", response_model=BankOverviewResponse)
def get_bank_overview(
    request: Request, conn: DbDep, owner: OwnerQuery = None, period: DaysQuery = "all",
) -> BankOverviewResponse:
    """Totals, months and categories for one person and period, and the state of every account."""
    require_full_session(request, conn, get_config(request))
    snapshot = _snapshot(request, conn)
    people = [(str(r[0]), masked(str(r[1]))) for r in conn.execute("SELECT pan_id, label FROM pans")]
    book = snapshot.book if snapshot else BankBook()
    with_account = {a.owner_id: a for a in book.accounts}
    owners = [
        BankOwnerDto(id=i, label=n, kind=store.PERSON, has_account=i in with_account)
        for i, n in people
    ] + [
        BankOwnerDto(id=a.owner_id, label=masked(a.owner_label), kind=a.owner_kind, has_account=True)
        for a in with_account.values() if a.owner_id not in dict(people)
    ]
    accounts, days = _accounts_of(book, owner), _period(book, owner, period)
    ids = {a.id for a in accounts}
    mine = [t for t in book.txns if t.account.id in ids]
    summary = summarize(t for t in mine if days.has(t.day))
    compared = compare(days, accounts, book.coverage, yearly=period.startswith("fy:"))
    both = compared and tuple(
        summarize(t for t in mine if t.account.id in compared.account_ids and p.has(t.day))
        for p in (compared.now, compared.before)
    )
    return BankOverviewResponse(
        owners=owners,
        accounts=_account_dtos(conn, book) if snapshot else [],
        years=sorted({t.fy for t in book.txns}, reverse=True),
        categories=_category_dtos(),
        small_amount_limit=_text(book.small_amount),
        period=BankPeriodDto(
            start=days.start and days.start.isoformat(), end=days.end and days.end.isoformat(),
            missing=[
                a.label for a in accounts
                if days.start and days.end and not store.covers(book.coverage, {a.id}, days.start, days.end)
            ],
        ),
        totals=_flow_dto(summary.total),
        comparison=_comparison_dto(compared, both) if compared and both else None,
        by_category=[
            BankCategoryTotalDto(
                category=c.total.category, direction=c.total.direction, group=c.group,
                amount=_text(c.total.amount), count=c.total.count,
                share=None if c.share is None else f"{c.share:.1f}",
                change=None if c.change is None else _text(c.change),
            )
            for c in category_lines(summary, both)
        ],
        friends=[masked(f.name) for f in friend_balances(book) if f.confirmed],
        loans_to_confirm=sum(not f.confirmed for f in friend_dtos(book, owner)),
        family=_family_dtos(book, days, owner),
        review_count=sum(t.category == cat.NEEDS_REVIEW for t in mine),
    )


@router.get("/api/bank/months", response_model=BankMonthsResponse)
def get_bank_months(
    request: Request, conn: DbDep, owner: OwnerQuery = None, period: PeriodQuery = "1Y",
) -> BankMonthsResponse:
    """Money in and out by month. A month that the period starts in counts as a whole."""
    require_full_session(request, conn, get_config(request))
    snapshot, days = _snapshot(request, conn), date_range(period, today_ist())
    book = snapshot.book if snapshot else BankBook()
    accounts = _accounts_of(book, owner)
    ids = {a.id for a in accounts}
    months = summarize(t for t in book.txns if t.account.id in ids).months
    covered = months_covered(accounts, book.coverage)
    return BankMonthsResponse(
        range=range_dto(days, covered[0].month if covered else None),
        months=[
            BankMonthDto(
                month=key, income=_text(flow.income) if m.known else None,
                spending=_text(flow.spending) if m.known else None, missing=[a.label for a in m.missing],
            )
            for m in covered if days.start is None or m.month >= month_start(days.start)
            for key in (f"{m.month:%Y-%m}",) for flow in (months.get(key, Flow()),)
        ],
    )


@router.get("/api/bank/balance-trends", response_model=BankBalanceTrendsResponse)
def get_bank_balance_trends(
    request: Request, conn: DbDep, owner: OwnerQuery = None, period: PeriodQuery = "1Y",
) -> BankBalanceTrendsResponse:
    """Each account's balance over a period, up to its newest statement and without a gap in it."""
    require_full_session(request, conn, get_config(request))
    snapshot, days = _snapshot(request, conn), date_range(period, today_ist())
    book = snapshot.book if snapshot else BankBook()
    ids = {a.id for a in _accounts_of(book, owner)}
    # The last loop of each account is its newest run of statements.
    newest = {x.account.id: x for x in account_loops(conn, book) if x.account.id in ids}
    return BankBalanceTrendsResponse(
        range=range_dto(days, days.first(x.start for x in newest.values())),
        trends={
            str(i): [
                BankBalancePointDto(as_of=day.isoformat(), value=_text(balance))
                for day, balance in balance_trend(book, x, days.start)
            ]
            for i, x in newest.items()
        },
    )


def _account_ids(book: BankBook, friend: FriendBalance) -> set[int]:
    wanted = set(friend.txn_ids)
    return {t.account.id for t in book.txns if t.id in wanted}


def friend_dtos(book: BankBook, owner: str | None) -> list[BankFriendDto]:
    """Those one person, or the family, lent to or may have."""
    ids = {a.id for a in _accounts_of(book, owner)}
    # Nobody knows whose loan it was when only cash is known, so it is in every view.
    return [
        _friend_dto(f) for f in friend_balances(book) if not owner or not f.txn_ids or ids & _account_ids(book, f)
    ]


def _comparison_dto(c: Comparison, both: tuple[BankSummary, ...]) -> BankComparisonDto:
    now, before = (s.total for s in both)
    return BankComparisonDto(
        start=str(c.now.start), end=str(c.now.end), before_start=str(c.before.start),
        before_end=str(c.before.end), income_change=_text(now.income - before.income),
        spending_change=_text(now.spending - before.spending), left_out=[a.label for a in c.left_out],
    )


def _account_dtos(conn: sqlite3.Connection, book: BankBook) -> list[BankAccountDto]:
    loops = account_loops(conn, book)
    statements = conn.execute(
        "SELECT account_id, id, file_name, period_from, period_to FROM bank_statements "
        "ORDER BY period_from DESC, id DESC"
    ).fetchall()
    return [
        BankAccountDto(
            id=a.id, bank=a.bank, last4=a.last4, owner_id=a.owner_id, owner_label=masked(a.owner_label),
            loops=[
                BankAccountLoopDto(
                    start=x.start.isoformat(), end=x.end.isoformat(), closes=x.closes,
                    **{
                        n: _text(getattr(x, n))
                        for n in ("opening", "money_in", "money_out", "closing", "difference")
                    },
                )
                for x in loops if x.account.id == a.id
            ],
            gaps=[
                BankGapDto(start=g.start.isoformat(), end=g.end.isoformat(), latest=g.latest)
                for g in gaps([c for c in book.coverage if c.account_id == a.id], today_ist())
            ],
            statements=[
                BankStatementDto(file_id=f"bank-{r[1]}", file_name=masked(r[2]), start=r[3], end=r[4])
                for r in statements if r[0] == a.id
            ],
        )
        for a in book.accounts
    ]


def _family_dtos(book: BankBook, days: Period, owner: str | None) -> list[BankFamilyFlowDto]:
    labels = {a.owner_id: a.owner_label for a in book.accounts} | book.family.labels

    def label(owner_id: str | None) -> str | None:
        return masked(labels.get(owner_id, "")) or None if owner_id else None

    return [
        BankFamilyFlowDto(
            from_label=label(f.from_owner), to_label=label(f.to_owner), amount=_text(f.amount),
            count=f.count, unseen_amount=_text(f.unseen_amount), unseen_count=f.unseen_count,
            missing=[
                BankMissingSideDto(
                    owner_label=label(m.owner_id) or "Someone", start=m.start, end=m.end, count=m.count,
                    amount=_text(m.amount), banks=list(m.banks), other_account=m.other_account,
                )
                for m in f.missing
            ],
        )
        for f in family_flows(book, days, owner)
    ]


def _category_dtos() -> list[BankCategoryDto]:
    return [BankCategoryDto(key=c.key, label=c.label, direction=c.direction) for c in cat.CATEGORIES]


def _payee_label(t: Txn) -> str:
    return masked(t.party.name or t.party.upi_id or t.narration)


def _payee_counts(snapshot: BankSnapshot) -> Counter[tuple[str, str]]:
    return Counter((rule_payee(t), t.direction) for t in snapshot.book.txns)


def _matches(snapshot: BankSnapshot) -> dict[int, bool]:
    """Whether each investment payment has its record. Payments that aren't one are left out."""
    return {
        txn_id: any(i.status in (rec.MATCHED, rec.MATCHED_FAMILY) for i in items)
        for txn_id, items in items_by_txn(snapshot).items()
    }


def _family_rent_dto(book: BankBook, t: Txn) -> BankFamilyRentDto | None:
    ends = family_ends(t)
    if ends is None or t.category != cat.FAMILY:
        return None
    payer, receiver = (masked(book.family.labels.get(o, "Someone")) for o in ends)
    return BankFamilyRentDto(
        is_rent=t.family_rent, source=t.rent_source or None, payer_id=ends[0], payer_label=payer,
        receiver_id=ends[1], receiver_label=receiver,
    )


def _suggestion_dto(s: Suggestion | None) -> BankSuggestionDto | None:
    return s and BankSuggestionDto(category=s.category, label=cat.BY_KEY[s.category].label, why=masked(s.why))


def payment_about(book: BankBook, t: Txn) -> PaymentAboutDto:
    note, offer = book.notes.get(t.id), note_suggestion(book, t)
    loan, friend = any(p.category in cat.FRIEND_LOANS for p in t.counted), loan_friend(book, t)
    said = loan and friend != rule_payee(t)
    name = book.friend_rows[t.id] if said else t.party.name or t.party.upi_id
    return PaymentAboutDto(
        note=note and masked(note.text), written_on=note and note.written_on.isoformat(),
        suggestion=_suggestion_dto(offer), friend=masked(name) if loan and friend else None, friend_said=said,
        asks_friend=loan or (offer is not None and offer.category in cat.FRIEND_LOANS),
    )


def _transaction_dto(
    book: BankBook, t: Txn, payees: Counter[tuple[str, str]], matches: dict[int, bool]
) -> BankTransactionDto:
    return BankTransactionDto(
        id=t.id, day=t.posted.isoformat(), account_id=t.account.id,
        owner_label=masked(t.account.owner_label), payee=_payee_label(t),
        narration=masked(t.narration), direction=t.direction, amount=_text(t.amount),
        balance=_text(t.balance), category=t.category, source=t.source,
        reason=masked(t.reason), has_payee=bool(rule_payee(t)),
        payee_count=payees[(rule_payee(t), t.direction)], matched=matches.get(t.id),
        family_rent=_family_rent_dto(book, t), about=payment_about(book, t),
        parts=[
            BankPartDto(
                category=p.category, label=cat.BY_KEY[p.category].label, amount=_text(p.amount), note=masked(p.note)
            )
            for p in book.splits.get(t.id, ())
        ],
        can_split=bool(t.parts) or not split_fault(t, matched=bool(matches.get(t.id))),
    )


@router.get("/api/bank/transactions", response_model=BankTransactionsResponse)
def get_bank_transactions(
    request: Request, conn: DbDep, owner: OwnerQuery = None, account_id: SqliteId | None = None,
    period: DaysQuery = "all",
    category: Annotated[str | None, Query(max_length=40)] = None,
    direction: Annotated[Direction | None, Query()] = None,
    min_amount: Annotated[Decimal | None, Query(ge=0, max_digits=15)] = None,
    max_amount: Annotated[Decimal | None, Query(ge=0, max_digits=15)] = None,
    matched: Annotated[bool | None, Query()] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> BankTransactionsResponse:
    """Newest first. `matched` keeps only investment payments with, or without, their record."""
    require_full_session(request, conn, get_config(request))
    snapshot = _snapshot(request, conn)
    if snapshot is None:
        return BankTransactionsResponse(rows=[], total=0, amount_in="0.00", amount_out="0.00")
    days, matches = _period(snapshot.book, owner, period), _matches(snapshot)
    rows = [
        t for t in reversed(snapshot.book.txns)
        if (not owner or t.account.owner_id == owner)
        and (account_id is None or t.account.id == account_id)
        and days.has(t.day)
        and (not category or any(p.category == category for p in t.counted))
        and (not direction or t.direction == direction)
        and (min_amount is None or t.amount >= min_amount)
        and (max_amount is None or t.amount <= max_amount)
        and (matched is None or matches.get(t.id) is matched)
    ]
    payees = _payee_counts(snapshot)
    amounts = [p for t in rows for p in t.counted if not category or p.category == category]
    return BankTransactionsResponse(
        rows=[_transaction_dto(snapshot.book, t, payees, matches) for t in rows[offset:offset + limit]],
        total=len(rows),
        amount_in=_text(sum((p.credit for p in amounts), ZERO)),
        amount_out=_text(sum((p.debit for p in amounts), ZERO)),
    )


@router.get("/api/bank/transactions/{txn_id}", response_model=BankExplainedDto)
def get_bank_transaction(txn_id: SqliteId, request: Request, conn: DbDep) -> BankExplainedDto:
    """One payment: why it was made, what it paid for, and the file and row it came from."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    t = _txn_or_404(snapshot, txn_id)
    explainer = Explainer(conn, get_ledger_cache(request).get(), snapshot)
    return _explained(
        Hit(EXACT, 1.0, 0, t.posted, txn=t), explainer, _payee_counts(snapshot), _matches(snapshot)
    )


@router.get("/api/bank/review", response_model=BankReviewResponse)
def get_bank_review(
    request: Request, conn: DbDep, owner: OwnerQuery = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 10,
) -> BankReviewResponse:
    """Payments without a category, in every month, grouped by payee."""
    require_full_session(request, conn, get_config(request))
    snapshot = _snapshot(request, conn)
    groups = review_groups(snapshot.book, owner) if snapshot else []
    return BankReviewResponse(
        count=sum(len(g.txns) for g in groups),
        amount=_text(sum((g.amount for g in groups), ZERO)),
        group_count=len(groups),
        groups=[
            BankReviewGroupDto(
                payee=_payee_label(g.txns[0]), has_payee=bool(g.payee), direction=g.direction,
                amount=_text(g.amount),
                payments=[
                    BankReviewLineDto(
                        id=t.id, day=t.posted.isoformat(), account_id=t.account.id,
                        amount=_text(t.amount), narration=masked(t.narration),
                        about=payment_about(snapshot.book, t),
                    )
                    for t in g.txns
                ],
                also=[BankAlsoDto(category=c, count=n) for c, n in g.also.most_common()],
                suggestion=_suggestion_dto(g.suggestion),
            )
            for g in groups[:limit]
        ],
    )


@router.post("/api/bank/find", response_model=BankFindResponse)
def find_bank_transaction(
    body: BankFindRequest, request: Request, conn: DbDep
) -> BankFindResponse:
    """Find a payment by reference, text, amount or date, and say why it was made."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    every = search(snapshot, body.text)
    hits = [h for h in every if not body.owner or h.owner_id == body.owner]
    rows = [h.txn for h in hits if h.txn]
    explainer = Explainer(conn, get_ledger_cache(request).get(), snapshot)
    payees, matches = _payee_counts(snapshot), _matches(snapshot)
    return BankFindResponse(
        results=[
            BankFoundDto(
                how=h.how, matched_text=_matched(snapshot.book, h.txn, body.text) if h.txn else [],
                **dict(_explained(h, explainer, payees, matches)),
            )
            for h in hits[:body.limit]
        ],
        total=len(hits),
        elsewhere=len(every) - len(hits),
        bank_rows=len(rows),
        amount_in=_text(sum((h.counted for h in hits if h.txn and h.txn.credit), ZERO)),
        amount_out=_text(sum((h.counted for h in hits if h.txn and h.txn.debit), ZERO)),
        same_payee=_same_payee(rows, matches),
    )


def _matched(book: BankBook, t: Txn, typed: str) -> list[BankTextPieceDto]:
    note = masked(book.notes[t.id].text) if t.id in book.notes else ""
    texts = (redact_text(t.narration), redact_text(t.reference), note)
    pieces = next((found for text in texts if (found := matched_text(text, typed))), [])
    return [BankTextPieceDto(text=text, hit=hit) for text, hit in pieces]


def _same_payee(rows: list[Txn], matches: dict[int, bool]) -> BankSamePayeeDto | None:
    """None when a choice would hide something better known: an investment, or the other side."""
    if len(rows) < 2 or len({(rule_payee(t), t.direction) for t in rows}) > 1 or not rule_payee(rows[0]):
        return None
    if any(matches.get(t.id) or t.pair_id is not None or t.parts for t in rows):
        return None
    return BankSamePayeeDto(
        payee=_payee_label(rows[0]), direction=rows[0].direction, txn_ids=[t.id for t in rows]
    )


def _explained(
    h: Hit, explainer: Explainer, payees: Counter[tuple[str, str]], matches: dict[int, bool]
) -> BankExplainedDto:
    answer, source, t, m = explainer.answer(h), explainer.source(h), h.txn, h.movement
    common = {
        "day": h.day.isoformat(), "owner_label": masked(explainer.owner(h.owner_id)),
        "explained": answer.found, "title": masked(answer.title), "detail": masked(answer.detail),
        "paid_for": [
            BankPaidForDto(
                name=masked(p.name), day=p.day.isoformat(), amount=_text(p.amount),
                units=None if p.units is None else format_units(p.units),
                usd=None if p.usd is None else f"{p.usd:.2f}", instrument_id=p.instrument_id,
            )
            for p in answer.paid_for
        ],
        "todo": [BankTodoDto(action=x.action, text=masked(x.text)) for x in answer.todo],
        "share": None if answer.share is None else BankShareDto(
            id=str(min(answer.share.txn_ids)), payments=len(answer.share.txn_ids),
            amount=_text(answer.share.amount), investments=len(answer.share.movements),
            one_of=answer.share.one_of,
        ),
        "source": None if source is None else BankSourceDto(
            file_name=masked(source.file_name), period_from=source.period_from,
            period_to=source.period_to, row=source.row, file_id=source.file_id,
        ),
    }
    if t is not None:
        return BankExplainedDto(
            direction=t.direction, amount=_text(t.amount), account=t.account.label,
            payee=_payee_label(t), method=method(t), narration=redact_text(t.narration),
            reference=redact_text(t.reference) or None,
            transaction=_transaction_dto(explainer.snapshot.book, t, payees, matches),
            **common,
        )
    return BankExplainedDto(
        direction=m.direction, amount=_text(m.amount), account=masked(m.provider),
        payee=masked(m.name), method=None, narration=None, reference=None, transaction=None, **common,
    )


def _txn_or_404(snapshot: BankSnapshot, txn_id: int) -> Txn:
    found = snapshot.book.by_id().get(txn_id)
    if found is None:
        raise HTTPException(status_code=404, detail="This bank transaction doesn't exist.")
    return found


def _payee_or_400(t: Txn) -> str:
    payee = rule_payee(t)
    if not payee:
        raise HTTPException(
            status_code=400, detail="The bank doesn't name anyone on this transaction."
        )
    return payee


_MAX_UNDOS = 100
# Kept here and not sent out: it names payees. Each belongs to one database.
_UNDOS: dict[str, tuple[str, store.Decisions]] = {}
_UNDOS_LOCK = Lock()


def _decide(
    request: Request, conn: sqlite3.Connection, new: store.Decisions, changed: int
) -> BankDoneResponse:
    before = store.decide(conn, new)
    token = secrets.token_urlsafe(24)
    with _UNDOS_LOCK:
        while len(_UNDOS) >= _MAX_UNDOS:
            del _UNDOS[next(iter(_UNDOS))]
        _UNDOS[token] = (str(get_config(request).db_path), before)
    return BankDoneResponse(changed=changed, undo=token)


@router.post("/api/bank/decisions", response_model=BankDoneResponse)
def decide_bank_category(
    body: BankDecisionRequest, request: Request, conn: DbDep
) -> BankDoneResponse:
    """Choose a category, or a family member, for payments; with `always`, for the payee too."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    txns = [_txn_or_404(snapshot, i) for i in dict.fromkeys(body.txn_ids)]
    first = txns[0]
    if any(t.parts for t in txns):
        raise HTTPException(status_code=400, detail="This payment is split. Remove the split to file all of it as one.")
    if body.category is not None and not all(cat.fits(body.category, t.direction) for t in txns):
        raise HTTPException(status_code=400, detail="This category doesn't fit this transaction.")
    if body.member is None and not body.always:
        # Chosen on the screen by the person, so it also counts as their word (`core/confidence`).
        new = store.Decisions(
            choices={t.id: body.category for t in txns},
            confirmed={store.payment_said(t.id): body.category for t in txns},
        )
        return _decide(request, conn, new, len(txns))
    payee = _payee_or_400(first)
    if any((rule_payee(t), t.direction) != (payee, first.direction) for t in txns):
        raise HTTPException(status_code=400, detail="These payments aren't all with one payee.")
    # Their own choices would hide the rule or the name.
    new = store.Decisions(
        choices=dict.fromkeys((t.id for t in txns), None),
        confirmed=dict.fromkeys((store.payment_said(t.id) for t in txns), None),
    )
    if body.member is None:
        new.rules = {(payee, first.direction): body.category}
        new.confirmed[store.payee_said(payee, first.direction)] = body.category
        same = [t for t in snapshot.book.txns if (rule_payee(t), t.direction) == (payee, first.direction)]
        return _decide(request, conn, new, len(same))
    if body.member not in snapshot.book.family.labels:
        raise HTTPException(status_code=404, detail="This family member doesn't exist.")
    if not first.party.payee:
        raise HTTPException(status_code=400, detail="The bank doesn't name anyone on this transaction.")
    new.rules = {(payee, cat.IN): None, (payee, cat.OUT): None}
    new.names = {first.party.payee: body.member}
    same = [t for t in snapshot.book.txns if t.party.payee == first.party.payee]
    return _decide(request, conn, new, len(same))


@router.post("/api/bank/loans", response_model=BankDoneResponse)
def answer_bank_loan(body: BankLoanRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Say whether money to and from someone is a loan."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    txn = _txn_or_404(snapshot, body.txn_id)
    payee = loan_friend(snapshot.book, txn) or _payee_or_400(txn)
    if not body.is_loan and store.cash_of(snapshot.book.friend_cash, payee):
        raise HTTPException(status_code=400, detail="Remove the cash that came back first.")
    lent, returned = (cat.LENT, cat.LOAN_RETURNED) if body.is_loan else (None, None)
    new = store.Decisions(
        rules={(payee, cat.OUT): lent, (payee, cat.IN): returned}, dismissed={payee: not body.is_loan}
    )
    theirs = [t for t in snapshot.book.txns if loan_friend(snapshot.book, t) == payee]
    if not body.is_loan:
        # Single payments may have been called a loan too, or said to be this friend's.
        new.choices = {t.id: None for t in theirs if snapshot.book.choices.get(t.id) in cat.FRIEND_LOANS}
        new.friend_rows = {t.id: None for t in theirs if t.id in snapshot.book.friend_rows}
    return _decide(request, conn, new, len(theirs))


@router.post("/api/bank/undo", response_model=BankDoneResponse)
def undo_bank_decision(body: BankUndoRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    with _UNDOS_LOCK:
        saved = _UNDOS.pop(body.token, None)
    if saved is None or saved[0] != str(cfg.db_path):
        raise HTTPException(
            status_code=409, detail="This can't be undone any more. Change the category instead."
        )
    store.decide(conn, saved[1])
    return BankDoneResponse(changed=1)


@router.post("/api/bank/settings", response_model=BankDoneResponse)
def set_bank_settings(
    body: BankSettingsRequest, request: Request, conn: DbDep
) -> BankDoneResponse:
    require_full_session(request, conn, get_config(request))
    ensure_bank_schema(conn)
    store.set_small_amount(conn, body.small_amount_limit)
    return BankDoneResponse(changed=1)


# --- Reconciliation --------------------------------------------------------------------------


def _movement_dto(m: rec.Movement) -> BankMovementDto:
    return BankMovementDto(
        key=m.key, day=m.day.isoformat(), name=masked(m.name), amount=_text(m.amount),
        usd=None if m.usd is None else f"{m.usd:.2f}",
    )


def _payment_dto(t: Txn, amount: Decimal, extra: Decimal = ZERO) -> BankPaymentDto:
    return BankPaymentDto(
        txn_id=t.id, day=t.posted.isoformat(), account=t.account.label,
        owner_label=masked(t.account.owner_label), text=masked(t.narration), amount=_text(amount),
        extra=_text(extra) if extra else None,
    )


def _item_dto(
    i: rec.Item, label: Callable[[str], str], txns: dict[int, Txn],
    movements: dict[str, rec.Movement],
) -> BankItemDto:
    return BankItemDto(
        status=i.status, provider=masked(i.provider), owner_id=i.owner_id, owner_label=label(i.owner_id),
        direction=i.direction, day=i.day.isoformat(), fy=i.fy,
        recorded=_text(i.recorded) if i.movements else None,
        banked=_text(i.banked) if i.payments else None,
        difference=_text(i.difference), source=i.source, why=i.why,
        movements=[_movement_dto(m) for m in i.movements],
        payments=[_payment_dto(p.first, p.amount, p.extra) for p in i.payments],
        candidate_payments=[
            _payment_dto(txns[t], txns[t].amount) for t in i.candidate_txns[:10] if t in txns
        ],
        candidate_movements=[
            _movement_dto(movements[k]) for k in i.candidate_movements[:10] if k in movements
        ],
    )


def _group_dto(g: OpenGroup, label: Callable[[str], str]) -> BankOpenGroupDto:
    out, into = g.total(cat.OUT), g.total(cat.IN)
    return BankOpenGroupDto(
        id=g.id, cause=g.cause, needs_attention=g.needs_attention, provider=masked(g.provider),
        name=g.name, owner_ids=g.owner_ids, owner_labels=[label(o) for o in g.owner_ids],
        count=len(g.items), money_out=None if out is None else _text(out),
        money_in=None if into is None else _text(into),
        start=g.start.isoformat(), end=g.end.isoformat(),
    )


def _standing_dto(s: Standing) -> BankStandingDto:
    return BankStandingDto(
        matched=s.matched, matched_amount=_text(s.matched_amount), to_look_at=s.to_look_at,
        unchecked=s.unchecked, unchecked_amount=_text(s.unchecked_amount),
    )


@router.get("/api/bank/reconcile", response_model=BankReconcileResponse)
def get_bank_reconcile(
    request: Request, conn: DbDep, owner: OwnerQuery = None, fy: FyQuery = None,
    provider: Annotated[str | None, Query(max_length=80)] = None,
    show: Annotated[str, Query(pattern=r"^(?:open|matched|not_checkable|all)$")] = "open",
    group: Annotated[str | None, Query(pattern=r"^[0-9a-f]{16}$")] = None,
    limit: Annotated[int, Query(ge=0, le=_MAX_ITEMS)] = _MAX_ITEMS,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> BankReconcileResponse:
    """Every investment against its bank payment, both ways, with what is still open.

    `group` asks for the items of one of `groups`, whatever `show` says.
    """
    require_full_session(request, conn, get_config(request))
    snapshot = _snapshot(request, conn)
    if snapshot is None:
        return BankReconcileResponse(
            has_statements=False, owners=[], years=[], providers=[], loops=[], items=[], item_count=0, groups=[],
            total=_standing_dto(Standing()), people=[], missing=[], broker_funds=[], problems=[],
            family=BankFamilyLoopDto(
                both_sides_count=0, both_sides_amount="0.00", one_side_count=0,
                one_side_amount="0.00",
            ),
        )
    labels = snapshot.book.family.labels
    by_owner = {a.owner_id: a.owner_label for a in snapshot.book.accounts}

    def label(owner_id: str) -> str:
        return masked(labels.get(owner_id) or by_owner.get(owner_id) or "Unknown")

    every = snapshot.reconciliation.items
    scoped = [
        i for i in every
        if (not owner or i.owner_id == owner) and (not fy or i.fy == fy)
    ]
    loops = provider_loops(scoped)
    totals = provider_totals(loops)
    if provider:
        scoped = [i for i in scoped if i.provider == provider]
        loops = [x for x in loops if x.provider == provider]
    wanted = {
        "open": lambda i: i.needs_attention,
        "matched": lambda i: i.status in (rec.MATCHED, rec.MATCHED_FAMILY),
        "not_checkable": lambda i: i.status == rec.NOT_CHECKABLE,
        "all": lambda _i: True,
    }[show]
    groups = open_groups(scoped)
    standing = standings(scoped, groups)
    shown = (
        next((g.items for g in groups if g.id == group), []) if group
        else [i for i in scoped if wanted(i)]
    )
    txns = snapshot.book.by_id()
    movements = {m.key: m for i in every for m in i.movements}
    family = [
        t for t in snapshot.book.txns
        if t.category == cat.FAMILY and (not fy or t.fy == fy)
        and (not owner or owner in (t.account.owner_id, t.other_owner))
    ]
    both = [t for t in family if t.pair_id is not None and t.debit]
    one = [t for t in family if t.pair_id is None]
    huf = {a.owner_id for a in snapshot.book.accounts if a.owner_kind != store.PERSON}
    with_account = {a.owner_id for a in snapshot.book.accounts}
    return BankReconcileResponse(
        has_statements=bool(snapshot.book.accounts),
        owners=[
            BankOwnerDto(
                id=o, label=label(o), kind=store.HUF if o in huf else store.PERSON,
                has_account=o in with_account,
            )
            for o in sorted({i.owner_id for i in every}, key=label)
        ],
        years=sorted({i.fy for i in every}, reverse=True),
        providers=[
            BankProviderDto(
                name=masked(t.name), matched=t.matched, open=t.still_open,
                not_checkable=t.not_checkable, state=t.state,
            )
            for t in totals
        ],
        loops=[
            BankProviderLoopDto(
                owner_id=x.owner_id, owner_label=label(x.owner_id), fy=x.fy,
                provider=masked(x.provider), direction=x.direction,
                recorded=_text(x.recorded), banked=_text(x.banked), bank_extra=_text(x.bank_extra),
                difference=_text(x.difference),
                checkable_pct=None if x.checkable_pct is None else f"{x.checkable_pct:.1f}",
                counts=x.counts, amounts={k: _text(v) for k, v in x.amounts.items()}, state=x.state,
            )
            for x in loops
        ],
        items=[_item_dto(i, label, txns, movements) for i in shown[offset:offset + limit]],
        item_count=len(shown),
        groups=[_group_dto(g, label) for g in groups],
        total=_standing_dto(standing.get("", Standing())),
        people=[
            BankPersonStandingDto(
                owner_id=o, owner_label=label(o), **_standing_dto(standing[o]).model_dump()
            )
            for o in sorted((o for o in standing if o), key=label)
        ],
        missing=[
            BankMissingStatementDto(
                owner_label=label(m.owner_id), kind=m.kind, start=m.start, end=m.end,
                sources=[masked(s) for s in m.sources], count=m.count, amount=_text(m.amount),
            )
            for m in missing_statements(snapshot) if not owner or m.owner_id == owner
        ],
        broker_funds=[
            BankBrokerFundsDto(
                owner_label=label(f.owner_id), broker=masked(f.funds.broker),
                period_from=f.funds.period_from.isoformat(),
                period_to=f.funds.period_to.isoformat(),
                closes=f.funds.worked_out_closing == f.funds.closing, settled=_text(f.settled),
                traded=None if f.traded is None else _text(f.traded),
                trade_gap=None if f.trade_gap is None else _text(f.trade_gap),
                **{
                    n: _text(getattr(f.funds, n))
                    for n in (
                        "opening", "paid_in", "paid_out", "purchases", "sales", "charges", "closing",
                    )
                },
            )
            for f in snapshot.broker_checks if not owner or f.owner_id == owner
        ],
        family=BankFamilyLoopDto(
            both_sides_count=len(both),
            both_sides_amount=_text(sum((t.amount for t in both), ZERO)),
            one_side_count=len(one),
            one_side_amount=_text(sum((t.amount for t in one), ZERO)),
        ),
        problems=[masked(p) for p in snapshot.reconciliation.problems],
    )


@router.post("/api/bank/links", response_model=BankDoneResponse)
def link_bank_payments(body: BankLinkRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Join bank payments and investment records by hand, or say they don't belong together."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    txns = [_txn_or_404(snapshot, t) for t in body.txn_ids]
    known = {m.key: m for i in snapshot.reconciliation.items for m in i.movements}
    if any(k not in known for k in body.movements):
        raise HTTPException(status_code=404, detail="This investment record doesn't exist.")
    if body.linked and len({t.direction for t in txns} | {known[k].direction for k in body.movements}) > 1:
        raise HTTPException(
            status_code=400, detail="Money in can't be joined with money out."
        )
    pairs = [(t.id, k) for t in txns for k in body.movements]
    store.save_links(conn, pairs, group=secrets.token_hex(8), linked=body.linked)
    return BankDoneResponse(changed=len(pairs))


# --- Import ----------------------------------------------------------------------------------


def _remember(raw: bytes, name: str, parsed: intake.Statement, db_path: str) -> str:
    token = secrets.token_urlsafe(24)
    with _PREVIEWS_LOCK:
        oldest_allowed = datetime.now(UTC) - _PREVIEW_LIFETIME
        for key in [k for k, p in _PREVIEWS.items() if p.made_at < oldest_allowed]:
            del _PREVIEWS[key]
        while len(_PREVIEWS) >= _MAX_PREVIEWS:
            del _PREVIEWS[next(iter(_PREVIEWS))]
        _PREVIEWS[token] = _Preview(raw, name, parsed, db_path)
    return token


def _preview_file(
    conn: sqlite3.Connection, raw: bytes, filename: str, db_path: str
) -> BankImportFileDto:
    shown = mask_pans_in_filename(filename)
    if len(raw) > intake.MAX_FILE_BYTES:
        return BankImportFileDto(
            file_name=shown, token=None, kind=None, problems=[intake.TOO_LARGE]
        )
    try:
        parsed = intake.read_file(raw)
    except BankStatementError as exc:
        return BankImportFileDto(
            file_name=shown, token=None, kind=None, problems=[masked(p) for p in exc.problems]
        )
    found = intake.check(conn, parsed)
    common = {
        "file_name": shown,
        "token": None if found.problems else _remember(raw, filename, parsed, db_path),
        "period_from": parsed.period_from, "period_to": parsed.period_to,
        "opening": _text(parsed.opening), "closing": _text(parsed.closing),
        "new_count": found.new_count, "already_saved": found.already_saved,
        "needs_owner": found.needs_owner, "notes": found.notes, "problems": found.problems,
    }
    if isinstance(parsed, BrokerFunds):
        return BankImportFileDto(
            kind="broker", bank=parsed.broker, money_in=_text(parsed.paid_in),
            money_out=_text(parsed.paid_out), row_count=len(parsed.transfers), **common,
        )
    return BankImportFileDto(
        kind="bank", bank=parsed.bank, last4=parsed.account_number[-4:],
        owner_label=masked(found.owner_label or ""), money_in=_text(parsed.total_credit),
        money_out=_text(parsed.total_debit), row_count=len(parsed.rows), **common,
    )


@router.post("/api/bank/import/preview", response_model=BankImportPreviewResponse)
def preview_bank_import(
    request: Request, conn: DbDep, files: Annotated[list[UploadFile], File()]
) -> BankImportPreviewResponse:
    """Read and check statements. Nothing is saved until they are confirmed."""
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    if len(files) > _MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Add at most {_MAX_FILES} files at a time.")
    ensure_bank_schema(conn)
    return BankImportPreviewResponse(
        files=[
            _preview_file(
                conn, f.file.read(intake.MAX_FILE_BYTES + 1), f.filename or "statement", str(cfg.db_path)
            )
            for f in files
        ]
    )


@router.post("/api/bank/import/commit", response_model=BankImportCommitResponse)
def commit_bank_import(
    body: BankImportCommitRequest, request: Request, conn: DbDep
) -> BankImportCommitResponse:
    """Save previewed files, oldest first, each in one transaction."""
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    with _PREVIEWS_LOCK:
        chosen = [(c, _PREVIEWS.get(c.token)) for c in body.files]
    if any(p is None or p.db_path != str(cfg.db_path) for _, p in chosen):
        raise HTTPException(status_code=409, detail="This preview has expired. Add the files again.")
    people = {str(r[0]) for r in conn.execute("SELECT pan_id FROM pans")}
    if any(isinstance(p.parsed, BrokerFunds) and c.owner_id not in people for c, p in chosen if p):
        raise HTTPException(status_code=400, detail="Choose whose broker account this is.")
    added = already = 0
    problems: list[str] = []
    with track_import(request):
        for choice, preview in sorted(chosen, key=lambda c: c[1].parsed.period_from if c[1] else 0):
            if preview is None:
                continue
            try:
                saved = intake.save(
                    conn, preview.parsed, raw=preview.raw, filename=preview.filename,
                    owner_id=choice.owner_id, config=cfg,
                )
            except OSError:
                problems.append(
                    f"{mask_pans_in_filename(preview.filename)}: its transactions were saved, but a "
                    "copy of the file couldn't be kept. Check the free disk space and import it again."
                )
                continue
            except BankStatementError as exc:
                problems += [
                    f"{mask_pans_in_filename(preview.filename)}: {masked(p)}" for p in exc.problems
                ]
                continue
            added += saved.new_count
            already += saved.already_saved
            with _PREVIEWS_LOCK:
                _PREVIEWS.pop(choice.token, None)
    return BankImportCommitResponse(added=added, already_saved=already, problems=problems)
