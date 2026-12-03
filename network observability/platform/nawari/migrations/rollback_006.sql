-- rollback_006.sql
-- Reverts migration 006 (Topology Semantics Hardening)

DROP INDEX IF EXISTS idx_topo_rel_pred_lookup;
DROP INDEX IF EXISTS idx_topo_rel_endpoints;

DELETE FROM schema_migrations WHERE version = 6;
