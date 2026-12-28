-- Dividends NSE announced for the whole market, from the daily file that also lists corporate
-- actions. They are kept apart from `corporate_action_feed` so nothing proposes them as actions.
CREATE TABLE dividend_announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    isin TEXT,                         -- As held before the ex-date; NULL when no price file settled it
    isin_file_date TEXT,               -- YYYY-MM-DD, the daily file `isin` comes from
    ex_date TEXT,                      -- YYYY-MM-DD, NULL when NSE gave only a record date
    record_date TEXT,                  -- YYYY-MM-DD
    raw_purpose TEXT NOT NULL,         -- NSE's own words, e.g. 'INTDIV - RS 3 PER SH'
    amount_per_share TEXT,             -- Rupees (decimal string), NULL when the words aren't clear
    first_file_date TEXT NOT NULL,     -- YYYY-MM-DD, the earliest daily file read that lists it
    last_file_date TEXT NOT NULL,      -- YYYY-MM-DD, the latest one
    CHECK (ex_date IS NOT NULL OR record_date IS NOT NULL)
) STRICT;

-- A share can have two dividends on one day, so NSE's words are part of what makes a row.
CREATE UNIQUE INDEX uq_dividend_announcements
    ON dividend_announcements(symbol, raw_purpose, COALESCE(ex_date, 'record ' || record_date));

CREATE INDEX idx_dividend_announcements_isin ON dividend_announcements(isin, ex_date);

-- The daily files read in full for dividends. The earliest is where coverage starts. NSE lists a
-- dividend in every file up to its ex-date, so one missing from a later file in that time was changed
-- or withdrawn: a `file_date` after its `last_file_date` and not after COALESCE(ex_date, record_date).
CREATE TABLE dividend_announcement_files (
    file_date TEXT PRIMARY KEY,        -- YYYY-MM-DD
    source_file TEXT NOT NULL,         -- e.g. PR211226.zip/bc21122026.csv
    source_url TEXT NOT NULL,
    fetched_at TEXT NOT NULL
) STRICT;
