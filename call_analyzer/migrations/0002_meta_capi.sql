-- Lead stages sent to Meta's Conversions API (see meta_capi.py): one row per opportunity and stage, so each stage a
-- Facebook lead reaches is sent once. A 'failed' or 'test' row doesn't stop the stage being sent again (for real).
CREATE TABLE meta_events (
    opportunity_id  TEXT NOT NULL,
    stage           TEXT NOT NULL,     -- the CRM stage value, which is the event's name
    lead_id         TEXT NOT NULL,     -- Meta's lead ID (digits only)
    event_time      TEXT NOT NULL,     -- when the lead reached the stage (ISO 8601 UTC)
    status          TEXT NOT NULL,     -- sent | test (sent with the test event code) | failed (Meta refused it)
    error           TEXT,
    attempts        INTEGER NOT NULL DEFAULT 1,
    sent_at         TEXT NOT NULL,     -- the last attempt
    PRIMARY KEY (opportunity_id, stage)
);
CREATE INDEX idx_meta_events_sent ON meta_events(sent_at);
