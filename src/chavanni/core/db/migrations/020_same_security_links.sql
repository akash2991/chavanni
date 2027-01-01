-- A link can also say that a holding saved without an ISIN is the same security as one that has an
-- ISIN. It has no date, no old ISIN and no corporate action, because nothing changed on any day.
CREATE TABLE instrument_links_new (
    id INTEGER PRIMARY KEY,
    old_instrument_id INTEGER NOT NULL REFERENCES instruments(id),
    new_instrument_id INTEGER NOT NULL REFERENCES instruments(id),
    action_id INTEGER REFERENCES corporate_actions(id),
    old_isin TEXT,
    new_isin TEXT NOT NULL,
    changed_on TEXT,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    undone_at TEXT,
    moved_rows TEXT NOT NULL DEFAULT '{}',
    CHECK (old_instrument_id <> new_instrument_id),
    CHECK ((old_isin IS NULL) = (changed_on IS NULL)),
    CHECK (changed_on IS NOT NULL OR action_id IS NULL)
) STRICT;

INSERT INTO instrument_links_new (
    id, old_instrument_id, new_instrument_id, action_id, old_isin, new_isin,
    changed_on, source, created_at, undone_at, moved_rows
)
SELECT id, old_instrument_id, new_instrument_id, action_id, old_isin, new_isin,
       changed_on, source, created_at, undone_at, moved_rows
FROM instrument_links;

DROP TABLE instrument_links;
ALTER TABLE instrument_links_new RENAME TO instrument_links;

CREATE INDEX idx_instrument_links_old ON instrument_links(old_instrument_id);
CREATE INDEX idx_instrument_links_new ON instrument_links(new_instrument_id);
CREATE INDEX idx_instrument_links_action ON instrument_links(action_id);
CREATE UNIQUE INDEX uq_instrument_links_active_old
    ON instrument_links(old_instrument_id)
    WHERE undone_at IS NULL;
