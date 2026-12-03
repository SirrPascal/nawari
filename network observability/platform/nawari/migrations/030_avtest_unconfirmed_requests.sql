-- Preserve unconfirmed call requests without inventing a SIP response code.
CREATE TABLE IF NOT EXISTS avtest_unconfirmed_requests (
    tenant TEXT NOT NULL,
    avtest_run_id TEXT NOT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    metadata TEXT NOT NULL,
    PRIMARY KEY (tenant,avtest_run_id)
);
INSERT INTO schema_migrations(version) VALUES (30) ON CONFLICT (version) DO NOTHING;
