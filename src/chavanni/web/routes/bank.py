"""Bank statements: import, money in and out, and the reconciliation with investments."""

from __future__ import annotations

import secrets
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile

from chavanni.core.bank import categories as cat
from chavanni.core.bank import intake, store
from chavanni.core.bank import reconcile as rec
from chavanni.core.bank.book import FriendBalance, Txn, friend_balances, rule_payee
from chavanni.core.bank.broker_funds import BrokerFunds
from chavanni.core.bank.display import masked
from chavanni.core.bank.explain import Explainer, method
from chavanni.core.bank.huf_links import (
    HufLinkError,
    link_huf,
    linked_hufs,
    unlink_huf,
    unlinked_owners,
)
from chavanni.core.bank.schema import (
    bank_schema_version,
    ensure_bank_schema,
    get_meta,
)
from chavanni.core.bank.search import Hit, search
from chavanni.core.bank.statement import BankStatementError
from chavanni.core.bank.summary import (
    BankSnapshot,
    Flow,
    account_loops,
    load_snapshot,
    missing_statements,
    provider_loops,
    provider_totals,
    summarize,
)
from chavanni.core.ledger.models import ZERO
from chavanni.core.log_redaction import mask_pans_in_filename, redact_text
from chavanni.core.number_format import format_units
from chavanni.core.rounding import to_paisa
from chavanni.web.auth import require_full_session
from chavanni.web.bank_schemas import (
    BankAccountDto,
    BankAccountLoopDto,
    BankBrokerFundsDto,
    BankCategoryDto,
    BankCategoryRequest,
    BankCategoryTotalDto,
    BankDoneResponse,
    BankFamilyLoopDto,
    BankFamilyNameRequest,
    BankFindRequest,
    BankFindResponse,
    BankFlowDto,
    BankFoundDto,
    BankFriendDto,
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
    BankMissingStatementDto,
    BankMonthDto,
    BankMovementDto,
    BankOtherOwnerDto,
    BankOtherOwnersResponse,
    BankOverviewResponse,
    BankOwnerDto,
    BankPaidForDto,
    BankPaymentDto,
    BankProviderDto,
    BankProviderLoopDto,
    BankReconcileResponse,
    BankSettingsRequest,
    BankSourceDto,
    BankTodoDto,
    BankTransactionDto,
    BankTransactionsResponse,
)
from chavanni.web.routes.common import (
    DbDep,
    get_config,
    get_ledger_cache,
    table_stamp,
    track_import,
)
from chavanni.web.schemas import SqliteId

router = APIRouter(tags=["bank"])

_MAX_FILES = 20
_MAX_FILE_BYTES = 20 * 1024 * 1024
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
    """Everything worked out from the saved rows; None when no statement was ever imported."""
    if bank_schema_version(conn) == 0:
        return None
    ensure_bank_schema(conn)
    cache = get_ledger_cache(request)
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
    names = (
        "money_in", "money_out", "net", "family_in", "family_out", "family_net", "unseen_in", "unseen_out",
        "reversed_in", "reversed_out",
    )
    return BankFlowDto(count=flow.count, balance_change=_text(flow.balance_change), **{n: _text(getattr(flow, n)) for n in names})


def _friend_dto(f: FriendBalance) -> BankFriendDto:
    return BankFriendDto(
        name=masked(f.name),
        lent=_text(f.lent),
        returned=_text(f.returned),
        open_balance=_text(f.open_balance),
        last_day=f.last_day.isoformat(),
        confirmed=f.confirmed,
        txn_id=f.txn_ids[-1],
    )


def _scoped(
    txns: Iterable[Txn], owner: str | None, account_id: int | None, period: str | None
) -> list[Txn]:
    """`period` is a financial year (2025-26) or a month (2025-04)."""
    return [
        t for t in txns
        if (not owner or t.account.owner_id == owner)
        and (account_id is None or t.account.id == account_id)
        and (not period or period in (t.fy, f"{t.day:%Y-%m}@month"))
    ]


OwnerQuery = Annotated[str | None, Query(max_length=200)]
FyQuery = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")]
MonthQuery = Annotated[str | None, Query(pattern=r"^\d{4}-(?:0[1-9]|1[0-2])$")]


