# Nawari Intelligence: discovery and release gate

## Update: 3 December 2026, 15:40 EAT

The current development branch is `feat/nawari-intelligence` (the revision for this update is recorded by the eventual PR commit). Read-only server inspection still found 2 vCPUs, 7.94 GiB total memory, 5.73 GiB available memory, 203 MiB swap in use, CPU pressure `some avg10` 24.63%, and I/O pressure `full avg10` 2.08%. This short sample does not establish peak-hour headroom. The development Mac had about 11 GiB free disk and its Docker VM had an 8 GiB memory ceiling. Neither environment was used to download a model or start inference.

This branch includes a disabled official Zabbix MCP overlay, read-only Grafana metadata and fixed SolarWinds Loki aggregate libraries, a curated knowledge retriever, a session-bound library broker, assistant profile drafts, and an [evaluation gate](evaluation.md). These are **development candidates only**. There is no authenticated WebUI account, live MCP connection, model, HTTP/runtime tool adapter, configured Loki HTTPS endpoint, HOMER/Netdata tool, or end-to-end AI answer. The production notification hold and the 3 December CM legacy-collector hold remain in place. The P0 CM correction and its limited verification are recorded in the [release record](../../network%20observability/docs/ha-assurance-phase3-p0-release-20261203.md).

Open WebUI must be served at the root of a dedicated internal HTTPS hostname. Its [official connection guidance](https://docs.openwebui.com/troubleshooting/connection-error/) does not support a subpath such as `/intelligence/`. The candidate persists its signing key in the protected data volume and starts with a private umask. According to [Open WebUI's role documentation](https://docs.openwebui.com/features/authentication-access/rbac/roles/), the first signup can become admin even when ordinary signup is disabled. Complete that single first-admin enrollment over the loopback-only listener before any internal HTTPS exposure, then verify signup remains disabled. Never put a bootstrap password in Compose, Git, or command arguments. HTTPS identity, backup/restore, actual team binding, and browser validation remain release gates.

Evidence captured **3 December 2026, 09:11–09:13 EAT** from read-only SSH to `mon-grafana01` (`10.2.1.58`). Development base: `feat/ci-recovery` at `157cf52`; GitHub `main` at `dd609a7` during repository inspection. The CI recovery pull request was draft and had a passing six-job GitHub run on its prior head; recheck the final SHA before release.

## Decision

**NO-GO for production start or model download.** The single VM has 2 vCPUs, 7.8 GiB RAM, 4 GiB swap, and 94 GiB free disk. At the observation point, 5.5 GiB RAM was available but 203 MiB swap was used. CPU pressure `some avg10` was 26.88%; I/O pressure `full avg10` was 2.96%. There were 23 running containers, including Zabbix, Grafana, PostgreSQL, Loki, Alloy, Netdata, and the network API. PostgreSQL used about 1.05 GiB of its container's memory view. A 3-second `vmstat` sample showed nonzero I/O wait. No GPU device was found. These are short observations, not a peak baseline, and cannot establish safe CPU inference capacity.

The production checkout `/opt/nawari` was at `25bf5b5` with 34 dirty Git entries. The CI recovery branch also records 787 untracked original-development files outside that branch. This blocks component release under the [existing review gate](../../network%20observability/docs/production-deployment-review-gate.md). No production container, configuration, database, model, or notification was changed in this assessment.

Before a local inference pilot, collect at least a representative business-day and peak-hour baseline of CPU/IO pressure, Zabbix queue, item freshness, Grafana response latency, PostgreSQL behavior, and free memory. Reconcile server checkout ownership and test backup/restore. If inference cannot run within an approved latency and monitoring headroom budget, increase the *same VM* to at least 4 vCPUs and 16 GiB RAM for a measured pilot; that is a candidate capacity change, not proof of sufficiency. Start with a quantized small model and one inference at a time. Do not pull Qwen3 8B, 14B, or GPT-OSS 20B on the present VM.

## Architecture decision

Use the official Open WebUI browser interface, local Ollama inference, and a separate Compose project. Open WebUI's SQLite and Ollama model data have separate volumes. The candidate does not join the Nawari monitoring network, has no production credentials, and cannot query Zabbix yet. The exact image indexes are Open WebUI `v0.13.5` (`sha256:e0dc5a8b…`) and Ollama `0.40.19` (`sha256:7e8c7ba3…`), inspected for `linux/amd64`. Retain the Open WebUI brand and its licence terms. No MongoDB or paid AI API is introduced.

Open WebUI supports [native Streamable HTTP MCP](https://docs.openwebui.com/features/extensibility/mcp/). This branch contains a disabled official Zabbix 8 MCP overlay with a read-only tool allowlist. Do not activate it until its deployed Zabbix version, TLS trust, user-scoped authorization, egress path, and tool response filtering are verified. The current WebUI candidate disables external tool servers. The network platform defaults new HA inventory records to `uninstrumented` and masks legacy asserted health in its read API, but the deployed database default has not been migrated.

## Required release steps

1. Reconcile the dirty server and Git branch; complete CI and two-axis review for the approved commit.
2. Gather representative resource, Zabbix queue, and Grafana latency baselines; approve explicit abort thresholds and any same-VM resource increase.
3. Choose an approved dedicated internal HTTPS hostname and identity bootstrap or SSO configuration. The candidate exposes only `127.0.0.1:13000` and has ordinary signup disabled; no first admin account exists yet. Enroll the first admin only through the private loopback path before wider exposure, verify later signup is closed, and keep API/tool registration restricted to administrators.
4. Verify image digests, vulnerabilities, licence, and host compatibility. Back up and restore the dedicated WebUI SQLite volume in isolation; establish retention and conversation access policy.
5. Authorize a narrow production deployment of the Intelligence Compose project. Record release SHA, mounted volume IDs, prior state, and rollback. Do not restart existing monitoring containers.
6. Benchmark a small quantized model against representative network/voice cases while checking CPU, RAM, swap, I/O, Zabbix queue, Grafana latency, and data freshness. Stop AI containers if monitoring degrades. `docker compose --profile candidate -f intelligence/deploy/compose.yaml stop` is the independent kill switch.
7. Only then connect a restricted, read-only Zabbix MCP path. Test host-group filtering, TLS, token scoping, audit, injection-resistant output handling, and missing/stale telemetry. Production notifications remain held.

## HA monitoring integration boundary

The HA policy and bounded Zabbix item adapter now live in the network platform and require no AI service. The adapter has offline tests but no production token connection. A future mapping must bind each physical member to verified vendor role/sync/service items, with source IDs, timestamps, and freshness. The CM virtual IP `10.2.156.30` is a service endpoint, not a third device. The existing communications profiles show the SBCE pair at `10.2.156.131/.132`, but only management/trap coverage for the first and broader generic coverage for the second; neither proves role/sync readiness.

A read-only Zabbix database query at **09:13 EAT** found `Hdq-AVCM-VIP` items `94458` (active CM), `94459` (duplication status), `94460` (standby readiness), `94482` (active node code), and `94483` (duplication health code). Their latest stored samples were all at **2 December 2026, 13:56:02 EAT**, roughly 19 hours old at inspection; item `94452` (active owner) had no `history_str` sample. VIP reachability item `94462` last sampled at **13:56:40 EAT** the same day. These records cannot prove current HA health. Later inspection found the server's cron sender **hardcodes** duplication and standby health after an unvalidated TLS fingerprint comparison. See the independent [HA capability and integrity register](../../network%20observability/docs/ha-assurance-phase2.md). Confirm collector origin, supported state, and fresh samples before enabling HA triggers or a dashboard.

## Outstanding phases

Model benchmarking, authenticated UI, live MCP and multi-source tool integration, specialized assistants, vector retrieval, automated investigations, self-observability, backup/restore proof, deployment and rollback, and production acceptance remain open. The delivered files are a safe foundation and an HA evidence contract, not an operational AI service.
