"""Equity funds that hold much the same shares, when each person's units can be sold, and the tax of moving them.

The groups come from the look-through's own measure of shares in common. The lock-in, the holding
period, the gains and the tax come from `core/tax`, through a trial sale of the units that are free
today. Which fund to keep is never worked out here: the person says (`core/bank/fund_choices.py`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal, localcontext
from itertools import combinations

from chavanni.core.analytics.fund_types import fund_type
from chavanni.core.analytics.lookthrough import (
    _disclosure_stale_limit,
    _latest_month_rows,
    _month_end,
    compute_look_through,
    overlap,
)
from chavanni.core.bank.fund_choices import FundChoice, Income
from chavanni.core.clock import add_months, indian_fy, today_ist
from chavanni.core.ledger.engine import (
    compute_holdings,
    fy_bounds,
    open_lot_tax_context,
    replay_lots,
    scheme_class_on,
)
from chavanni.core.ledger.models import (
    ZERO,
    Instrument,
    Ledger,
    LedgerEvent,
    OpenLot,
    ReplayResult,
)
from chavanni.core.rounding import to_paisa
from chavanni.core.tax.fund_class import EQUITY_ORIENTED, elss_status
from chavanni.core.tax.gains import (
    NPS_TAX_UNSUPPORTED,
    RealizedGainRow,
    _harvest_price,
    _net_same_rate_ltcg,
    _raw_groups,
    _set_off,
    left_out_gain_apart,
    realized_gains,
)
from chavanni.core.tax.rebate import (
    REBATE_INCOME_LIMIT,
    rebate_lost_to_gains,
    unused_basic_exemption,
)
from chavanni.core.tax.rules import equity_ltcg_exemption

# The types of `fund_types` that are funds of Indian shares.
EQUITY_FUND_TYPES = frozenset(
    {"index", "flexi_multi_cap", "large_cap", "large_mid_cap", "mid_cap", "small_cap", "value_focused", "elss", "thematic"}
)
# Funds join one group while they have this much of their money in the same shares, on average.
SAME_SHARES_PCT = Decimal("30")
ELSS_LOCK_MONTHS = 36
# More funds than this for one person, and the split over two years is made one fund at a time.
_EVERY_SPLIT_UP_TO = 12
REBATE_NOTE = (
    "Check with your CA: a tax-free gain still counts towards the "
    f"₹{REBATE_INCOME_LIMIT / 100000:.0f} lakh rebate line of the new regime."
)

NEXT_YEAR_NOTE = "Placed here because this year's tax isn't known"

NO_LIST = "No list of this fund's shares is loaded, so it can't be compared with the others."
_Raw = dict[tuple[str, Decimal | None], Decimal]


def is_equity_fund(ledger: Ledger, instrument_id: int) -> bool:
    """A mutual fund of Indian shares, by its AMFI type and its tax class."""
    if fund_type(ledger, instrument_id) not in EQUITY_FUND_TYPES:
        return False
    return scheme_class_on(ledger, instrument_id, ledger.as_of).basis == EQUITY_ORIENTED


def fund_key(inst: Instrument) -> str:
    """What names a fund in a saved choice: its ISIN, which a rebuild keeps."""
    if inst.isin:
        return inst.isin.strip().upper()
    return f"amfi-{inst.amfi_code}" if inst.amfi_code and inst.amfi_code.isdigit() else f"id-{inst.id}"


def _is_elss(inst: Instrument) -> bool | None:
    return elss_status(
        kind=inst.kind, name=inst.name, category=inst.category, sub_category=inst.sub_category,
        ticker=inst.ticker, isin=inst.isin,
    )


# --- Groups ----------------------------------------------------------------------------------


def group_by_shares(
    funds: Sequence[int], common: Mapping[tuple[int, int], Decimal], cut: Decimal = SAME_SHARES_PCT
) -> list[list[int]]:
    """Average-linkage groups: the two groups with the most in common join, until none has `cut`.

    `common` has a pair of funds once, the smaller first. A fund in no pair has no list of shares
    and stays a group of its own.
    """
    listed = {i for pair in common for i in pair}
    groups = [[i] for i in funds if i in listed]

    def between(a: list[int], b: list[int]) -> Decimal:
        pairs = [common.get((min(x, y), max(x, y)), ZERO) for x in a for y in b]
        return sum(pairs, ZERO) / len(pairs)

    while len(groups) > 1:
        most, i, j = max(
            ((between(groups[i], groups[j]), i, j) for i, j in combinations(range(len(groups)), 2)),
            key=lambda found: (found[0], -found[1], -found[2]),
        )
        if most < cut:
            break
        groups[i] += groups.pop(j)
    return [sorted(g) for g in groups] + [[i] for i in funds if i not in listed]


# --- What comes back --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Wait:
    """Units that can't be sold yet, or would be taxed as short-term."""

    reason: str  # lock | short
    first: date
    last: date
    value: Decimal


