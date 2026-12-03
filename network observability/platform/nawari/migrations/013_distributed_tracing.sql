-- 013_distributed_tracing.sql
-- Persistent correlation between OpenTelemetry traces, incidents, synthetic runs, and API operations.

CREATE TABLE IF NOT EXISTS trace_correlation_links (
    link_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    traceparent TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    service_name TEXT NOT NULL,
    operation_name TEXT NOT NULL,
    duration_ms DOUBLE PRECISION NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('OK', 'ERROR')),
    attributes_json TEXT,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_trace_links_lookup
    ON trace_correlation_links(tenant, entity_type, entity_id);

CREATE INDEX IF NOT EXISTS idx_trace_links_trace_id
    ON trace_correlation_links(tenant, trace_id);
