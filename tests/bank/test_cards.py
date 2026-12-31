"""Card bills by card and month, on made-up statements. Today is 20 December 2026."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from chavanni.core.analytics.date_range import date_range
from chavanni.core.bank.cards import CardBills, card_bills, read_card
from tests.bank.test_recurring import TODAY, bank, out, upi
from tests.bank.world import World
from tests.support.app import client_for

HDFC = "IB BILLPAY DR-HDFCCS-123456XXXXXX7890"
CRED = "UPI-CRED CLUB-CRED.CLUB@AXISB-UTIB0000001-500000000001-PAYMENT ON CRED"


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with client_for(world.cfg, world.conn) as c:
        yield c


@pytest.mark.parametrize(
    ("text", "bank_name", "last4", "through"),
    [
        (HDFC, "HDFC Bank", "7890", ""),
        ("BIL/INFT/ABC0000001/CC BillPay-1234/Self", "ICICI Bank", "1234", ""),
        ("UPI-SBI CARD-SBICARD@SBI-SBIN0000001-500000000001-BILL", "SBI Card", "", ""),
        ("BIL/ONL/000000000001/AXIS BANK CREDIT CARD/XX", "Axis Bank", "", ""),
        ("NEFT DR-SBIN00CARDS-ASHA SHARMA-NETBANK, MUM-N0001-CREDIT CARD", "SBI Card", "", ""),
        ("AUTOPAY CREDIT CARD ENDING 4321", "", "4321", ""),
        # The app's own bank isn't the card's.
        (CRED, "", "", "CRED"),
        # The other side's account isn't a card number, nor its bank the card's.
        ("IMPS-500000000001-ASHA SHARMA-ICIC-XXXXXXXX4444-CREDIT CARD BILL", "", "", ""),
    ],
)
def test_only_what_the_payment_says_names_a_card(text: str, bank_name: str, last4: str, through: str) -> None:
    card = read_card(text)
    assert (card.bank, card.last4, card.through) == (bank_name, last4, through)


def bills(world: World, period: str = "1Y", owner: str | None = None, today: date = TODAY) -> CardBills:
    return card_bills(world.snapshot().book, owner, date_range(period, today))


def test_a_card_is_one_card_whoever_pays_and_the_others_stay_with_the_payer(world: World) -> None:
    bank(world, [out("2026-03-10", HDFC, "1000"), out("2026-04-10", CRED, "300")])
    world.bank(
        [
            out("2026-05-10", "WDL TFR CREDIT CARD 123456XXXXXX7890", "500"),
            out("2026-06-10", "WDL TFR UPI/DR/500000000002/CRED Club/UTIB/cred.club@axisb/UPI", "200"),
        ],
        who="Ravi", start="2025-01-01", end="2026-12-19", opening="900000",
    )
    found = bills(world)
    assert [(c.name.bank, c.name.last4, c.name.through, len(c.payments), len(c.payers)) for c in found.cards] == [
        ("", "", "CRED", 1, 1), ("HDFC Bank", "7890", "", 2, 2), ("", "", "CRED", 1, 1),
    ]
    assert found.total == Decimal(2000)
    ravi = bills(world, owner=world.ids["Ravi"])
    assert (ravi.total, len(ravi.cards)) == (Decimal(700), 2)
    march = next(m for m in found.months if m.month == date(2026, 3, 1))
    assert (march.total, march.by_card, march.by_payer) == (Decimal(1000), {1: 1000}, {world.ids["Asha"]: 1000})


def test_a_month_without_a_statement_is_unknown_and_one_without_a_bill_is_nothing(world: World) -> None:
    bank(world, [out("2026-01-10", HDFC, "1000")], start="2026-01-01", end="2026-02-28")
    bank(world, [out("2026-05-10", HDFC, "400")], start="2026-05-01", end="2026-12-19", opening="8999000")
    found = bills(world, "CY")
    assert [m.total for m in found.months] == [1000, 0, None, None, 400, *[0] * 7]
    assert [(g.start, g.end) for _a, g in found.gaps] == [
        (date(2026, 3, 1), date(2026, 4, 30)),
    ]
    assert found.data_from == date(2026, 1, 1)


def test_only_a_gap_long_enough_for_a_bill_is_named(world: World) -> None:
    bank(world, [out("2026-01-10", HDFC, "1000")], start="2026-01-01", end="2026-01-31")
    bank(world, [], start="2026-02-05", end="2026-02-28", opening="8999000")
    bank(world, [], start="2026-04-01", end="2026-12-19", opening="8999000")
    found = bills(world, "CY")
    assert [(g.start, g.end) for _a, g in found.gaps] == [(date(2026, 3, 1), date(2026, 3, 31))]


def test_dates_after_the_last_statement_have_no_total(world: World) -> None:
    bank(world, [out("2025-02-10", HDFC, "1000")], end="2025-03-31")
    found = bills(world, "6M")
    assert (found.total, found.payments, len(found.cards)) == (None, [], 1)
    assert bills(world, "ALL").total == Decimal(1000)


def test_the_answer_has_no_card_number_and_says_what_is_missing(client: TestClient, world: World) -> None:
    empty = client.get("/api/bank/cards").json()
    assert (empty["has_statements"], empty["total"], empty["cards"]) == (False, None, [])
    bank(world, [out("2026-03-10", HDFC, "1000"), out("2026-03-12", upi("SAMPLE SHOP", 1), "50")])
    body = client.get("/api/bank/cards", params={"period": "ALL"})
    assert "123456" not in body.text
    found = body.json()
    assert (found["total"], found["cards"][0]["paid"], found["cards"][0]["last4"]) == ("1000.00", "1000.00", "7890")
    assert [p["card_id"] for p in found["payments"]] == [0]
    other = client.get("/api/bank/cards", params={"owner": world.ids["Ravi"]}).json()
    assert (other["has_statements"], other["cards"]) == (False, [])
