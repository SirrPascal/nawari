DROP TABLE IF EXISTS teams_assurance_queue;
DROP TABLE IF EXISTS teams_assurance_subscriptions;
DROP TABLE IF EXISTS teams_assurance_bindings;
DROP TABLE IF EXISTS teams_assurance_sync;
DROP TABLE IF EXISTS teams_assurance_records;
DROP TABLE IF EXISTS assurance_observations;
DROP TABLE IF EXISTS assurance_services;
DELETE FROM schema_migrations WHERE version=21;
