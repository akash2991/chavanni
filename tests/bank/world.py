"""A made-up family with bank statements and investment records."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from chavanni.core.bank.book import BankBook
from chavanni.core.bank.reconcile import Item
from chavanni.core.bank.statement import parse_grid
from chavanni.core.bank.store import ImportPlan, save_statement
from chavanni.core.bank.summary import BankSnapshot, load_snapshot
from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.engine import load_ledger
from tests.support.app import fresh_db
from tests.support.bank_files import Cells, Row, hdfc_cells, sbi_cells

ASHA = "ABCDE1234F"
RAVI = "FGHIJ5678K"
NOW = "2026-12-20T00:00:00+00:00"
FUND_HOUSE = "ACH D- INDIAN CLEARING CORP-O12345678901"
YEAR = {"start": "2025-04-01", "end": "2026-03-31"}


def grid(cells: Cells) -> list[list[str | None]]:
    return [[None if c is None else str(c) for c in row] for row in cells]


class World:
    def __init__(self, path: Path) -> None:
        self.cfg, self.conn = fresh_db(path)
        self.seq = 0
        self.ids: dict[str, str] = {}
        self.accounts: dict[str, int] = {}
        self.deposits: dict[str, int] = {}
        with write_tx(self.conn):
            for pan, label, primary in ((ASHA, "Asha", 1), (RAVI, "Ravi", 0)):
                self.conn.execute(
                    "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, ?, ?, ?)",
                    (pan, label, primary, NOW),
                )
                self.accounts[label] = self.conn.execute(
                    "INSERT INTO accounts (kind, institution, external_id, owner_pan, status, "
                    "created_at) VALUES ('mf_folio', 'Sample AMC', ?, ?, 'active', ?)",
                    (f"F-{label}", pan, NOW),
                ).lastrowid
            self.fund = self.conn.execute(
                "INSERT INTO instruments (kind, isin, name) "
                "VALUES ('mutual_fund', 'INF000A01012', 'Sample Flexi Cap Fund')"
            ).lastrowid
        self.ids = {str(r[1]): str(r[0]) for r in self.conn.execute("SELECT pan_id, label FROM pans")}

    def event(
        self, day: str, amount: str, *, who: str = "Asha", event_type: str = "BUY",
        words: str = "Purchase", instrument: int | None = None, tds: str = "",
        detail: dict[str, object] | None = None,
    ) -> None:
        self.seq += 1
        with write_tx(self.conn):
            self.conn.execute(
                "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, "
                "quantity, price, amount, fees, currency, source_kind, dedup_key, "
                "occurrence_index, detail, created_at) "
                "VALUES (?, ?, ?, ?, '10', '1', ?, '0', 'INR', 'cas_cams', ?, 0, ?, ?)",
                (
                    event_type, self.accounts[who], instrument or self.fund, day, amount, f"k{self.seq}",
                    json.dumps({"description": words} | ({"tds": tds} if tds else {}) | (detail or {})), NOW,
                ),
            )

    def bank(self, rows: Sequence[Row], *, who: str = "Asha", **more: str) -> ImportPlan:
        """Asha banks with HDFC Bank and Ravi with SBI."""
        cells = (hdfc_cells if who == "Asha" else sbi_cells)(rows, **{**YEAR, **more})
        return self.save(cells)

    def save(self, cells: Cells) -> ImportPlan:
        raw = json.dumps(cells).encode()
        return save_statement(self.conn, parse_grid(grid(cells)), raw=raw, filename="made-up.xlsx")

    def snapshot(self) -> BankSnapshot:
        return load_snapshot(self.conn, load_ledger(self.conn))

    def book(self) -> BankBook:
        return self.snapshot().book

    def items(self, channel: str = "mutual_funds") -> list[Item]:
        return [i for i in self.snapshot().reconciliation.items if i.channel == channel]

    def statuses(self, channel: str = "mutual_funds") -> list[str]:
        return sorted(i.status for i in self.items(channel))

    def deposit(
        self, day: str, amount: str, number: str, *, event_type: str = "CONTRIBUTION",
        kind: str = "fixed_deposit", bank: str = "Sample Bank", tds: str = "",
    ) -> None:
        """Money into, or out of, Asha's deposit with this number."""
        with write_tx(self.conn):
            if number not in self.deposits:
                terms = json.dumps({"fixed_deposit": {"reference": number}})
                self.deposits[number] = self.conn.execute(
                    "INSERT INTO instruments (kind, name, metadata) VALUES (?, ?, ?)",
                    (kind, f"{bank} FD ••{number[-4:]}", terms),
                ).lastrowid
        self.event(day, amount, event_type=event_type, instrument=self.deposits[number], tds=tds)
