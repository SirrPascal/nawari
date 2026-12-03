-- Explicit preferred source when a device retains multiple verified host aliases.
CREATE TABLE IF NOT EXISTS endpoint_telemetry_bindings (
    tenant TEXT NOT NULL,
    endpoint_id TEXT NOT NULL,
    source_instance TEXT NOT NULL,
    host_id TEXT NOT NULL,
    verified_at DOUBLE PRECISION NOT NULL,
    verification_note TEXT NOT NULL,
    PRIMARY KEY (tenant, endpoint_id, source_instance),
    UNIQUE (tenant, source_instance, host_id),
    FOREIGN KEY (tenant, endpoint_id) REFERENCES endpoint_registry(tenant, endpoint_id)
);
INSERT INTO schema_migrations(version) VALUES (31) ON CONFLICT (version) DO NOTHING;
