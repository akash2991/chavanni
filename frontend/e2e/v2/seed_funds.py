"""Give one person of the demo family three made-up funds with many of the same shares, one of them a tax saver."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from chavanni.core.clock import today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx

# Name, AMFI heading, units, and the shares it holds with their weights.
FUNDS = (
    ("Maple Large Cap Fund - Direct Plan - Growth", "Equity Scheme", "Large Cap Fund", 3000, {"INE040A01034": 50, "INE009A01021": 50}),
    ("Maple Nifty 50 Index Fund - Direct Plan - Growth", "Other Scheme", "Index Funds", 1500, {"INE040A01034": 40, "INE009A01021": 40, "INE002A01018": 20}),
    ("Maple ELSS Tax Saver Fund - Direct Plan - Growth", "Equity Scheme", "ELSS", 600, {"INE040A01034": 60, "INE002A01018": 40}),
)


def main() -> None:
    conn = connect_rw(Config.load().db_path)
    now = datetime.now(UTC).isoformat()
    today = today_ist()
    bought = (today - timedelta(days=4 * 365)).isoformat()
    month = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")

    def add(table: str, **values: object) -> int:
        marks = ", ".join("?" * len(values))
        return int(conn.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({marks})", tuple(values.values())).lastrowid or 0)

    try:
        with write_tx(conn):
            owner = conn.execute("SELECT pan FROM pans ORDER BY is_primary DESC, label").fetchone()["pan"]
            folio = add("accounts", kind="mf_folio", institution="Maple AMC", external_id="MAPLE-1", owner_pan=owner,
                        status="confirmed", created_at=now)
            for n, (name, category, sub_category, units, shares) in enumerate(FUNDS):
                fund = add("instruments", kind="mutual_fund", isin=f"INF999Z0{n}01{n}", name=name, category=category,
                           sub_category=sub_category, currency="INR")
                add("ledger_events", event_type="BUY", account_id=folio, instrument_id=fund, trade_date=bought,
                    quantity=str(units), price="10", amount=str(units * 10), fees="0", source_kind="manual",
                    dedup_key=f"maple-{n}", detail="{}", created_at=now, currency="INR")
                add("prices", instrument_id=fund, as_of=today.isoformat(), source="manual", price="12", currency="INR")
                for isin, weight in shares.items():
                    add("mf_portfolio_holdings", scheme_id=fund, month=month, holding_isin=isin, holding_name=f"Share {isin[3:6]}",
                        weight=str(weight), asset_type="equity", is_hedged=0, source="manual")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