@dataclass(frozen=True, slots=True)
class MovePart:
    """One person's units of one fund."""

    pan: str
    value: Decimal | None
    # Unlocked and long-term today. None with `missing`.
    free_value: Decimal | None
    gain: Decimal | None  # on the free units
    waits: tuple[Wait, ...]
    missing: str | None  # why a figure above isn't known
    # stays | this_year | next_year, for the free units. None when there are none, or while the fund
    # may yet be the one kept.
    when: str | None = None


@dataclass(frozen=True, slots=True)
class MoveFund:
    instrument_id: int
    key: str
    name: str
    value: Decimal | None  # of the people in view
    gain: Decimal | None  # not realised, on every unit in view
    lock_in: bool | None
    cost_pct: Decimal | None
    cost_a_year: Decimal | None
    in_common_pct: Decimal | None  # with the other funds of its group, on average
    shares_month: str | None
    shares_old: bool
    can_keep: bool  # may be chosen as the fund to keep
    parts: tuple[MovePart, ...]


@dataclass(frozen=True, slots=True)
class MoveGroup:
    key: str
    facts: str  # the name the facts give it
    label: str  # the person's own name for it, or empty
    funds: tuple[MoveFund, ...]  # every fund of the family in it, by name
    in_common_pct: Decimal | None
    note: str | None
    keep: str | None  # fund | new | all | None; a fund alone in its group stays, unless its money is to leave
    to_fund: int | None
    to_name: str | None
    can_keep_all: bool
    # Funds of other groups that may be chosen too, where no fund of this one can be kept: those without a lock-in.
    other_funds: tuple[int, ...] = ()
    value: Decimal | None = None
    free_value: Decimal | None = None


@dataclass(frozen=True, slots=True)
class StepFund:
    instrument_id: int
    name: str
    to_name: str | None
    value: Decimal
    gain: Decimal | None
    first: date | None = None
    last: date | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class StepPerson:
    pan: str
    funds: tuple[StepFund, ...]
    value: Decimal
    gain: Decimal | None
    tax: Decimal | None
    missing: str | None = None
    # Of the loss already realised this year: what these sales use up, which then isn't carried forward.
    loss_used: Decimal = ZERO
    # unknown | above | amount: what the person said of their other income, which decides the next figure.
    income: str = "unknown"
    # More income tax because these gains take total income over the rebate line. None unless an amount was given.
    rebate_tax: Decimal | None = None
    # Why the sales are in this year, where that needs saying.
    note: str | None = None


@dataclass(frozen=True, slots=True)
class Step:
    when: str  # this_year | next_year | later | unknown
    people: tuple[StepPerson, ...]


@dataclass(frozen=True, slots=True)
class LossKept:
    """A person's realised loss of this year that sales this year would use up before the free limit."""

    pan: str
    loss: Decimal
    used: Decimal  # by the sales placed in this year
    used_at_once: Decimal  # if everything free were sold this year


@dataclass(frozen=True, slots=True)
class MovesReport:
    today: date
    year_end: date
    next_year_start: date
    elss_out: bool
    groups: tuple[MoveGroup, ...]
    funds_now: int
    funds_after: int | None  # None while a group waits for a choice
    to_choose: int
    moving_value: Decimal  # free units of the funds that move, known ones
    # The next three leave out the people in `not_known`. None when nobody's tax is known. The tax is
    # that on the gains, and the income tax that comes back where a person gave an income near the rebate line.
    no_tax_value: Decimal | None
    tax_at_once: Decimal | None
    tax_split: Decimal | None
    not_known: tuple[tuple[str, str], ...]  # (PAN, why that person's tax isn't known)
    # People with a gain that moves who haven't said what their other income is: the rebate line isn't checked for them.
    line_unchecked: tuple[str, ...]
    incomes: tuple[tuple[str, Income], ...]  # of everyone in view who holds one of these funds
    rebate_line: Decimal
    losses: tuple[LossKept, ...]
    steps: tuple[Step, ...]
    free_limit: Decimal
    rebate_note: str = REBATE_NOTE
    same_shares_pct: Decimal = SAME_SHARES_PCT
    any_list: bool = True


