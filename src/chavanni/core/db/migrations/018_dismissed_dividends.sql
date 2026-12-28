-- Announced dividends the user took off the list. The announcements come from a feed and can be
-- downloaded again under other ids, so a row names the dividend itself, not its announcement.
CREATE TABLE dismissed_dividends (
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    symbol TEXT NOT NULL,
    raw_purpose TEXT NOT NULL,         -- NSE's own words, as in dividend_announcements
    announced_for TEXT NOT NULL,       -- COALESCE(ex_date, 'record ' || record_date), as in 017
    dismissed_at TEXT NOT NULL,
    PRIMARY KEY (account_id, symbol, raw_purpose, announced_for)
) STRICT;
