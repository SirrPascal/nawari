# HOMER and Netdata diagnostic boundary

**Evidence:** The [2 December 2026 production incident audit](../../communication-observability/docs/monitoring/unified-incident-production-audit-20261202.md) queried the running environment. HOMER PostgreSQL held 109,406 retained rows and 17,912 rows in the preceding 24 hours, all tagged `nawari-avtest-lab`; no approved production capture ID appeared. The three Grafana HOMER targets were table views, not qualified production alert rules. Those counts prove laboratory capture retention only. They cannot establish production SIP call volume, registration health, response-code distribution, or call setup failures.

A HOMER AI tool remains disabled. Its commissioning requires an approved production capture source and stable capture ID, a read-only aggregate query that filters that ID and a bounded time range, and proof that raw SIP payloads, numbers, headers, credentials, and personal communication content cannot leave the data service. Until then, the assistant must answer production SIP questions with `production signaling uninstrumented` and may cite the lab data only when explicitly describing the lab.

The same audit found the Netdata parent container running but no live Netdata Grafana datasource and no validated read-only Netdata metric query through its configured TLS path. A running container does not establish available CPU, memory, I/O, process, or pressure measurements. The Netdata AI tool remains disabled pending read-only chart inventory, TLS and team-scope validation, source timestamps, units, and a comparison with existing Nawari/Zabbix metrics to avoid duplicate claims.

Read-only SSH to `mon-grafana01` timed out on **3 December 2026** during this follow-up, so these are the latest verified records available to this branch, not a fresh server measurement. No HOMER, Netdata, or monitoring configuration was changed.

## Nawari API authorization boundary

The development server's `/api/v1/inventory/canonical` and `/api/v1/topology/canonical-graph` GET handlers return broad data without a token check. Several authenticated incident/overview handlers accept a caller-supplied `tenant` query parameter in preference to the authenticated tenant. These routes cannot yet be presented as team-isolated AI tools. The safe next slice is a tested server-side tenant and owner enforcement change, preserving existing authorized API consumers, followed by a read-only adapter that cannot supply tenant or team from model arguments. No Nawari API tool was exposed in this release.
