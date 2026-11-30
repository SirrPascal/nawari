# Phase B repository reproducibility audit

**Date:** 30 November 2026  
**Release baseline reviewed:** `831677f` and later Phase B commits  
**Production changes:** none

## Result

The repository is not yet reproducible from Git. A newly refreshed detached checkout fails
test collection before executing the dashboard suite. This is a pre-existing platform source
closure defect exposed by Phase B validation, not a dashboard regression.

The first clean checkout reported missing `synthetic_measurement` and
`cisco_source_resolver`. Both were reviewed and tracked in `b4e18fb`. A fresh checkout then
reached the next imports and failed on `agent_buffer` and `cisco_discovery`. The resolver no
longer depends on the discovery runtime after `eb6517b`, but tracked `store.py` still imports
a large platform implementation that is present only as unrelated untracked workspace files.

## Deterministic reproduction

```text
git worktree add --detach <empty-temporary-directory> HEAD
pytest -q tests
```

The original unavailable `nawari.agent_buffer` import had no runtime references and was
removed as obsolete. Clean discovery now stops at the required `nawari.assurance` feature
boundary. No import cache, main-worktree file, or generated artifact may be used as release
evidence.

## Untracked Python dependency closure

Static traversal of the nine `nawari` modules imported by tracked root tests finds 37
untracked internal dependencies:

```text
agent_buffer
ai_grounding
alert_escalation
alert_ownership
alert_watchdog
asset_service
assurance
cisco_access_audit
cisco_compliance
cisco_discovery
cisco_interface_telemetry
disaster_recovery
endpoint_telemetry
enterprise_email
event_time
evidence_topology
external_execution
fault_localization
fqdn_probe
hardened_agent_buffer
incident_engine
macbook_collector
microsoft_graph
netdata_live_bridge
otel_engine
platform_deep_health
platform_health
resilience
security_audit
source_ownership
synthetic_runner
synthetic_service
telemetry_lifecycle
telemetry_normalizer
zabbix_connector
zabbix_sync
zabbix_synthetics
```

These files must not be committed as a bulk repair. Each belongs to broader Network
Observability work and requires ownership, source review, dependency review, security review
and its applicable tests. Alternatively, the tracked Store interface must be narrowed so it
does not eagerly depend on unshipped features. That architecture decision is outside the
Avaya dashboard slice and remains a release blocker.

## Production configuration closure

The production Compose overlay originally referenced three untracked files:

- `communication-observability/docker/zabbix/snmptraps/entrypoint.sh`
- `communication-observability/docker/zabbix/snmptraps/snmptrapd.conf`
- `communication-observability/docker/zabbix/snmptraps/zabbix_trap_handler.sh`

This closure is remediated in the current Phase B slice. All three files are reviewed release
assets; the base policy contains no community or passphrase values; Compose mounts passphrases
as read-only secret files; and the entrypoint fails clearly when a required file is absent.
Merged Compose validation and isolated render tests pass. Production remains unchanged, and
live SNMPv3 acceptance plus credential rotation remain release-gate requirements.

The Python dependency closure is resolved through explicit optional feature boundaries in `store.py` and tracking prerequisite schema migrations (`005`, `017`). See
`phase-b-dependency-closure-matrix-20261130.md` for per-module classification and the implementation details.

## Resolved live acceptance failure

The four Grafana checks were not datasource outages or empty telemetry. The datasource was
healthy and returned HTTP 200 with empty frames because the tests used non-existent display
labels as Zabbix query identities. Verified source identities returned one frame and 60
one-minute observations for CM, SBCE, SM and G450. Commit `6f3b558` corrects the filters and
requires explicit live endpoint/authentication environment variables.

Production readiness remains **NO-GO** until live SNMPv3 receiver acceptance and authorized
deployment review gates are executed against the production environment.
