-- Migration 023: Avaya Diagnostic Traces (traceSBC/traceSM) and RTCPMON Voice Quality Telemetry
-- Provides isolated multi-leg call flow correlation and ground-truth media metrics.

CREATE TABLE IF NOT EXISTS avaya_trace_runs (
    trace_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    source_tool TEXT NOT NULL,
    primary_call_id TEXT NOT NULL,
    correlated_call_ids TEXT NOT NULL,
    b2bua_legs INTEGER NOT NULL,
    from_user TEXT NOT NULL,
    to_user TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    total_duration_ms REAL NOT NULL,
    final_status_code INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    total_hops INTEGER NOT NULL,
    hops_json TEXT NOT NULL,
    mermaid TEXT NOT NULL,
    gdpr_sanitized BOOLEAN NOT NULL DEFAULT TRUE,
    capture_point TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_avaya_trace_call_id ON avaya_trace_runs (primary_call_id);
CREATE INDEX IF NOT EXISTS idx_avaya_trace_tenant ON avaya_trace_runs (tenant);
CREATE INDEX IF NOT EXISTS idx_avaya_trace_created ON avaya_trace_runs (created_at DESC);

CREATE TABLE IF NOT EXISTS avaya_rtcpmon_records (
    record_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    call_id TEXT,
    calling_party TEXT,
    called_party TEXT,
    local_ip TEXT NOT NULL,
    remote_ip TEXT NOT NULL,
    codec TEXT NOT NULL,
    endpoint_model TEXT NOT NULL,
    packets_sent INTEGER NOT NULL,
    packets_lost INTEGER NOT NULL,
    loss_rate_pct REAL NOT NULL,
    discard_rate_pct REAL NOT NULL,
    jitter_mean_ms REAL NOT NULL,
    jitter_max_ms REAL NOT NULL,
    round_trip_delay_ms REAL NOT NULL,
    burst_duration_ms REAL NOT NULL,
    calculated_r_factor REAL,
    calculated_mos REAL,
    reported_r_factor REAL,
    reported_mos REAL,
    evidence_valid BOOLEAN NOT NULL,
    diagnostics_json TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_avaya_rtcp_call_id ON avaya_rtcpmon_records (call_id);
CREATE INDEX IF NOT EXISTS idx_avaya_rtcp_tenant ON avaya_rtcpmon_records (tenant);
CREATE INDEX IF NOT EXISTS idx_avaya_rtcp_created ON avaya_rtcpmon_records (created_at DESC);
