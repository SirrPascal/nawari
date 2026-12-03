-- 011_fault_localization_and_platform_resilience.sql
-- Fault Localization, Genuine Interface Metrics, AI Tracing, and Platform Resilience

-- 1. Genuine Interface Metrics & Traffic History (64-bit Counters & Rate Calculations)
CREATE TABLE IF NOT EXISTS device_interface_metrics (
    tenant TEXT NOT NULL,
    device_id TEXT NOT NULL,
    port_name TEXT NOT NULL,
    observed_at DOUBLE PRECISION NOT NULL,
    in_octets BIGINT NOT NULL DEFAULT 0,
    out_octets BIGINT NOT NULL DEFAULT 0,
    in_bps DOUBLE PRECISION,
    out_bps DOUBLE PRECISION,
    in_errors INTEGER NOT NULL DEFAULT 0,
    out_errors INTEGER NOT NULL DEFAULT 0,
    in_discards INTEGER NOT NULL DEFAULT 0,
    out_discards INTEGER NOT NULL DEFAULT 0,
    speed_mbps DOUBLE PRECISION,
    utilization_in_pct DOUBLE PRECISION,
    utilization_out_pct DOUBLE PRECISION,
    PRIMARY KEY (tenant, device_id, port_name, observed_at)
);

CREATE INDEX IF NOT EXISTS idx_device_interface_metrics_lookup
    ON device_interface_metrics(tenant, device_id, port_name, observed_at DESC);

-- 2. Traversed Path Segments for Evidence-Based Fault Localization
CREATE TABLE IF NOT EXISTS path_segments (
    tenant TEXT NOT NULL,
    segment_id TEXT NOT NULL,
    name TEXT NOT NULL,
    segment_type TEXT NOT NULL CHECK (segment_type IN ('edge_access', 'core_link', 'gateway_transit', 'wan_circuit', 'internet_transit', 'service_link')),
    source_node TEXT NOT NULL,
    target_node TEXT NOT NULL,
    speed_mbps DOUBLE PRECISION,
    health_status TEXT NOT NULL DEFAULT 'healthy' CHECK (health_status IN ('healthy', 'degraded', 'failing', 'unknown')),
    last_evaluated_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, segment_id)
);

CREATE INDEX IF NOT EXISTS idx_path_segments_search
    ON path_segments(tenant, segment_type, health_status);

-- 3. Path-to-Segment Mappings (Traversed Segments per Probe Test)
CREATE TABLE IF NOT EXISTS path_segment_mappings (
    tenant TEXT NOT NULL,
    test_id TEXT NOT NULL,
    segment_id TEXT NOT NULL,
    hop_order INTEGER NOT NULL,
    PRIMARY KEY (tenant, test_id, segment_id)
);

-- 4. Fault Localization Analysis Runs
CREATE TABLE IF NOT EXISTS fault_localization_runs (
    run_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    incident_id TEXT,
    analyzed_at DOUBLE PRECISION NOT NULL,
    total_paths INTEGER NOT NULL,
    degraded_paths INTEGER NOT NULL,
    healthy_paths INTEGER NOT NULL,
    classification TEXT NOT NULL CHECK (classification IN ('observed', 'supported_inference', 'candidate_hypothesis', 'inconclusive')),
    candidate_segments_json TEXT NOT NULL DEFAULT '[]',
    uncertainty_note TEXT,
    supporting_paths_json TEXT NOT NULL DEFAULT '[]',
    contradicting_paths_json TEXT NOT NULL DEFAULT '[]',
    evidence_summary TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_fault_localization_runs_lookup
    ON fault_localization_runs(tenant, analyzed_at DESC);

-- 5. AI Investigation Observability Traces
CREATE TABLE IF NOT EXISTS ai_investigation_traces (
    trace_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    investigation_id TEXT NOT NULL,
    target_entity_id TEXT NOT NULL,
    target_type TEXT NOT NULL,
    model_name TEXT NOT NULL,
    duration_ms DOUBLE PRECISION NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('success', 'partial', 'failed')),
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    tokens_prompt INTEGER DEFAULT 0,
    tokens_completion INTEGER DEFAULT 0,
    cost_estimate_usd DOUBLE PRECISION DEFAULT 0.0,
    evidence_ids_json TEXT NOT NULL DEFAULT '[]',
    traceparent TEXT,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_investigation_traces_lookup
    ON ai_investigation_traces(tenant, created_at DESC);

-- 6. Platform Resilience & Backup Telemetry
CREATE TABLE IF NOT EXISTS platform_resilience_records (
    record_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    component TEXT NOT NULL,
    last_backup_at DOUBLE PRECISION,
    last_restore_test_at DOUBLE PRECISION,
    restore_test_status TEXT CHECK (restore_test_status IN ('passed', 'failed', 'pending', 'unverified')),
    measured_rpo_seconds DOUBLE PRECISION,
    measured_rto_seconds DOUBLE PRECISION,
    target_rpo_seconds DOUBLE PRECISION,
    target_rto_seconds DOUBLE PRECISION,
    status TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    updated_at DOUBLE PRECISION NOT NULL
);

-- 7. Agent Buffered Telemetry (Durable Store-and-Forward Queue)
CREATE TABLE IF NOT EXISTS agent_buffered_telemetry (
    buffer_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    sequence_number BIGINT NOT NULL,
    measured_at DOUBLE PRECISION NOT NULL,
    buffered_at DOUBLE PRECISION NOT NULL,
    ingested_at DOUBLE PRECISION,
    status TEXT NOT NULL CHECK (status IN ('buffered', 'replayed', 'dropped')),
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agent_buffer_search
    ON agent_buffered_telemetry(tenant, agent_id, status, sequence_number ASC);
