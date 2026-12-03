CREATE TABLE IF NOT EXISTS rbac_users (
    user_id TEXT PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'operator', 'viewer', 'auditor', 'collector')),
    tenant TEXT NOT NULL DEFAULT 'default',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DOUBLE PRECISION NOT NULL,
    last_login_at DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS security_audit_logs (
    audit_id TEXT PRIMARY KEY,
    timestamp DOUBLE PRECISION NOT NULL,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT,
    client_ip TEXT NOT NULL DEFAULT '127.0.0.1',
    status TEXT NOT NULL CHECK (status IN ('success', 'denied', 'failed')),
    details_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_security_audit_time ON security_audit_logs(timestamp);
CREATE INDEX IF NOT EXISTS idx_security_audit_actor ON security_audit_logs(actor_id);

CREATE TABLE IF NOT EXISTS api_keys (
    key_id TEXT PRIMARY KEY,
    key_hash TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'collector',
    tenant TEXT NOT NULL DEFAULT 'default',
    expires_at DOUBLE PRECISION NOT NULL,
    is_revoked BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DOUBLE PRECISION NOT NULL
);
