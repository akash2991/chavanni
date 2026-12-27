"""Each tax paper's reader, from a made-up PDF to figures that add up, or are flagged."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from chavanni.core.ingest.models import IngestionError
from chavanni.core.tax_docs.model import TaxDocument, assessment_year, parse_amount
from chavanni.core.tax_docs.reader import read_tax_document
from tests.support import tax_files as files

PAN = "ABCDE1234F"
OTHER_PAN = "FGHIJ5678K"


def problems(doc: TaxDocument) -> list[str]:
    return [p.line for p in doc.problems]


def test_a_computation_gives_each_head_and_the_tax() -> None:
    doc = read_tax_document(files.computation(PAN, "ASHA SAMPLE"))
    assert (doc.kind, doc.pan, doc.name, doc.assessment_year, doc.regime) == (
        "computation",
        PAN,
        "ASHA SAMPLE",
        "2025-26",
        "old",
    )
    assert doc.printed_on == date(2025, 7, 20)
    assert problems(doc) == []
    expected = {
        "head_salary": 1000000,
        "salary_gross": 1050000,
        "salary_exempt": 50000,
        "gain_short_listed": 1000,
        "interest_savings": 9000,
        "interest_deposits": 21000,
        "dividend": 500,
        "gross_total_income": 1031500,
        "deductions": 159000,
        "total_income_rounded": 872500,
        "tax_total": 83200,
        "refund": 6000,
        "tds_salary": 89200,
        "sales": 10000,
    }
    assert {code: doc.total(code) for code in expected} == expected


def test_a_computation_that_does_not_add_up_names_the_line() -> None:
    doc = read_tax_document(files.computation(PAN, "ASHA SAMPLE", gross=1031999))
    assert problems(doc) == ["Gross total income"]
    assert (doc.problems[0].adds_to, doc.problems[0].printed) == (
        Decimal(1031500),
        Decimal(1031999),
    )


def test_a_revised_computation_does_not_take_the_first_returns_number() -> None:
    raw = files.computation(
        PAN, "ASHA SAMPLE", header=[files.replaces("100000000100725", "10/07/2025")]
    )
    doc = read_tax_document(raw)
    assert (doc.revised, doc.ack_number, doc.filed_on) == (True, None, None)
    raw = files.computation(
        PAN,
        "ASHA SAMPLE",
        header=[
            files.filed("100000000100725", "10/07/2025"),
            files.year_before("100000000100724", "10/07/2024"),
        ],
    )
    doc = read_tax_document(raw)
    assert (doc.ack_number, doc.filed_on) == ("100000000100725", date(2025, 7, 10))
    assert (doc.previous_ack, doc.previous_filed_on) == ("100000000100724", date(2024, 7, 10))


def test_an_acknowledgment_takes_the_taxpayers_pan_and_the_refunds_sign() -> None:
    doc = read_tax_document(files.acknowledgment(PAN, "ASHA SAMPLE", verifier=OTHER_PAN))
    assert (doc.pan, doc.form, doc.ack_number, doc.filed_on) == (
        PAN,
        "ITR-2",
        "100000000200725",
        date(2025, 7, 20),
    )
    assert problems(doc) == []
    assert doc.total("total_income_rounded") == 872500
    assert (doc.total("refund"), doc.total("payable")) == (6000, None)


def test_the_tis_counts_a_repeated_report_once_and_keeps_no_pan() -> None:
    doc = read_tax_document(files.tis(PAN, "ASHA SAMPLE"))
    assert problems(doc) == []
    assert doc.total("salary_gross") == 1100000
    repeat = [f for f in doc.figures if f.detail and f.code == "dividend"]
    assert [(f.reported, f.amount) for f in repeat] == [(500, 500), (500, None)]
    assert {f.source for f in repeat} == {"SAMPLE COMPANY LIMITED"}


def test_the_ais_leaves_out_inactive_rows_and_never_totals_across_reports() -> None:
    doc = read_tax_document(files.ais(PAN, "ASHA SAMPLE"))
    assert problems(doc) == []
    report = next(f for f in doc.figures if f.code == "interest_deposits")
    assert (report.amount, report.tds, report.source) == (21000, 2100, "SAMPLE BANK")
    assert doc.total("interest_deposits") is None
    refund = next(f for f in doc.figures if f.code == "refund_paid")
    assert (refund.label, refund.amount) == ("2024-25", 6300)
    wrong = read_tax_document(files.ais(PAN, "ASHA SAMPLE", interest="25,000"))
    assert problems(wrong) == ["TDS-194A, interest from deposit"]


def test_form_26as_checks_each_deductors_sum() -> None:
    doc = read_tax_document(files.form_26as(PAN, "ASHA SAMPLE"))
    assert (problems(doc), doc.total("tax_deducted")) == ([], Decimal("89200.00"))
    assert next(f for f in doc.figures if f.code == "rent").amount == 240000
    wrong = read_tax_document(files.form_26as(PAN, "ASHA SAMPLE", deducted="99200.00"))
    assert problems(wrong) == [
        "SAMPLE EMPLOYER LIMITED: tax",
        "SAMPLE EMPLOYER LIMITED: tax deposited",
    ]


@pytest.mark.parametrize(
    ("pages", "says"), [([[]], "scan"), ([[[(10, "A gas bill")]]], "isn't a tax")]
)
def test_other_pdfs_are_refused_with_the_reason(pages: list, says: str) -> None:
    with pytest.raises(IngestionError, match=says):
        read_tax_document(files.pdf(pages))


def test_amounts_and_years() -> None:
    printed = {
        "1,23,456": 123456,
        "-12": -12,
        "(-) 12,340": -12340,
        "(+) 0": 0,
        "Nil": 0,
        "12.50": Decimal("12.5"),
    }
    assert {text: parse_amount(text) for text in printed} == printed
    assert [parse_amount(t) for t in ("1A", "u/s 80C", "", "-")] == [None] * 4
    assert [assessment_year(t) for t in ("2025-2026", "2025-26", "2025-27")] == [
        "2025-26",
        "2025-26",
        None,
    ]
