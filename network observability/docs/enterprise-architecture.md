# Nawari enterprise observability architecture

Nawari owns evidence retrieval, identity reconciliation, temporal and dependency correlation, incident state, source-aware analysis and the operator UI. It does not own active monitoring execution.

| Responsibility | Authority | Nawari boundary |
|---|---|---|
| Availability, infrastructure, SNMP, DNS, ICMP, TCP, TLS, HTTP and supported paths | Zabbix server/proxy/agent | Read items/history/problems; submit supported execution requests by explicit binding |
| Browser journeys | Zabbix Browser and approved drivers | Import source results; current native driver/journey setup is not verified |
| Endpoint CPU/memory/disk/interfaces | Native Zabbix first; OS extensions only for verified gaps | Explicit tenant/device/source binding, item clocks and units; retain Netdata until parity is accepted |
| Existing Netdata host telemetry and supported RUM | Netdata | Preserve functioning collection and its original measurement semantics |
| Existing network inventory and forwarded device events | SolarWinds | Source adapter and reconciliation; no SolarWinds production connection proved here |
| Metrics routing | Grafana Alloy | Forward native source telemetry and receiver operational metrics |
| Logs | Grafana Loki | Bounded, tenant-scoped retrieval; dedicated TLS receiver owns durable intake |
| Metrics history | Grafana Mimir plus source-native history | Preserve units and source clocks; do not substitute HTTP timing for ICMP RTT |
| Distributed application traces | Grafana Tempo | Real instrumented request spans and evidence links; network hops are separate evidence |
| Operational entities and references | PostgreSQL | Devices/endpoints/services/sites, incidents, policies, selected investigation evidence and requests |
| SIP capture and protocol evidence | HOMER/Heplify, Avaya import adapters | Read captured packets and parsed media evidence |
| Controlled call execution | Asterisk/AVTEST | Submit approved requests; missing response and unproved correlation remain unknown |
| Teams/Microsoft evidence | Microsoft Graph/CQD and supported feeds | Separate service health, completed calls, media and front-door reachability |

## Data flow

Zabbix owns schedules and produces source item history. The external evidence synchronizer reads bounded pages, validates provenance, and projects selected observations into retained compatibility views. Manual execution queues a source task. Only source history produces a measured result. There is no local probe fallback.

The [endpoint rebuild](endpoint-rebuild/README.md) makes native Zabbix the endpoint resource baseline. OS extensions fill demonstrated platform gaps. Netdata remains available for existing resource telemetry and supported RUM until replacement parity is accepted. The companion emits passive connection context and, only when enabled, bounded local application/DNS observations. Its HTTPS intake queue is separate from active measurement. A Zabbix-managed execution component can attach that passive context to a source-owned result.

Source adapters preserve tenant, source entity, observation time, receipt time, units and quality. Endpoint reconciliation uses stronger hardware/source identifiers, not similar names. Service identities live in `services`; assurance and source-check policies extend those identities. Legacy global inventory models remain restricted management surfaces until tenant/schema consolidation is completed.

Source-native alerts feed existing deduplication and incident correlation. Removing the synthetic evaluator prevents it from competing with Zabbix triggers. The remaining general alert/escalation compatibility models still need further consolidation and deployed paging governance.

The syslog pilot uses mutual TLS, vendor-aware parsing and a persisted Vector queue before Loki acceptance. Alloy forwards receiver metrics. The tested Alloy WAL was insufficient for the chosen log-replay acceptance test, so raw log delivery currently bypasses Alloy. See the [readiness report](ownership-consolidation/log-ingestion-readiness.md).

## Visibility and interpretation

The UI has nine navigation groups. Distinct source checks, business objectives, employee experience, infrastructure, communications and incidents share identity/evidence rather than creating independent measurements. Missing data, stale samples, source errors and incomplete paths remain distinguishable. There is no fixed cloud latency, flow share, topology edge duration or invented recovery score.

No RTT exists unless the source actually measures round-trip time. TCP/TLS/DNS/HTTP/browser durations retain their own labels and milliseconds. An HTTP 200 does not establish a working Teams call, authenticated mailbox or business transaction. A running container does not prove a dependency edge.

Recovery stays unverified without an authoritative backup and restore provider. Historical SQLite schema exercises do not prove PostgreSQL recovery. Fault localization requires actual supplied paths and preserves uncertainty about physical mappings.

## Deployment and acceptance

The current changes are verified locally; they are not a corporate rollout. SSH to the supplied server timed out. Existing Zabbix 8088/8089, Netdata streaming and shared Grafana stores were preserved. Local source execution uses dedicated development Zabbix 18874 and a fixed-key loopback agent extension. See [the consolidation register](ownership-consolidation/README.md), [source execution runbook](../monitoring/zabbix/README.md), and [verification limits](ownership-consolidation/verification.md).
