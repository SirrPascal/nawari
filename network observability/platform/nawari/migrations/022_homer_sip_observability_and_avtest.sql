-- Migration 021: HOMER SIP Observability, Native HEPv3 Capture, and AVTEST Correlation
-- Tracks genuine isolated SIP test executions, Call-IDs, and HOMER ladder references.

CREATE TABLE IF NOT EXISTS avtest_sip_correlations (
    avtest_run_id TEXT PRIMARY KEY,
    action_id TEXT NOT NULL,
    tenant TEXT NOT NULL,
    target_extension TEXT NOT NULL,
    test_name TEXT NOT NULL,
    sip_call_id TEXT NOT NULL,
    capture_source_id TEXT NOT NULL,
    homer_reference TEXT NOT NULL,
    actual_code INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    setup_duration_ms REAL NOT NULL,
    correlation_status TEXT NOT NULL,
    source_timestamp TEXT NOT NULL,
    ladder_json TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_avtest_sip_call_id ON avtest_sip_correlations (sip_call_id);
CREATE INDEX IF NOT EXISTS idx_avtest_sip_tenant ON avtest_sip_correlations (tenant);
CREATE INDEX IF NOT EXISTS idx_avtest_sip_created ON avtest_sip_correlations (created_at DESC);
