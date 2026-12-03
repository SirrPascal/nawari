-- rollback_013.sql
-- Rollback for 013_distributed_tracing.sql

DROP INDEX IF EXISTS idx_trace_links_trace_id;
DROP INDEX IF EXISTS idx_trace_links_lookup;
DROP TABLE IF EXISTS trace_correlation_links;
