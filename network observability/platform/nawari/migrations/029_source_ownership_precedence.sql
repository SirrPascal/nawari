-- Replace only obsolete built-in precedence values; preserve custom source policies.
UPDATE source_precedence_rules SET secondary_source='solarwinds'
WHERE attribute_name='device_operational_status' AND secondary_source='synthetic_runner';
UPDATE source_precedence_rules SET primary_source='avtest'
WHERE attribute_name='voice_assurance_mos' AND primary_source='synthetic_runner';
INSERT INTO schema_migrations(version) VALUES (29) ON CONFLICT (version) DO NOTHING;
