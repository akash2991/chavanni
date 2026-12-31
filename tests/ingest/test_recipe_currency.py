"""Broker recipes for files in a currency other than rupees (#337)."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.ingest.parsers import mapped
from chavanni.core.ingest.parsers.mapped import (
    MappingQuestionsError,
    parse_mapped,
    parse_with_recipe,
    save_mapping,
)
from chavanni.core.ingest.parsers.mapped_columns import load_table
from chavanni.core.ingest.pipeline import reverse_import
from chavanni.core.ingest.pipeline.commit import commit_import
from chavanni.core.ingest.pipeline.preview import preview_import
from chavanni.core.ingest.pipeline.reread import commit_reread_import, reread_import_preview
from chavanni.core.ingest.recipes import load_bundled_recipes, store
from chavanni.core.ingest.recipes.contribute import (
    ContributionUnsafeError,
    extract_safe_contribution_spec,
)
from chavanni.core.ingest.recipes.schema import RecipeValidationError, parse_recipe_toml
from chavanni.core.ledger.account_links import account_links
from chavanni.core.ledger.engine import compute_unmatched_sales, load_ledger

SAMPLE = Path(__file__).resolve().parents[1] / "fixtures/recipes/indmoney_us_trades/sample.xlsx"
TOML = (
    Path(__file__).resolve().parents[2]
    / "src/chavanni/core/ingest/recipes/bundled/indmoney_us_trades.toml"
).read_text(encoding="utf-8")
PAN = "ABCDE1234F"


def test_usd_import_commit_reread_and_reimport(tmp_path: Path) -> None:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    try:
        # A rupee share under the same ticker must never receive the dollar trades.
        conn.execute(
            "INSERT INTO instruments (kind, ticker, exchange, name, currency) "
            "VALUES ('equity', 'ZZTA', 'NSE', 'Rupee Namesake', 'INR')"
        )
        conn.commit()
        raw = SAMPLE.read_bytes()
        preview = preview_import(conn, raw, "trades.xlsx")
        result = commit_import(
            conn,
            cfg,
            preview,
            raw,
            pan_confirmations={preview.accounts[0].account_key: PAN},
        )
        rows = conn.execute(
            "SELECT i.currency AS ic, e.currency AS ec, i.name AS name, e.quantity, e.amount "
            "FROM ledger_events e JOIN instruments i ON i.id = e.instrument_id"
        ).fetchall()
        assert len(rows) == 3
        assert {(r["ic"], r["ec"]) for r in rows} == {("USD", "USD")}
        assert "Rupee Namesake" not in {r["name"] for r in rows}
        assert sorted(Decimal(r["quantity"]) for r in rows)[0] == Decimal("0.123456789")
        assert compute_unmatched_sales(load_ledger(conn, basis="native")) == []

        again = preview_import(conn, raw, "trades.xlsx")
        assert [d for d in again.diff_events if d.status != "duplicate"] == []

        # Reading the saved file again keeps it in dollars.
        reread, reread_bytes, context = reread_import_preview(conn, cfg, result.import_file_id)
        commit_reread_import(conn, cfg, reread, reread_bytes, context)
        assert {
            r[0] for r in conn.execute("SELECT DISTINCT currency FROM ledger_events")
        } == {"USD"}
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('currency = "USD"', 'currency = "JPY"'),
        ('kind = "shares_etf"', 'kind = "mutual_fund"'),
        ('  "ticker",\n', '  "name",\n'),
        ('  "ignore",\n  "ignore",\n]', '  "isin",\n  "ignore",\n]'),
    ],
)
def test_dollar_recipe_refuses_what_it_cannot_read(old: str, new: str) -> None:
    assert old in TOML
    with pytest.raises(RecipeValidationError):
        parse_recipe_toml(TOML.replace(old, new), source="user")


def test_rupee_recipes_are_unchanged() -> None:
    for recipe in load_bundled_recipes():
        if recipe.id != "indmoney_us_trades":
            assert recipe.currency == "INR"
            assert "currency" not in recipe.to_mapping_dict(recipe.columns)


def test_contributing_a_dollar_mapping_is_refused() -> None:
    recipe = parse_recipe_toml(TOML, source="user")
    with pytest.raises(ContributionUnsafeError, match="rupees"):
        extract_safe_contribution_spec(recipe.to_mapping_dict(recipe.columns))


def _rupee_mapping() -> dict[str, object]:
    recipe = parse_recipe_toml(TOML, source="user")
    mapping = recipe.to_mapping_dict(recipe.columns)
    del mapping["currency"]
    return mapping


def test_matching_columns_by_hand_never_reads_dollar_headings_as_rupees() -> None:
    with pytest.raises(MappingQuestionsError) as refused:
        parse_mapped(None, SAMPLE.read_bytes(), "trades.xlsx", _rupee_mapping())
    assert any("is in dollars" in message for message in refused.value.errors)


def test_dollar_recipe_replaces_a_mapping_saved_in_rupees(tmp_path: Path) -> None:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    try:
        conn.execute(
            "INSERT INTO import_files (id, sha256, filename, source_kind, parser_version, "
            "imported_at, status) VALUES (1, 'x', 'x', 'column_mapping', 'x', '2026-01-01', "
            "'committed')"
        )
        save_mapping(conn, 1, {**_rupee_mapping(), "file_kind": "excel"})
        preview = preview_import(conn, SAMPLE.read_bytes(), "trades.xlsx")
        assert preview.recipe is not None
        assert preview.used_saved_mapping is False
    finally:
        conn.close()


def test_a_share_already_held_as_an_etf_stays_one(tmp_path: Path) -> None:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    try:
        _commit_all(conn, cfg, _csv("etf"), "a.csv")
        recipe = parse_recipe_toml(TOML, source="user")
        statement = parse_with_recipe(conn, SAMPLE.read_bytes(), "trades.xlsx", recipe)
        assert statement.instruments["ETF:ZZTB"].kind == "etf"
        assert statement.instruments["EQUITY:ZZTA"].kind == "equity"
    finally:
        conn.close()


def _commit_all(conn, cfg, raw: bytes, name: str):
    preview = preview_import(conn, raw, name)
    pans = {a.account_key: PAN for a in preview.unconfirmed_accounts}
    commit_import(conn, cfg, preview, raw, pan_confirmations=pans)
    return preview


def _csv(kind: str) -> bytes:
    return (
        "account,institution,kind,ticker,name,event_type,trade_date,currency,quantity,price,amount,fees\n"
        f"INDmoney,INDmoney,{kind},ZZTB,ZZTB,BUY,2026-05-04,USD,2,50.5,101.00,0.13\n"
    ).encode()


def _later_report(tmp_path: Path, side: str = "Buy") -> bytes:
    """The sample with one more trade, as a newer download of the same report."""
    book = openpyxl.load_workbook(SAMPLE)
    sheet = book.active
    sheet.insert_rows(5)
    row = ["2026-07-01", "ZZTB", side, 1, 60, 60, 0.08, "FILLED", "INDMONEY GLOBAL"]
    for column, value in enumerate(row, 1):
        sheet.cell(5, column, value)
    path = tmp_path / "later.xlsx"
    book.save(path)
    return path.read_bytes()


def _units(conn) -> Decimal:
    rows = conn.execute(
        "SELECT e.quantity FROM ledger_events e JOIN instruments i ON i.id = e.instrument_id "
        "WHERE i.ticker = 'ZZTB' AND e.event_type = 'BUY'"
    )
    return sum((Decimal(r[0]) for r in rows), Decimal(0))


@pytest.mark.parametrize("second_kind", [None, "equity"])
def test_a_later_report_never_repeats_trades_when_the_ticker_is_an_etf(
    tmp_path: Path, second_kind: str | None
) -> None:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    try:
        conn.execute(
            "INSERT INTO instruments (kind, ticker, name, currency) "
            "VALUES ('etf', 'ZZTB', 'ZZTB', 'USD')"
        )
        conn.commit()
        _commit_all(conn, cfg, SAMPLE.read_bytes(), "trades.xlsx")
        if second_kind:
            # Another US broker's file always saves the ticker as a share.
            conn.execute(
                "INSERT INTO instruments (kind, ticker, name, currency) "
                "VALUES (?, 'ZZTB', 'ZZTB', 'USD')",
                (second_kind,),
            )
            conn.commit()
        _commit_all(conn, cfg, _later_report(tmp_path), "later.xlsx")
        assert _units(conn) == Decimal(3)
    finally:
        conn.close()


@pytest.mark.parametrize("undone", [False, True])
def test_a_later_sale_stays_with_the_shares_this_account_holds(
    tmp_path: Path, undone: bool
) -> None:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    try:
        _commit_all(conn, cfg, SAMPLE.read_bytes(), "trades.xlsx")
        other = _csv("etf").replace(b"INDmoney,INDmoney", b"Other,Other")
        preview = preview_import(conn, other, "other.csv")
        pans = {a.account_key: PAN for a in preview.unconfirmed_accounts}
        result = commit_import(conn, cfg, preview, other, pan_confirmations=pans)
        if undone:
            reverse_import(conn, result.import_file_id)
        _commit_all(conn, cfg, _later_report(tmp_path, side="Sell"), "later.xlsx")
        assert compute_unmatched_sales(load_ledger(conn, basis="native")) == []
    finally:
        conn.close()


def _accounts(conn) -> list[tuple[str, str]]:
    return [(r["kind"], r["external_id"]) for r in conn.execute("SELECT * FROM accounts ORDER BY id")]


def test_the_dollar_report_is_a_foreign_broker_account_named_once(tmp_path: Path) -> None:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    try:
        preview = _commit_all(conn, cfg, SAMPLE.read_bytes(), "trades.xlsx")
        # Owner and account choices saved by an earlier import are stored under this key.
        assert [a.account_key for a in preview.accounts] == ["demat:INDmoney:INDmoney"]
        assert _accounts(conn) == [("broker", "INDmoney")]
        ledger = load_ledger(conn)
        (account_id,) = ledger.accounts
        links = account_links(ledger)
        assert links.is_foreign_broker(account_id)
        assert links.label(account_id) == "INDmoney"
        # A later Chavanni CSV of the same account adds to it.
        _commit_all(conn, cfg, _csv("equity"), "a.csv")
        assert _accounts(conn) == [("broker", "INDmoney")]
    finally:
        conn.close()


@pytest.mark.parametrize("number", ["INDmoney", "1234-5678"])
def test_the_dollar_report_joins_the_account_a_csv_already_made(
    tmp_path: Path, number: str
) -> None:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    try:
        csv = _csv("equity").replace(b"INDmoney,INDmoney", f"{number},{number}".encode())
        _commit_all(conn, cfg, csv, "a.csv")
        before = _accounts(conn)
        assert [kind for kind, _ in before] == ["demat"]
        toml = TOML.replace('default_account = "INDmoney"', f'default_account = "{number}"')
        recipe = parse_recipe_toml(toml, source="user")
        mapping = recipe.to_mapping_dict(recipe.columns)
        raw = SAMPLE.read_bytes()
        preview = preview_import(conn, raw, "trades.xlsx", mapping=mapping)
        pans = {a.account_key: PAN for a in preview.unconfirmed_accounts}
        commit_import(conn, cfg, preview, raw, pan_confirmations=pans)
        assert _accounts(conn) == before
        assert _units(conn) == Decimal(2)
    finally:
        conn.close()


def test_a_dollar_recipe_refuses_rupee_headings() -> None:
    mapping = _rupee_mapping() | {"currency": "USD"}
    raw = b"Date,Ticker,Side,Quantity,Amount (INR)\n2026-05-04,ZZTA,Buy,1,8500\n"
    mapping["fields"] = ["date", "ticker", "type", "quantity", "amount"]
    with pytest.raises(MappingQuestionsError) as refused:
        parse_mapped(None, raw, "a.csv", mapping)
    assert any("is in rupees" in message for message in refused.value.errors)


def test_a_trade_already_entered_as_an_etf_is_not_added_again(tmp_path: Path) -> None:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    try:
        _commit_all(conn, cfg, _csv("etf"), "a.csv")
        preview = preview_import(conn, SAMPLE.read_bytes(), "trades.xlsx")
        statuses = {d.status for d in preview.diff_events if d.quantity == Decimal(2)}
        assert statuses != {"new"}
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("heading", "in_dollars"),
    [
        ("($) Price", True),
        ("price_usd", True),
        ("PriceUSD", True),
        ("Price (US Dollars)", True),
        ("Price", False),
        ("Amount (INR, USD x rate)", False),
        ("Amount ₹ (converted from $)", False),
        ("Amount in Rs. @ USD rate", False),
        ("USD amount in INR", False),
        ("amount_usd_to_inr", False),
        ("Price (USD converted from INR)", True),
        ("Price (USD/INR)", True),
        ("INR price converted to US dollars", True),
    ],
)
def test_only_dollar_money_columns_are_refused(heading: str, in_dollars: bool) -> None:
    raw = f"Date,Ticker,Side,Quantity,{heading}\n2026-05-04,ZZTA,Buy,1,10\n".encode()
    mapping = {
        "fields": ["date", "ticker", "type", "quantity", "price"],
        "kind": "shares_etf",
        "account_name": "A",
        "type_source": "column",
        "words": {"Buy": "buy"},
        "instruments": {"ticker:zzta": {"ticker": "ZZTA", "different": True}},
    }
    try:
        parse_mapped(None, raw, "a.csv", mapping)
        errors: list[str] = []
    except MappingQuestionsError as exc:
        errors = exc.errors
    assert any("is in dollars" in message for message in errors) is in_dollars


def test_dollar_stt_is_never_read_as_rupees() -> None:
    raw = b"Date,Ticker,Side,Quantity,Price,STT (USD)\n2026-05-04,ZZTA,Buy,1,10,1\n"
    mapping = {
        "fields": ["date", "ticker", "type", "quantity", "price", "stt"],
        "kind": "shares_etf",
        "account_name": "A",
        "type_source": "column",
        "words": {"Buy": "buy"},
        "instruments": {"ticker:zzta": {"ticker": "ZZTA", "different": True}},
    }
    with pytest.raises(MappingQuestionsError) as refused:
        parse_mapped(None, raw, "a.csv", mapping)
    assert any("STT (USD)" in message and "is in dollars" in message for message in refused.value.errors)


def test_a_dollar_recipe_for_another_sheet_leaves_a_saved_mapping_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recipe = parse_recipe_toml(TOML, source="user")
    monkeypatch.setattr(store, "matching_enabled_recipes", lambda *_: [recipe])
    monkeypatch.setattr(mapped, "_saved_payload", lambda _row: {})
    table = load_table(SAMPLE.read_bytes(), "trades.xlsx")
    assert mapped._dollar_recipe_replaces(None, table, None)
    other = replace(table, selected_sheet="India")
    assert not mapped._dollar_recipe_replaces(None, other, None)
