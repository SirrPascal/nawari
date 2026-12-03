CREATE TABLE IF NOT EXISTS ai_investigation_contracts (
    contract_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    evidence_citations_json TEXT NOT NULL DEFAULT '[]',
    confidence_score DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    groundedness_score DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    is_sanitized BOOLEAN NOT NULL DEFAULT TRUE,
    conclusion TEXT NOT NULL,
    model_name TEXT NOT NULL DEFAULT 'nawari-deterministic-grounded-v1',
    created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS platform_deep_health_checks (
    check_id TEXT PRIMARY KEY,
    timestamp DOUBLE PRECISION NOT NULL,
    component TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('healthy', 'degraded', 'unhealthy')),
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    details_json TEXT NOT NULL DEFAULT '{}'
);
