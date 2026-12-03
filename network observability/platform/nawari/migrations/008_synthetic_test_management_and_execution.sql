-- 008_synthetic_test_management_and_execution.sql
-- Synthetic Test Management Control Plane, Recurring Scheduler, and Real Test Run Results

-- 1. Test Definitions
CREATE TABLE IF NOT EXISTS test_definitions (
    tenant TEXT NOT NULL,
    test_id TEXT NOT NULL,
    name TEXT NOT NULL,
    test_type TEXT NOT NULL CHECK (test_type IN ('network', 'dns', 'http', 'path', 'voice', 'browser')),
    target TEXT NOT NULL,
    protocol TEXT NOT NULL CHECK (protocol IN ('ICMP', 'TCP', 'UDP', 'HTTP', 'HTTPS', 'DNS', 'SIP')),
    port INTEGER,
    interval_seconds INTEGER NOT NULL DEFAULT 60,
    timeout_seconds DOUBLE PRECISION NOT NULL DEFAULT 5.0,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    target_objective_ms DOUBLE PRECISION NOT NULL DEFAULT 100.0,
    config_json TEXT NOT NULL DEFAULT '{}',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, test_id)
);

CREATE INDEX IF NOT EXISTS idx_test_definitions_lookup
    ON test_definitions(tenant, test_type, enabled);

-- 2. Test Agent Assignments
CREATE TABLE IF NOT EXISTS test_agent_assignments (
    tenant TEXT NOT NULL,
    test_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    assigned_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, test_id, agent_id),
    FOREIGN KEY (tenant, test_id) REFERENCES test_definitions(tenant, test_id) ON DELETE CASCADE
);

-- 3. Test Runs
CREATE TABLE IF NOT EXISTS test_runs (
    run_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    test_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    scheduled_at DOUBLE PRECISION NOT NULL,
    started_at DOUBLE PRECISION,
    completed_at DOUBLE PRECISION,
    state TEXT NOT NULL CHECK (state IN ('scheduled', 'dispatched', 'running', 'succeeded', 'failed', 'timed_out', 'cancelled', 'expired')),
    error_message TEXT,
    FOREIGN KEY (tenant, test_id) REFERENCES test_definitions(tenant, test_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_test_runs_lookup
    ON test_runs(tenant, test_id, scheduled_at DESC);

-- 4. Test Results (Normalized Performance Observations)
CREATE TABLE IF NOT EXISTS test_results (
    result_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL UNIQUE,
    tenant TEXT NOT NULL,
    test_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    observed_at DOUBLE PRECISION NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('healthy', 'degraded', 'failing', 'error')),
    rtt_ms DOUBLE PRECISION,
    packet_loss_pct DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    jitter_ms DOUBLE PRECISION,
    dns_lookup_ms DOUBLE PRECISION,
    tcp_connect_ms DOUBLE PRECISION,
    tls_handshake_ms DOUBLE PRECISION,
    ttfb_ms DOUBLE PRECISION,
    http_status INTEGER,
    raw_metrics_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (run_id) REFERENCES test_runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_test_results_search
    ON test_results(tenant, test_id, observed_at DESC);

-- 5. Test Path Hops (Measured Network Traceroute / Hop Details)
CREATE TABLE IF NOT EXISTS test_path_hops (
    hop_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    tenant TEXT NOT NULL,
    test_id TEXT NOT NULL,
    hop_position INTEGER NOT NULL,
    hop_ip TEXT,
    hostname TEXT,
    rtt_ms DOUBLE PRECISION,
    probe_protocol TEXT NOT NULL DEFAULT 'ICMP',
    responded BOOLEAN NOT NULL DEFAULT TRUE,
    provenance TEXT NOT NULL DEFAULT 'traceroute_probe',
    attributes_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (run_id) REFERENCES test_runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_test_path_hops_lookup
    ON test_path_hops(run_id, hop_position ASC);
