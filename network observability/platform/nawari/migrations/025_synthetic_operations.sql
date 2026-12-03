CREATE TABLE IF NOT EXISTS synthetic_execution_context (
    run_id TEXT PRIMARY KEY REFERENCES test_runs(run_id) ON DELETE CASCADE,
    trigger_type TEXT NOT NULL CHECK (trigger_type IN ('manual','scheduled','retry')),
    retry_count INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS synthetic_run_latest ON test_runs(tenant,test_id,scheduled_at DESC);

INSERT INTO schema_migrations(version) VALUES (25) ON CONFLICT (version) DO NOTHING;
