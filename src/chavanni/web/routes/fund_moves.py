"""Rebalance, on Mutual funds: the funds that do the same job, where the person moves them, and the tax."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.analytics.fund_moves import (
    MoveGroup,
    MovePart,
    MovesReport,
    StepPerson,
    fund_moves,
)
from chavanni.core.bank.fund_choices import (
    FundChoice,
    FundChoiceError,
    Income,
    checked_choice,
    checked_income,
    elss_moves_out,
    load_fund_choices,
    load_incomes,
    set_elss_moves_out,
    set_fund_choice,
    set_income,
)
from chavanni.core.clock import today_ist
from chavanni.core.ledger.models import Ledger
from chavanni.core.log_redaction import redact_text
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s, _scope_pan, _staleness_limits
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.routes.contributions import _in_family_order

router = APIRouter()

When = Literal["stays", "this_year", "next_year"]


class MoveWaitDto(BaseModel):
    reason: Literal["lock", "short"] = Field(
        description="`lock`: tax-saving units inside their three years. `short`: units a sale would tax as short-term."
    )
    first: date
    last: date
    value: str


class MovePartDto(BaseModel):
    """One person's units of one fund."""

    pan_id: str
    label: str
    value: str | None
    free_value: str | None = Field(description="Unlocked and long-term today. None with `missing`.")
    gain: str | None = Field(description="On the free units, as a sale today would be taxed.")
    waits: list[MoveWaitDto]
    missing: str | None = Field(description="Why a figure isn't known.")
    when: When | None = Field(
        description="Of the free units. None when there are none, or while the fund may yet be the one kept."
    )


class MoveFundDto(BaseModel):
    instrument_id: int
    key: str = Field(description="What names the fund in a choice.")
    name: str
    value: str | None = Field(description="Of the people in view.")
    gain: str | None = Field(description="Not realised, on every unit in view.")
    lock_in: bool | None
    cost_pct: str | None
    cost_a_year: str | None
    in_common_pct: str | None = Field(description="Shares in common with the other funds of its group, on average.")
    shares_month: str | None = Field(description="The month of its list of shares.")
    shares_old: bool
    can_keep: bool
    parts: list[MovePartDto] = Field(description="Empty when nobody in view holds it.")


class MoveGroupDto(BaseModel):
    key: str
    facts: str = Field(description="The name the facts give the group.")
    label: str = Field(description="The person's own name for it, or empty.")
    value: str | None
    free_value: str | None
    in_common_pct: str | None
    note: str | None
    keep: Literal["fund", "new", "all"] | None = Field(description="None while the person hasn't chosen.")
    to_fund: int | None
    to_name: str | None
    can_keep_all: bool
    chosen: bool = Field(description="Whether the person said something that can be taken back.")
    other_funds: list[MoveFundDto] = Field(description="Funds of other groups that may be chosen too.")
    funds: list[MoveFundDto]


class StepFundDto(BaseModel):
    instrument_id: int
    name: str
    to_name: str | None
    value: str
    gain: str | None
    first: date | None
    last: date | None
    reason: str | None


class StepPersonDto(BaseModel):
    pan_id: str
    label: str
    value: str
    gain: str | None
    tax: str | None
    missing: str | None
    loss_used: str | None
    income: Literal["unknown", "above", "amount"] = Field(
        description="What the person said of their other income. `unknown`: the rebate line isn't checked."
    )
    rebate_tax: str | None = Field(
        description="More income tax because these gains take total income over the rebate line. None unless an amount was given."
    )
    note: str | None = Field(description="Why the sales are in this year, where that needs saying.")
    funds: list[StepFundDto]


class StepDto(BaseModel):
    when: Literal["this_year", "next_year", "later", "unknown"]
    people: list[StepPersonDto]


class PersonNoteDto(BaseModel):
    pan_id: str
    label: str
    why: str


class IncomeDto(BaseModel):
    pan_id: str
    label: str
    kind: Literal["unknown", "above", "amount"]
    amount: str | None
    next_amount: str | None = Field(description="Rupees a year from the next 1 April. None: the same as this year.")


class LossKeptDto(BaseModel):
    pan_id: str
    label: str
    loss: str = Field(description="Realised this year and not yet set off.")
    used: str = Field(description="What the sales placed in this year use up.")
    used_at_once: str = Field(description="What would be used up if everything free were sold this year.")


class FundMovesResponse(BaseModel):
    today: date
    year_end: date
    next_year_start: date
    elss_out: bool = Field(description="Tax-saving (ELSS) money leaves for a fund without a lock-in as it unlocks.")
    any_list: bool = Field(description="False when no fund has a list of its shares, so nothing can be grouped.")
    same_shares_pct: str
    funds_now: int
    funds_after: int | None = Field(description="None while a group waits for a choice.")
    to_choose: int
    moving_value: str = Field(description="Free units of the funds that move.")
    no_tax_value: str | None
    tax_at_once: str | None
    tax_split: str | None
    not_known: list[PersonNoteDto] = Field(description="People the three figures above leave out, and why.")
    line_unchecked: list[PersonNoteDto] = Field(
        description="People with a gain that moves who haven't said their other income: a tax-free gain may still cost them the rebate."
    )
    incomes: list[IncomeDto] = Field(description="What each person in view said of their income besides these gains.")
    rebate_line: str
    losses: list[LossKeptDto]
    free_limit: str
    rebate_note: str
    groups: list[MoveGroupDto]
    steps: list[StepDto]


