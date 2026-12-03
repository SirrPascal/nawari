CREATE TABLE IF NOT EXISTS alert_ownership_registry (
    domain TEXT PRIMARY KEY,
    owner_system TEXT NOT NULL,
    description TEXT NOT NULL,
    dedup_window_seconds INTEGER NOT NULL DEFAULT 300,
    priority INTEGER NOT NULL DEFAULT 10,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS escalation_policies (
    policy_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tenant TEXT NOT NULL DEFAULT 'default',
    domain TEXT NOT NULL DEFAULT 'all',
    severity_trigger TEXT NOT NULL DEFAULT 'critical',
    ack_timeout_seconds INTEGER NOT NULL DEFAULT 900,
    tier1_target TEXT NOT NULL,
    tier2_target TEXT NOT NULL,
    manager_target TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS incident_escalations (
    escalation_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    policy_id TEXT NOT NULL,
    current_tier INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL DEFAULT 'escalating' CHECK (state IN ('escalating', 'acknowledged', 'resolved', 'timed_out')),
    escalated_at DOUBLE PRECISION NOT NULL,
    last_tier_advanced_at DOUBLE PRECISION NOT NULL,
    acknowledged_at DOUBLE PRECISION,
    acknowledged_by TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS alert_inhibition_rules (
    rule_id TEXT PRIMARY KEY,
    source_match_domain TEXT NOT NULL,
    source_match_severity TEXT NOT NULL,
    target_match_domain TEXT NOT NULL,
    target_match_severity TEXT NOT NULL,
    equal_labels_json TEXT NOT NULL DEFAULT '["device_id"]',
    description TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE
);