# --- Units, locks and gains -------------------------------------------------------------------


@dataclass(slots=True)
class _Held:
    """One person's units of one fund, over every folio."""

    pan: str
    instrument_id: int
    value: Decimal = ZERO
    free_value: Decimal = ZERO
    gain: Decimal = ZERO
    raw: _Raw = field(default_factory=dict)
    waits: dict[str, list[tuple[date, Decimal]]] = field(default_factory=lambda: defaultdict(list))
    missing: str | None = None

    def part(self, when: str | None) -> MovePart:
        known = self.missing is None
        return MovePart(
            pan=self.pan,
            value=to_paisa(self.value) if known or self.value else None,
            free_value=to_paisa(self.free_value) if known else None,
            gain=to_paisa(self.gain) if known else None,
            waits=tuple(
                Wait(reason, min(d for d, _v in found), max(d for d, _v in found), to_paisa(sum((v for _d, v in found), ZERO)))
                for reason, found in sorted(self.waits.items())
            ),
            missing=self.missing,
            when=when if when == "stays" or (known and self.free_value > ZERO) else None,
        )


def _trial_sale(lot: OpenLot, units: Decimal, price: Decimal, day: date, event_id: int) -> LedgerEvent:
    return LedgerEvent(
        id=event_id, event_type="SELL", account_id=lot.account_id, instrument_id=lot.instrument_id,
        trade_date=day, settle_date=None, quantity=units, price=price, amount=to_paisa(units * price),
        fees=ZERO, currency="INR", related_event_id=None, source_kind="manual", import_file_id=None,
        dedup_key=f"fund-move-{event_id}", occurrence_index=0, detail={},
    )


_Sales = dict[int, tuple[tuple[str, int], Decimal]]


def _held_units(
    ledger: Ledger, rep: ReplayResult, funds: set[int], today: date
) -> tuple[dict[tuple[str, int], _Held], _Sales, list[LedgerEvent]]:
    """Each person's units of each fund, what waits, and a trial sale of the rest per folio."""
    by_folio: dict[tuple[int, int], list[OpenLot]] = defaultdict(list)
    for lot in rep.open_lots:
        if lot.owner_pan and lot.instrument_id in funds and lot.remaining_units > ZERO:
            by_folio[(lot.account_id, lot.instrument_id)].append(lot)
    held: dict[tuple[str, int], _Held] = {}
    sales: _Sales = {}
    events: list[LedgerEvent] = []
    next_id = max((ev.id for ev in ledger.events), default=0) + 1
    for (account_id, instrument_id), lots in sorted(by_folio.items()):
        pan = str(lots[0].owner_pan)
        mine = held.setdefault((pan, instrument_id), _Held(pan, instrument_id))
        price, _code, why = _harvest_price(ledger, instrument_id, today, account_id)
        if price is None:
            mine.missing = mine.missing or why or "The price isn't known."
            continue
        mine.value += sum((lot.remaining_units for lot in lots), ZERO) * price.price
        elss = _is_elss(ledger.instruments[instrument_id])
        if elss is None:
            mine.missing = mine.missing or "It isn't known whether this is a tax-saving (ELSS) fund with a lock-in."
            continue
        free = ZERO
        blocked = False
        for lot in lots:
            worth = lot.remaining_units * price.price
            if not lot.acquired_known or not lot.cost_known:
                what = "cost" if lot.acquired_known else "purchase date"
                mine.missing = mine.missing or f"The {what} of some units isn't on record."
                break
            decision, _note, _cls = open_lot_tax_context(ledger, lot, price=price.price, on_date=today)
            if decision is None:
                mine.missing = mine.missing or "The tax class of this fund isn't settled, so the holding period isn't known."
                break
            unlock = add_months(lot.acq_date, ELSS_LOCK_MONTHS) if elss else today
            if today < unlock:
                mine.waits["lock"].append((unlock, worth))
                blocked = True
            elif decision.term == "STCG":
                # Long-term from the day after the holding period, as the alerts count it.
                mine.waits["short"].append(
                    (today + timedelta(days=decision.ltcg_threshold_days + 1 - decision.holding_days), worth)
                )
                blocked = True
            elif blocked:
                # Older units are sold first, so these can't go before the ones that wait.
                mine.waits["lock" if mine.waits["lock"] else "short"].append((today, worth))
            else:
                free += lot.remaining_units
        if mine.missing is None and free > ZERO:
            mine.free_value += free * price.price
            sales[next_id] = ((pan, instrument_id), free)
            events.append(_trial_sale(lots[0], free, price.price, today, next_id))
            next_id += 1
    return held, sales, events


