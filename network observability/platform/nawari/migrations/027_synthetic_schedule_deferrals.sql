CREATE TABLE IF NOT EXISTS synthetic_schedule_deferrals (
    tenant TEXT NOT NULL,
    test_id TEXT NOT NULL,
    deferred_at DOUBLE PRECISION NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (tenant,test_id,deferred_at),
    FOREIGN KEY (tenant,test_id) REFERENCES test_definitions(tenant,test_id) ON DELETE CASCADE
);

INSERT INTO schema_migrations(version) VALUES (27) ON CONFLICT (version) DO NOTHING;
