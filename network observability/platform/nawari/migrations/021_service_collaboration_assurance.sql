CREATE TABLE IF NOT EXISTS assurance_services (
    tenant TEXT NOT NULL,
    service_id TEXT NOT NULL,
    configuration TEXT NOT NULL,
    PRIMARY KEY (tenant, service_id),
    FOREIGN KEY (tenant, service_id) REFERENCES services(tenant, service_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS assurance_observations (
    tenant TEXT NOT NULL,
    service_id TEXT NOT NULL,
    source TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    observed_at DOUBLE PRECISION NOT NULL,
    duration_ms DOUBLE PRECISION NOT NULL,
    succeeded BOOLEAN NOT NULL,
    PRIMARY KEY (tenant, service_id, source, observation_id),
    FOREIGN KEY (tenant, service_id) REFERENCES assurance_services(tenant, service_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS assurance_observations_window
    ON assurance_observations (tenant, service_id, observed_at);

CREATE INDEX IF NOT EXISTS assurance_observations_retention
    ON assurance_observations (observed_at);

CREATE TABLE IF NOT EXISTS teams_assurance_records (
    tenant TEXT NOT NULL,
    kind TEXT NOT NULL,
    record_id TEXT NOT NULL,
    version BIGINT NOT NULL,
    observed_at DOUBLE PRECISION NOT NULL,
    collected_at DOUBLE PRECISION NOT NULL,
    evidence TEXT NOT NULL,
    PRIMARY KEY (tenant, kind, record_id)
);

CREATE INDEX IF NOT EXISTS teams_assurance_window
    ON teams_assurance_records (tenant, kind, observed_at);

CREATE INDEX IF NOT EXISTS teams_assurance_retention
    ON teams_assurance_records (observed_at);

CREATE TABLE IF NOT EXISTS teams_assurance_sync (
    tenant TEXT NOT NULL,
    feed TEXT NOT NULL,
    last_success_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, feed)
);

CREATE TABLE IF NOT EXISTS teams_assurance_bindings (
    tenant TEXT PRIMARY KEY,
    directory_id TEXT NOT NULL UNIQUE,
    key_fingerprint TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS teams_assurance_subscriptions (
    tenant TEXT PRIMARY KEY,
    subscription_id TEXT NOT NULL UNIQUE,
    expires_at DOUBLE PRECISION NOT NULL,
    configuration_digest TEXT NOT NULL,
    FOREIGN KEY (tenant) REFERENCES teams_assurance_bindings(tenant) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS teams_assurance_queue (
    tenant TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    generation TEXT NOT NULL,
    queued_at DOUBLE PRECISION NOT NULL,
    retry_at DOUBLE PRECISION NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tenant, provider_id),
    FOREIGN KEY (tenant) REFERENCES teams_assurance_bindings(tenant) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS teams_assurance_queue_due
    ON teams_assurance_queue (tenant, retry_at);

INSERT INTO schema_migrations(version) VALUES (21) ON CONFLICT (version) DO NOTHING;
