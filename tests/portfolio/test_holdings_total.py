"""The one rule for adding holdings up. All amounts are made up.

`tests/fixtures/holdings_totals.json` is also read by the browser's test (holdingFigures.test.ts),
which adds up the rows a filter leaves: both must give the same totals for the same rows.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from chavanni.web.presenters import holdings_totals_dto
from tests.support.corporate_action_world import World

CASES = json.loads((Path(__file__).parents[1] / "fixtures" / "holdings_totals.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_the_server_gives_the_shared_totals(case: dict) -> None:
    def known(row: dict, prefix: str) -> dict:
        return {k: Decimal(v) if v else None for k, v in row.items() if k.startswith(prefix)}

    rows = [
        SimpleNamespace(
            instrument_id=i, currency=row["currency"], **known(row, ("cost", "tax", "market", "unrealized"))
        )
        for i, row in enumerate(case["rows"])
    ]
    native = {
        i: SimpleNamespace(**known(row, "native"))
        for i, row in enumerate(case["rows"])
        if row["currency"] != "INR"
    }
    assert holdings_totals_dto(rows, native).model_dump() == case["totals"]


def test_every_total_is_that_of_the_rows_under_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("chavanni.core.clock.now_utc", lambda: datetime(2026, 12, 10, 6, tzinfo=UTC))
    world = World(tmp_path)
    share, fund = world.instrument(), world.instrument("mutual_fund", "Sample Fund", "INF000A01011")
    deposit = world.instrument("fixed_deposit", "Sample Bank FD", "")
    unpriced = world.instrument(name="Sample Unpriced", isin="INE000B01019")
    for inst, cost in ((share, "1000"), (fund, "2000"), (unpriced, "300")):
        world.buy(world.acc_a, inst, "2024-01-01", "10", cost)
    world.event(world.acc_a, deposit, "CONTRIBUTION", "2024-01-01", "1", "10000")
    world.price(share, "150")
    world.price(fund, "190")
    client = world.client()
    got = client.get("/api/holdings-v2").json()
    held = {h["instrument_id"]: h for h in client.get("/api/holdings").json()}

    def added(rows: list[dict], figure: str) -> Decimal:
        own = [held[r["instrument_id"]] for r in rows]
        return sum((Decimal(h[figure]) for h in own if h["market_value"] and h[figure]), Decimal(0))

    every = [row for g in got["groups"] for row in g["rows"]]
    for totals, rows in ((got["totals"], every), *((g["totals"], g["rows"]) for g in got["groups"])):
        assert totals["count"] == len(rows)
        for name, figure in (("value", "market_value"), ("invested", "cost_basis"), ("gain", "unrealized_gain")):
            assert Decimal(totals["inr"][name]) == added(rows, figure)
    assert got["totals"]["unpriced_count"] == 1
    assert client.get("/api/holdings/summary").json()["totals"] == got["totals"]
    assert {g["id"]: g["principal"] for g in got["groups"]} == {
        "india_stocks": None, "mutual_funds": None, "fixed_deposits": "10000.00",
    }
    world.conn.close()
