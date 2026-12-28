"""Tax (TDS) a bank held back from a fixed deposit: import, edit, archive, undo and returns."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from chavanni.core.ingest.models import IngestionError
from chavanni.core.ingest.parsers.chavanni_csv import parse_chavanni_csv
from chavanni.core.ingest.pipeline import commit_import, preview_import, reverse_import
from chavanni.core.ledger_export import export_ledger_archive

from .test_manual_account_ownership import (
    ORIGIN,
    PAN,
    chavanni,
    client_for,
    import_file,
    manual,
    setup,
)

HEADER = "account,pan,kind,name,event_type,trade_date,amount,tds\n"


def row(event_type: str, day: str, amount: str, tds: str = "", *, name: str = "Sample FD", kind: str = "fixed_deposit"):
    return ("Test Bank", PAN, kind, name, event_type, day, amount, tds)


CLOSED = chavanni(
    row("CONTRIBUTION", "2025-04-10", "100000"),
    row("INTEREST", "2026-04-10", "7000"),
    row("WITHDRAWAL", "2026-04-10", "107000", "700.50"),
    header=HEADER,
)


def withdrawal(conn) -> tuple[int, dict]:
    found = conn.execute(
        "SELECT id, detail FROM ledger_events e WHERE event_type = 'WITHDRAWAL' AND NOT EXISTS "
        "(SELECT 1 FROM ledger_events r WHERE r.event_type = 'REVERSAL' AND r.related_event_id = e.id)"
    ).fetchall()
    assert len(found) == 1
    return found[0]["id"], json.loads(found[0]["detail"])


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (row("WITHDRAWAL", "2026-04-10", "1000", "-1"), "negative"),
        (row("WITHDRAWAL", "2026-04-10", "1000", "1000.01"), "cannot be more than"),
        (row("WITHDRAWAL", "2026-04-10", "1000", "ten"), "tds"),
        (row("INTEREST", "2026-04-10", "1000", "100"), "applies only to a WITHDRAWAL"),
        (row("WITHDRAWAL", "2026-04-10", "1000", "100", kind="ppf"), "applies only to a WITHDRAWAL"),
    ],
)
def test_tds_is_part_of_a_deposit_withdrawal_only(bad, message):
    with pytest.raises(IngestionError, match=message):
        parse_chavanni_csv(chavanni(bad, header=HEADER))


@pytest.mark.parametrize(("tds", "saved"), [("", None), ("0", None), ("1000", "1000"), ("100.10", "100.10")])
def test_tds_can_be_anything_up_to_the_whole_amount(tds, saved):
    parsed = parse_chavanni_csv(chavanni(row("WITHDRAWAL", "2026-04-10", "1000", tds), header=HEADER))
    assert parsed.events[0].detail.get("tds") == saved


def test_tds_is_shown_survives_an_archive_and_leaves_returns_before_tax(tmp_path: Path) -> None:
    cfg, conn = setup(tmp_path / "source")
    with conn, client_for(cfg, conn) as client:
        import_file(conn, cfg, CLOSED, "deposit.csv", pan=PAN)
        event_id, detail = withdrawal(conn)
        assert detail["tds"] == "700.50"
        instrument_id = conn.execute("SELECT id FROM instruments").fetchone()["id"]
        shown = client.get(f"/api/holdings/{instrument_id}").json()
        (deposit,) = shown["fixed_deposits"]
        assert (deposit["withdrawals"], deposit["tds"]) == ("107000.00", "700.50")
        assert Decimal(deposit["balance"]) == 0
        assert [e["tds"] for e in shown["events"] if e["id"] == event_id] == ["700.50"]
        with_tax = client.get("/api/overview").json()
        assert Decimal(with_tax["xirr_pct"]) == Decimal("7.0")

        cleared = client.patch(f"/api/events/{event_id}", json={"tds": ""}, headers=ORIGIN)
        assert cleared.status_code == 200 and cleared.json()["tds"] is None
        assert client.get("/api/overview").json()["xirr_pct"] == with_tax["xirr_pct"]
        restored = client.patch(f"/api/events/{withdrawal(conn)[0]}", json={"tds": "700.50"}, headers=ORIGIN)
        assert restored.status_code == 200, restored.text
        archive = export_ledger_archive(conn)
    conn.close()

    cfg, conn = setup(tmp_path / "restored")
    with conn:
        commit_import(conn, cfg, preview_import(conn, archive, "archive.zip"), archive)
        assert withdrawal(conn)[1]["tds"] == "700.50"
    conn.close()


def test_edits_keep_or_refuse_the_tds(tmp_path: Path) -> None:
    cfg, conn = setup(tmp_path)
    with conn, client_for(cfg, conn) as client:
        import_file(conn, cfg, CLOSED, "deposit.csv", pan=PAN)

        def edit(**changes: str):
            return client.patch(f"/api/events/{withdrawal(conn)[0]}", json=changes, headers=ORIGIN)

        before = withdrawal(conn)[0]
        assert edit(tds="700.5").status_code == 200
        assert withdrawal(conn)[0] == before  # The same amount changes nothing.
        assert edit(trade_date="2026-04-11").json()["tds"] == "700.50"
        too_small = edit(amount="600")
        assert too_small.status_code == 400 and "cannot be more than" in too_small.json()["detail"]
        assert withdrawal(conn)[1]["tds"] == "700.50"
        interest = conn.execute("SELECT id FROM ledger_events WHERE event_type = 'INTEREST'").fetchone()["id"]
        refused = client.patch(f"/api/events/{interest}", json={"tds": "5"}, headers=ORIGIN)
        assert refused.status_code == 400
        changed = edit(event_type="CONTRIBUTION")
        assert changed.status_code == 200 and changed.json()["tds"] is None
    conn.close()


def test_a_manual_withdrawal_takes_tds(tmp_path: Path) -> None:
    cfg, conn = setup(tmp_path)
    fd = {
        "kind": "fixed_deposit", "account_external_id": "Test Bank", "ticker": None, "isin": None,
        "name": "Sample FD", "quantity": "1", "price": "1", "trade_date": "2026-04-10",
    }
    with conn, client_for(cfg, conn) as client:
        assert manual(client, **fd, event_type="CONTRIBUTION", amount="1000").status_code == 200
        assert manual(client, **fd, event_type="WITHDRAWAL", amount="1000", tds="1001").status_code == 400
        saved = manual(client, **fd, event_type="WITHDRAWAL", amount="1000", tds="10")
        assert saved.status_code == 200, saved.text
        assert withdrawal(conn)[1]["tds"] == "10"
    conn.close()


def test_undoing_an_import_keeps_a_tds_added_later(tmp_path: Path) -> None:
    cfg, conn = setup(tmp_path)
    without = CLOSED.replace(b"700.50", b"")
    other = chavanni(row("CONTRIBUTION", "2026-05-10", "5000", name="Another FD"), header=HEADER)
    with conn, client_for(cfg, conn) as client:
        import_file(conn, cfg, without, "deposit.csv", pan=PAN)
        _, second = import_file(conn, cfg, other, "other.csv", pan=PAN)
        edited = client.patch(f"/api/events/{withdrawal(conn)[0]}", json={"tds": "700.50"}, headers=ORIGIN)
        assert edited.status_code == 200, edited.text
        reverse_import(conn, second.import_file_id)
        assert withdrawal(conn)[1]["tds"] == "700.50"
    conn.close()


def test_a_repeated_row_says_that_its_tds_is_not_saved(tmp_path: Path) -> None:
    cfg, conn = setup(tmp_path)
    with conn:
        import_file(conn, cfg, CLOSED.replace(b"700.50", b""), "deposit.csv", pan=PAN)
        preview = preview_import(conn, CLOSED, "again.csv")
        assert preview.duplicate_count == 3
        assert "TDS in this file won't be saved" in preview.diff_events[2].reason
    conn.close()