def _period(fy: str | None, month: str | None) -> str | None:
    return f"{month}@month" if month else fy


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
    request: Request, conn: DbDep, owner: OwnerQuery = None, account_id: SqliteId | None = None,
    fy: FyQuery = None, month: MonthQuery = None,
) -> BankOverviewResponse:
    """Totals, months and categories for one scope, with what the page needs to filter by."""
    require_full_session(request, conn, get_config(request))
    snapshot = _snapshot(request, conn)
    people = [(str(r[0]), masked(str(r[1]))) for r in conn.execute("SELECT pan_id, label FROM pans")]
    if snapshot is None:
        return BankOverviewResponse(
            owners=[BankOwnerDto(id=i, label=n, kind=store.PERSON, has_account=False) for i, n in people],
            accounts=[], years=[], categories=_category_dtos(),
            small_amount_limit=_text(cat.DEFAULT_SMALL_AMOUNT), totals=_flow_dto(Flow()), months=[],
            by_category=[], loops=[], friends=[],
        )
    book = snapshot.book
    with_account = {a.owner_id: a for a in book.accounts}
    owners = [
        BankOwnerDto(id=i, label=n, kind=store.PERSON, has_account=i in with_account)
        for i, n in people
    ] + [
        BankOwnerDto(id=a.owner_id, label=masked(a.owner_label), kind=a.owner_kind, has_account=True)
        for a in with_account.values() if a.owner_id not in dict(people)
    ]
    summary = summarize(_scoped(book.txns, owner, account_id, _period(fy, month)))
    return BankOverviewResponse(
        owners=owners,
        accounts=[
            BankAccountDto(
                id=a.id, bank=a.bank, last4=a.last4, owner_id=a.owner_id,
                owner_label=masked(a.owner_label),
            )
            for a in book.accounts
        ],
        years=sorted({t.fy for t in book.txns}, reverse=True),
        categories=_category_dtos(),
        small_amount_limit=_text(book.small_amount),
        totals=_flow_dto(summary.total),
        months=[
            BankMonthDto(month=m, money_in=_text(f.money_in), money_out=_text(f.money_out))
            for m, f in summary.months.items()
        ],
        by_category=[
            BankCategoryTotalDto(
                category=c.category, direction=c.direction, amount=_text(c.amount), count=c.count
            )
            for c in summary.categories
        ],
        loops=[
            BankAccountLoopDto(
                account_id=x.account.id, start=x.start.isoformat(), end=x.end.isoformat(),
                opening=_text(x.opening), money_in=_text(x.money_in), money_out=_text(x.money_out),
                closing=_text(x.closing), closes=x.closes,
            )
            for x in account_loops(conn, book)
        ],
        friends=[_friend_dto(f) for f in friend_balances(book)],
    )


def _category_dtos() -> list[BankCategoryDto]:
    return [BankCategoryDto(key=c.key, label=c.label, direction=c.direction) for c in cat.CATEGORIES]


def _payee_label(t: Txn) -> str:
    return masked(t.party.name or t.party.upi_id or t.narration)


def _payee_counts(snapshot: BankSnapshot) -> Counter[tuple[str, str]]:
    return Counter((rule_payee(t), t.direction) for t in snapshot.book.txns)


def _transaction_dto(t: Txn, payees: Counter[tuple[str, str]]) -> BankTransactionDto:
    return BankTransactionDto(
        id=t.id, day=t.posted.isoformat(), account_id=t.account.id,
        owner_label=masked(t.account.owner_label), payee=_payee_label(t),
        narration=masked(t.narration), direction=t.direction, amount=_text(t.amount),
        balance=_text(t.balance), category=t.category, source=t.source,
        reason=masked(t.reason), has_payee=bool(rule_payee(t)),
        payee_count=payees[(rule_payee(t), t.direction)],
    )


