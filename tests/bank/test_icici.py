"""What ICICI Bank's narrations say, and how its payments pair up. Made-up people and numbers."""

from __future__ import annotations

from decimal import Decimal

import pytest

from chavanni.core.bank.narration import Party, deposit_numbers, read_party, references
from chavanni.core.bank.providers import provider_in
from tests.bank.world import YEAR, World
from tests.support.bank_files import icici_cells

IFSC = "SBIN0000001"


@pytest.mark.parametrize(
    ("text", "party"),
    [
        ("UPI/500000000001/for tea/corner.shop@ybl/Yes Bank Ltd/ICI0a1b/", Party("upi", upi_id="corner.shop", note="for tea")),
        ("UPI/corner.shop@ybl/UPI/Yes Bank Ltd/500000000001/ICI0a1b/", Party("upi", upi_id="corner.shop")),
        ("UPI/CORNER SHO/corner.shop@ybl/UPI/Yes Bank Ltd/500000000001/ICI0a1b/", Party("upi", "CORNER SHO", "corner.shop")),
        ("UPI/RVSLCORNER/corner.shop@ybl/UPI/Yes Bank Ltd/500000000001/ICI0a1b", Party("upi", "CORNER", "corner.shop")),
        (
            f"MMT/IMPS/500000000001/Rent/ASHA SHARM/{IFSC} /chgRs5.00GSTRs0.90",
            Party("imps", "ASHA SHARM", bank="SBIN", note="Rent", fee=Decimal("5.90")),
        ),
        ("MMT/IMPS/500000000001/ASHA  .  /CITI BANK", Party("imps", "ASHA", bank="CITI")),
        ("MMT/500000000001/5000000000", Party("imps", note="5000000000")),
        (
            "NEFT-HDFCN52025010100000001-ASHA SHARMA-0001-50100000001111-HDFC0000001",
            Party("neft", "ASHA SHARMA", bank="HDFC", account_digits="50100000001111", note="0001"),
        ),
        ("RTGS/ICICR12025010100000001/UTIB0000001/ASHA SHAR MA", Party("rtgs", "ASHA SHARMA", bank="UTIB")),
        ("BIL/NEFT/IN10000000000001/Family/ASHA SHARM/HDFC BANK", Party("neft", "ASHA SHARM", bank="HDFC", note="Family")),
        ("BIL/INFT/ABC0000001/Rent/     RAVI SHARMA", Party("transfer", "RAVI SHARMA", bank="ICIC", note="Rent")),
        ("BIL/ONL/000000000001/CORNER SHO/ORDER1", Party("other", "CORNER SHO", note="ORDER1")),
        ("ACH/INDIAN CLEARING CORP/ICIC0000000000000001/O1", Party("ach", "INDIAN CLEARING CORP")),
        # Axis Bank's own UPI text is not ICICI's.
        ("UPI/P2M/500000000001/CORNER SHOP", Party("other", note="UPI/P2M/500000000001/CORNER SHOP")),
    ],
)
def test_who_a_narration_names(text: str, party: Party) -> None:
    assert read_party(text) == party


def test_the_payment_number_is_found_when_the_bank_joins_it_to_other_text() -> None:
    paid = references("UPI/500000000001/UPI/corner.shop@ybl/Yes Bank Ltd/", "")
    assert paid & references("REV UPI 500000000001DT09 11 2025", "")
    assert paid & references("UPI/RVSL500000000001/UPI/corner.shop@ybl/Yes Bank Ltd/", "")
    # A mandate number is the same on every payment.
    assert not references("ACH/INDIAN CLEARING CORP/ICIC7000000000000000/O600000000000000", "")


@pytest.mark.parametrize(
    ("text", "provider"),
    [
        ("To RD Ac no 300025000001", "Deposits and savings schemes"),
        ("300025000001 RD clos 13-09-2025 RAVI SHARMA", "Deposits and savings schemes"),
        ("NEFT-N000000000000001-ICICI PRUDENTIAL M F-CON0001-0000001-HDFC0000001", "Mutual funds"),
        ("INF/IWISH CONTRIBUTION", "Deposits and savings schemes"),
        ("BIL/000000000001/SIPG/ABCDEF", "Mutual funds"),
        ("EBA/NSE N  2025001/20250401120000", "ICICI Direct"),
        ("BIL/ONL/000000000001/NPS Trust/XB1", "NPS"),
    ],
)
def test_investments(text: str, provider: str) -> None:
    found = provider_in(text)
    assert found is not None and found.name == provider


def test_a_deposit_has_its_number() -> None:
    assert deposit_numbers("To RD Ac no 300025000001") == {"300025000001"}


@pytest.mark.parametrize(
    ("text", "out", "into", "category"),
    [
        ("NFS/CASH WDL/500000000001/S1/PUNE", "2000", "", "cash"),
        ("GIB/000000000001/DTAX      /1", "2000", "", "tax"),
        ("SMSChgsJan25-Mar25+GST", "17.70", "", "bank_charges"),
        ("BIL/INFT/ABC0000001/CC BillPay-0000/Self", "2000", "", "card_payment"),
        ("300000004444:Int.Pd:30-12-2024 to 29-03-2025", "", "2000", "interest"),
        ("CMS/ CMS1000000001/ICICI BANK LTD CREDIT CARD WIT", "", "2000", "refund"),
        ("ACH/Payment for PF Advan/CMP00000000000000001", "", "2000", "investment_sold"),
    ],
)
def test_categories(world: World, text: str, out: str, into: str, category: str) -> None:
    world.save(icici_cells([("2025-04-03", text, "", out, into)], **YEAR))
    assert world.snapshot().book.txns[0].category == category


def test_a_transfer_pairs_with_what_arrived_after_the_banks_charge(world: World) -> None:
    sent = ("2025-04-03", f"MMT/IMPS/500000000001/NA/ASHA SHARM/{IFSC}/chgRs5.00GSTRs0.90", "", "2005.90", "")
    world.save(icici_cells([sent], **YEAR))
    world.bank([("2025-04-03", "IMPS-500000000001-RAVI SHARMA-ICIC-XXXX4444-NA", "", "", "2000")])
    assert [t.pair_id is not None for t in world.book().txns] == [True, True]


def test_a_upi_address_alone_can_name_a_relative(world: World) -> None:
    world.bank([])
    world.save(icici_cells([
        ("2025-04-03", "UPI/500000000001/UPI/ashasharma1@oksbi/HDFC BANK LTD/", "", "2000", ""),
        ("2025-04-04", "UPI/500000000002/UPI/ashafoods@oksbi/HDFC BANK LTD/", "", "2000", ""),
    ], **YEAR))
    assert [t.other_owner for t in world.book().txns] == [world.ids["Asha"], None]


def test_an_address_seen_with_a_relatives_name_is_theirs_without_it_too(world: World) -> None:
    world.bank([])
    world.save(icici_cells([
        ("2025-04-03", "UPI/500000000001/UPI/runner42@oksbi/HDFC BANK LTD/", "", "2000", ""),
        ("2025-04-04", "UPI/ASHA SHARM/runner42@oksbi/UPI/HDFC BANK/500000000002/ICI1/", "", "2000", ""),
    ], **YEAR))
    assert [t.other_owner for t in world.book().txns] == [world.ids["Asha"]] * 2
