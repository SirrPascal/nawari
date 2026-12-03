-- 010_network_intelligence_and_compliance.sql
-- Nautomation Prime-inspired read-only network intelligence:
-- Switchport details (PoE, STP, errors), MAC address table (CAM), Endpoint L2 attachment, and IOS-XE compliance findings.

-- 1. Switchport Intelligence & Port Telemetry
CREATE TABLE IF NOT EXISTS device_switchports (
    tenant TEXT NOT NULL,
    device_id TEXT NOT NULL,
    port_name TEXT NOT NULL,
    description TEXT,
    admin_status TEXT NOT NULL DEFAULT 'up',
    oper_status TEXT NOT NULL DEFAULT 'connected',
    vlan_id INTEGER,
    voice_vlan_id INTEGER,
    port_mode TEXT NOT NULL DEFAULT 'access' CHECK (port_mode IN ('access', 'trunk', 'routed', 'dynamic')),
    speed_mbps DOUBLE PRECISION,
    duplex TEXT DEFAULT 'full',
    poe_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    poe_watts DOUBLE PRECISION DEFAULT 0.0,
    stp_role TEXT DEFAULT 'Designated',
    stp_state TEXT DEFAULT 'Forwarding',
    input_errors INTEGER NOT NULL DEFAULT 0,
    crc_errors INTEGER NOT NULL DEFAULT 0,
    observed_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, device_id, port_name)
);

CREATE INDEX IF NOT EXISTS idx_device_switchports_lookup
    ON device_switchports(tenant, device_id, oper_status);

-- 2. Dynamic MAC Address Table (CAM Table)
CREATE TABLE IF NOT EXISTS device_mac_table (
    tenant TEXT NOT NULL,
    device_id TEXT NOT NULL,
    port_name TEXT NOT NULL,
    vlan_id INTEGER NOT NULL,
    mac_address TEXT NOT NULL,
    entry_type TEXT NOT NULL DEFAULT 'dynamic',
    last_seen_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, device_id, port_name, vlan_id, mac_address)
);

CREATE INDEX IF NOT EXISTS idx_device_mac_table_search
    ON device_mac_table(tenant, mac_address, last_seen_at DESC);

-- 3. Verified Endpoint Layer 2 Attachments
CREATE TABLE IF NOT EXISTS endpoint_l2_attachments (
    tenant TEXT NOT NULL,
    endpoint_id TEXT NOT NULL,
    switch_device_id TEXT NOT NULL,
    switch_port_name TEXT NOT NULL,
    vlan_id INTEGER,
    mac_address TEXT NOT NULL,
    attachment_type TEXT NOT NULL CHECK (attachment_type IN ('access_port', 'wireless_ap', 'transit_trunk', 'unknown')),
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.95,
    provenance TEXT NOT NULL DEFAULT 'access_switch_audit',
    first_seen_at DOUBLE PRECISION NOT NULL,
    last_seen_at DOUBLE PRECISION NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (tenant, endpoint_id)
);

CREATE INDEX IF NOT EXISTS idx_endpoint_l2_attachments_lookup
    ON endpoint_l2_attachments(tenant, switch_device_id, switch_port_name);

-- 4. Cisco IOS-XE Configuration Compliance & Security Findings
CREATE TABLE IF NOT EXISTS device_compliance_findings (
    finding_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    device_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    rule_name TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('port_security', 'spanning_tree', 'storm_control', 'management', 'service_hygiene')),
    severity INTEGER NOT NULL DEFAULT 3,
    status TEXT NOT NULL CHECK (status IN ('compliant', 'non_compliant', 'warning')),
    interface_name TEXT,
    observed_value TEXT,
    expected_value TEXT,
    evidence TEXT,
    audited_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_device_compliance_findings_search
    ON device_compliance_findings(tenant, device_id, status, severity);