@dataclass(frozen=True, slots=True)
class _YearBefore:
    """What a person has already realised this tax year, and the room each of the two years has."""

    raw: _Raw
    # The s.112A limit of each year, and with an income given, the basic exemption it leaves unused.
    limit: Decimal
    next_limit: Decimal
    missing: str | None
    fy: str = ""
    next_fy: str = ""
    income: Income = Income()
    # The gain in this year's sales that the totals leave out, when it is known and can't be an equity
    # gain or a loss (`left_out_gain_apart`). None when there are none, or they could be anything.
    left_out: Decimal | None = None

    def rebate_lost(self, moved: Sequence[_Held], *, this_year: bool) -> Decimal | None:
        """More tax on the person's other income of that year, as these gains join total income."""
        said = self.income if this_year else self.income.next_year()
        if said.kind != "amount" or said.amount is None:
            return None
        before = sum(self.raw.values(), ZERO) + (self.left_out or ZERO) if this_year else ZERO
        after = before + sum((amount for h in moved for amount in h.raw.values()), ZERO)
        return rebate_lost_to_gains(said.amount, before, after, self.fy if this_year else self.next_fy)

    def left_out_changes_nothing(self, moving: Sequence[_Held]) -> bool:
        """Whether this year's tax of selling any of `moving` is the same whatever the sales left out are.

        By `_set_off`: a gain outside s.112A takes none of the free limit, and meets an equity gain
        only through a loss, which goes against the lowest-taxed gain first. So the gain must be known,
        and no loss may be among this year's results or these funds. With an income given, the gain
        also counts towards the rebate line, where its class would decide the tax: then only while
        everything together stays under the line.
        """
        if self.left_out is None:
            return False
        results = [*self.raw.values(), *(amount for h in moving for amount in h.raw.values())]
        if any(amount < ZERO for amount in results):
            return False
        if self.income.kind == "amount" and self.income.amount is not None:
            return self.income.amount + self.left_out + sum(results, ZERO) <= REBATE_INCOME_LIMIT
        return True


def _limit(ledger: Ledger, pan: str, fy: str, said: Income, gains_besides: Decimal) -> Decimal:
    """The s.112A limit, and the basic exemption that an income the person gave leaves unused.

    `gains_besides` are the year's other gains, which use the basic exemption before an equity gain does.
    Not for a person who said they weren't resident that year.
    """
    limit = equity_ltcg_exemption(fy)
    if said.kind != "amount" or said.amount is None or ledger.tax_residency.get((pan, fy)) is False:
        return limit
    return limit + unused_basic_exemption(said.amount + gains_besides, fy)


def _gains_of_trial_sales(
    ledger: Ledger, held: dict[tuple[str, int], _Held], sales: _Sales, events: list[LedgerEvent], today: date,
    incomes: Mapping[str, Income],
) -> dict[str, _YearBefore]:
    """Fill in each holding's gain from the app's own tax calculation of its trial sale."""
    fy = indian_fy(today)
    next_fy = indian_fy(fy_bounds(fy)[1] + timedelta(days=1))
    draft = replace(ledger, events=[*ledger.events, *events], memo=dict(ledger.memo))
    rep = replay_lots(draft, as_of=today)
    before: dict[str, _YearBefore] = {}
    for pan in sorted({pan for pan, _fund in held}):
        report = realized_gains(draft, fy, pan, replay=rep)
        own: list[RealizedGainRow] = []
        by_sale: dict[int, list[RealizedGainRow]] = defaultdict(list)
        for row in report.rows:
            (by_sale[row.sell_event_id] if row.sell_event_id in sales else own).append(row)
        for event_id, (key, units) in sales.items():
            if key[0] != pan:
                continue
            rows = by_sale.get(event_id, [])
            mine = held[key]
            if abs(sum((r.units for r in rows), ZERO) - units) > Decimal("0.0001") or any(r.unsupported for r in rows):
                mine.missing = mine.missing or "The gain on these units can't be worked out from what is on record."
                continue
            mine.gain += sum((r.gain for r in rows), ZERO)
            for group, amount in _raw_groups(rows).items():
                mine.raw[group] = mine.raw.get(group, ZERO) + amount
        missing = left_out = None
        if not report.totals_complete:
            left_out = left_out_gain_apart(report.incomplete_rows)
            by_hand = all(r.left_by_hand for r in report.incomplete_rows if NPS_TAX_UNSUPPORTED not in r.reasons)
            missing = f"{report.excluded_sales_count} of this year's sales " + (
                "are left for you to work out, and with them a loss or the rebate line could change this tax."
                if by_hand
                else "have no cost or date on record, so the tax-free room left this year isn't known."
            )
        raw = dict(_raw_groups(own))
        said = incomes.get(pan, Income())
        besides = sum((amount for (bucket, _rate), amount in raw.items() if bucket != "112A" and amount > ZERO), ZERO)
        before[pan] = _YearBefore(
            raw, _limit(ledger, pan, fy, said, besides + (left_out or ZERO)), _limit(ledger, pan, next_fy, said.next_year(), ZERO),
            missing, fy, next_fy, said, left_out,
        )
    return before


