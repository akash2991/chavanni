"""Reading each bank's layout, and refusing a file whose figures don't prove themselves."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.bank.grid import read_grid
from chavanni.core.bank.statement import BankStatement, BankStatementError, parse_grid
from chavanni.core.ingest.models import IngestionError
from tests.bank.world import grid
from tests.support.bank_files import axis_cells, hdfc_cells, icici_cells, sbi_cells, xls, xlsx

ROWS = [
    ("2025-04-03", "UPI-CORNER SHOP-SHOP@OKAXIS-UTIB0000001-500000000001-UPI", "500000000001", "250.10", ""),
    ("2025-04-03", "UPI-CORNER SHOP-SHOP@OKAXIS-UTIB0000001-500000000002-UPI", "500000000002", "250.10", ""),
    ("2025-05-01", "NEFT CR-CITI0000001-SAMPLE SOFTWARE PVT LTD-ASHA SHARMA-REF1", "", "", "50000.35"),
]


def read_bank_statement(raw: bytes) -> BankStatement:
    return parse_grid(read_grid(raw))


@pytest.mark.parametrize(
    ("make", "bank", "number"),
    [
        (hdfc_cells, "HDFC Bank", "50100000001111"),
        (sbi_cells, "SBI", "20000000002222"),
        (axis_cells, "Axis Bank", "920000000003333"),
        (icici_cells, "ICICI Bank", "300000004444"),
    ],
)
@pytest.mark.parametrize("pack", [xlsx, xls])
def test_each_layout_in_both_excel_formats(make, bank: str, number: str, pack) -> None:  # noqa: ANN001
    found = read_bank_statement(pack(make(ROWS)))
    assert (found.bank, found.account_number, len(found.rows)) == (bank, number, 3)
    assert (found.period_from, found.period_to) == (date(2025, 4, 1), date(2026, 3, 31))
    assert (found.opening, found.total_debit, found.total_credit, found.closing) == (
        Decimal("10000"), Decimal("500.20"), Decimal("50000.35"), Decimal("59500.15"),
    )
    assert found.is_huf is (bank == "Axis Bank")


def test_csv_reads_like_excel() -> None:
    lines = ["\t".join("" if c is None else str(c) for c in row) for row in sbi_cells(ROWS)]
    assert len(read_bank_statement("\n".join(lines).encode()).rows) == 3


def test_a_side_table_and_added_columns_are_ignored() -> None:
    cells = hdfc_cells(ROWS)
    cells[3] += [None, "Date", "Narration", "Closing Balance", "My note"]
    for row in cells[5:8]:
        row += [None, "01/01/20", "copied row", 1, "for the car"]
    found = parse_grid(grid(cells))
    assert len(found.rows) == 3
    assert found.ignored_cells >= 15
    assert not any("car" in r.narration or "copied" in r.narration for r in found.rows)


def test_sbi_text_broken_over_lines_is_joined() -> None:
    cells = sbi_cells([("2025-04-03", "WDL TFR UPI/DR/500000000001/CORNER SH\n OP/UTIB/shop/UPI", "", "10", "")])
    assert "CORNER SHOP" in parse_grid(grid(cells)).rows[0].narration


def test_a_changed_amount_names_the_row_but_not_the_amount() -> None:
    cells = hdfc_cells(ROWS)
    cells[6][4] = 999.0
    with pytest.raises(BankStatementError) as refused:
        parse_grid(grid(cells))
    text = str(refused.value)
    assert "Row 7" in text and "don't add up" in text
    assert "999" not in text


@pytest.mark.parametrize(
    ("row", "column", "value", "says"),
    [
        (6, 4, "=1+1", "add up"),
        (6, 4, "lots", "can't be read as an amount"),
        (6, 0, "soon", "date can't be read"),
        (6, 5, 5.0, "not both"),
        (-3, 4, 1.0, "total money out"),
        (-1, 0, 9, "number of payments"),
        (1, 4, None, "account number is missing"),
    ],
)
def test_a_file_that_does_not_prove_itself_is_refused(
    row: int, column: int, value: object, says: str
) -> None:
    cells = hdfc_cells(ROWS)
    if value == "=1+1":
        # A deleted row, as after editing in Excel.
        del cells[row]
    else:
        cells[row][column] = value
    with pytest.raises(BankStatementError, match=says):
        parse_grid(grid(cells))


def test_a_payment_undone_as_a_negative_withdrawal_is_money_in() -> None:
    undone = [("2025-04-04", "POS 400000XXXXXX0000 SAMPLE STORE", "", amount, "") for amount in ("80", "-80")]
    # The bank's own totals leave the pair out, and count both rows as withdrawals.
    cells = hdfc_cells([*undone, ROWS[2]])
    found = parse_grid(grid(cells))
    assert [(r.debit, r.credit) for r in found.rows[:2]] == [(80, 0), (0, 80)]
    assert found.closing == found.opening + Decimal("50000.35")
    cells[6][6] = 1.0
    with pytest.raises(BankStatementError, match="add up"):
        parse_grid(grid(cells))


def test_a_negative_amount_beside_another_is_refused() -> None:
    cells = hdfc_cells(ROWS)
    cells[6][4], cells[6][5] = -5.0, 5.0
    with pytest.raises(BankStatementError, match="not both"):
        parse_grid(grid(cells))


def test_a_formula_in_the_banks_columns_is_refused() -> None:
    cells = hdfc_cells(ROWS)
    cells[6][6] = "=G6-E7"
    with pytest.raises(BankStatementError, match="formula"):
        read_bank_statement(xlsx(cells))


def test_year_end_interest_posted_the_next_day_belongs_to_the_statement() -> None:
    cells = hdfc_cells([("2026-04-01", "INTEREST PAID TILL 31-MAR-2026", "", "", "12")])
    cells[5][3] = "31/03/26"
    assert parse_grid(grid(cells)).rows[0].value_date == date(2026, 3, 31)
    cells[5][3] = "02/04/26"
    with pytest.raises(BankStatementError, match="outside"):
        parse_grid(grid(cells))


@pytest.mark.parametrize("raw", [b"", b"\x00\x01binary", bytes.fromhex("d0cf11e0a1b11ae1") + b"junk"])
def test_files_that_are_not_statements(raw: bytes) -> None:
    with pytest.raises(IngestionError):
        read_grid(raw)


def test_another_table_is_not_taken_for_a_statement() -> None:
    with pytest.raises(BankStatementError, match="layout"):
        parse_grid([["Name", "Amount"], ["x", "1"]])


def test_icici_narration_that_goes_on_after_a_page_is_joined() -> None:
    text = "NEFT-AXISP00000000001-SAMPLE SOFTWARE \nPRIVATE LIMITED-SALARY-300000000001-UTIB0000001"
    found = parse_grid(grid(icici_cells([("2025-04-03", text, "", "", "10"), *ROWS[:1]])))
    assert [r.narration for r in found.rows] == [text.replace("\n", ""), ROWS[0][1]]


def test_icici_rows_of_one_day_are_put_in_the_order_of_their_balances() -> None:
    rows = [("2025-04-02", "a", "", "5", ""), ("2025-04-03", "b", "", "7", ""),
            ("2025-04-03", "c", "", "", "20"), ("2025-04-03", "d", "", "1", ""), ("2025-04-04", "e", "", "2", "")]
    cells = icici_cells(rows)
    cells[7], cells[9] = cells[9], cells[7]
    found = parse_grid(grid(cells))
    assert [r.narration for r in found.rows] == ["a", "b", "c", "d", "e"]
    # Another day's row can't be moved, and a changed amount is still refused.
    cells[9][6] = "8.00"
    with pytest.raises(BankStatementError, match="add up"):
        parse_grid(grid(cells))
    cells = icici_cells(rows)
    cells[9], cells[10] = cells[10], cells[9]
    with pytest.raises(BankStatementError, match="add up"):
        parse_grid(grid(cells))
