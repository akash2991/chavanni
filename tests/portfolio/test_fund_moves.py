"""Rebalance, on Mutual funds: the groups, what is free to move, and the tax of moving it.

All PANs, names and numbers here are made up.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core import clock
from chavanni.core.analytics.fund_moves import (
    MoveGroup,
    MovesReport,
    _set_off_of,
    fund_moves,
    group_by_shares,
)
from chavanni.core.bank.choices_file import (
    FUND_CHOICES,
    export_choices,
    read_choices,
    restore_choices,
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
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.tax.rebate import (
    rebate_lost_to_gains,
    tax_on_other_income,
    unused_basic_exemption,
)
from tests.support.app import client_for, fresh_db

ASHA = "ABCDE1234F"
RAVI = "FGHIJ5678K"
TODAY = date(2027, 1, 2)
NOW = "2027-01-02T00:00:00+00:00"
LARGE, INDEX, SAVER, SAVER_2, ALONE = "INF000A01012", "INF000A01020", "INF000A01038", "INF000A01046", "INF000A01053"
# Shares the made-up funds hold, and how much of each.
BANK, SOFTWARE, OIL, PHARMA = "INE040A01034", "INE009A01021", "INE002A01018", "INE467B01029"


@pytest.fixture(autouse=True)
def _pinned_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = datetime.combine(TODAY, datetime.min.time(), tzinfo=UTC).replace(hour=6)
    monkeypatch.setattr(clock, "now_utc", lambda: fixed)


class Family:
    """Asha and Ravi, with a folio each at one fund house."""

    def __init__(self, path: Path) -> None:
        self.cfg, self.conn = fresh_db(path)
        self.seq = 0
        self.folio: dict[str, int] = {}
        self.funds: dict[str, int] = {}
        with write_tx(self.conn):
            for pan, label in ((ASHA, "Asha"), (RAVI, "Ravi")):
                self.conn.execute(
                    "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, ?, ?, ?)",
                    (pan, label, int(pan == ASHA), NOW),
                )
                self.folio[pan] = self.conn.execute(
                    "INSERT INTO accounts (kind, institution, external_id, owner_pan, holding_pattern, status, created_at) "
                    "VALUES ('mf_folio', 'Sample AMC', ?, ?, 'single', 'active', ?)",
                    (f"F-{label}", pan, NOW),
                ).lastrowid

    def fund(self, isin: str, name: str, kind: str, price: str | None = "20", shares: dict[str, str] | None = None) -> None:
        with write_tx(self.conn):
            self.funds[isin] = self.conn.execute(
                "INSERT INTO instruments (kind, isin, name, category, sub_category, currency) "
                "VALUES ('mutual_fund', ?, ?, ?, ?, 'INR')",
                (isin, name, "Other Scheme" if kind == "Index Funds" else "Equity Scheme", kind),
            ).lastrowid
            if price is not None:
                self.conn.execute(
                    "INSERT INTO prices (instrument_id, as_of, source, price, prev_close, currency) "
                    "VALUES (?, ?, 'amfi', ?, NULL, 'INR')",
                    (self.funds[isin], TODAY.isoformat(), price),
                )
            for share, weight in (shares or {}).items():
                self.conn.execute(
                    "INSERT INTO mf_portfolio_holdings (scheme_id, month, holding_isin, holding_name, weight, "
                    "asset_type, sector, market_cap, is_hedged, source) VALUES (?, '2026-12', ?, ?, ?, 'equity', NULL, NULL, 0, 'test')",
                    (self.funds[isin], share, f"Share {share[-4:]}", weight),
                )

    def trade(self, who: str, isin: str, day: str, units: str, price: str, event_type: str = "BUY") -> None:
        self.seq += 1
        with write_tx(self.conn):
            self.conn.execute(
                "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, price, amount, "
                "fees, currency, source_kind, dedup_key, occurrence_index, detail, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, '0', 'INR', 'manual', ?, 0, '{}', ?)",
                (event_type, self.folio[who], self.funds[isin], day, units, price, str(Decimal(units) * Decimal(price)), f"k{self.seq}", NOW),
            )

    def other_asset(self, who: str, bought_at: str, sold_at: str) -> None:
        """100 units of something the app leaves to be worked out by hand, bought in 2021 and sold this year."""
        with write_tx(self.conn):
            self.funds["plot"] = self.conn.execute(
                "INSERT INTO instruments (kind, name, currency) VALUES ('custom', 'Sample Plot', 'INR')"
            ).lastrowid
        self.trade(who, "plot", "2021-06-01", "100", bought_at)
        self.trade(who, "plot", "2026-06-01", "100", sold_at, event_type="SELL")

    def moves(self, choices: dict[str, FundChoice] | None = None, **more: object) -> MovesReport:
        return fund_moves(load_ledger(self.conn), choices or {}, **more)  # type: ignore[arg-type]


@pytest.fixture
def family(tmp_path: Path) -> Family:
    """Two funds and a tax saver with many of the same shares, and one tax saver unlike them."""
    f = Family(tmp_path)
    f.fund(LARGE, "Sample Large Cap Fund - Direct Growth", "Large Cap Fund", shares={BANK: "50", SOFTWARE: "50"})
    f.fund(INDEX, "Sample Nifty 50 Index Fund - Direct Growth", "Index Funds", shares={BANK: "40", SOFTWARE: "40", OIL: "20"})
    f.fund(SAVER, "Sample ELSS Tax Saver Fund - Direct Growth", "ELSS", shares={BANK: "60", OIL: "40"})
    f.fund(SAVER_2, "Other ELSS Tax Saver Fund - Direct Growth", "ELSS", shares={PHARMA: "100"})
    f.trade(ASHA, LARGE, "2022-06-01", "1000", "10")
    f.trade(ASHA, INDEX, "2022-06-01", "1000", "10")
    # Two lots of the tax saver: one past its three years, one not.
    f.trade(ASHA, SAVER, "2022-06-01", "1000", "10")
    f.trade(ASHA, SAVER, "2025-02-10", "500", "16")
    f.trade(RAVI, SAVER_2, "2021-06-01", "10000", "10")
    return f


def names(report: MovesReport) -> list[list[str]]:
    return [[f.name.split(" - ")[0] for f in g.funds] for g in report.groups]


def big(report: MovesReport) -> MoveGroup:
    """The three funds with many of the same shares. The groups come largest first."""
    return next(g for g in report.groups if len(g.funds) == 3)


def test_funds_join_while_their_average_overlap_stays_over_the_line() -> None:
    assert group_by_shares([1, 2, 3], {(1, 2): Decimal(60), (2, 3): Decimal(40), (1, 3): Decimal(10)}) == [[1, 2], [3]]
    assert group_by_shares([1, 2, 3], {(1, 2): Decimal(60), (2, 3): Decimal(40), (1, 3): Decimal(30)}) == [[1, 2, 3]]
    # Nothing is known of the third fund's shares.
    assert group_by_shares([1, 2, 3], {(1, 2): Decimal(60)}) == [[1, 2], [3]]


def test_the_groups_are_named_by_what_is_known(family: Family) -> None:
    family.fund(ALONE, "Sample Flexi Cap Fund - Direct Growth", "Flexi Cap Fund")
    family.trade(RAVI, ALONE, "2022-06-01", "100", "10")
    report = family.moves()
    assert report.funds_now == 5
    assert names(report) == [
        ["Other ELSS Tax Saver Fund"],
        ["Sample ELSS Tax Saver Fund", "Sample Large Cap Fund", "Sample Nifty 50 Index Fund"],
        ["Sample Flexi Cap Fund"],
    ]
    saver, together, alone = report.groups
    assert together.facts == "3 funds with many of the same shares"
    assert together.value == Decimal("70000.00")
    assert together.in_common_pct is not None and together.in_common_pct > 30
    assert (saver.note, alone.note) == (None, "No list of this fund's shares is loaded, so it can't be compared with the others.")
    assert [f.in_common_pct for f in alone.funds] == [None]


def test_tax_saving_money_leaves_as_each_lot_turns_three(family: Family) -> None:
    together = big(family.moves())
    saver = together.funds[0]
    # It can't be the fund to keep, and the group can't be kept whole.
    assert (saver.lock_in, saver.can_keep, together.can_keep_all) == (True, False, False)
    part = saver.parts[0]
    assert (part.value, part.free_value, part.gain) == (Decimal("30000.00"), Decimal("20000.00"), Decimal("10000.00"))
    assert [(w.reason, w.first, w.value) for w in part.waits] == [("lock", date(2028, 2, 10), Decimal("10000.00"))]
    # The other two can be kept, and don't move until one is chosen.
    assert [(f.can_keep, f.parts[0].when) for f in together.funds[1:]] == [(True, None), (True, None)]
    assert {s.when for s in family.moves().steps} == {"this_year", "later"}

    # A choice of the tax saver is not taken.
    assert big(family.moves({together.key: FundChoice("fund", SAVER)})).keep is None
    kept = family.moves({together.key: FundChoice("fund", INDEX)})
    assert (big(kept).to_name, kept.funds_after) == ("Sample Nifty 50 Index Fund - Direct Growth", None)
    assert kept.to_choose == 1  # Ravi's tax saver has nowhere to go yet

    # With the setting off a tax saver is a fund like the others, and one alone stays.
    off = family.moves(elss_out=False)
    assert (big(off).can_keep_all, big(off).funds[0].can_keep, off.groups[0].keep) == (True, True, "fund")
    assert off.moving_value == 0


def test_a_person_sees_only_their_own_money(family: Family) -> None:
    report = family.moves(pan=RAVI)
    assert [p.pan for g in report.groups for f in g.funds for p in f.parts] == [RAVI]
    # The groups are the family's, so the choice is the same on every person's page.
    assert [g.key for g in report.groups] == [family.moves().groups[0].key]


def test_whole_funds_are_split_over_two_years_to_stay_under_the_limit(family: Family) -> None:
    family.fund(ALONE, "Third ELSS Tax Saver Fund - Direct Growth", "ELSS", shares={PHARMA: "100"})
    family.trade(RAVI, ALONE, "2021-06-01", "10000", "10")
    report = family.moves(pan=RAVI)
    # A gain of 1,00,000 in each fund: together 75,000 over the limit, at 12.5%.
    assert (report.tax_at_once, report.tax_split) == (Decimal("9375.00"), Decimal("0.00"))
    assert report.no_tax_value == report.moving_value == Decimal("400000.00")
    assert [(s.when, [f.name[:5] for p in s.people for f in p.funds], s.people[0].tax) for s in report.steps] == [
        ("this_year", ["Other"], Decimal("0.00")), ("next_year", ["Third"], Decimal("0.00")),
    ]
    # Nothing is said of Ravi's income, so the rebate line isn't checked.
    assert report.line_unchecked == (RAVI,)
    assert {p.income for s in report.steps for p in s.people} == {"unknown"}


def test_a_gain_already_made_this_year_uses_up_the_limit(family: Family) -> None:
    # Ravi sold 8,000 units of another fund in June, with a gain of 80,000.
    family.fund(ALONE, "Sample Flexi Cap Fund - Direct Growth", "Flexi Cap Fund", shares={OIL: "100"})
    family.trade(RAVI, ALONE, "2021-06-01", "8000", "10")
    family.trade(RAVI, ALONE, "2026-06-01", "8000", "20", event_type="SELL")
    report = family.moves(pan=RAVI)
    # 80,000 and 1,00,000 make 55,000 over the limit this year, so the fund waits for April.
    assert report.tax_at_once == Decimal("6875.00")
    assert [(s.when, s.people[0].tax) for s in report.steps] == [("next_year", Decimal("0.00"))]


def test_a_loss_of_the_year_is_not_used_up_before_the_limit(family: Family) -> None:
    family.fund(ALONE, "Sample Flexi Cap Fund - Direct Growth", "Flexi Cap Fund", shares={OIL: "100"})
    family.trade(RAVI, ALONE, "2021-06-01", "4000", "20")
    family.trade(RAVI, ALONE, "2026-06-01", "4000", "10", event_type="SELL")
    report = family.moves(pan=RAVI)
    assert [(x.pan, x.loss, x.used, x.used_at_once) for x in report.losses] == [
        (RAVI, Decimal("40000.00"), Decimal("0.00"), Decimal("40000.00"))
    ]
    assert [s.when for s in report.steps] == ["next_year"]


def test_what_is_not_known_is_said_and_never_a_zero(family: Family) -> None:
    # A fund without a price, and a sale this year of units whose purchase isn't on record.
    family.fund(ALONE, "Third ELSS Tax Saver Fund - Direct Growth", "ELSS", price=None, shares={PHARMA: "100"})
    family.trade(ASHA, ALONE, "2021-06-01", "100", "10")
    family.trade(RAVI, LARGE, "2026-06-01", "10", "20", event_type="SELL")
    report = family.moves()
    blind = next(f for g in report.groups for f in g.funds if f.name.startswith("Third"))
    assert (blind.value, blind.parts[0].value, blind.parts[0].free_value) == (None, None, None)
    assert blind.parts[0].missing
    assert [pan for pan, _why in report.not_known] == [RAVI]
    assert "unknown" in {s.when for s in report.steps}
    # Ravi's gain of 1,00,000 is inside next year's limit whatever this year holds, so it waits for April.
    ravi = [(s.when, p.tax, p.note) for s in report.steps for p in s.people if p.pan == RAVI]
    assert ravi == [("next_year", Decimal("0.00"), "Placed here because this year's tax isn't known")]

    # A second such fund doesn't fit in next year's limit too: its tax this year stays unknown.
    family.fund(INDEX[:-1] + "9", "Third Flexi Cap Fund - Direct Growth", "ELSS", shares={PHARMA: "100"})
    family.trade(RAVI, INDEX[:-1] + "9", "2021-06-01", "10000", "10")
    both = {s.when: p for s in family.moves(pan=RAVI).steps for p in s.people}
    assert (both["this_year"].tax, both["next_year"].tax) == (None, Decimal("0.00"))
    assert both["this_year"].missing and both["this_year"].note is None


def test_a_sale_worked_out_by_hand_blocks_the_tax_only_where_it_could_change_it(family: Family) -> None:
    # A gain of 50,000 outside s.112A: it takes none of the limit, and with no loss about it meets no other gain.
    family.other_asset(RAVI, "1000", "1500")
    report = family.moves(pan=RAVI)
    assert report.not_known == ()
    assert [(s.when, s.people[0].tax, s.people[0].note) for s in report.steps] == [("this_year", Decimal("0.00"), None)]
    # With an income given it counts towards the rebate line: known while all of it stays under the line.
    under = family.moves(pan=RAVI, incomes={RAVI: Income("amount", Decimal(1000000))})
    assert (under.not_known, under.steps[0].people[0].rebate_tax) == ((), Decimal(0))
    over = family.moves(pan=RAVI, incomes={RAVI: Income("amount", Decimal(1100000))})
    assert [pan for pan, _why in over.not_known] == [RAVI]


def test_by_the_set_off_a_gain_outside_112a_changes_an_equity_gains_tax_only_through_a_loss() -> None:
    limit, rate = Decimal(125000), Decimal("12.5")
    short: tuple[str, Decimal | None] = ("111A", Decimal(20))

    def tax_of_selling(sold: Decimal, *others: dict[tuple[str, Decimal | None], Decimal]) -> Decimal:
        return _set_off_of(limit, *others, {("112A", rate): sold})[0] - _set_off_of(limit, *others)[0]

    for left_out in (("112", rate), ("SLAB", None), short):
        hidden = {left_out: Decimal(70000)}
        for own in ({}, {("112A", rate): Decimal(90000)}, {short: Decimal(50000), ("112", rate): Decimal(10000)}):
            for sold in (Decimal(0), Decimal(100000), Decimal(400000)):
                assert tax_of_selling(sold, own, hidden) == tax_of_selling(sold, own)
    # A loss of the year would go to the gain left out and no longer to the equity gain.
    loss = {("112", rate): Decimal(-50000)}
    assert (tax_of_selling(Decimal(200000), loss), tax_of_selling(Decimal(200000), loss, {("112", rate): Decimal(70000)})) == (
        Decimal("3125.00"), Decimal("9375.00"),
    )


def test_a_loss_worked_out_by_hand_keeps_the_tax_unknown(family: Family) -> None:
    # It might be set off against the fund's gain, so this year's tax is not guessed.
    family.other_asset(RAVI, "1000", "500")
    report = family.moves(pan=RAVI)
    assert [why for _pan, why in report.not_known] == [
        "1 of this year's sales are left for you to work out, and with them a loss or the rebate line could change this tax."
    ]
    assert [s.when for s in report.steps] == ["next_year"]


def test_income_from_april_decides_next_years_tax(family: Family) -> None:
    for n, name in enumerate(("Third", "Fourth")):
        family.fund(f"INF000A0106{n}", f"{name} ELSS Tax Saver Fund - Direct Growth", "ELSS", shares={PHARMA: "100"})
        family.trade(RAVI, f"INF000A0106{n}", "2021-06-01", "10000", "10")
    # Three gains of 1,00,000. At 11,50,000 in both years, either year's gain costs the rebate: 57,200 of
    # income tax comes back, beside 21,875 on the gains over the limit, if all are sold in one year.
    same = family.moves(pan=RAVI, incomes={RAVI: Income("amount", Decimal(1150000))})
    assert same.tax_split == Decimal("79075.00")
    # From April the income is 3,00,000: under the rebate line, and 1,00,000 of the basic exemption
    # is unused, so 2,25,000 of gain is free. The rest, 75,000, is taxed at 12.5%.
    falls = family.moves(pan=RAVI, incomes={RAVI: Income("amount", Decimal(1150000), Decimal(300000))})
    assert [(s.when, len(s.people[0].funds), s.people[0].tax, s.people[0].rebate_tax) for s in falls.steps] == [
        ("next_year", 3, Decimal("9375.00"), Decimal(0))
    ]
    assert (falls.tax_split, falls.no_tax_value) == (Decimal("9375.00"), Decimal("400000.00"))
    # Only next year's income is said: both years are free of gains tax, and this year's line stays unchecked.
    only = family.moves(pan=RAVI, incomes={RAVI: Income(next_amount=Decimal(0))})
    assert [(s.when, s.people[0].income, s.people[0].tax) for s in only.steps] == [
        ("this_year", "unknown", Decimal("0.00")), ("next_year", "amount", Decimal("0.00")),
    ]
    assert only.line_unchecked == (RAVI,)


def test_the_basic_exemption_a_low_income_leaves_unused() -> None:
    assert unused_basic_exemption(Decimal(300000), "2027-28") == Decimal(100000)
    assert unused_basic_exemption(Decimal(0), "2026-27") == Decimal(400000)
    assert unused_basic_exemption(Decimal(400000), "2026-27") == 0
    assert unused_basic_exemption(Decimal(0), "2024-25") == 0


def test_the_rebate_line_of_the_new_regime() -> None:
    year = "2026-27"
    # Income of 12,05,000 has marginal relief; a tax-free gain of 1,00,000 beside it brings the whole slab tax back.
    assert tax_on_other_income(Decimal(1205000), Decimal(0), year) == Decimal(5200)
    assert tax_on_other_income(Decimal(1205000), Decimal(100000), year) == Decimal(63180)
    assert rebate_lost_to_gains(Decimal(1000000), Decimal(0), Decimal(100000), year) == 0
    assert rebate_lost_to_gains(Decimal(1400000), Decimal(0), Decimal(100000), year) == 0
    # A lower income crosses the line with a larger gain, and pays no more than what is over the line.
    assert rebate_lost_to_gains(Decimal(1150000), Decimal(0), Decimal(60000), year) == Decimal(10400)
    assert tax_on_other_income(Decimal(1205000), Decimal(0), "2024-25") is None


def test_a_known_income_shows_what_a_tax_free_gain_costs(family: Family) -> None:
    near = family.moves(pan=RAVI, incomes={RAVI: Income("amount", Decimal(1150000))})
    ravi = near.steps[0].people[0]
    # A gain of 1,00,000 is inside the limit, and takes 11,50,000 to 50,000 over 12 lakh: that much tax, and cess.
    assert (ravi.tax, ravi.rebate_tax, ravi.income) == (Decimal("0.00"), Decimal(52000), "amount")
    assert (near.tax_split, near.line_unchecked) == (Decimal("52000.00"), ())
    assert near.no_tax_value == 0
    far = family.moves(pan=RAVI, incomes={RAVI: Income("above")})
    assert (far.steps[0].people[0].rebate_tax, far.tax_split, far.line_unchecked) == (None, Decimal("0.00"), ())


def test_choices_are_checked_saved_and_taken_back(family: Family) -> None:
    conn = family.conn
    assert (load_fund_choices(conn), elss_moves_out(conn), load_incomes(conn)) == ({}, True, {})
    set_fund_choice(conn, LARGE, checked_choice(LARGE, "new", None, "  Some Index Fund ", " Core "))
    assert load_fund_choices(conn) == {LARGE: FundChoice("new", None, "Some Index Fund", "Core")}
    set_fund_choice(conn, LARGE, checked_choice(LARGE, None, None, "", ""))
    assert load_fund_choices(conn) == {}
    for bad in (("fund", None, ""), ("new", None, ""), ("sell", None, ""), ("fund", "not a fund", "")):
        with pytest.raises(FundChoiceError):
            checked_choice(LARGE, *bad, "")
    set_elss_moves_out(conn, False)
    assert elss_moves_out(conn) is False
    set_income(conn, "p1", checked_income("amount", "11,50,000"))
    assert load_incomes(conn) == {"p1": Income("amount", Decimal(1150000))}
    set_income(conn, "p1", checked_income("unknown", None))
    assert load_incomes(conn) == {}
    # From April, beside this year's or alone; empty means the same as this year.
    set_income(conn, "p1", checked_income("above", None, "3,00,000"))
    assert load_incomes(conn) == {"p1": Income("above", None, Decimal(300000))}
    assert load_incomes(conn)["p1"].next_year() == Income("amount", Decimal(300000))
    set_income(conn, "p1", checked_income("unknown", None, "0"))
    assert load_incomes(conn) == {"p1": Income(next_amount=Decimal(0))}
    set_income(conn, "p1", checked_income("above", None, " "))
    assert load_incomes(conn) == {"p1": Income("above")}
    assert Income("above").next_year() == Income("above")
    set_income(conn, "p1", checked_income("unknown", None))
    with pytest.raises(FundChoiceError):
        checked_income("above", None, "less")
    for kind, amount in (("amount", "a lot"), ("amount", "-5"), ("rich", None)):
        with pytest.raises(FundChoiceError):
            checked_income(kind, amount)


def test_a_rebuild_gets_the_choices_back(family: Family, tmp_path: Path) -> None:
    ravi = str(family.conn.execute("SELECT pan_id FROM pans WHERE pan = ?", (RAVI,)).fetchone()[0])
    set_fund_choice(family.conn, LARGE, checked_choice(LARGE, "fund", INDEX, "", "Core"))
    set_elss_moves_out(family.conn, False)
    set_income(family.conn, ravi, checked_income("amount", "1150000", "300000"))
    data = read_choices(json.dumps(export_choices(family.conn)).encode())
    assert len(data[FUND_CHOICES]) == 3

    again = Family(tmp_path / "again")
    done = restore_choices(again.conn, data, apply=True)
    assert done.saved[FUND_CHOICES] == 3
    assert load_fund_choices(again.conn) == {LARGE: FundChoice("fund", INDEX, "", "Core")}
    assert elss_moves_out(again.conn) is False
    assert list(load_incomes(again.conn).values()) == [Income("amount", Decimal(1150000), Decimal(300000))]
    assert restore_choices(again.conn, data, apply=True).already[FUND_CHOICES] == 3
    # A file of an earlier version says nothing of next year: the same as this year.
    for entry in data[FUND_CHOICES]:
        entry.pop("next_amount", None)
    assert restore_choices(again.conn, data, apply=True).saved[FUND_CHOICES] == 1
    assert list(load_incomes(again.conn).values()) == [Income("amount", Decimal(1150000))]


def _ids(conn: sqlite3.Connection) -> dict[str, str]:
    return {str(r[0]): str(r[1]) for r in conn.execute("SELECT pan, pan_id FROM pans")}


def test_the_page_reads_and_saves_over_the_api(family: Family) -> None:
    ids = _ids(family.conn)
    with client_for(family.cfg, family.conn) as client:
        client.headers["Origin"] = "https://localhost"
        assert client.get("/api/holdings-v2?bucket=funds").json()["equity_fund_count"] == 4
        first = client.get("/api/fund-moves").json()
        assert (first["funds_now"], first["funds_after"], first["to_choose"], first["elss_out"]) == (4, None, 2, True)
        assert first["rebate_line"] == "1200000"
        group = first["groups"][1]
        assert [f["can_keep"] for f in group["funds"]] == [False, True, True]

        url = f"/api/fund-moves/groups/{group['key']}"
        assert client.put(url, json={"keep": "fund", "fund": SAVER}).status_code == 400
        assert client.put("/api/fund-moves/groups/INF999Z01999", json={"keep": "all"}).status_code == 404
        assert client.put(url, json={"keep": "fund", "fund": INDEX, "label": "Core"}).status_code == 200
        said = client.get("/api/fund-moves").json()["groups"][1]
        assert (said["chosen"], said["label"], said["to_name"]) == (True, "Core", "Sample Nifty 50 Index Fund - Direct Growth")
        assert client.put(url, json={"keep": None}).status_code == 200
        assert client.get("/api/fund-moves").json()["groups"][1]["chosen"] is False

        assert client.put(f"/api/fund-moves/income/{ids[RAVI]}", json={"kind": "amount", "amount": "1150000"}).status_code == 200
        assert client.put(f"/api/fund-moves/income/{ids[RAVI]}", json={"kind": "amount", "amount": "lots"}).status_code == 400
        own = client.get(f"/api/fund-moves?pan_id={ids[RAVI]}").json()
        assert [(i["label"], i["kind"], i["amount"]) for i in own["incomes"]] == [("Ravi", "amount", "1150000")]
        assert own["steps"][0]["people"][0]["rebate_tax"] == "52000.00"
        assert own["line_unchecked"] == []
        later = {"kind": "amount", "amount": "1150000", "next_amount": "3,00,000"}
        assert client.put(f"/api/fund-moves/income/{ids[RAVI]}", json=later).json()["next_amount"] == "300000"
        own = client.get(f"/api/fund-moves?pan_id={ids[RAVI]}").json()
        assert [(i["amount"], i["next_amount"]) for i in own["incomes"]] == [("1150000", "300000")]
        assert [(s["when"], s["people"][0]["tax"], s["people"][0]["rebate_tax"]) for s in own["steps"]] == [("next_year", "0.00", "0.00")]

        assert client.put("/api/fund-moves/setting", json={"elss_out": False}).status_code == 200
        off = client.get("/api/fund-moves").json()
        assert (off["elss_out"], off["moving_value"]) == (False, "0.00")
        assert ASHA not in json.dumps(off) and RAVI not in json.dumps(off)
