CREATE TABLE IF NOT EXISTS synthetic_service_profiles (
    tenant TEXT NOT NULL,
    service_id TEXT NOT NULL,
    definition TEXT NOT NULL,
    PRIMARY KEY (tenant,service_id)
);

CREATE TABLE IF NOT EXISTS synthetic_assurance_checks (
    tenant TEXT NOT NULL,
    test_id TEXT NOT NULL,
    service_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    definition TEXT NOT NULL,
    PRIMARY KEY (tenant,test_id),
    FOREIGN KEY (tenant,test_id) REFERENCES test_definitions(tenant,test_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant,service_id) REFERENCES synthetic_service_profiles(tenant,service_id)
);

CREATE TABLE IF NOT EXISTS synthetic_probe_locations (
    tenant TEXT NOT NULL,
    location_id TEXT NOT NULL,
    definition TEXT NOT NULL,
    heartbeat_at DOUBLE PRECISION,
    PRIMARY KEY (tenant,location_id)
);

CREATE TABLE IF NOT EXISTS microsoft_endpoint_catalog (
    cloud TEXT PRIMARY KEY,
    version TEXT NOT NULL,
    observed_at DOUBLE PRECISION NOT NULL,
    document TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS synthetic_configuration_audit (
    event_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    action TEXT NOT NULL,
    recorded_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS synthetic_configuration_audit_scope
    ON synthetic_configuration_audit (tenant, recorded_at);

INSERT INTO schema_migrations(version) VALUES (23) ON CONFLICT (version) DO NOTHING;
