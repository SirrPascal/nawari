# Avaya device monitoring coverage matrix

**Inventory date:** 30 November 2026

**Sources:** Zabbix naming manifest, Phase A retained-sample audit, canonical release
dashboards, and production read-only Grafana/Zabbix queries.

This is the denominator for B.4–B.6. The two SBCEs are regression profiles, not the scope
boundary. The inventory contains 14 device targets and three service-level entities. A
category dashboard does not count as an individual monitoring context unless navigation
selects and isolates the chosen entity automatically.

## Device targets

| Source ID | Canonical display identity | IP | Verified capability profile | Individual context | Navigation | Remaining gap |
| --- | --- | --- | --- | --- | --- | --- |
| 11037 | Hdq-AVSBC (10.2.156.131) | 10.2.156.131 | Management partial; CPU/RAM/interfaces missing | Reusable candidate | Overview and Devices | Diagnose resource collection |
| 10864 | SIPAVSBCE2 (10.2.156.132) | 10.2.156.132 | Availability, CPU, RAM and interfaces fresh | Reusable candidate | Overview and Devices | Live release validation |
| 11239 | Hdq-AVSMGR (10.2.156.21) | 10.2.156.21 | Availability, CPU, RAM, storage and interfaces | Reusable candidate | Overview and Devices | Live release validation |
| 10865 | Hdq-AVSM1 (10.2.156.22) | 10.2.156.22 | Availability, CPU, RAM, storage, interfaces; SIP gap | Reusable candidate | Overview and Devices | Keep SIP gap explicit |
| 11240 | DR-AVSM2 (10.2.156.24) | 10.2.156.24 | Availability, CPU, RAM, storage, interfaces; SIP gap | Reusable candidate | Overview and Devices | Keep SIP gap explicit |
| 11241 | Hdq-AVAADS (10.2.156.33) | 10.2.156.33 | Availability, CPU, RAM, storage and interfaces | Reusable candidate | Overview and Devices | Live release validation |
| 11242 | Hdq-AVAWG (10.2.156.48) | 10.2.156.48 | Availability, CPU, RAM, storage and interfaces | Reusable candidate | Overview and Devices | Live release validation |
| not established | Hdq-AVBRZ (10.2.156.51) | 10.2.156.51 | No production Zabbix host | Reusable candidate | Overview and Devices | Explicitly show not configured |
| 11246 | Hdq-AVEMS (10.2.156.38) | 10.2.156.38 | Management availability only | Reusable candidate | Overview and Devices | Keep resource gaps explicit |
| 10867 | DRv-AVG450-002 (10.2.156.50) | 10.2.156.50 | Availability and partial interface telemetry | Reusable candidate | Overview and Devices | No unsupported capacity claims |
| 11244 | Hdq-AVCM1 (10.2.156.26) | 10.2.156.26 | Availability and HA role | Reusable candidate | Overview and Devices | Keep HA evidence distinct |
| 11245 | Hdq-AVCM2 (10.2.156.27) | 10.2.156.27 | Availability and HA role | Reusable candidate | Overview and Devices | Keep HA evidence distinct |
| 11039 | DR-AVCM1 (10.2.156.28) | 10.2.156.28 | Availability and HA role | Reusable candidate | Overview and Devices | Keep HA evidence distinct |
| 10866 | CM-VIP (10.2.156.30) | 10.2.156.30 | Availability, SIP ports and H.323 latency | Reusable candidate | Overview and Devices | VIP remains a service identity |

## Service-level entities

| Source ID | Entity | Current evidence | Required monitoring context |
| --- | --- | --- | --- |
| 10869 | CMS/WFO placeholder | Loopback identity; retained storage/call evidence missing | Keep classified as configuration gap until a real source is commissioned |
| 10868 | Safaricom SIP Carrier Interconnect | ICMP fresh; SIP status missing | Carrier service context separating reachability from SIP service |
| 10870 | Nawari Voice Synthetic Probe | Synthetic SIP/call/media evidence fresh | Probe/service context; never present as appliance telemetry |

## Coverage summary

- Individually selectable device contexts in the release candidate: **14 of 14**.
- Device targets accounted for in the matrix: **14 of 14 known targets**.
- Service-level entities accounted for: **3 of 3**.
- B.4 capability verification remains partial because freshness must be revalidated for the
  12 non-SBCE targets and the Breeze source ID is unresolved.
