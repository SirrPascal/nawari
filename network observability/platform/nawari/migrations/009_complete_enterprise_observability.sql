-- 009_complete_enterprise_observability.sql
-- Enterprise Services, Global Sites, WAN Circuits, Alert Rules, Active Alerts, and Investigation Snapshots

-- 1. Canonical Site Registry
CREATE TABLE IF NOT EXISTS sites (
    tenant TEXT NOT NULL,
    site_id TEXT NOT NULL,
    name TEXT NOT NULL,
    country_code TEXT NOT NULL DEFAULT 'KE',
    region TEXT NOT NULL DEFAULT 'East Africa',
    city TEXT NOT NULL DEFAULT 'Nairobi',
    latitude DOUBLE PRECISION NOT NULL DEFAULT -1.2921,
    longitude DOUBLE PRECISION NOT NULL DEFAULT 36.8219,
    address TEXT,
    status TEXT NOT NULL DEFAULT 'healthy' CHECK (status IN ('healthy', 'degraded', 'critical', 'maintenance')),
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, site_id)
);

CREATE INDEX IF NOT EXISTS idx_sites_lookup
    ON sites(tenant, status);

-- 2. Business Services & Application Catalog
CREATE TABLE IF NOT EXISTS services (
    tenant TEXT NOT NULL,
    service_id TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('saas', 'internal', 'voice', 'infrastructure', 'cloud')),
    tier TEXT NOT NULL CHECK (tier IN ('tier_1', 'tier_2', 'tier_3')),
    description TEXT,
    target_url TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'healthy' CHECK (status IN ('healthy', 'degraded', 'critical', 'maintenance')),
    health_score DOUBLE PRECISION NOT NULL DEFAULT 100.0,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant, service_id)
);

CREATE INDEX IF NOT EXISTS idx_services_lookup
    ON services(tenant, category, status);

-- 3. Mapping Business Services to Synthetic Tests
CREATE TABLE IF NOT EXISTS service_tests (
    tenant TEXT NOT NULL,
    service_id TEXT NOT NULL,
    test_id TEXT NOT NULL,
    weight DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    PRIMARY KEY (tenant, service_id, test_id)
);

-- 4. WAN Circuits & Tunnels
CREATE TABLE IF NOT EXISTS wan_circuits (
    circuit_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    name TEXT NOT NULL,
    carrier TEXT NOT NULL,
    circuit_type TEXT NOT NULL CHECK (circuit_type IN ('dia_internet', 'mpls', 'ipsec_tunnel', 'cloud_interconnect', 'sd_wan')),
    site_a_id TEXT NOT NULL,
    site_b_id TEXT,
    committed_bandwidth_mbps DOUBLE PRECISION NOT NULL DEFAULT 100.0,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'degraded', 'down', 'maintenance')),
    latency_ms DOUBLE PRECISION,
    loss_pct DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    jitter_ms DOUBLE PRECISION,
    last_observed_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_wan_circuits_lookup
    ON wan_circuits(tenant, site_a_id, status);

-- 5. Alert Rules Engine
CREATE TABLE IF NOT EXISTS alert_rules (
    rule_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    name TEXT NOT NULL,
    metric_target TEXT NOT NULL,
    condition_operator TEXT NOT NULL CHECK (condition_operator IN ('>', '>=', '<', '<=', '==', '!=')),
    threshold_value DOUBLE PRECISION NOT NULL,
    duration_seconds INTEGER NOT NULL DEFAULT 60,
    severity INTEGER NOT NULL DEFAULT 2,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    notification_channel TEXT NOT NULL DEFAULT 'webhook',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

-- 6. Active Triggered Alerts
CREATE TABLE IF NOT EXISTS active_alerts (
    alert_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('endpoint', 'device', 'service', 'test', 'circuit')),
    entity_id TEXT NOT NULL,
    severity INTEGER NOT NULL DEFAULT 2,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    current_value DOUBLE PRECISION,
    triggered_at DOUBLE PRECISION NOT NULL,
    acknowledged BOOLEAN NOT NULL DEFAULT FALSE,
    acknowledged_by TEXT,
    acknowledged_at DOUBLE PRECISION
);

CREATE INDEX IF NOT EXISTS idx_active_alerts_lookup
    ON active_alerts(tenant, acknowledged, triggered_at DESC);

-- 7. Investigation Snapshots & Frozen Manifests
CREATE TABLE IF NOT EXISTS investigation_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    created_by TEXT NOT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    time_range_start DOUBLE PRECISION NOT NULL,
    time_range_end DOUBLE PRECISION NOT NULL,
    manifest_json TEXT NOT NULL DEFAULT '{}'
);
