CREATE TABLE IF NOT EXISTS alert_time_quarantine (
    event_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    source TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    event_status TEXT NOT NULL,
    timestamp_quality TEXT NOT NULL,
    ingested_at DOUBLE PRECISION NOT NULL,
    raw_payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shadow_dispatch_attempts (
    notification_id TEXT NOT NULL REFERENCES notification_outbox(notification_id),
    attempt INTEGER NOT NULL,
    claimed_at DOUBLE PRECISION NOT NULL,
    accepted_at DOUBLE PRECISION,
    failed_at DOUBLE PRECISION,
    PRIMARY KEY (notification_id, attempt)
);

CREATE TABLE IF NOT EXISTS verified_shadow_receipts (
    notification_id TEXT PRIMARY KEY REFERENCES notification_outbox(notification_id),
    receipt_id TEXT NOT NULL REFERENCES shadow_delivery_receipts(receipt_id)
);

INSERT INTO schema_migrations(version) VALUES (16) ON CONFLICT (version) DO NOTHING;
