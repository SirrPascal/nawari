CREATE TABLE IF NOT EXISTS canonical_telemetry_events (
    event_id TEXT PRIMARY KEY,
    event_timestamp DOUBLE PRECISION NOT NULL,
    observed_timestamp DOUBLE PRECISION NOT NULL,
    ingestion_timestamp DOUBLE PRECISION NOT NULL,
    source_system TEXT NOT NULL,
    source_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('critical', 'warning', 'info', 'debug')),
    event_type TEXT NOT NULL,
    message TEXT NOT NULL,
    attributes_json TEXT NOT NULL DEFAULT '{}',
    correlation_id TEXT,
    is_delayed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_canonical_events_entity ON canonical_telemetry_events(entity_id);
CREATE INDEX IF NOT EXISTS idx_canonical_events_time ON canonical_telemetry_events(event_timestamp);

CREATE TABLE IF NOT EXISTS agent_buffer_journal (
    journal_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    sequence_num BIGINT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'buffered' CHECK (status IN ('buffered', 'replaying', 'replayed', 'dropped')),
    buffered_at DOUBLE PRECISION NOT NULL,
    replayed_at DOUBLE PRECISION,
    retry_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS telemetry_retention_policies (
    telemetry_type TEXT PRIMARY KEY,
    retention_days INTEGER NOT NULL DEFAULT 30,
    max_records BIGINT DEFAULT 1000000,
    last_pruned_at DOUBLE PRECISION DEFAULT 0
);
