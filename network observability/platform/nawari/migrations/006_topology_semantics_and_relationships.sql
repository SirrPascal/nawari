-- 006_topology_semantics_and_relationships.sql
-- Topology Semantics Hardening & Adjacency Migration
-- Separates physical/logical L2 neighbor adjacency from hierarchical dependency.
-- Migrates previously misclassified LLDP/CDP 'uplink_to' records to symmetric 'connected_to_l2'.

-- 1. Migrate historical discovered L2 relationships to connected_to_l2
UPDATE topology_relationships
SET predicate = 'connected_to_l2'
WHERE predicate = 'uplink_to'
  AND (relationship_class = 'discovered_l2_topology'
       OR provenance_source IN ('lldp_neighbor', 'cdp_neighbor', 'zabbix_snmp'));

-- 2. Optimize lookup indices for topology traversal and predicate filtering
CREATE INDEX IF NOT EXISTS idx_topo_rel_pred_lookup
    ON topology_relationships(tenant, predicate, valid_until);

CREATE INDEX IF NOT EXISTS idx_topo_rel_endpoints
    ON topology_relationships(tenant, subject_id, object_id, predicate);

-- 3. Register schema migration
INSERT INTO schema_migrations(version) VALUES (6) ON CONFLICT (version) DO NOTHING;
