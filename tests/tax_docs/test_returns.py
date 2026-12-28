"""Saving tax papers, telling which version was filed, and one year side by side."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.cli import main as cli
from chavanni.core.ledger.engine import load_ledger
from chavanni.core.tax_docs.compare import ComparisonLine, OwnFigures, compare_year, own_figures
from chavanni.core.tax_docs.reader import read_tax_document
from chavanni.core.tax_docs.returns import TaxYear, tax_years
from chavanni.core.tax_docs.schema import (
    TaxDocsSchemaError,
    ensure_tax_docs_schema,
    set_meta,
    tax_docs_schema_version,
)
from chavanni.core.tax_docs.store import load_documents, save_document
from tests.bank.world import ASHA, World
from tests.support import tax_files as files
from tests.support.app import client_for

NAME = "ASHA SAMPLE"
# Made up: a sample PAN with the letter that marks a HUF's.
HUF_PAN = "FGHIJ5678K".replace("I", "H")
FIRST, SECOND = ("100000000100725", "10/07/2025"), ("100000000201225", "20/12/2025")


def save(world: World, *raws: bytes) -> list[TaxYear]:
    for i, raw in enumerate(raws):
        save_document(world.conn, world.cfg, f"paper-{i}.pdf", raw, read_tax_document(raw))
    return tax_years(load_documents(world.conn))


def compared(
    world: World, year: TaxYear, own: OwnFigures | None = None
) -> dict[str, ComparisonLine]:
    lines = compare_year(year, load_documents(world.conn), own or OwnFigures())
    return {line.code: line for line in lines}


def test_the_tables_are_apart_from_upstreams_migrations(world: World) -> None:
    before = world.conn.execute("PRAGMA user_version").fetchone()[0]
    assert (tax_docs_schema_version(world.conn), load_documents(world.conn)) == (0, [])
    ensure_tax_docs_schema(world.conn)
    ensure_tax_docs_schema(world.conn)
    assert world.conn.execute("PRAGMA user_version").fetchone()[0] == before
    set_meta(world.conn, "schema_version", "99")
    with pytest.raises(TaxDocsSchemaError):
        ensure_tax_docs_schema(world.conn)


def test_saving_twice_changes_nothing_and_no_pan_is_kept(world: World) -> None:
    raw = files.computation(ASHA, NAME)
    first = save(world, raw)[0].documents[0]
    again = save(world, raw)[0].documents[0]
    assert (first.id, len(first.doc.figures)) == (again.id, len(again.doc.figures))
    assert again.owner.label == "Asha"
    assert again.doc.total("dividend") == Decimal(500)
    saved = " ".join(
        str(tuple(r))
        for t in ("tax_documents", "tax_document_figures")
        for r in world.conn.execute(f"SELECT * FROM {t}")
    )
    assert ASHA not in saved
    assert len(list(world.cfg.imports_dir.iterdir())) == 1
    assert world.conn.execute("SELECT count(*) FROM ledger_events").fetchone()[0] == 0


def test_a_huf_keeps_its_name_until_its_pan_is_added(world: World) -> None:
    year = save(world, files.computation(HUF_PAN, "RAVI SHARMA HUF"))[0]
    assert (year.owner.id, year.owner.label, year.owner.known) == (
        "huf:ravi sharma",
        "Ravi Sharma HUF",
        False,
    )
    world.conn.execute(
        "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, 'Ravi HUF', 0, '2026-01-01')",
        (HUF_PAN,),
    )
    assert tax_years(load_documents(world.conn))[0].owner.label == "Ravi HUF"


def test_the_acknowledgment_picks_the_version_that_was_filed(world: World) -> None:
    draft = files.computation(ASHA, NAME, dividend=900, printed="25.07.2025")
    year = save(world, draft, files.computation(ASHA, NAME), files.acknowledgment(ASHA, NAME))[0]
    assert (year.status, year.filed_on) == ("matched", date(2025, 7, 20))
    assert year.computation and year.computation.file_name == "paper-1.pdf"
    assert year.missing() == ["26as", "ais", "tis"]


def test_an_acknowledgment_with_other_figures_is_said_not_hidden(world: World) -> None:
    year = save(
        world, files.computation(ASHA, NAME), files.acknowledgment(ASHA, NAME, income="8,77,500")
    )[0]
    assert (year.status, year.disagreements) == ("differs", ["taxable income"])
    assert year.filed("total_income_rounded") == 877500


def test_without_an_acknowledgment_the_next_years_paper_tells(world: World) -> None:
    original = files.computation(ASHA, NAME, header=[files.filed(*FIRST)])
    revised = files.computation(
        ASHA, NAME, dividend=900, header=[files.replaces(*FIRST)], printed="20.12.2025"
    )
    assert save(world, original)[0].status == "named"
    # Both held, and nothing says the revised one went in.
    assert save(world, revised)[0].status == "which_not_known"
    later = files.computation(ASHA, NAME, year="2026-2027", header=[files.year_before(*SECOND)])
    year = save(world, later)[1]
    assert (year.status, year.filed_on) == ("named", date(2025, 12, 20))
    assert year.computation and year.computation.doc.revised


def test_a_lone_computation_is_taken_as_filed_until_the_acknowledgment_is_here(world: World) -> None:
    year = save(world, files.computation(ASHA, NAME))[0]
    assert (year.status, year.regime_note()) == ("assumed", None)
    assert "itr_v" in year.missing()
    year = save(world, files.acknowledgment(ASHA, NAME))[0]
    assert year.status == "matched" and "itr_v" not in year.missing()


def test_a_reprint_with_the_same_figures_is_taken_as_filed(world: World) -> None:
    again = files.computation(ASHA, NAME, printed="25.07.2025")
    assert save(world, files.computation(ASHA, NAME), again)[0].status == "assumed"


def test_a_computation_the_return_replaced_is_not_taken_as_filed(world: World) -> None:
    original = files.computation(ASHA, NAME, header=[files.filed(*FIRST)])
    later = files.computation(ASHA, NAME, year="2026-2027", header=[files.year_before(*SECOND)])
    year = save(world, original, later)[1]
    assert year.status == "which_not_known"
    assert year.regime_note() == "From a computation that may not be what was filed."


def test_without_return_papers_nothing_says_it_was_filed(world: World) -> None:
    year = save(world, files.tis(ASHA, NAME, dividend="2,500", rent="2,40,000"))[0]
    assert year.status == "not_known"


NEW_REGIME = " [As per Section 115BAC (New Tax Regime)]"


def test_the_regime_is_what_the_filed_version_prints(world: World) -> None:
    other = files.computation(
        ASHA, NAME, dividend=900, printed="25.07.2025", provisions=NEW_REGIME
    )
    filed = files.computation(ASHA, NAME)
    year = save(world, filed, files.acknowledgment(ASHA, NAME))[0]
    assert (year.regime(), year.regime_note()) == ("old", None)
    year = save(world, other)[0]
    assert year.regime() == "old"
    assert year.regime_note() == "Another computation here uses the other regime."


def test_the_regime_says_when_it_is_not_sure_or_not_known(world: World) -> None:
    def note(*raws: bytes) -> tuple[str | None, str]:
        world.conn.execute("DELETE FROM tax_document_figures")
        world.conn.execute("DELETE FROM tax_document_problems")
        world.conn.execute("DELETE FROM tax_documents")
        year = save(world, *raws)[0]
        return year.regime(), year.regime_note() or ""

    ensure_tax_docs_schema(world.conn)
    new = files.computation(ASHA, NAME, provisions=NEW_REGIME)
    filed = files.acknowledgment(ASHA, NAME, income="8,77,500")
    assert note(new) == ("new", "")
    assert note(new, filed) == ("new", "From a computation that isn't quite what was filed.")
    assert note(filed) == (None, "Needs the tax computation. The acknowledgment doesn't say.")
    assert note(files.computation(ASHA, NAME, provisions="")) == (
        None,
        "The computation doesn't say.",
    )
    early = files.computation(ASHA, NAME, year="2020-2021")
    assert note(early) == ("old", "There was only one regime that year.")


def test_income_missing_from_the_return_is_marked(world: World) -> None:
    year = save(
        world,
        files.computation(ASHA, NAME),
        files.tis(ASHA, NAME, dividend="2,500", rent="2,40,000"),
    )[0]
    lines = compared(world, year)
    dividend, rent = lines["dividend"], lines["rent"]
    assert (dividend.filed_lower, dividend.difference, dividend.notes) == (True, -2000, [])
    assert (rent.filed_lower, rent.filed.state, rent.difference) == (True, "not_listed", None)
    # The employer's figure has the exempt part in it, so the return's does too.
    assert lines["salary"].official == lines["salary"].filed
    assert "interest_savings" in lines and not lines["interest_savings"].filed_lower


def test_foreign_dividends_explain_a_difference_only_when_they_fit(world: World) -> None:
    year = save(world, files.computation(ASHA, NAME, dividend=900), files.tis(ASHA, NAME))[0]

    def notes(foreign: str) -> list[str]:
        own = OwnFigures(foreign_dividend=Decimal(foreign))
        return compared(world, year, own)["dividend"].notes

    assert "The difference is about" in notes("401")[0]
    assert "Chavanni has more" in notes("700")[0]
    assert notes("100") == []
    left_out = save(world, files.computation(ASHA, NAME, printed="25.07.2025"))[0]
    own = OwnFigures(foreign_dividend=Decimal(400))
    assert "only what the TIS lists" in compared(world, left_out, own)["dividend"].notes[0]


def test_the_same_gains_under_another_kind_are_pointed_out(world: World) -> None:
    year = save(world, files.computation(ASHA, NAME))[0]
    lines = compared(world, year, OwnFigures(ledger={"gain_short_other": Decimal("1000.40")}))
    assert "another kind" in lines["gain_short_listed"].notes[0]
    assert "another kind" in lines["gain_short_other"].notes[0]


def test_a_refund_is_found_in_a_later_ais_and_counted_once(world: World) -> None:
    ais = files.ais(ASHA, NAME, refund_for="2025-26")
    year = save(world, files.computation(ASHA, NAME), ais)[0]
    refund = compared(world, year)["refund"]
    assert (refund.official.amount, refund.filed.amount, refund.difference) == (6300, 6000, -300)
    assert refund.notes == ["A refund can include interest from the department."]


def test_chavannis_own_figures_leave_unknown_as_unknown(world: World) -> None:
    ledger = load_ledger(world.conn)
    own = own_figures(
        ledger, None, None, owner_id=world.ids["Asha"], pan=ASHA, assessment_year="2025-26"
    )
    assert (own.ledger, own.bank) == ({}, {})
    world.event("2025-05-06", "120", event_type="DIVIDEND", words="Dividend")
    world.bank([("2025-06-30", "INTEREST PAID TILL 30-JUN-2025", "", "", "75")])
    own = own_figures(
        load_ledger(world.conn),
        None,
        world.snapshot(),
        owner_id=world.ids["Asha"],
        pan=ASHA,
        assessment_year="2026-27",
    )
    assert own.ledger == {"dividend": Decimal(120)}
    assert own.bank == {"interest_total": Decimal(75)}


def test_rent_from_family_is_rent_for_tax(world: World) -> None:
    world.bank([
        ("2025-05-05", "NEFT CR-SBIN0000001-RAVI SHARMA-ASHA SHARMA-SBINN00000000001-RENT MAY", "", "", "20000"),
        ("2025-05-06", "NEFT CR-SBIN0000001-RAVI SHARMA-ASHA SHARMA-SBINN00000000002-GIFT", "", "", "3000"),
    ])
    own = own_figures(
        load_ledger(world.conn), None, world.snapshot(),
        owner_id=world.ids["Asha"], pan=None, assessment_year="2026-27",
    )
    assert own.bank == {"rent": Decimal(20000)}
    assert (own.from_family, own.family_rent) == (Decimal(23000), Decimal(20000))
    year = save(world, files.tis(ASHA, NAME, rent="2,40,000"))[0]
    rent = compared(world, year, own)["rent"]
    assert rent.bank == Decimal(20000)
    assert rent.notes == ["The bank figure includes rent from family, which Bank shows as a family transfer."]


def folder(tmp_path: Path) -> Path:
    place = tmp_path / "papers"
    (place / "FY 24-25").mkdir(parents=True)
    raw = files.computation(ASHA, NAME, gross=1031999)
    (place / "FY 24-25" / f"{ASHA}.pdf").write_bytes(raw)
    (place / "copy.pdf").write_bytes(raw)
    (place / "bill.pdf").write_bytes(files.pdf([[[(10, "A gas bill")]]]))
    (place / "notes.txt").write_text("not a PDF")
    return place


def test_the_command_saves_only_when_asked(
    world: World,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))
    command = ["tax-documents", "import", str(folder(tmp_path))]

    def run(*more: str) -> str:
        with pytest.raises(SystemExit) as stopped:
            cli.main([*command, *more])
        assert stopped.value.code == 1  # The bill couldn't be read.
        return capsys.readouterr().out

    out = run()
    assert (
        "Nothing was saved" in out
        and "Same file twice" in out
        and "NOT READ         bill.pdf" in out
    )
    assert "Gross total income doesn't add up" in out
    assert ASHA not in out and "10,31" not in out and "1031" not in out
    assert tax_docs_schema_version(world.conn) == 0
    assert "Saved: 1" in run("--apply")
    assert "Already saved: 1" in run("--apply")
    assert len(load_documents(world.conn)) == 1


def test_the_api_lists_years_and_opens_one(world: World) -> None:
    save(
        world,
        files.computation(ASHA, NAME),
        files.acknowledgment(ASHA, NAME),
        files.tis(ASHA, NAME, dividend="2,500"),
        files.computation(HUF_PAN, "RAVI SHARMA HUF", gross=1031999),
    )
    with client_for(world.cfg, world.conn) as client:
        body = client.get("/api/tax-returns")
        assert body.headers["cache-control"] == "no-store"
        asha, huf = body.json()["owners"]
        assert (asha["pan_id"], huf["pan_id"], huf["label"]) == (
            world.ids["Asha"],
            None,
            "Ravi Sharma HUF",
        )
        row = asha["years"][0]
        assert (row["taxable_income"], row["at_filing"], row["status"]) == (
            "872500.00",
            {"outcome": "refund", "amount": "6000.00", "reason": None},
            "matched",
        )
        assert (row["regime"], row["regime_note"]) == ("old", None)
        assert (row["lower_lines"], row["missing"]) == (1, ["Form 26AS", "AIS"])
        assert huf["years"][0]["not_adding_up"] == 1
        answer = client.get(f"/api/tax-returns/{row['id']}")
        detail = answer.json()
        assert (row["total_income"], row["total_income_note"]) == ("1131500.00", None)
        steps = [(s["code"], s["amount"]) for s in detail["income_steps"]]
        assert steps[:4] == [("total", "1131500.00"), ("less", "50000.00"), ("less", "50000.00"), ("gross", "1031500.00")]
        assert steps[-1] == ("taxable", "872500.00")
        assert sum(Decimal(a) for c, a in steps[4:-1] if c == "less") == 159000
        assert (detail["no_income_steps"], detail["business_receipts"], detail["other_exempt_income"]) == (None, None, None)
        assert [s["amount"] for s in detail["filing_steps"]] == ["83200.00", "89200.00", "0.00", "6000.00"]
        assert (detail["computation_paid"], detail["paid_in_bank_on"]) == (None, None)
        assert ASHA not in answer.text and HUF_PAN not in answer.text
        assert {d["file_id"] for d in detail["documents"]} == {"tax-1", "tax-2", "tax-3"}
        line = next(x for x in detail["lines"] if x["code"] == "dividend")
        assert (line["filed_lower"], line["ledger"], line["difference"]) == (True, None, "-2000.00")
        assert client.get("/api/tax-returns/99").status_code == 404
        paper = client.get("/api/originals/tax-1/download", headers={"Origin": "https://localhost"})
        assert paper.content == files.computation(ASHA, NAME)
        assert client.get("/api/originals/tax-99").status_code == 404


def test_the_api_needs_a_session(world: World) -> None:
    from chavanni.web.app import create_app

    with TestClient(create_app(world.cfg), base_url="https://localhost") as client:
        assert client.get("/api/tax-returns").status_code in (401, 403)
