"""Give the demo family eighteen made-up stocks and ETFs in the US and as many in India, one of each without a price."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from chavanni.core.clock import today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx

NAMES = (
    "Amber Foods", "Birch Semiconductor", "Cedar Bank", "Dahlia 500 ETF", "Elm Software", "Fern Motors",
    "Garnet Pharma", "Hazel Energy", "Indigo Retail", "Juniper Data Centres", "Kite Aviation", "Lotus Paints",
    "Maple Cloud", "Nutmeg Hotels", "Olive Consumer Products", "Pine Steel", "Quartz Cement", "Rowan Media",
)
# More units in India, where the demo family has large holdings already.
MARKETS = (("USD", "Inc", "US", 10), ("INR", "Ltd", "IN", 1000))


def main() -> None:
    conn = connect_rw(Config.load().db_path)
    now = datetime.now(UTC).isoformat()
    today = today_ist().isoformat()
    bought = (today_ist() - timedelta(days=200)).isoformat()

    def add(table: str, **values: object) -> int:
        marks = ", ".join("?" * len(values))
        # A sample rate or price of the same day stays.
        done = conn.execute(
            f"INSERT OR IGNORE INTO {table} ({', '.join(values)}) VALUES ({marks})", tuple(values.values())
        )
        return int(done.lastrowid or 0)

    try:
        with write_tx(conn):
            for on in (bought, today):
                add("fx_rates", base="USD", quote="INR", as_of=on, source="manual", rate="90")
            people = [r["pan"] for r in conn.execute("SELECT pan FROM pans ORDER BY label")]
            for currency, ending, country, units in MARKETS:
                accounts = [
                    add("accounts", kind="demat", institution=f"Sample {country} Broker", external_id=f"{country}{n}",
                        owner_pan=pan, status="confirmed", created_at=now)
                    for n, pan in enumerate(people)
                ]
                for i, name in enumerate(NAMES):
                    etf = name.endswith("ETF")
                    stock = add(
                        "instruments", kind="etf" if etf else "equity", name=name if etf else f"{name} {ending}",
                        ticker=name.split()[0][:4].upper(), currency=currency,
                        isin=f"INE{i:03d}Z01011" if currency == "INR" else None,
                    )
                    # Each about a sixth smaller than the one before, and some held by both people.
                    price = 2000 * 0.84**i
                    for n, account in enumerate(accounts[: 1 + (i % 3 == 0)]):
                        add("ledger_events", event_type="BUY", account_id=account, instrument_id=stock, trade_date=bought,
                            quantity=str(units), price="0", amount=f"{price * units * 0.8:.2f}", fees="0", source_kind="manual",
                            dedup_key=f"stock-{country}-{i}-{n}", detail="{}", created_at=now, currency=currency)
                    if name != NAMES[-1]:
                        add("prices", instrument_id=stock, as_of=today, source="manual", price=f"{price:.2f}", currency=currency)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
