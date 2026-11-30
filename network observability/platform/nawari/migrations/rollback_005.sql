-- rollback_005.sql
-- Reverses Migration 005 (Enterprise Network Infrastructure & Topology Model)
--
-- NON-DESTRUCTIVE FAIL-CLOSED POLICY:
-- This rollback script safeguards against accidental loss of network devices,
-- interfaces, segments, and discovery events.
--
-- If ANY of the network topology tables contain records, the transaction immediately ABORTS
-- via a CHECK constraint violation on temporary guard table '_rollback_guard'.
--
-- OPERATOR RECOVERY & MIGRATION PROCEDURES:
-- 1. Forward Recovery (Standard):
--    Fix issues via forward schema migrations (e.g. 006_fix.sql) rather than rolling back.
-- 2. Planned Downward Migration / Archiving:
--    If rollback is required, first export or archive all topology records:
--      CREATE TABLE network_devices_backup AS SELECT * FROM network_devices;
--      CREATE TABLE network_interfaces_backup AS SELECT * FROM network_interfaces;
--      CREATE TABLE network_segments_backup AS SELECT * FROM network_segments;
--      CREATE TABLE topology_discovery_events_backup AS SELECT * FROM topology_discovery_events;
--    Then explicitly truncate/delete the tables:
--      DELETE FROM topology_discovery_events;
--      DELETE FROM network_segments;
--      DELETE FROM network_interfaces;
--      DELETE FROM network_devices;
--    After emptying the tables, re-run rollback_005.sql to cleanly drop tables and revert version.

-- 1. Fail-closed safeguard: abort transaction if any topology table contains data
CREATE TEMPORARY TABLE IF NOT EXISTS _rollback_guard (row_count INT CHECK (row_count = 0));
INSERT INTO _rollback_guard 
    SELECT (SELECT COUNT(*) FROM network_devices)
         + (SELECT COUNT(*) FROM network_interfaces)
         + (SELECT COUNT(*) FROM network_segments)
         + (SELECT COUNT(*) FROM topology_discovery_events);
DROP TABLE _rollback_guard;

-- 2. Drop active indices and tables (only reached if all topology tables are empty)
DROP INDEX IF EXISTS idx_topo_events_subj;
DROP INDEX IF EXISTS idx_topo_events_time;
DROP TABLE IF EXISTS topology_discovery_events;
DROP INDEX IF EXISTS idx_network_segments_lookup;
DROP TABLE IF EXISTS network_segments;
DROP INDEX IF EXISTS idx_network_interfaces_ip;
DROP INDEX IF EXISTS idx_network_interfaces_mac;
DROP INDEX IF EXISTS idx_network_interfaces_device;
DROP TABLE IF EXISTS network_interfaces;
DROP INDEX IF EXISTS idx_network_devices_zabbix;
DROP INDEX IF EXISTS idx_network_devices_ip;
DROP INDEX IF EXISTS idx_network_devices_search;
DROP TABLE IF EXISTS network_devices;

-- 3. Revert schema migration version
DELETE FROM schema_migrations WHERE version = 5;