@router.get("/api/bank/transactions", response_model=BankTransactionsResponse)
def get_bank_transactions(
    request: Request, conn: DbDep, owner: OwnerQuery = None, account_id: SqliteId | None = None,
    fy: FyQuery = None, month: MonthQuery = None,
    category: Annotated[str | None, Query(max_length=40)] = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    largest_first: bool = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> BankTransactionsResponse:
    require_full_session(request, conn, get_config(request))
    snapshot = _snapshot(request, conn)
    if snapshot is None:
        return BankTransactionsResponse(rows=[], total=0, amount_in="0.00", amount_out="0.00")
    rows = _scoped(snapshot.book.txns, owner, account_id, _period(fy, month))
    if category:
        rows = [t for t in rows if t.category == category]
    if search and (words := search.casefold().split()):
        rows = [
            t for t in rows
            if all(w in f"{masked(t.narration)} {_payee_label(t)} {t.amount}".casefold() for w in words)
        ]
    rows = (
        sorted(rows, key=lambda t: (-t.amount, t.posted)) if largest_first else list(reversed(rows))
    )
    payees = _payee_counts(snapshot)
    return BankTransactionsResponse(
        rows=[_transaction_dto(t, payees) for t in rows[offset:offset + limit]],
        total=len(rows),
        amount_in=_text(sum((t.credit for t in rows), ZERO)),
        amount_out=_text(sum((t.debit for t in rows), ZERO)),
    )


_MAX_FOUND = 30


@router.post("/api/bank/find", response_model=BankFindResponse)
def find_bank_transaction(
    body: BankFindRequest, request: Request, conn: DbDep
) -> BankFindResponse:
    """Find a payment by reference, text, amount or date, and say why it was made."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    every = search(snapshot, body.text)
    hits = [h for h in every if not body.owner or h.owner_id == body.owner]
    explainer = Explainer(conn, get_ledger_cache(request).get(), snapshot)
    payees = _payee_counts(snapshot)
    return BankFindResponse(
        results=[_found_dto(h, explainer, payees) for h in hits[:_MAX_FOUND]],
        total=len(hits),
        elsewhere=len(every) - len(hits),
    )


def _found_dto(h: Hit, explainer: Explainer, payees: Counter[tuple[str, str]]) -> BankFoundDto:
    answer, source, t, m = explainer.answer(h), explainer.source(h), h.txn, h.movement
    common = {
        "how": h.how, "day": h.day.isoformat(), "owner_label": masked(explainer.owner(h.owner_id)),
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
        "source": None if source is None else BankSourceDto(
            file_name=masked(source.file_name), period_from=source.period_from,
            period_to=source.period_to, row=source.row, file_id=source.file_id,
        ),
    }
    if t is not None:
        return BankFoundDto(
            direction=t.direction, amount=_text(t.amount), account=t.account.label,
            payee=_payee_label(t), method=method(t), narration=redact_text(t.narration),
            reference=redact_text(t.reference) or None, transaction=_transaction_dto(t, payees),
            **common,
        )
    return BankFoundDto(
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


@router.post("/api/bank/transactions/{txn_id}/category", response_model=BankDoneResponse)
def set_bank_category(
    txn_id: SqliteId, body: BankCategoryRequest, request: Request, conn: DbDep
) -> BankDoneResponse:
    """Choose a category for one transaction, or for everything to or from the same payee."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    t = _txn_or_404(snapshot, txn_id)
    if body.category is not None and not cat.fits(body.category, t.direction):
        raise HTTPException(status_code=400, detail="This category doesn't fit this transaction.")
    if not body.apply_to_payee:
        store.set_choice(conn, t.id, body.category)
        return BankDoneResponse(changed=1)
    payee = _payee_or_400(t)
    # Its own choice would hide the rule.
    store.set_choice(conn, t.id, None)
    store.set_payee_rules(conn, payee, {t.direction: body.category})
    same = [x for x in snapshot.book.txns if rule_payee(x) == payee and x.direction == t.direction]
    return BankDoneResponse(changed=len(same))


@router.post("/api/bank/loans", response_model=BankDoneResponse)
def answer_bank_loan(body: BankLoanRequest, request: Request, conn: DbDep) -> BankDoneResponse:
    """Say whether money to and from someone is a loan."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    payee = _payee_or_400(_txn_or_404(snapshot, body.txn_id))
    if body.is_loan:
        store.set_payee_rules(conn, payee, {cat.OUT: cat.LENT, cat.IN: cat.LOAN_RETURNED})
    else:
        store.set_payee_rules(conn, payee, {cat.OUT: None, cat.IN: None})
        store.dismiss_loan(conn, payee)
    return BankDoneResponse(changed=sum(1 for t in snapshot.book.txns if rule_payee(t) == payee))


@router.post("/api/bank/family-names", response_model=BankDoneResponse)
def add_bank_family_name(
    body: BankFamilyNameRequest, request: Request, conn: DbDep
) -> BankDoneResponse:
    """Say that a payee is a member of the family, as when the bank spells the name differently."""
    require_full_session(request, conn, get_config(request))
    snapshot = _need_snapshot(request, conn)
    t = _txn_or_404(snapshot, body.txn_id)
    if body.owner_id not in snapshot.book.family.labels:
        raise HTTPException(status_code=404, detail="This family member doesn't exist.")
    if not t.party.payee:
        raise HTTPException(
            status_code=400, detail="The bank doesn't name anyone on this transaction."
        )
    store.set_family_name(conn, t.party.payee, body.owner_id)
    return BankDoneResponse(
        changed=sum(1 for x in snapshot.book.txns if x.party.payee == t.party.payee)
    )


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


@router.get("/api/bank/reconcile", response_model=BankReconcileResponse)
def get_bank_reconcile(
    request: Request, conn: DbDep, owner: OwnerQuery = None, fy: FyQuery = None,
    provider: Annotated[str | None, Query(max_length=80)] = None,
    show: Annotated[str, Query(pattern=r"^(?:open|matched|not_checkable|all)$")] = "open",
) -> BankReconcileResponse:
    """Every investment against its bank payment, both ways, with what is still open."""
    require_full_session(request, conn, get_config(request))
    snapshot = _snapshot(request, conn)
    if snapshot is None:
        return BankReconcileResponse(
            has_statements=False, owners=[], years=[], providers=[], loops=[], items=[], item_count=0, missing=[], broker_funds=[], problems=[],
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
        "open": lambda i: i.status in (rec.AMBIGUOUS, rec.NO_PAYMENT, rec.NO_INVESTMENT)
        or bool(i.difference and i.status in (rec.MATCHED, rec.MATCHED_FAMILY)),
        "matched": lambda i: i.status in (rec.MATCHED, rec.MATCHED_FAMILY),
        "not_checkable": lambda i: i.status == rec.NOT_CHECKABLE,
        "all": lambda _i: True,
    }[show]
    shown = [i for i in scoped if wanted(i)]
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
        items=[_item_dto(i, label, txns, movements) for i in shown[:_MAX_ITEMS]],
        item_count=len(shown),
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
    if len(raw) > _MAX_FILE_BYTES:
        return BankImportFileDto(
            file_name=shown, token=None, kind=None, problems=["This file is larger than 20 MB."]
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
                conn, f.file.read(_MAX_FILE_BYTES + 1), f.filename or "statement", str(cfg.db_path)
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
