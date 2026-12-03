-- Rollback Migration 036: Enterprise Email Notifications and Audit Tables
DROP TABLE IF EXISTS incident_lifecycle_audit;
DROP TABLE IF EXISTS email_notification_audit;
DROP TABLE IF EXISTS email_recipient_groups;
DELETE FROM schema_migrations WHERE version = 36;
