-- Migration 036: Enterprise Email Notifications, Configurable Recipient Groups, and Lifecycle Audit Trail
-- Compatible with both PostgreSQL (production) and SQLite (offline tests).

-- 1. Administrator-Configurable Recipient Routing Groups
CREATE TABLE IF NOT EXISTS email_recipient_groups (
    group_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    category TEXT NOT NULL,
    primary_recipients_json TEXT NOT NULL DEFAULT '[]',
    secondary_recipients_json TEXT NOT NULL DEFAULT '[]',
    escalation_contacts_json TEXT NOT NULL DEFAULT '[]',
    cc_recipients_json TEXT NOT NULL DEFAULT '[]',
    active BOOLEAN NOT NULL DEFAULT TRUE,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at DOUBLE PRECISION NOT NULL
);

-- 2. Durable Enterprise Email Notification Outbox & Delivery Audit Trail
CREATE TABLE IF NOT EXISTS email_notification_audit (
    audit_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    notification_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    priority TEXT NOT NULL,
    recipient_group_id TEXT,
    recipients_json TEXT NOT NULL DEFAULT '[]',
    sender_address TEXT NOT NULL,
    transport_provider TEXT NOT NULL,
    subject TEXT NOT NULL,
    delivery_state TEXT NOT NULL CHECK (
        delivery_state IN (
            'suppressed_disabled',
            'suppressed_policy',
            'shadow_recorded',
            'pending',
            'retry_scheduled',
            'provider_accepted',
            'confirmed_delivered',
            'failed_permanent',
            'dead_letter'
        )
    ),
    provider_message_id TEXT,
    provider_response_json TEXT NOT NULL DEFAULT '{}',
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at DOUBLE PRECISION,
    last_error TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_email_audit_tenant_incident
    ON email_notification_audit(tenant, incident_id, created_at);

CREATE INDEX IF NOT EXISTS idx_email_audit_delivery_state
    ON email_notification_audit(delivery_state, next_retry_at);

-- 3. Immutable Incident Lifecycle & Notification Policy Audit Trail
CREATE TABLE IF NOT EXISTS incident_lifecycle_audit (
    audit_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    actor TEXT NOT NULL,
    notes TEXT,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_incident_lifecycle_audit_inc
    ON incident_lifecycle_audit(tenant, incident_id, created_at);

INSERT INTO schema_migrations(version) VALUES (36) ON CONFLICT (version) DO NOTHING;