# --- The split over two tax years -------------------------------------------------------------


def _set_off_of(limit: Decimal, *raws: Mapping[tuple[str, Decimal | None], Decimal]) -> tuple[Decimal, Decimal]:
    """The app's own estimated tax of these results together, and the loss no gain absorbed."""
    out: _Raw = defaultdict(Decimal)
    for raw in raws:
        for group, amount in raw.items():
            out[group] += amount
    so = _set_off(_net_same_rate_ltcg(out), limit)
    tax = to_paisa(so.tax_111a) + to_paisa(so.tax_112a) + to_paisa(so.tax_112)
    return tax, so.short_loss_left + so.long_loss_left


@dataclass(frozen=True, slots=True)
class _Split:
    this_year: tuple[_Held, ...]
    next_year: tuple[_Held, ...]
    tax_this: Decimal
    tax_next: Decimal
    tax_at_once: Decimal
    no_tax_value: Decimal
    # Of the three before: more income tax as the rebate goes. None unless the person gave their income.
    rebate_this: Decimal | None
    rebate_next: Decimal | None
    loss: Decimal  # realised this year and still unused
    loss_used: Decimal
    loss_used_at_once: Decimal


def split_over_two_years(moving: Sequence[_Held], year: _YearBefore) -> _Split:
    """Whole funds before and after the year's end, so that the tax of both years is least.

    The tax is that on the gains, and the income tax that comes back where they take an income the
    person gave over the rebate line.

    Of the splits with the same tax, the one that uses up the least of a loss already realised this
    year (a loss is set off before the free limit, and what a tax-free gain absorbs is not carried
    forward), then the one that moves the most money this year. The tax is the app's own estimate,
    with what the person has already realised this year counted first.
    """
    base_tax, base_loss = _set_off_of(year.limit, year.raw)

    def this_year(chosen: Sequence[_Held]) -> tuple[Decimal, Decimal]:
        tax, loss = _set_off_of(year.limit, year.raw, *(h.raw for h in chosen))
        return tax - base_tax + (year.rebate_lost(chosen, this_year=True) or ZERO), max(ZERO, base_loss - loss)

    def next_year(chosen: Sequence[_Held]) -> Decimal:
        return _set_off_of(year.next_limit, *(h.raw for h in chosen))[0] + (year.rebate_lost(chosen, this_year=False) or ZERO)

    def value(chosen: Sequence[_Held]) -> Decimal:
        return sum((h.free_value for h in chosen), ZERO)

    def without_tax(chosen: Sequence[_Held], tax: Callable[[Sequence[_Held]], Decimal]) -> list[_Held]:
        kept: list[_Held] = []
        for h in sorted(chosen, key=lambda h: (-h.free_value, h.instrument_id)):
            if tax([*kept, h]) <= ZERO:
                kept.append(h)
        return kept

    order = sorted(moving, key=lambda h: (-h.gain, h.instrument_id))
    small = len(order) <= _EVERY_SPLIT_UP_TO
    # While this year's tax isn't known, what next year taxes at nil waits for it: the most money that can.
    waits: list[_Held] = []
    if year.missing is not None:
        waits = without_tax(order, next_year)
        for mask in range(1 << len(order)) if small else ():
            tried = [h for n, h in enumerate(order) if mask >> n & 1]
            if value(tried) > value(waits) and next_year(tried) <= ZERO:
                waits = tried
    open_ = [h for h in order if h not in waits]
    best: tuple[Decimal, Decimal, Decimal, int] | None = None
    now: list[_Held] = []
    if small:
        for mask in range(1 << len(open_)):
            first = [h for n, h in enumerate(open_) if mask >> n & 1]
            rest = [*waits, *(h for n, h in enumerate(open_) if not mask >> n & 1)]
            tax, used = this_year(first)
            found = (tax + next_year(rest), used, -value(first), mask)
            if best is None or found < best:
                best, now = found, first
    else:
        for h in open_:
            if this_year([*now, h]) <= this_year(now):
                now.append(h)
    later = [h for h in order if h not in now]

    def free_of_tax(chosen: list[_Held], tax: Callable[[Sequence[_Held]], Decimal]) -> Decimal:
        return value(without_tax(chosen, tax))

    at_once = this_year(order)
    return _Split(
        tuple(now), tuple(later), this_year(now)[0], next_year(later), at_once[0],
        free_of_tax(now, lambda chosen: this_year(chosen)[0]) + free_of_tax(later, next_year),
        year.rebate_lost(now, this_year=True), year.rebate_lost(later, this_year=False),
        base_loss, this_year(now)[1], at_once[1],
    )


