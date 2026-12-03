# Nawari Zabbix mobile upgrade: discovery and readiness

**Superseded by the [execution record](zabbix-mobile-upgrade-execution-20261202.md).** This document preserves the pre-upgrade baseline.

**Observed:** 2 December 2026, 10:35 UTC, read-only SSH to `mon-grafana01` (`10.2.1.58`). **State:** discovery complete; staging, enrollment, and production upgrade not performed. Production notification hold remains in force.

## Actual production baseline

| Component | Observed state |
| --- | --- |
| Compose owner | Project `nawari`; config `/opt/nawari/docker/compose.yaml`; server Git revision `25bf5b5` with 23 pre-existing working-tree entries. Development checkout also has extensive pre-existing changes. |
| Zabbix server/frontend/SNMP traps | Official `alpine-7.4.0` images, running; server and web healthy. Server image digest `sha256:243d339dbe56a69c74a0df7744bfc79d64699e398fa9e5ad86f87d8d9a37d271`; web digest `sha256:85d8db7aa94a661f69b60615c0264fd9653f07e0a99510cfb7b088912e923660`. Database `dbversion` mandatory/optional = `7040000/7040000`. |
| PostgreSQL | `postgres:17-alpine`, healthy, named volume `nawari-postgres-data`; Zabbix database size 1,210 MB. `plpgsql` was the only extension reported. This is a live size measurement, not backup-size or restore-time proof. |
| Grafana | `nawari-grafana:11.6.0-zabbix-6.10.2`, healthy; installed Zabbix plugin 6.10.2. |
| Other Zabbix component | Agent 2 `alpine-7.4.0` running. No bridge adapter container observed. |
| Access | Zabbix frontend container exposes port 8080 internally; Compose binds it to loopback. An HTTPS endpoint with validated certificate and Docker-network reachability for the adapter has **not** been established. The `verify_full` example in the supplied plan is not ready to apply. |
| Notification hold | SQL read returned **zero enabled trigger actions** (`eventsource=0 AND status=0`). This does not imply that other action types are disabled. |
| Capacity | Root filesystem 147 GB, 42 GB used, 98 GB available; 7.8 GiB RAM, 5.4 GiB available; Docker images 15.79 GB, local volumes 2.624 GB. Capacity for a protected production clone and simultaneous staging workload has **not** been proved by these totals. |

The repository's `docker/compose.prod.yaml` contains older pinned `postgres:17.2-alpine3.21` and generic Grafana image overrides, while the running deployment uses `postgres:17-alpine` and a custom Grafana image. Resolve this deployment drift before producing a release archive or relying on the override for rollback.

## Compatibility and corrections to the supplied procedure

- Zabbix's official [8.0 upgrade guide](https://www.zabbix.com/documentation/8.0/en/manual/installation/upgrade) lists direct 7.4.x to 8.0.x upgrade. The [8.0 requirements](https://www.zabbix.com/documentation/8.0/en/manual/installation/requirements) support PostgreSQL 15–18, so the observed PostgreSQL 17 major version meets the version range. A restored database migration and performance test are still required.
- Native mobile devices, push media, `EnableMobileDevices`, and `BridgeAdapterURL` are [8.0 features](https://www.zabbix.com/documentation/8.0/en/manual/whatsnew). The adapter alone cannot add them to 7.4.0.
- The official [Bridge Adapter container guide](https://hub.docker.com/r/zabbix/zabbix-bridge-adapter) uses `ZBX_BRIDGEADAPTERURL` on the Zabbix server container and `ZBX_SERVERID`, `ZBX_ZABBIXAPIURL`, `ZBX_ZABBIXAPITLSCONNECT`, and numbered `ZBX_ALLOWEDAPIMETHODS_<N>` on the adapter. `ZBX_EULAVERSION` is used for a separate `accept-license` command; setting it during normal startup does not constitute acceptance. Do not add it or enroll a server before organizational EULA and external-data-flow review.
- The adapter's default listener is **unencrypted**. A production `https://...:10054/rpc` URL requires adapter TLS/mTLS configuration and trusted certificates; a scheme change alone is insufficient. The health endpoint is unauthenticated HTTP and must remain private. See [secure mobile access](https://www.zabbix.com/documentation/8.0/en/app/secure_mobile_access).
- The current Grafana plugin is 6.10.2. Its maintainer's [8.0 compatibility issue](https://github.com/grafana/grafana-zabbix/issues/2615) reports passing basic integration tests but outstanding 8.0 behavior concerns. Dashboard queries, variable ordering, trends, problems, and direct DB mode need staging regression. Do not assume compatibility from the version number.
- Acknowledge permission is distinct from viewing. Prepare a mobile role with only approved host-group access and the exact allowed API methods; leave problem closure, suppression and severity editing disabled unless separately authorized. Zabbix's [mobile security guide](https://www.zabbix.com/documentation/8.0/en/app/secure_mobile_access) describes role and method controls.

## Prepared staging and release gates

1. Reconcile server Compose and custom image changes into a controlled development release without overwriting the server's 23 existing changes. Select and pin one released 8.0 patch image set and the Bridge Adapter by immutable AMD64 digests. Record exact upstream release notes.
2. Choose an isolated staging host and capacity budget. Obtain an authorized, protected database backup, verify its checksum, restore into a separate PostgreSQL volume, and record object counts and sampled historical timestamps before upgrade. No production agents, proxies, SNMP targets, recipients or hosted Bridge identity may be reachable from staging.
3. First upgrade only staging server and frontend. Compare database version, hosts/items/triggers, history/trends, Graph media script, Grafana plugin queries, Nawari API, agent and SNMP behavior. Capture migration duration and a tested **database restore** rollback. An image downgrade alone is not rollback after schema migration.
4. Design a trusted HTTPS route from the adapter to the Zabbix API and TLS/mTLS from server to adapter. Use a dedicated private Docker network, no published adapter RPC or health port, persistent adapter state with protected permissions, explicit API allowlist and least-privilege users. Verify actual egress destinations and payload classes with the security owner.
5. After organizational EULA and hosted-service approval, test adapter enrollment with a **separate staging Server ID**, an approved staging device, read-only problem retrieval, permitted acknowledgement, denied operations, revocation, container restart and state persistence. Use synthetic incidents and no production recipients.
6. Prepare the exact production delta, image digests, protected backups, restore rehearsal, rollback location, abort thresholds, maintenance window and deployment review. Keep trigger actions disabled until a separate notification commissioning approval.

## Decision register

| Gate | Current result |
| --- | --- |
| Production version and database compatibility | 7.4.0 / PostgreSQL 17 observed; version path supported, migration untested. |
| Authoritative Compose and image reconciliation | Open: server runs configuration that differs from repository production override. |
| Isolated staging environment and protected database clone | Open: no isolated host or authorized protected clone identified. |
| Backup/restore and migration rehearsal | Open. |
| Verified adapter-to-API HTTPS and server-to-adapter TLS | Open; current frontend path is internal HTTP. |
| EULA and hosted Bridge data-flow approval | Open. |
| Mobile roles, API allowlist and push routing | Design pending staging validation; no production changes. |
| Production upgrade and notification activation | On hold; require distinct authorized changes. |

No production service was restarted, no database was copied, no image was pulled on the server, no adapter was enrolled, and no notification was sent during this assessment.
