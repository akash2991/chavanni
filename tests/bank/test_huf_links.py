"""A HUF's PAN: a placeholder until it is added, then linked only when the person says so."""

from __future__ import annotations

import pytest

from chavanni.core.bank import store
from chavanni.core.bank.huf_links import (
    HufLinkError,
    link_huf,
    linked_hufs,
    unlink_huf,
    unlinked_owners,
)
from chavanni.core.db.connect import write_tx
from tests.bank.world import NOW, World
from tests.support.bank_files import axis_cells

# Made up: a sample PAN with the letter that marks a HUF's.
HUF_PAN = "FGHIJ5678K".replace("I", "H")
RAVI_HUF = "huf:ravi sharma"


@pytest.fixture
def family(world: World) -> World:
    """Ravi and his HUF, of one name, both paid by Asha."""
    world.bank(
        [
            ("2025-05-01", "NEFT DR-UTIB0000001-RAVI SHARMA HUF-NETBANK, MUM-HDFCN52025050100001", "", "700", ""),
            ("2025-05-02", "NEFT DR-SBIN0000001-RAVI SHARMA-NETBANK, MUM-HDFCN52025050200002", "", "800", ""),
            ("2025-05-03", "UPI-BLUE CAB-9000000001@YBL-UTIB0000001-500000000042-RIDE", "", "90", ""),
        ]
    )
    world.bank([("2025-05-02", "NEFT*HDFC0099999*HDFCN52025050200002*ASHA SHARMA", "", "", "800")], who="Ravi")
    world.save(axis_cells([("2025-05-01", "NEFT/HDFCN52025050100001/ASHA SHARMA", "", "", "700")]))
    return world


def add_pan(world: World, pan: str = HUF_PAN, label: str = "Ravi Sharma HUF") -> str:
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, ?, 0, ?)", (pan, label, NOW)
        )
    return str(world.conn.execute("SELECT pan_id FROM pans WHERE pan = ?", (pan,)).fetchone()[0])


def picture(world: World, huf: str) -> list[tuple[object, ...]]:
    """Every row's figures, category and other side, with the HUF under one name."""
    def name(owner: str | None) -> str | None:
        return "HUF" if owner == huf else owner

    return [
        (t.id, t.posted, t.debit, t.credit, t.balance, t.category, t.source, t.pair_id,
         name(t.account.owner_id), name(t.other_owner))
        for t in world.book().txns
    ]


def test_a_placeholder_without_any_pan(family: World) -> None:
    huf, = unlinked_owners(family.conn)
    assert (huf.id, huf.label, huf.is_huf, huf.matches) == (RAVI_HUF, "Ravi Sharma HUF", True, [])
    assert family.conn.execute("SELECT count(*) FROM pans").fetchone()[0] == 2


def test_adding_the_pan_offers_it_and_changes_nothing(family: World) -> None:
    before = picture(family, RAVI_HUF)
    pan_id = add_pan(family)
    assert [m.pan_id for m in unlinked_owners(family.conn)[0].matches] == [pan_id]
    assert picture(family, RAVI_HUF) == before
    assert linked_hufs(family.conn) == {}


def test_linking_moves_everything_and_undo_puts_it_back(family: World) -> None:
    store.set_family_name(family.conn, "RAVEE FAMILY FUND", RAVI_HUF)
    cab = next(t for t in family.book().txns if "BLUE CAB" in t.narration)
    store.set_choice(family.conn, cab.id, "medical")
    before, dump = picture(family, RAVI_HUF), owners(family)
    pan_id = add_pan(family)
    link_huf(family.conn, RAVI_HUF, pan_id)
    assert picture(family, pan_id) == before
    assert unlinked_owners(family.conn) == []
    assert linked_hufs(family.conn) == {pan_id: "Ravi Sharma HUF"}
    assert RAVI_HUF not in str(owners(family))
    unlink_huf(family.conn, pan_id)
    assert (picture(family, RAVI_HUF), owners(family)) == (before, dump)


def owners(world: World) -> list[tuple[object, ...]]:
    return [
        tuple(r) for table in ("SELECT id, owner_kind, owner_id, owner_label FROM bank_accounts ORDER BY id",
                               "SELECT name, owner_id FROM bank_names ORDER BY name")
        for r in world.conn.execute(table)
    ]


def test_the_person_and_the_huf_of_one_name_stay_apart(family: World) -> None:
    pan_id = add_pan(family)
    link_huf(family.conn, RAVI_HUF, pan_id)
    sent = {t.debit: t.other_owner for t in family.book().txns if t.debit and "NEFT" in t.narration}
    assert {int(k): v for k, v in sent.items()} == {700: pan_id, 800: family.ids["Ravi"]}


def test_later_statements_go_to_the_linked_person(family: World) -> None:
    pan_id = add_pan(family)
    link_huf(family.conn, RAVI_HUF, pan_id)
    family.save(axis_cells([("2026-04-02", "INTEREST", "", "", "5")], opening="10700", start="2026-04-01",
                           end="2026-06-30"))
    family.save(axis_cells([("2025-05-01", "INTEREST", "", "", "6")], number="920000000004444"))
    assert {a.owner_id for a in store.load_accounts(family.conn) if a.owner_kind == store.HUF} == {pan_id}
    unlink_huf(family.conn, pan_id)
    assert {a.owner_id for a in store.load_accounts(family.conn) if a.owner_kind == store.HUF} == {RAVI_HUF}


def test_what_is_never_offered_or_accepted(family: World) -> None:
    other = add_pan(family, "PQRST6789K".replace("S", "H"), "Meena HUF")
    assert unlinked_owners(family.conn)[0].matches == []
    with pytest.raises(HufLinkError, match="4th letter"):
        link_huf(family.conn, RAVI_HUF, family.ids["Ravi"])
    with pytest.raises(HufLinkError, match="isn't there"):
        link_huf(family.conn, "huf:nobody", other)
    with pytest.raises(HufLinkError, match="isn't linked"):
        unlink_huf(family.conn, other)


def test_a_huf_pan_is_never_taken_for_the_person_of_a_new_account(world: World) -> None:
    add_pan(world, label="Ravi")
    world.bank([("2025-05-02", "INTEREST", "", "", "1")], who="Ravi")
    assert [a.owner_id for a in store.load_accounts(world.conn)] == [world.ids["Ravi"]]