# --- The report -------------------------------------------------------------------------------


def _shares_in_common(ledger: Ledger, funds: Sequence[int]) -> tuple[dict[tuple[int, int], Decimal], dict[int, str]]:
    """Shares in common of each pair with a list of shares, by the look-through's formula, and each list's month."""
    rows = {i: _latest_month_rows(ledger.mf_holdings.get(i, []), as_of=ledger.as_of) for i in funds}
    listed = sorted(i for i in funds if rows[i] and overlap(rows[i], rows[i])[0] > ZERO)
    common = {(a, b): overlap(rows[a], rows[b])[0] for a, b in combinations(listed, 2)}
    if len(listed) == 1:
        common[(listed[0], listed[0])] = ZERO
    return common, {i: rows[i][0].month for i in listed}


def _facts(count: int, listed: bool) -> str:
    if not listed:
        return "No list of shares"
    return f"{count} funds with many of the same shares" if count > 1 else "One fund, unlike the others"


def fund_moves(
    ledger: Ledger,
    choices: Mapping[str, FundChoice],
    *,
    elss_out: bool = True,
    incomes: Mapping[str, Income] | None = None,
    pan: str | None = None,
    replay: ReplayResult | None = None,
    staleness_days: Mapping[str, int] | None = None,
) -> MovesReport:
    """The picture for the people in view. The groups and the choices are the family's.

    With `elss_out`, money in a tax-saving (ELSS) fund leaves as it unlocks: such a fund can't be
    the one kept, and one alone in its group needs a fund to go to as well.
    """
    with localcontext() as ctx:
        ctx.prec = 60
        return _fund_moves(ledger, choices, elss_out, incomes or {}, pan, replay, staleness_days)


