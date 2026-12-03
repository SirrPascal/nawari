CREATE TABLE IF NOT EXISTS site_geography (
    tenant TEXT NOT NULL,
    site_id TEXT NOT NULL,
    environment TEXT NOT NULL,
    site_type TEXT NOT NULL,
    latitude DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    precision TEXT NOT NULL CHECK (precision IN ('facility','city','region')),
    provenance TEXT NOT NULL,
    approved_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant,site_id),
    FOREIGN KEY (tenant,site_id) REFERENCES sites(tenant,site_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS site_zabbix_hosts (
    tenant TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    host_id TEXT NOT NULL,
    site_id TEXT NOT NULL,
    PRIMARY KEY (tenant,instance_id,host_id),
    FOREIGN KEY (tenant,site_id) REFERENCES site_geography(tenant,site_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS site_geographic_links (
    tenant TEXT NOT NULL,
    link_id TEXT NOT NULL,
    site_a_id TEXT NOT NULL,
    site_b_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    provenance TEXT NOT NULL,
    observation_at DOUBLE PRECISION,
    PRIMARY KEY (tenant,link_id),
    FOREIGN KEY (tenant,site_a_id) REFERENCES site_geography(tenant,site_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant,site_b_id) REFERENCES site_geography(tenant,site_id) ON DELETE CASCADE
);

INSERT INTO schema_migrations(version) VALUES (24) ON CONFLICT (version) DO NOTHING;
