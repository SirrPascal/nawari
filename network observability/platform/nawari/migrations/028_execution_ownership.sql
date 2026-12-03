CREATE TABLE IF NOT EXISTS external_check_bindings (
    tenant TEXT NOT NULL,
    test_id TEXT NOT NULL,
    owner_system TEXT NOT NULL CHECK (owner_system IN ('zabbix', 'avtest')),
    source_item_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    last_clock BIGINT NOT NULL DEFAULT 0,
    last_ns BIGINT NOT NULL DEFAULT 0,
    updated_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, test_id),
    UNIQUE (tenant, owner_system, source_item_id)
);
CREATE TABLE IF NOT EXISTS external_check_requests (
    tenant TEXT NOT NULL,
    request_id TEXT NOT NULL,
    test_id TEXT NOT NULL,
    source_task_id TEXT NOT NULL,
    requested_at DOUBLE PRECISION NOT NULL,
    source_clock BIGINT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('queued','observed','unsupported','failed')),
    source_run_id TEXT,
    PRIMARY KEY (tenant, request_id)
);
INSERT INTO schema_migrations(version) VALUES (28) ON CONFLICT (version) DO NOTHING;
