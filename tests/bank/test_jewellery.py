"""Jewellery invoices: gold in 22 carat, the parts of the price, and scheme money beside the bank."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest

from chavanni.cli.main import main
from chavanni.core.jewellery.store import load_shops
from chavanni.core.ledger.metals import in_22_carat
from tests.bank.world import World
from tests.support.app import client_for

D = Decimal


@pytest.fixture(autouse=True)
def _folders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(world.cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(world.cfg.config_dir))


def paid_in(day: str, ref: str, out: str = "", back: str = "") -> tuple[str, str, str, str, str]:
    return (day, f"UPI-SAMPLE JEWELLERS-SAMPLEJEWELLERS@OKBANK-BANK0000001-{ref}-GOLD", ref, out, back)


def bank(world: World) -> None:
    world.bank(
        [
            paid_in("2025-04-05", "500000000001", "40000"), paid_in("2025-05-05", "500000000002", "40000"),
            # In the shop, on the day of the purchase: not an instalment.
            paid_in("2025-06-10", "500000000003", "3090"),
            ("2025-06-20", "UPI-SAMPLE SWEETS-SWEETS@OKBANK-BANK0000001-500000000004-BOX", "500000000004", "900", ""),
            paid_in("2025-09-05", "500000000005", back="10000"), paid_in("2026-02-05", "500000000006", "7000"),
        ],
        opening="500000",
    )


def ring(**more: Any) -> dict[str, Any]:
    return {
        "what": "Ring", "carat": "18", "grams": "11", "rate": "5000", "gold": "55000", "making": "6000", "discount": "1000",
        "stones": [{"kind": "diamond", "value": "20000", "carats": "0.5"}], **more,
    }


def invoice(number: str, day: str, total: str, gst: str, items: list[Any], paid: dict[str, str], **more: str) -> dict[str, Any]:
    return {
        "number": number, "date": day, "total": total, "gst": gst, "items": items,
        "paid": [{"by": by, "amount": amount} for by, amount in paid.items()], **more,
    }


INVOICES = [
    invoice("S-1", "2025-06-10", "82400", "2400", [ring()], {"scheme": "79310", "card": "3090"}),
    # A day later, so the same purchase. Its coins don't say how pure they are.
    invoice(
        "S-2", "2025-06-11", "10300", "300",
        [
            {"what": "Chain", "carat": "22", "grams": "1", "gold": "9000", "making": "500", "stones": [{"kind": "other", "value": "200"}]},
            {"what": "Free coin", "pieces": 2, "grams": "2"}, {"what": "Imitation studs", "other": "300"},
        ],
        {"scheme": "5300", "old_gold": "5000"},
    ),
    invoice("S-3", "2025-10-01", "20600", "600", [{"what": "Coin", "carat": "22", "grams": "2", "gold": "20000"}],
            {"scheme": "20600.01", "round_off": "-0.01"}, scheme_note="May have been paid by card."),
]


def shop(**more: Any) -> dict[str, Any]:
    return {
        "name": "Sample Jewellers", "person": "Asha", "holding": "Gold jewellery", "payees": ["Sample Jewellers"],
        "not_instalments": [{"date": "2025-06-10", "amount": "3090"}], "invoices": INVOICES, **more,
    }


def load(world: World, *shops: dict[str, Any], apply: bool = True) -> int:
    file = world.cfg.data_dir.parent / "jewellery.json"
    file.write_text(json.dumps({"format": "chavanni-jewellery", "version": 1, "jewellers": shops or [shop()]}))
    try:
        main(["jewellery", "load", str(file), *(["--apply"] if apply else [])])
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


def hold(world: World, grams: str, cost: str, price: str = "1") -> None:
    gold = world.conn.execute("INSERT INTO instruments (kind, name) VALUES ('custom', 'Gold jewellery')").lastrowid
    world.conn.execute(
        "INSERT INTO ledger_events (event_type, account_id, instrument_id, trade_date, quantity, price, amount, fees, "
        "currency, source_kind, dedup_key, occurrence_index, detail, created_at) "
        "VALUES ('BUY', ?, ?, '2025-06-10', ?, ?, ?, '0', 'INR', 'manual', ?, 0, '{}', '2025-06-10')",
        (world.accounts["Asha"], gold, grams, price, cost, f"gold {grams}"),
    )


def answer(world: World, who: str = "") -> dict[str, Any]:
    got = client_for(world.cfg, world.conn).get("/api/jewellery", params={"pan_id": world.ids[who]} if who else {})
    assert got.status_code == 200, got.text
    (only,) = got.json()["shops"]
    return only


def test_purity_counts_as_22_carat() -> None:
    assert (in_22_carat(D(11), D(18)), in_22_carat(D(11), D(22)), in_22_carat(D(11), D(24))) == (9, 11, 12)


def test_the_parts_come_to_what_was_paid(world: World) -> None:
    bank(world)
    assert load(world) == 0
    got = answer(world)
    assert [(p["number"], p["grams_22"], [tuple(w.values()) for w in p["weights"]]) for p in got["purchases"]] == [
        ("S-3", "2.000", [("22", "2.000", None)]), ("S-2", "1.000", [("22", "1.000", None), (None, "2.000", None)]),
        ("S-1", "9.000", [("18", "11.000", "5000.00")]),
    ]
    total = got["total"]
    assert total["money"] == {
        "gold": "84000.00", "diamonds": "20000.00", "other_stones": "200.00", "stones": "20200.00", "making": "5500.00", "tax": "3300.00",
        "other": "300.00", "making_and_other": "5800.00", "total": "113300.00",
    }
    assert (total["grams_22"], total["grams_unknown"], total["diamond_carats"]) == ("12.000", "2.000", "0.500")
    assert (total["old_gold"], total["vouchers"]) == ("5000.00", "0.00")
    coin, studs = got["purchases"][1]["items"][1:]
    assert (coin["carat"], coin["grams"], coin["grams_22"], studs["grams"]) == (None, "2.000", None, None)
    assert total["shares"] == {"gold": "74.1", "stones": "17.8", "making": "4.9", "tax": "2.9", "other": "0.3"}
    assert load(world, shop(), shop(name="Sample Jewellers 2", payees=[], not_instalments=[], invoices=[INVOICES[2]])) == 0
    client = client_for(world.cfg, world.conn)
    assert [(s["name"], len(s["purchases"])) for s in client.get("/api/jewellery").json()["shops"]] == [
        ("Sample Jewellers", 3), ("Sample Jewellers 2", 1),
    ]
    assert client.get("/api/jewellery", params={"pan_id": world.ids["Ravi"]}).json() == {"shops": []}


def test_printed_figures_that_do_not_follow_are_named_and_kept(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    bank(world)
    low_tax = invoice("S-1", "2025-06-10", "82399.50", "2399.50", [ring(rate="5001")], {"card": "82399.50"})
    a_paisa = invoice("S-2", "2025-06-11", "82400.02", "2400.01", [ring()], {"card": "82400.02"})
    assert load(world, shop(invoices=[low_tax, a_paisa])) == 0
    assert "CHECK: S-1: Ring: 11 g at 5001 is 55011.00, not 55000.00" in capsys.readouterr().out
    fine, wrong = answer(world)["purchases"]
    assert (fine["doubts"], fine["money"]["tax"], fine["money"]["total"]) == ([], "2400.02", "82400.02")
    assert wrong["doubts"][1] == "3% of 80000.00 is 2400.00, but the tax is 2399.50"
    assert (wrong["money"]["tax"], wrong["money"]["gold"]) == ("2399.50", "55000.00")


def test_instalments_go_with_the_purchase_after_them(world: World) -> None:
    bank(world)
    assert load(world) == 0
    got = answer(world, "Asha")
    later, first = got["scheme"]
    assert first["days"] == ["2025-06-10", "2025-06-11"]
    assert (first["used"], first["paid"], first["instalments"], first["difference"]) == ("84610.00", "80000.00", 2, "-4610.00")
    # What the jeweller paid back was scheme money too.
    assert (later["used"], later["paid_back"], later["paid"], later["difference"]) == ("30600.01", "10000.00", "0.00", "-30600.01")
    assert later["note"] == "May have been paid by card."
    assert got["scheme_total"] == {
        "used": "115210.01", "rest": [{"by": "card", "amount": "3090.00"}, {"by": "old_gold", "amount": "5000.00"}],
        "paid": "80000.00", "difference": "-35210.01", "waiting": "7000.00",
    }


def said(number: str, *parts: tuple[str, str, str]) -> list[dict[str, Any]]:
    """The invoices, one of them paid in other ways than it prints."""
    how = {"said_paid": [{"by": by, "amount": amount, "instead_of": printed} for by, amount, printed in parts]}
    return [i | how if i["number"] == number else i for i in INVOICES]


def test_cash_said_instead_of_scheme_money_lowers_what_was_used(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    bank(world)
    assert load(world, shop(invoices=said("S-2", ("cash", "4000", "scheme")))) == 0
    got = answer(world)
    first = got["scheme"][1]
    assert (first["used"], first["paid"], first["difference"]) == ("80610.00", "80000.00", "-610.00")
    rest = [{"by": "cash", "amount": "4000.00"}, {"by": "card", "amount": "3090.00"}, {"by": "old_gold", "amount": "5000.00"}]
    assert first["rest"] == got["scheme_total"]["rest"] == rest
    assert (got["scheme_total"]["used"], got["scheme_total"]["difference"]) == ("111210.01", "-31210.01")
    # The printed figures stay.
    assert got["purchases"][1]["paid"][0] == {"by": "scheme", "amount": "5300.00"}
    assert got["purchases"][1]["said_paid"] == [{"by": "cash", "amount": "4000.00", "instead_of": "scheme"}]
    capsys.readouterr()
    main(["jewellery", "list"])
    listed = capsys.readouterr().out
    assert "4000.00 paid by cash, you said; the invoice says scheme" in listed
    assert "difference -610.00, plus 4000.00 by cash, plus 3090.00 by card, plus 5000.00 by old_gold" in listed


def test_old_gold_that_was_really_cash_and_scheme_money(world: World) -> None:
    bank(world)
    swapped = INVOICES[2] | {
        "paid": [{"by": "old_gold", "amount": "20600"}], "scheme_note": "",
        "said_paid": [{"by": "cash", "amount": "600", "instead_of": "old_gold"}, {"by": "scheme", "amount": "19000", "instead_of": "old_gold"}],
    }
    assert load(world, shop(invoices=[INVOICES[0], swapped])) == 0
    got = answer(world)
    assert (got["total"]["cash"], got["total"]["old_gold"]) == ("600.00", "1000.00")
    # It prints no scheme money, and is a purchase of the scheme all the same. 10,000 was paid back.
    assert (got["scheme"][0]["days"], got["scheme"][0]["used"]) == (["2025-10-01"], "29000.00")


def test_without_a_statement_what_was_paid_in_is_not_known(world: World) -> None:
    assert load(world, shop(not_instalments=[], invoices=said("S-1", ("cash", "500", "scheme")))) == 0
    got = answer(world)
    assert [(u["paid"], u["difference"]) for u in got["scheme"]] == [(None, None)] * 2
    assert got["scheme_total"]["paid"] is None


def test_it_warns_when_the_holding_has_other_gold(world: World) -> None:
    assert load(world, shop(not_instalments=[])) == 0
    missing = answer(world)["not_as_held"]
    assert (missing["grams"], missing["cost"], missing["held_grams"]) == ("12.000", "113300.00", None)
    # Each invoice's grams are rounded, so a hair's breadth isn't a difference.
    hold(world, "12.0001", "113300")
    assert answer(world)["not_as_held"] is None
    hold(world, "1", "9000")
    more = answer(world)["not_as_held"]
    assert (more["held_grams"], more["held_cost"]) == ("13.000", "122300.00")


def test_everything_but_the_gold_counts_as_lost(world: World) -> None:
    assert load(world, shop(not_instalments=[])) == 0
    unknown = {"gain": None, "gain_pct": None, "xirr_pct": None, "xirr_annualised": True}
    assert answer(world)["returns"] == {
        "worth": None, "everything": {"cost": "113300.00", **unknown}, "gold_only": {"cost": "84000.00", **unknown},
    }
    hold(world, "12", "113300", price="10500")
    got = answer(world)["returns"]
    (held,) = client_for(world.cfg, world.conn).get("/api/holdings", params={"bucket": "metals"}).json()
    assert got["worth"] == held["market_value"] == "126000.00"
    everything, gold = got["everything"], got["gold_only"]
    assert (everything["gain"], everything["gain_pct"]) == ("12700.00", "11.2")
    assert (everything["xirr_pct"], everything["xirr_annualised"]) == (held["xirr_pct"], held["xirr_annualised"])
    assert (gold["cost"], gold["gain"], gold["gain_pct"]) == ("84000.00", "42000.00", "50.0")
    assert D(gold["xirr_pct"]) > D(everything["xirr_pct"]) > 0


def test_loading_again_changes_nothing_and_export_gives_the_same(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    bank(world)
    assert load(world, apply=False) == 0
    assert "would be added: S-1" in capsys.readouterr().out
    assert load_shops(world.conn) == []
    assert load(world) == 0
    assert "said_paid" not in world.conn.execute("SELECT shop FROM jewellery_shops").fetchone()[0]
    capsys.readouterr()
    parts = ("cash", "180.50", "scheme"), ("card", "10", "scheme")
    assert load(world, shop(invoices=said("S-1", *parts))) == 0
    assert capsys.readouterr().out.splitlines()[1:] == ["changed: S-1, 2025-06-10", "Already here: 2"]
    saved = world.conn.execute("SELECT * FROM jewellery_shops").fetchall()
    file = world.cfg.data_dir.parent / "again.json"
    main(["jewellery", "export", str(file)])
    exported = json.loads(file.read_text())["jewellers"][0]
    assert exported["person"] == "Asha"
    assert [i.get("said_paid") for i in exported["invoices"]] == [said("S-1", *parts)[0]["said_paid"], None, None]
    capsys.readouterr()
    main(["jewellery", "load", str(file), "--apply"])
    assert capsys.readouterr().out.splitlines()[1:] == ["Already here: 3"]
    assert world.conn.execute("SELECT * FROM jewellery_shops").fetchall() == saved
    main(["jewellery", "list"])
    listed = capsys.readouterr().out
    assert "used 84419.50, from the bank 80000.00, difference -4419.50" in listed
    assert "WARNING" in listed


@pytest.mark.parametrize(
    ("wrong", "why"),
    [
        ({"person": "Kiran"}, "Nobody has that name"),
        ({"invoices": [INVOICES[0] | {"total": "90000"}]}, "don't come to its total"),
        ({"invoices": [INVOICES[0] | {"paid": [{"by": "cash", "amount": "5"}]}]}, "what was paid doesn't come"),
        ({"invoices": [INVOICES[0], INVOICES[0]]}, "in the file twice"),
        ({"invoices": [INVOICES[0] | {"items": [ring(carat=None)]}]}, "needs its “carat”"),
        ({"invoices": [INVOICES[0] | {"total": 82400.5}]}, "must be a number in quotes"),
        ({"not_instalments": [{"date": "2025-06-10", "amount": "1"}]}, "no such payment"),
        ({"invoices": said("S-2", ("cash", "5000", "scheme"), ("card", "300.01", "scheme"))}, "has 5300.01 instead of “scheme”"),
        ({"invoices": said("S-1", ("cash", "1", "old_gold"))}, "which the invoice prints as 0.00"),
        ({"invoices": said("S-2", ("cash", "0", "scheme"))}, "must be above 0"),
        ({"invoices": said("S-2", ("scheme", "1", "scheme"))}, "two different ones of scheme, card"),
        ({"invoices": said("S-3", ("cash", "1", "round_off"))}, "two different ones of scheme, card"),
        ({"payees": ["UPI"]}, "of 4 letters or more"),
        ({"colour": "red"}, "doesn't know: colour"),
    ],
)
def test_one_mistake_saves_nothing(world: World, capsys: pytest.CaptureFixture[str], wrong: dict[str, Any], why: str) -> None:
    bank(world)
    assert load(world, shop(**wrong)) == 1
    assert why in capsys.readouterr().err
    assert load_shops(world.conn) == []


def test_two_jewellers_cannot_share_a_payment(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    bank(world)
    assert load(world, shop(), shop(name="Sample Jewellers 2", invoices=[])) == 1
    assert "used 2 times" in capsys.readouterr().err
