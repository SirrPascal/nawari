-- 015_shadow_pipeline_and_receipts.sql
-- Work Package: Stage 1.1 Complete Centralized Alerting Shadow Mode Verification & Receiver Evidence

-- 1. Persistent Shadow Delivery Receipts (Immutable evidence that Alertmanager delivered to the shadow sink)
CREATE TABLE IF NOT EXISTS shadow_delivery_receipts (
    receipt_id TEXT PRIMARY KEY,
    received_at DOUBLE PRECISION NOT NULL,
    receiver_name TEXT NOT NULL,
    status TEXT NOT NULL,
    alert_count INTEGER NOT NULL DEFAULT 0,
    incident_id TEXT,
    fingerprint TEXT,
    raw_headers_json TEXT NOT NULL DEFAULT '{}',
    raw_payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_shadow_receipts_lookup
    ON shadow_delivery_receipts(received_at DESC);

CREATE INDEX IF NOT EXISTS idx_shadow_receipts_incident
    ON shadow_delivery_receipts(incident_id, status);

-- Register schema migration
INSERT INTO schema_migrations(version) VALUES (15) ON CONFLICT (version) DO NOTHING;