def _pct(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.1f}"


def _rupees(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.0f}"


def _response(ledger: Ledger, report: MovesReport, choices: dict[str, FundChoice]) -> FundMovesResponse:
    def who(pan: str) -> dict[str, str]:
        info = ledger.pans[pan]
        return {"pan_id": info.pan_id, "label": redact_text(info.label)}

    order = {pan: n for n, pan in enumerate(_in_family_order(ledger, ledger.pans))}

    def part(p: MovePart) -> MovePartDto:
        return MovePartDto(
            **who(p.pan), value=_s(p.value), free_value=_s(p.free_value), gain=_s(p.gain), missing=p.missing,
            when=p.when,  # type: ignore[arg-type]
            waits=[MoveWaitDto(reason=w.reason, first=w.first, last=w.last, value=_s(w.value) or "0.00") for w in p.waits],  # type: ignore[arg-type]
        )

    def fund(f) -> MoveFundDto:
        return MoveFundDto(
            instrument_id=f.instrument_id, key=f.key, name=redact_text(f.name), value=_s(f.value), gain=_s(f.gain),
            lock_in=f.lock_in, cost_pct=None if f.cost_pct is None else f"{f.cost_pct:.2f}", cost_a_year=_s(f.cost_a_year),
            in_common_pct=_pct(f.in_common_pct), shares_month=f.shares_month, shares_old=f.shares_old, can_keep=f.can_keep,
            parts=[part(p) for p in sorted(f.parts, key=lambda p: order[p.pan])],
        )

    by_id = {f.instrument_id: f for g in report.groups for f in g.funds}

    def group(g: MoveGroup) -> MoveGroupDto:
        return MoveGroupDto(
            key=g.key, facts=g.facts, label=g.label, value=_s(g.value), free_value=_s(g.free_value),
            in_common_pct=_pct(g.in_common_pct), note=g.note, keep=g.keep,  # type: ignore[arg-type]
            to_fund=g.to_fund, to_name=redact_text(g.to_name) if g.to_name else None, can_keep_all=g.can_keep_all,
            chosen=choices.get(g.key, FundChoice()).keep is not None,
            other_funds=[fund(by_id[i]) for i in g.other_funds if i in by_id],
            funds=[fund(f) for f in g.funds],
        )

    def person(p: StepPerson) -> StepPersonDto:
        return StepPersonDto(
            **who(p.pan), value=_s(p.value) or "0.00", gain=_s(p.gain), tax=_s(p.tax), missing=p.missing,
            loss_used=_s(p.loss_used) if p.loss_used else None,
            income=p.income, rebate_tax=_s(p.rebate_tax), note=p.note,  # type: ignore[arg-type]
            funds=[
                StepFundDto(
                    instrument_id=f.instrument_id, name=redact_text(f.name),
                    to_name=redact_text(f.to_name) if f.to_name else None, value=_s(f.value) or "0.00",
                    gain=_s(f.gain), first=f.first, last=f.last, reason=f.reason,
                )
                for f in p.funds
            ],
        )

    return FundMovesResponse(
        today=report.today, year_end=report.year_end, next_year_start=report.next_year_start,
        elss_out=report.elss_out, any_list=report.any_list, same_shares_pct=f"{report.same_shares_pct:.0f}",
        funds_now=report.funds_now, funds_after=report.funds_after, to_choose=report.to_choose,
        moving_value=_s(report.moving_value) or "0.00", no_tax_value=_s(report.no_tax_value),
        tax_at_once=_s(report.tax_at_once), tax_split=_s(report.tax_split),
        not_known=[PersonNoteDto(**who(pan), why=why) for pan, why in report.not_known],
        line_unchecked=[PersonNoteDto(**who(pan), why="Income besides these gains isn't known.") for pan in report.line_unchecked],
        incomes=[
            IncomeDto(**who(pan), kind=said.kind, amount=_rupees(said.amount), next_amount=_rupees(said.next_amount))  # type: ignore[arg-type]
            for pan, said in sorted(report.incomes, key=lambda found: order[found[0]])
        ],
        rebate_line=f"{report.rebate_line:.0f}",
        losses=[
            LossKeptDto(**who(x.pan), loss=_s(x.loss) or "0.00", used=_s(x.used) or "0.00", used_at_once=_s(x.used_at_once) or "0.00")
            for x in report.losses
        ],
        free_limit=_s(report.free_limit) or "0.00", rebate_note=report.rebate_note,
        groups=[group(g) for g in report.groups],
        steps=[
            StepDto(when=s.when, people=[person(p) for p in sorted(s.people, key=lambda p: order[p.pan])])  # type: ignore[arg-type]
            for s in report.steps
        ],
    )


