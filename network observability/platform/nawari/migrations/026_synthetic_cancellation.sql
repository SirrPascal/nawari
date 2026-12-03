CREATE TABLE IF NOT EXISTS synthetic_cancel_requests (
    run_id TEXT PRIMARY KEY REFERENCES synthetic_execution_context(run_id) ON DELETE CASCADE,
    requested_at DOUBLE PRECISION NOT NULL
);

INSERT INTO schema_migrations(version) VALUES (26) ON CONFLICT (version) DO NOTHING;
