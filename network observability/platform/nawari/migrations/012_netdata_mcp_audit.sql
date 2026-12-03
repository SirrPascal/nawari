-- 012_netdata_mcp_audit.sql
-- Durable, tamper-evident audit logging for Netdata MCP tools and live functions

CREATE TABLE IF NOT EXISTS netdata_mcp_audit_log (
    audit_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    target TEXT NOT NULL,
    duration_ms DOUBLE PRECISION NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('success', 'failed')),
    error TEXT,
    client_id TEXT NOT NULL DEFAULT 'default',
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_netdata_mcp_audit_log_lookup
    ON netdata_mcp_audit_log(tenant, client_id, created_at DESC);