def _fund_moves(
    ledger: Ledger,
    choices: Mapping[str, FundChoice],
    elss_out: bool,
    incomes: Mapping[str, Income],
    pan: str | None,
    replay: ReplayResult | None,
    staleness_days: Mapping[str, int] | None,
) -> MovesReport:
    today = today_ist()
    rep = replay if replay is not None and ledger.as_of == today else replay_lots(ledger, as_of=today)
    gain_of = {
        h.instrument_id: h.unrealized_gain
        for h in compute_holdings(ledger, rep, pan=pan, bucket="mutual_funds")
    }
    funds = sorted(
        h.instrument_id
        for h in compute_holdings(ledger, rep, bucket="mutual_funds")
        if is_equity_fund(ledger, h.instrument_id)
    )
    held, sales, events = _held_units(ledger, rep, set(funds), today)
    before = _gains_of_trial_sales(ledger, held, sales, events, today, incomes)
    common, months = _shares_in_common(ledger, funds)
    costs = {
        row.instrument_id: row.ter
        for row in compute_look_through(ledger, bucket="mutual_funds", replay=rep, staleness_days=staleness_days).plan_audit
    }
    old_after = _disclosure_stale_limit(staleness_days)
    key_of = {i: fund_key(ledger.instruments[i]) for i in funds}
    by_key = {key: i for i, key in key_of.items()}
    leaves = {i for i in funds if elss_out and _is_elss(ledger.instruments[i])}
    in_view = [p for p in sorted(ledger.pans) if pan is None or p == pan]

    # Which funds move, and where to.
    moving: dict[str, list[_Held]] = defaultdict(list)
    when_of: dict[tuple[str, int], str] = {}
    drafts: list[tuple[MoveGroup, list[int]]] = []
    for members in group_by_shares(funds, common):
        key = min(key_of[i] for i in members)
        said = choices.get(key, FundChoice())
        staying = [i for i in members if i not in leaves]
        others = tuple(i for i in funds if elss_out and i not in leaves and i not in members)
        kept = by_key.get(said.fund or "") if said.keep == "fund" else None
        if kept is not None and kept not in staying and kept not in others:
            kept = None
        keep = said.keep
        if keep == "fund" and kept is None or keep == "all" and len(staying) < len(members):
            keep = None
        if len(members) == 1 and staying:
            keep, kept = "fund", members[0]
        stays = set(members) if keep == "all" else {kept} if kept is not None else set()
        for i in members:
            for person in ledger.pans:
                if (person, i) in held:
                    if i in stays:
                        when_of[(person, i)] = "stays"
                    elif (keep is not None or i in leaves) and held[(person, i)].missing is None and held[(person, i)].free_value > ZERO:
                        # Until a fund is chosen, only money that leaves whatever the choice counts as moving.
                        moving[person].append(held[(person, i)])
        listed = members[0] in months
        pairs = [common[pair] for pair in combinations(members, 2)]
        drafts.append(
            (
                MoveGroup(
                    key=key,
                    facts=_facts(len(members), listed),
                    label=said.label,
                    funds=(),
                    in_common_pct=(sum(pairs, ZERO) / len(pairs)).quantize(Decimal("0.1")) if pairs else None,
                    note=None if listed else NO_LIST,
                    keep=keep,
                    to_fund=kept if keep == "fund" else None,
                    to_name=(
                        ledger.instruments[kept].name if keep == "fund" and kept is not None
                        else said.new_name if keep == "new" else None
                    ),
                    can_keep_all=len(members) > 1 and len(staying) == len(members),
                    other_funds=() if staying else others,
                ),
                members,
            )
        )

    for person, found in moving.items():
        if before[person].missing is not None and before[person].left_out_changes_nothing(found):
            before[person] = replace(before[person], missing=None)
    splits = {person: split_over_two_years(found, before[person]) for person, found in moving.items()}
    for person, split in splits.items():
        for h in split.this_year:
            when_of[(person, h.instrument_id)] = "this_year"
        for h in split.next_year:
            when_of[(person, h.instrument_id)] = "next_year"

    def money(values: Sequence[Decimal | None]) -> Decimal | None:
        known = [v for v in values if v is not None]
        return to_paisa(sum(known, ZERO)) if known else None

    groups: list[MoveGroup] = []
    for draft, members in drafts:
        shown: list[MoveFund] = []
        for i in members:
            parts = tuple(held[(p, i)].part(when_of.get((p, i))) for p in in_view if (p, i) in held)
            value = money([p.value for p in parts])
            with_others = [common[(min(i, o), max(i, o))] for o in members if o != i]
            inst = ledger.instruments[i]
            month_end = _month_end(months[i]) if i in months else None
            cost = costs.get(i)
            shown.append(
                MoveFund(
                    instrument_id=i,
                    key=key_of[i],
                    name=inst.name,
                    value=value,
                    gain=gain_of.get(i) if parts else None,
                    lock_in=_is_elss(inst),
                    cost_pct=cost,
                    cost_a_year=to_paisa(value * cost / 100) if value is not None and cost is not None else None,
                    in_common_pct=(sum(with_others, ZERO) / len(with_others)).quantize(Decimal("0.1")) if with_others else None,
                    shares_month=months.get(i),
                    shares_old=month_end is not None and (today - month_end).days > old_after,
                    can_keep=i not in leaves,
                    parts=parts,
                )
            )
        shown.sort(key=lambda f: (f.name.casefold(), f.instrument_id))
        groups.append(
            replace(
                draft,
                funds=tuple(shown),
                value=money([f.value for f in shown]),
                free_value=money([p.free_value for f in shown for p in f.parts]),
            )
        )
    groups = [g for g in groups if any(f.parts for f in g.funds)]
    groups.sort(key=lambda g: (-(g.value or ZERO), g.key))

    # Steps: what is free, by the year it moves in, and then what waits.
    group_of = {f.instrument_id: g for g in groups for f in g.funds}

    def step_fund(h: _Held, value: Decimal, gain: Decimal | None, **more: object) -> StepFund:
        return StepFund(
            instrument_id=h.instrument_id,
            name=ledger.instruments[h.instrument_id].name,
            to_name=group_of[h.instrument_id].to_name,
            value=to_paisa(value),
            gain=None if gain is None else to_paisa(gain),
            **more,  # type: ignore[arg-type]
        )

    def by_name(h: _Held) -> str:
        return ledger.instruments[h.instrument_id].name.casefold()

    steps: list[Step] = []
    known_split = {p: s for p, s in splits.items() if p in in_view}
    for when in ("this_year", "next_year"):
        people = []
        for person, split in known_split.items():
            chosen = split.this_year if when == "this_year" else split.next_year
            if not chosen:
                continue
            year = before[person]
            why = year.missing if when == "this_year" else None
            rebate = split.rebate_this if when == "this_year" else split.rebate_next
            waited = when == "next_year" and year.missing is not None and split.tax_next <= ZERO
            people.append(
                StepPerson(
                    pan=person,
                    funds=tuple(step_fund(h, h.free_value, h.gain) for h in sorted(chosen, key=by_name)),
                    value=to_paisa(sum((h.free_value for h in chosen), ZERO)),
                    gain=to_paisa(sum((h.gain for h in chosen), ZERO)),
                    tax=None if why else (split.tax_this if when == "this_year" else split.tax_next) - (rebate or ZERO),
                    missing=why,
                    loss_used=to_paisa(split.loss_used) if when == "this_year" and not why else ZERO,
                    income=year.income.kind if when == "this_year" else year.income.next_year().kind,
                    rebate_tax=rebate,
                    note=NEXT_YEAR_NOTE if waited else None,
                )
            )
        if people:
            steps.append(Step(when, tuple(people)))
    later: list[StepPerson] = []
    unknown: list[StepPerson] = []
    for person in in_view:
        waits: list[StepFund] = []
        blank: list[StepFund] = []
        for h in sorted((h for (owner, _i), h in held.items() if owner == person), key=by_name):
            if h.instrument_id not in group_of or when_of.get((person, h.instrument_id)) == "stays":
                continue
            if h.missing is not None:
                blank.append(step_fund(h, h.value, None, reason=h.missing))
            for reason, found in sorted(h.waits.items()):
                waits.append(
                    step_fund(
                        h, sum((v for _d, v in found), ZERO), None,
                        first=min(d for d, _v in found), last=max(d for d, _v in found), reason=reason,
                    )
                )
        for rows, into in ((waits, later), (blank, unknown)):
            if rows:
                into.append(StepPerson(person, tuple(rows), to_paisa(sum((r.value for r in rows), ZERO)), None, None))
    if later:
        steps.append(Step("later", tuple(later)))
    if unknown:
        steps.append(Step("unknown", tuple(unknown)))

    not_known = tuple((p, str(before[p].missing)) for p in known_split if before[p].missing)
    sure = [s for p, s in known_split.items() if not before[p].missing]
    has_tax = bool(sure) or not known_split
    after: set[object] | None = set()
    for g in groups:
        if g.keep is None:
            after = None
            break
        after |= (
            {f.instrument_id for f in g.funds if f.parts} if g.keep == "all"
            else {g.to_fund or f"new:{(g.to_name or '').casefold()}"}
        )
    year_end = fy_bounds(indian_fy(today))[1]
    return MovesReport(
        today=today,
        year_end=year_end,
        next_year_start=year_end + timedelta(days=1),
        elss_out=elss_out,
        groups=tuple(groups),
        funds_now=sum(1 for g in groups for f in g.funds if f.parts),
        funds_after=None if after is None else len(after),
        to_choose=sum(1 for g in groups if g.keep is None),
        moving_value=to_paisa(sum((h.free_value for p in known_split for h in moving[p]), ZERO)),
        no_tax_value=to_paisa(sum((s.no_tax_value for s in sure), ZERO)) if has_tax else None,
        tax_at_once=to_paisa(sum((s.tax_at_once for s in sure), ZERO)) if has_tax else None,
        tax_split=to_paisa(sum((s.tax_this + s.tax_next for s in sure), ZERO)) if has_tax else None,
        not_known=not_known,
        line_unchecked=tuple(
            p for p, s in known_split.items()
            if before[p].income.kind == "unknown" and any(h.gain > ZERO for h in s.this_year)
            or before[p].income.next_year().kind == "unknown" and any(h.gain > ZERO for h in s.next_year)
        ),
        incomes=tuple((p, before[p].income) for p in in_view if p in before),
        rebate_line=REBATE_INCOME_LIMIT,
        losses=tuple(
            LossKept(p, to_paisa(s.loss), to_paisa(s.loss_used), to_paisa(s.loss_used_at_once))
            for p, s in known_split.items()
            if not before[p].missing and s.loss_used_at_once > ZERO
        ),
        steps=tuple(steps),
        free_limit=equity_ltcg_exemption(indian_fy(today)),
        any_list=bool(months),
    )
