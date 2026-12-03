-- 007_hardened_enrollment_and_incident_persistence.sql
-- Work Packages B & G: Hardened Enrollment, Challenge Tracking, Audit Logging, and Persistent Incident Store

-- 1. Bootstrap Enrollments (Short-lived, single-use, pre-authorized device enrollment)
CREATE TABLE IF NOT EXISTS bootstrap_enrollments (
    tenant TEXT NOT NULL,
    bootstrap_token_hash TEXT PRIMARY KEY,
    allowed_serial TEXT,
    allowed_chassis_uuid TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    used_at DOUBLE PRECISION,
    enrolled_endpoint_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_bootstrap_enrollments_lookup
    ON bootstrap_enrollments(tenant, expires_at, used_at);

-- 2. Enrollment Challenges (Server-side nonce challenge-response for replay protection)
CREATE TABLE IF NOT EXISTS enrollment_challenges (
    tenant TEXT NOT NULL,
    nonce TEXT PRIMARY KEY,
    issued_at DOUBLE PRECISION NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    consumed_at DOUBLE PRECISION
);

-- 3. Enrollment Audit Log (Immutable record of enrollment lifecycle events)
CREATE TABLE IF NOT EXISTS enrollment_audit_log (
    audit_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    endpoint_id TEXT,
    hostname TEXT,
    ip_address TEXT,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT,
    observed_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_enrollment_audit_search
    ON enrollment_audit_log(tenant, event_type, observed_at);

-- 4. Persistent Incidents (Correlated operational incidents across network & endpoint telemetry)
CREATE TABLE IF NOT EXISTS persistent_incidents (
    tenant TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    title TEXT NOT NULL,
    suspected_domain TEXT NOT NULL,
    severity INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('investigating', 'mitigated', 'resolved', 'closed')),
    root_cause_entity_id TEXT,
    affected_endpoints_json TEXT NOT NULL DEFAULT '[]',
    affected_infrastructure_json TEXT NOT NULL DEFAULT '[]',
    evidence_summary TEXT,
    confidence DOUBLE PRECISION NOT NULL,
    opened_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    resolved_at DOUBLE PRECISION,
    PRIMARY KEY (tenant, incident_id)
);

CREATE INDEX IF NOT EXISTS idx_persistent_incidents_search
    ON persistent_incidents(tenant, state, severity, opened_at);

-- 5. Incident Observations (Underlying telemetry & alert evidence attached to an incident)
CREATE TABLE IF NOT EXISTS incident_observations (
    observation_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    source TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    title TEXT NOT NULL,
    severity INTEGER NOT NULL,
    observed_at DOUBLE PRECISION NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (tenant, incident_id) REFERENCES persistent_incidents(tenant, incident_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_incident_obs_lookup
    ON incident_observations(tenant, incident_id, observed_at);

-- 6. Incident Timeline (Chronological event lifecycle and mitigation history)
CREATE TABLE IF NOT EXISTS incident_timeline (
    event_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    event_time DOUBLE PRECISION NOT NULL,
    event_type TEXT NOT NULL,
    description TEXT NOT NULL,
    data_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (tenant, incident_id) REFERENCES persistent_incidents(tenant, incident_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_incident_timeline_time
    ON incident_timeline(tenant, incident_id, event_time);

-- Register schema migration
INSERT INTO schema_migrations(version) VALUES (7) ON CONFLICT (version) DO NOTHING;
