CREATE TABLE IF NOT EXISTS canonical_devices (
    canonical_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    management_ip TEXT,
    mac_address TEXT,
    serial_number TEXT,
    vendor TEXT,
    model TEXT,
    device_type TEXT NOT NULL DEFAULT 'switch',
    environment TEXT NOT NULL DEFAULT 'production' CHECK (environment IN ('production', 'staging', 'lab', 'synthetic')),
    authoritative_source TEXT NOT NULL DEFAULT 'zabbix',
    trust_score DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    is_stale BOOLEAN NOT NULL DEFAULT FALSE,
    source_system TEXT NOT NULL,
    source_id TEXT NOT NULL,
    observed_at DOUBLE PRECISION NOT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_canonical_devices_env ON canonical_devices(environment);
CREATE INDEX IF NOT EXISTS idx_canonical_devices_ip ON canonical_devices(management_ip);

CREATE TABLE IF NOT EXISTS canonical_interfaces (
    interface_id TEXT PRIMARY KEY,
    canonical_id TEXT NOT NULL,
    if_index INTEGER,
    if_name TEXT NOT NULL,
    if_descr TEXT,
    mac_address TEXT,
    speed_bps BIGINT DEFAULT 0,
    duplex TEXT DEFAULT 'full',
    admin_status TEXT NOT NULL DEFAULT 'up',
    oper_status TEXT NOT NULL DEFAULT 'up',
    vlan_id INTEGER,
    ip_address TEXT,
    source_system TEXT NOT NULL,
    observed_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (canonical_id) REFERENCES canonical_devices(canonical_id)
);

CREATE TABLE IF NOT EXISTS canonical_topology_links (
    link_id TEXT PRIMARY KEY,
    source_canonical_id TEXT NOT NULL,
    source_port TEXT NOT NULL,
    target_canonical_id TEXT NOT NULL,
    target_port TEXT NOT NULL,
    link_type TEXT NOT NULL DEFAULT 'physical' CHECK (link_type IN ('physical', 'logical', 'vpn', 'voice_trunk')),
    discovery_protocol TEXT NOT NULL DEFAULT 'lldp' CHECK (discovery_protocol IN ('lldp', 'cdp', 'fdb', 'manual', 'config')),
    confidence_score DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    status TEXT NOT NULL DEFAULT 'active',
    environment TEXT NOT NULL DEFAULT 'production',
    observed_at DOUBLE PRECISION NOT NULL,
    source_system TEXT NOT NULL,
    FOREIGN KEY (source_canonical_id) REFERENCES canonical_devices(canonical_id),
    FOREIGN KEY (target_canonical_id) REFERENCES canonical_devices(canonical_id)
);

CREATE TABLE IF NOT EXISTS source_precedence_rules (
    attribute_name TEXT PRIMARY KEY,
    primary_source TEXT NOT NULL,
    secondary_source TEXT,
    tertiary_source TEXT,
    description TEXT
);

