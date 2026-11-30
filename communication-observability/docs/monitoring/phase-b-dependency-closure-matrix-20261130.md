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
| `agent_buffer` | — | — | Unknown; test-referenced | process execution |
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
| `external_execution` | `server.py` | `zabbix_connector` | Required runtime candidate | delegated execution/tokens |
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
| `zabbix_synthetics` | `store.py` | `external_execution` | Required runtime candidate | delegated execution |

## Remediation decision

The clean checkout failure is architectural, not a list of 37 independent
missing files. Tracked `store.py` eagerly imports 18 untracked feature modules;
tracked server/CLI entry points directly import another five, with additional
transitive dependencies. The next source slice must either review and promote
a complete feature closure with its tests, or introduce an explicit optional
feature boundary that preserves behavior when enabled. Bulk-adding the
worktree is prohibited.

The current deterministic clean-checkout failure remains:

```text
ImportError: cannot import name 'agent_buffer' from 'nawari'
```

No module in this matrix is approved for production merely because it is
listed here.
