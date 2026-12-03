-- 014_centralized_alerting_and_outbox.sql
-- Work Package: Centralized Alerting Ingestion, Deduplication, and Durable Notification Outbox (Stage 1: Shadow Mode)

-- 1. Ingested Alert Source Events (Immutable raw audit log of ingested alerts)
CREATE TABLE IF NOT EXISTS alert_source_events (
    event_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    source TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    canonical_entity_id TEXT,
    severity INTEGER NOT NULL DEFAULT 2,
    status TEXT NOT NULL CHECK (status IN ('firing', 'resolved')),
    title TEXT NOT NULL,
    message TEXT,
    observed_at DOUBLE PRECISION NOT NULL,
    ingested_at DOUBLE PRECISION NOT NULL,
    incident_id TEXT,
    is_provisional BOOLEAN NOT NULL DEFAULT FALSE,
    is_shadow BOOLEAN NOT NULL DEFAULT TRUE,
    raw_payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_alert_source_events_lookup
    ON alert_source_events(tenant, source, source_event_id, observed_at);

CREATE INDEX IF NOT EXISTS idx_alert_source_events_canonical
    ON alert_source_events(tenant, canonical_entity_id, status);

-- 2. Durable Notification Outbox
CREATE TABLE IF NOT EXISTS notification_outbox (
    notification_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    destination TEXT NOT NULL,
    channel TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'delivered', 'failed', 'shadow_suppressed')),
    payload_json TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at DOUBLE PRECISION NOT NULL,
    delivered_at DOUBLE PRECISION,
    last_error TEXT
);

CREATE INDEX IF NOT EXISTS idx_notification_outbox_lookup
    ON notification_outbox(tenant, state, created_at);

-- Register schema migration
INSERT INTO schema_migrations(version) VALUES (14) ON CONFLICT (version) DO NOTHING;
