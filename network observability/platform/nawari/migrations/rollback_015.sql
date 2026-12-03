-- rollback_015.sql
DROP TABLE IF EXISTS shadow_delivery_receipts;
DELETE FROM schema_migrations WHERE version = 15;
