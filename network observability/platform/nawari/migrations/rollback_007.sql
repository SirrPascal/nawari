-- rollback_007.sql
-- Reverts migration 007 (Hardened Enrollment & Incident Persistence)

DROP TABLE IF EXISTS incident_timeline;
DROP TABLE IF EXISTS incident_observations;
DROP TABLE IF EXISTS persistent_incidents;
DROP TABLE IF EXISTS enrollment_audit_log;
DROP TABLE IF EXISTS enrollment_challenges;
DROP TABLE IF EXISTS bootstrap_enrollments;

DELETE FROM schema_migrations WHERE version = 7;
