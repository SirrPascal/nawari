-- rollback_014.sql
DROP TABLE IF EXISTS notification_outbox;
DROP TABLE IF EXISTS alert_source_events;
DELETE FROM schema_migrations WHERE version = 14;