def _incomes(ledger: Ledger, conn: DbDep) -> dict[str, Income]:
    by_id = load_incomes(conn)
    return {pan: by_id[info.pan_id] for pan, info in ledger.pans.items() if info.pan_id in by_id}


@router.get("/api/fund-moves", response_model=FundMovesResponse, tags=["portfolio"])
def get_fund_moves(request: Request, conn: DbDep, pan_id: str | None = Query(default=None)) -> FundMovesResponse:
    """Equity funds grouped by the shares they have in common, when each person's units can move, and the tax.

    Which fund a group keeps is the person's own choice, saved with `PUT /api/fund-moves/groups/{key}`.
    """
    cfg = get_config(request)
    ledger_cache = get_ledger_cache(request)
    require_full_session(request, conn, cfg)
    pan = _scope_pan(conn, pan_id)
    ledger = ledger_cache.get()

    def said() -> tuple[object, ...]:
        return (
            "fund-moves", pan, today_ist(), elss_moves_out(conn), tuple(sorted(load_fund_choices(conn).items())),
            tuple(sorted(load_incomes(conn).items())), tuple(sorted(_staleness_limits(conn, cfg).items())),
        )

    def build() -> FundMovesResponse:
        choices = load_fund_choices(conn)
        report = fund_moves(
            ledger, choices, elss_out=elss_moves_out(conn), incomes=_incomes(ledger, conn), pan=pan,
            replay=ledger_cache.replay(ledger),
            staleness_days=_staleness_limits(conn, cfg),
        )
        return _response(ledger, report, choices)

    return ledger_cache.derived(ledger, said(), build, key_check=said)


class FundChoiceBody(BaseModel):
    keep: Literal["fund", "new", "all"] | None = Field(
        default=None, description="`fund`: a fund held, named by `fund`. `new`: one not held, named `new_name`. None takes the choice back."
    )
    fund: str | None = Field(default=None, description="The `key` of the fund to keep.")
    new_name: str = Field(default="", max_length=200)
    label: str = Field(default="", max_length=200, description="The person's own name for the group.")


class FundChoiceSaved(FundChoiceBody):
    key: str


@router.put("/api/fund-moves/groups/{key}", response_model=FundChoiceSaved, tags=["portfolio"])
def put_fund_choice(key: str, body: FundChoiceBody, request: Request, conn: DbDep) -> FundChoiceSaved:
    """Say which fund a group keeps, or name the group. Nothing chosen and no name forgets the group."""
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    try:
        said = checked_choice(key, body.keep, body.fund, body.new_name, body.label)
    except FundChoiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ledger_cache = get_ledger_cache(request)
    ledger = ledger_cache.get()
    now = fund_moves(ledger, {key: said}, elss_out=elss_moves_out(conn), replay=ledger_cache.replay(ledger))
    group = next((g for g in now.groups if g.key == key), None)
    if group is None:
        raise HTTPException(status_code=404, detail="No group of funds has this key now.")
    if said.keep is not None and group.keep != said.keep:
        raise HTTPException(status_code=400, detail="That fund can't be the one this group keeps.")
    set_fund_choice(conn, key, said)
    return FundChoiceSaved(key=key, keep=said.keep, fund=said.fund, new_name=said.new_name, label=said.label)  # type: ignore[arg-type]


class FundMovesSetting(BaseModel):
    elss_out: bool = Field(description="Tax-saving (ELSS) money leaves for a fund without a lock-in as it unlocks.")


@router.put("/api/fund-moves/setting", response_model=FundMovesSetting, tags=["portfolio"])
def put_fund_moves_setting(body: FundMovesSetting, request: Request, conn: DbDep) -> FundMovesSetting:
    """Whether tax-saving money is moved out as it unlocks. On until the person says otherwise."""
    require_full_session(request, conn, get_config(request))
    set_elss_moves_out(conn, body.elss_out)
    return body


class IncomeBody(BaseModel):
    kind: Literal["unknown", "above", "amount"] = Field(
        description="`above`: well over the rebate line. `amount`: `amount` rupees. `unknown` forgets what was said."
    )
    amount: str | None = Field(default=None, max_length=20)
    next_amount: str | None = Field(
        default=None, max_length=20, description="Rupees a year from the next 1 April. None or empty: the same as this year."
    )


@router.put("/api/fund-moves/income/{pan_id}", response_model=IncomeBody, tags=["portfolio"])
def put_fund_moves_income(pan_id: str, body: IncomeBody, request: Request, conn: DbDep) -> IncomeBody:
    """A person's income besides these gains, this year and from 1 April, to see whether a tax-free gain costs them the rebate."""
    require_full_session(request, conn, get_config(request))
    _scope_pan(conn, pan_id, required=True)
    try:
        said = checked_income(body.kind, body.amount, body.next_amount)
    except FundChoiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    set_income(conn, pan_id, said)
    return IncomeBody(kind=said.kind, amount=_rupees(said.amount), next_amount=_rupees(said.next_amount))  # type: ignore[arg-type]