- B.5 and B.6 are implemented in the release candidate; production rendering and datasource
  isolation remain deployment acceptance checks.

The scalable implementation direction is to reuse the existing variable-driven server
resource dashboard for resource-capable hosts and add device-type-specific contexts for CM,
G450, management-only and service profiles. Separate generated JSON is acceptable when
Grafana cannot conditionally hide unsupported sections, but capability data—not copied panel
definitions—must remain the maintained source.

## Device acceptance checklist

`Gap` means the limitation is shown honestly; it does not mean telemetry exists. `Pending`
means the required individual behavior is not implemented or verified.

| Device | Type | Sources | CPU | RAM | Historical | Interfaces | Telecom | Logs/events | Isolation | Range | Browser | Implementation | Validation/blocker |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Hdq-AVSBC (10.2.156.131) | SBCE | Zabbix | Gap | Gap | Gap | Gap | Gap | Trap evidence only | Passed | Passed | Passed | `49b6c39` | Add verified interfaces/incidents; diagnose SNMP samples |
| SIPAVSBCE2 (10.2.156.132) | SBCE | Zabbix | Gauge | Gauge | CPU/RAM | Fresh, not in detail view | SIP/calls gap | Trap evidence only | Passed | Passed | Passed | `49b6c39` | Add interface/history and incident sections |
| Hdq-AVSMGR (10.2.156.21) | System Manager | Zabbix | Available | Available | Available | Available | N/A | Stale/gap | Pending | Pending | Category only | Pending | Individual preselection required |
| Hdq-AVSM1 (10.2.156.22) | Session Manager | Zabbix | Available | Available | Available | Available | SIP gap | Stale/gap | Pending | Pending | Category only | Pending | Individual preselection required |
| DR-AVSM2 (10.2.156.24) | Session Manager | Zabbix | Available | Available | Available | Available | SIP gap | Stale/gap | Pending | Pending | Category only | Pending | Individual preselection required |
| Hdq-AVAADS (10.2.156.33) | Application server | Zabbix | Available | Available | Available | Available | N/A | Gap | Pending | Pending | Category only | Pending | Individual preselection required |
| Hdq-AVAWG (10.2.156.48) | Application server | Zabbix | Available | Available | Available | Available | N/A | Gap | Pending | Pending | Category only | Pending | Individual preselection required |
| Hdq-AVBRZ (10.2.156.51) | Application server | Zabbix candidate | Gap | Gap | Gap | Unknown | N/A | Gap | Pending | Pending | Category only | Pending | Resolve source ID and collection state |
| Hdq-AVEMS (10.2.156.38) | SBCE manager | Zabbix | N/A | N/A | Availability | N/A | N/A | Gap | Pending | Pending | Category only | Pending | Management-only context required |
| DRv-AVG450-002 (10.2.156.50) | Media gateway | Zabbix | N/A | N/A | Availability/interface | Partial | SIP gap | Unverified | Pending | Pending | Category only | Pending | G450-specific context required |
| Hdq-AVCM1 (10.2.156.26) | CM processor | Zabbix | N/A | N/A | Availability/role | N/A | HA role | Gap | Pending | Pending | Category only | Pending | Isolated CM-node context required |
| Hdq-AVCM2 (10.2.156.27) | CM processor | Zabbix | N/A | N/A | Availability/role | N/A | HA role | Gap | Pending | Pending | Category only | Pending | Isolated CM-node context required |
| DR-AVCM1 (10.2.156.28) | CM processor | Zabbix | N/A | N/A | Availability/role | N/A | HA role | Gap | Pending | Pending | Category only | Pending | Isolated CM-node context required |
| CM-VIP (10.2.156.30) | CM virtual service | Zabbix | N/A | N/A | Availability/latency | N/A | SIP ports/H.323 | Gap | Pending | Pending | Category only | Pending | Keep service evidence distinct from processors |

Monitoring source and capability claims above come from the dated Phase A sample audit. They
must be refreshed before production acceptance. Mimir, Netdata and Loki are not listed for a
device unless source identity and retained observations establish that device-specific path.
