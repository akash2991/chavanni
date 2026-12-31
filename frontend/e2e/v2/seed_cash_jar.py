"""Save made-up cash in and out for the demo family: more went out than came in, and none is left."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import seed_cash
from seed_loans import day

from chavanni.cli.main import main as chavanni


def said(name: str, what: str, amount: str, when: str | None, person: str = "Aarav", **more: object) -> dict[str, object]:
    return {"id": name, "what": what, "amount": amount, "date": when, "person": person, **more}


def main() -> None:
    seed_cash.main()
    flat = {"property": "Sample Flat", "part": {"date": day(4, 2), "paid_by": "Kiran Rao"}}
    data = {
        "format": "chavanni-cash", "version": 1,
        "in_hand": [{"person": "Aarav", "date": day(0, 1), "amount": "2500"}],
        "in": [
            said("scooter", "Old scooter sold", "38000", day(14, 9)),
            said("lent", "Rohan, loan returned", "60000", None, unsure={"day": "The day isn't known."}),
            said("gifts", "Wedding gifts", "45000", day(6, 20), "Meera", direct=[{"to": "coins"}, {"to": "flat", "amount": "24000"}]),
        ],
        "out": [
            {"id": "flat", "record": flat, "part": "70000", "group": "Sample Flat", "only_said": True},
            {
                "id": "flat-rest", "record": flat, "part": "rest", "group": "Sample Flat", "only_said": True,
                "unsure": {"cash": "It may have been by cheque."},
            },
            {"id": "registration", "record": {"property": "Sample Flat", "cost": "Registration"}, "group": "Sample Flat"},
            said("coins", "Silver coins", "21000", day(13, 4), "Meera", note="Bought at the market."),
            said("repairs", "House repairs", "12000", day(2, 17)),
        ],
    }
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "cash.json"
        file.write_text(json.dumps(data))
        code = chavanni(["cash", "load", str(file), "--apply"])
    if code:
        sys.exit(code)


if __name__ == "__main__":
    main()
