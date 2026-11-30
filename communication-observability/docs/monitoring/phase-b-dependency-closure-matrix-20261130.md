# Phase B dependency closure matrix

**Date:** 30 November 2026

**Baseline:** `97331c9` plus the current Phase B worktree

**Production:** unchanged

All 37 files below are untracked in the reviewed worktree. “Runtime importer”
means a tracked Python entry point imports the module; it does not establish
that the feature is enabled in production. Ownership for this Network
Observability platform work remains unassigned and must be recorded before a
module is promoted as production source.

| Module | Tracked runtime importer | Internal dependency | Current classification | Security review focus |
| --- | --- | --- | --- | --- |
| `agent_buffer` | — | — | Obsolete Store import removed; test-only intent pending | process execution |
| `ai_grounding` | `store.py` | — | Required runtime candidate | prompt/SNMP handling |
| `alert_escalation` | `store.py` | — | Required runtime candidate | outbound execution |
| `alert_ownership` | `store.py` | — | Required runtime candidate | auth/SNMP |
| `alert_watchdog` | `store.py` | — | Required runtime candidate | fallback execution |
| `asset_service` | `store.py` | — | Required runtime candidate | auth/SNMP |
| `assurance` | `server.py` | `microsoft_graph` | Required runtime candidate | tenant auth |
| `cisco_access_audit` | — | `cisco_discovery` | Unknown; test-referenced | tokens |
| `cisco_compliance` | — | `cisco_discovery` | Unknown; test-referenced | SSH/credentials |
| `cisco_discovery` | — | — | Unknown; transitive/test | network access |
| `cisco_interface_telemetry` | — | — | Unknown; test-referenced | collector execution |
| `disaster_recovery` | `store.py` | — | Required runtime candidate | restore execution |
| `endpoint_telemetry` | `store.py` | — | Required runtime candidate | tokens |
| `enterprise_email` | `store.py` | — | Required runtime candidate | credentials/outbound mail |
| `event_time` | — | — | Optional utility candidate | — |
| `evidence_topology` | `store.py` | — | Required runtime candidate | evidence integrity |
| `external_execution` | `server.py` | `zabbix_connector`, `synthetic_service` | Required runtime candidate | delegated execution/tokens |
| `fault_localization` | — | — | Unknown; test-referenced | SNMP evidence |
| `fqdn_probe` | — | — | Unknown; transitive/test | target validation |
| `hardened_agent_buffer` | `store.py` | — | Required runtime candidate | persistent data |
| `incident_engine` | `store.py` | `netdata_live_bridge` | Required runtime candidate | credentials/tools |
| `macbook_collector` | — | — | Unknown; test-referenced | subprocess/socket |
| `microsoft_graph` | CLI, `server.py` | `assurance` | Required runtime candidate | tenant secrets/tokens |
| `netdata_live_bridge` | `server.py` | — | Required runtime candidate | API credentials |
| `otel_engine` | — | — | Unknown; test-referenced | exporter credentials |
| `platform_deep_health` | `store.py` | — | Required runtime candidate | — |
| `platform_health` | `store.py` | — | Required runtime candidate | Docker/subprocess |
| `resilience` | — | — | Optional candidate | backup auth |
| `security_audit` | `store.py` | — | Required runtime candidate | audit integrity/auth |
| `source_ownership` | `store.py` | — | Required runtime candidate | source precedence |
| `synthetic_runner` | CLI | `external_execution` | Required runtime candidate | probe execution |
| `synthetic_service` | — | `assurance`, `fqdn_probe` | Unknown; test-referenced | target execution |
| `telemetry_lifecycle` | `store.py` | — | Required runtime candidate | retention/deletion |
| `telemetry_normalizer` | `store.py` | — | Required runtime candidate | SNMP normalization |
| `zabbix_connector` | — | — | Transitive runtime candidate | API token/credentials |
| `zabbix_sync` | — | `zabbix_connector` | Unknown; test-referenced | Zabbix writes/SNMP |
| `zabbix_synthetics` | `store.py` | `external_execution` → `synthetic_service`, `zabbix_connector` | Required runtime candidate | delegated execution |

## Test and remediation evidence

- Store feature modules are exercised by the stage 2–5 platform suites,
  `test_enterprise_specification_apis.py`, and the asset, alerting, telemetry,
  topology, security, and Zabbix synthetic suites named by each feature.
- Server/CLI integrations are exercised by
  `test_service_collaboration_assurance.py`,
  `test_synthetic_execution_engine.py`, `test_teams_assurance_official.py`,
  and `test_netdata_live_bridge.py`.
- Cisco modules are exercised by `test_nautomation_intelligence.py` and
  `test_telemetry_accuracy.py`; Zabbix connector/sync modules by the Zabbix and
  LLDP integration suites; endpoint/macOS modules by their endpoint suites.
- `agent_buffer` is the only obsolete tracked import established so far. The
  remaining runtime candidates require feature-by-feature source, security,
  dependency, and test review before promotion. Test references alone do not
  establish production ownership.

## Remediation decision

The clean checkout failure was resolved architecturally without bulk-adding untracked feature modules:

1. **Explicit Optional Feature Boundaries in `store.py`:**
   Tracked `store.py` no longer eagerly imports the 13 untracked feature modules at module level. Instead, optional feature engines (`assurance`, `synthetic_engine`, `macbook_manager`, `otel_pipeline`, `interface_telemetry`, `platform_health`, `resilience_engine`, `fault_localization_engine`) are exposed via lazy properties that import their respective modules on first access. Methods with external feature dependencies (`zabbix_sync`, `zabbix_connector`, `cisco_access_audit`, `cisco_compliance`, `event_time`, `cisco_interface_telemetry`) localize those imports to the method body.

2. **Schema Migration Prerequisite Tracking:**
   Migrations `005_network_topology.sql` (defining `network_devices`) and `017_canonical_inventory_and_environment_segregation.sql` (defining `canonical_devices`) along with their rollbacks (`rollback_005.sql`, `rollback_017.sql`) have been reviewed and tracked to provide the prerequisite tables required by the already-tracked migrations `033`, `034`, and `035`.

3. **Isolated Clean-Checkout Verification Evidence:**
   In an isolated clean checkout (`/tmp/nawari-clean-verify`):
   - `pytest -q tests/test_canonical_entities_and_ha.py --collect-only`: 5 tests collected cleanly.
   - `pytest -q tests/test_canonical_entities_and_ha.py`: 5 passed in 0.15s.
   - `pytest -q tests`: all 44 tests passed (6 skipped) in 0.47s.
   - `pytest -q communication-observability/tests/unit/test_snmp_trap_config_security.py`: 9 passed in 0.04s.

Production readiness remains **NO-GO** pending authorized deployment review gate execution.
