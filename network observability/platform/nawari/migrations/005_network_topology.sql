-- 005_network_topology.sql
-- Enterprise Network Infrastructure & Topology Model
-- Extends the canonical topology foundation to represent physical/logical devices,
-- interfaces, network segments, Wi-Fi associations, and discovery evidence.

CREATE TABLE IF NOT EXISTS network_devices (
    tenant TEXT NOT NULL,
    device_id TEXT NOT NULL,
    name TEXT NOT NULL,
    device_role TEXT NOT NULL CHECK (device_role IN (
        'access_switch', 'distribution_switch', 'core_switch', 'router',
        'wireless_ap', 'wireless_controller', 'firewall', 'gateway',
        'server', 'synthetic_probe', 'other'
    )),
    management_ip TEXT,
    serial_number TEXT,
    chassis_uuid TEXT,
    mac_address TEXT,
    model TEXT,
    vendor TEXT,
    os_version TEXT,
    site_id TEXT NOT NULL,
    routing_domain_id TEXT NOT NULL,
    snmp_sys_name TEXT,
    snmp_sys_descr TEXT,
    snmp_sys_object_id TEXT,
    zabbix_hostid TEXT,
    health_status TEXT NOT NULL DEFAULT 'unknown' CHECK (health_status IN (
        'healthy', 'warning', 'critical', 'unreachable', 'unknown'
    )),
    health_details TEXT NOT NULL DEFAULT '{}',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    last_seen_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, device_id),
    FOREIGN KEY (tenant, device_id) REFERENCES topology_entities(tenant, entity_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_network_devices_search
    ON network_devices(tenant, site_id, device_role, health_status);
CREATE INDEX IF NOT EXISTS idx_network_devices_ip
    ON network_devices(tenant, management_ip);
CREATE INDEX IF NOT EXISTS idx_network_devices_zabbix
    ON network_devices(tenant, zabbix_hostid);

CREATE TABLE IF NOT EXISTS network_interfaces (
    tenant TEXT NOT NULL,
    interface_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    interface_name TEXT NOT NULL,
    if_index INTEGER,
    interface_type TEXT NOT NULL CHECK (interface_type IN (
        'ETHERNET', 'WIFI', 'VIRTUAL', 'LOOPBACK', 'AGGREGATE', 'CELLULAR', 'OTHER'
    )),
    mac_address TEXT,
    ip_address TEXT,
    subnet_mask TEXT,
    admin_status TEXT NOT NULL DEFAULT 'up' CHECK (admin_status IN ('up', 'down', 'testing')),
    oper_status TEXT NOT NULL DEFAULT 'up' CHECK (oper_status IN ('up', 'down', 'testing', 'unknown')),
    speed_bps BIGINT,
    vlan_id INTEGER,
    duplex TEXT,
    attributes TEXT NOT NULL DEFAULT '{}',
    last_seen_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, interface_id),
    FOREIGN KEY (tenant, device_id) REFERENCES topology_entities(tenant, entity_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_network_interfaces_device
    ON network_interfaces(tenant, device_id, interface_name);
CREATE INDEX IF NOT EXISTS idx_network_interfaces_mac
    ON network_interfaces(tenant, mac_address);
CREATE INDEX IF NOT EXISTS idx_network_interfaces_ip
    ON network_interfaces(tenant, ip_address);

CREATE TABLE IF NOT EXISTS network_segments (
    tenant TEXT NOT NULL,
    segment_id TEXT NOT NULL,
    site_id TEXT NOT NULL,
    routing_domain_id TEXT NOT NULL,
    vlan_id INTEGER,
    name TEXT NOT NULL,
    cidr TEXT NOT NULL,
    gateway_ip TEXT,
    segment_type TEXT NOT NULL DEFAULT 'corporate_lan' CHECK (segment_type IN (
        'corporate_lan', 'guest_wifi', 'data_center', 'dmz', 'management', 'wan'
    )),
    attributes TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (tenant, segment_id)
);

CREATE INDEX IF NOT EXISTS idx_network_segments_lookup
    ON network_segments(tenant, site_id, vlan_id);

CREATE TABLE IF NOT EXISTS topology_discovery_events (
    tenant TEXT NOT NULL,
    event_id TEXT NOT NULL,
    source_adapter TEXT NOT NULL CHECK (source_adapter IN (
        'zabbix_snmp', 'lldp_neighbor', 'cdp_neighbor', 'switch_fdb',
        'arp_table', 'wireless_controller', 'endpoint_observation', 'manual_configuration'
    )),
    source_identifier TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN (
        'link_detected', 'association_detected', 'roaming_event',
        'mac_learned', 'gateway_observed', 'route_observed', 'health_changed'
    )),
    subject_id TEXT NOT NULL,
    object_id TEXT NOT NULL,
    confidence DOUBLE PRECISION NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    evidence_payload TEXT NOT NULL,
    observed_at DOUBLE PRECISION NOT NULL,
    received_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, event_id)
);

CREATE INDEX IF NOT EXISTS idx_topo_events_time
    ON topology_discovery_events(tenant, observed_at);
CREATE INDEX IF NOT EXISTS idx_topo_events_subj
    ON topology_discovery_events(tenant, subject_id, observed_at);

INSERT INTO schema_migrations(version) VALUES (5) ON CONFLICT (version) DO NOTHING;

