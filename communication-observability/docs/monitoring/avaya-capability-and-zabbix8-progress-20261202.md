# Avaya capability and Zabbix 8 implementation progress — 2 December 2026

Production: `mon-grafana01` (10.2.1.58). The read-only item/interface snapshot was taken at
16:34 UTC (19:34 Africa/Nairobi) using Zabbix 8.0.0 `host.get` and `item.get`.
The [sanitized snapshot](../../evidence/monitoring/20261202/avaya-item-state.json)
contains item names, types, states, delays, and timestamps, but no item values,
credentials, API tokens, or raw interface errors. The
[generated register](../../evidence/monitoring/20261202/avaya-capability-register.json)
covers all 14 scoped entities. Regenerate it with
`scripts/avaya_capability_register.py PROFILE SNAPSHOT --output OUTPUT`.
The snapshot can be refreshed on the server with the read-only
`scripts/export_avaya_item_state.py PROFILE` exporter using the existing
protected Zabbix API configuration. The exporter was executed via standard
input with a temporary copy of the non-secret committed profile; that
temporary profile was removed afterward. No server application file changed.
The snapshot retains its 2 December observation time. The register was
regenerated on 3 December with the corrected BRZ identity in the committed
profile. The shared working tree also contains earlier uncommitted
dashboard/profile edits.

## Collection findings

| Entity | Fresh polling / configured polling | SNMP interface | Evidence and next action |
| --- | ---: | --- | --- |
| SBCE .131 | 2 / 10 | Unavailable; timeout | Eight configured SNMP polling items failed, including CPU and memory. The separate packet capture saw outbound requests with no replies. Check appliance SNMPv3 service and allowlist and the intervening path. |
| SBCE .132 | 67 / 67 | Available | Polling works; event-driven alarm/trapper items are assessed separately. Disk, SIP, HA, and interface roles still require source qualification. |
| SMGR .21 | 21 / 21 | Available | Source and vendor semantics of application-specific items remain unverified. |
| SM1 .22 | 21 / 21 | Available | SIP service evidence remains separate from host resource polling. |
| SM2 .24 | 19 / 19 | Available | SIP service evidence remains separate from host resource polling. |
| AADS .33 | 21 / 21 | Available | Application health still needs source qualification. |
| AWG .48 | 21 / 21 | Available | Verify byte and percentage storage semantics before deriving capacity alerts. |
| BRZ .51 | 4 / 17 | Unavailable; timeout | The live Zabbix host is ID 11243. Thirteen enabled polling items failed, including resource checks. The committed static profile was corrected on 3 December; collection remains failed. |
| EMS .38 | 6 / 6 | Unknown | Management reachability is collected; appliance management and alarm scope remain unverified. |
| DR G450 .50 | 8 / 10 | Available | Two enabled items are in Zabbix item failure state; inspect exact errors and supported OIDs before changing templates. |
| CM1 .26 | 3 / 3 | Unknown | Polled ICMP is fresh; role values are event-driven and require authoritative HA validation. |
| CM2 .27 | 3 / 3 | Unknown | Same role validation gate. |
| DR CM1 .28 | 3 / 3 | Unknown | Same role validation gate. |
| CM-VIP .30 | 12 / 23 | Unavailable; authentication-class error | This is a virtual service endpoint. Eleven enabled SNMP polling items exist on it despite SNMP not being an established service requirement. Review and retire only confirmed inappropriate checks while preserving their history; do not infer node resources from the VIP. |

The polling denominator excludes SNMP traps and Zabbix trapper items because
their silence can be expected. A poll is called fresh when its last observation
is within the larger of 15 minutes or three configured intervals. A collecting
item means a measurement arrived, **not** that the measured service is healthy.
Zabbix item failure state means collection or processing failed; it does not
prove the vendor does not support the metric. Vendor support and alert
qualification remain `UNVERIFIED` until appliance/version evidence and
operational replay establish them. No production item or trigger changed.

The existing static profile's `capabilities` field cannot serve as a live
collection indicator: it omits configured resource checks on .131 and BRZ and
mixes configured with sampled capabilities. The register keeps both the static
profile list and a name-derived configured-item classification, and flags drift.
The category labels are a review aid; the underlying item rows and timestamps
are the evidence. The current Grafana
capability table still needs a live collection-status, latest-observation, and
coverage view; its static text must not be presented as current device health.
Browser navigation for all 14 selections remains an acceptance gate.

## Zabbix 8 feature implementation register

| Capability | Verified state on 8.0.0 | Next controlled step |
| --- | --- | --- |
| Complex event processing | `ceprule.get` succeeds; zero rules. | Use qualified topology and incident replay before any cause/symptom or suppression rule. The held team actions already use the canonical `nawari_notification=approved` gate. |
| SNMPv3 EngineID reuse | Available in Zabbix 8 documentation; no causal performance result measured here. | Compare poller, queue, request, and timeout evidence before claiming an optimization. It has not repaired .131 or BRZ. |
| JSON item values | Documented Zabbix value type 6; no representative source implemented here. | Pilot one non-sensitive structured source with dependent items and verified field semantics. |
| Native dashboards | `dashboard.get` returned three dashboards. | Export and review ownership and team access before adding a coverage view. Grafana dashboards remain in place. |
| Trigger-specific maintenance | No new maintenance period created during this work. | Test one scoped trigger maintenance in staging with suppression readback; preserve unrelated host monitoring. |
| MCP server | No MCP container in the production container inventory. | Confirm pinned compatible image and least-privilege local access in staging. Do not connect production telemetry to an external AI service. |
| OpenTelemetry/APM | No APM proxy or ClickHouse container. Host has 7.8 GiB RAM (5.6 GiB available at observation) and 94 GiB free storage. | Isolated capacity and security pilot first. The official single-machine demo guide assumes 16 GB RAM and 8 CPU cores; that is a demo prerequisite, not an approval to add components to this host. |
| Independent telemetry | Loki SolarWinds records exist, but no qualified production Grafana alert rule is installed. | Keep one authoritative evaluator per condition; validate firing and recovery against the held Grafana-to-Zabbix adapter before routing. |
| Template modernization | Custom Avaya templates and existing items remain in place. | Compare one official 8.0 template at a time in staging; preserve host and item IDs. |
| Endpoint and distributed monitoring | No new endpoint rollout or proxy commissioned here. | Use the previously requested bounded pilot after capacity, ownership, and privacy checks. |
| Storage and resilience | PostgreSQL 17 remains the Zabbix history store. | Benchmark actual retention, growth, backup, and recovery before considering any ClickHouse history or failover change. |
| Mobile and Bridge | Already installed. | Team phone enrollment was deferred; receipt and recovery are untested. |
| Microsoft Graph email | Sender mailbox `Zabbix.Alerts@kenya-airways.com` will be provisioned later. | Verify mailbox and scoped Mail.Send grant, then perform separately authorized delivery test. |

The installed server reports `8.0.0`; the official
[8.0 release notes](https://www.zabbix.com/documentation/8.0/en/manual/whatsnew),
[CEP manual](https://www.zabbix.com/documentation/8.0/en/manual/events/complex_event_processing),
[item API](https://www.zabbix.com/documentation/8.0/en/manual/api/reference/item/object),
[host interface API](https://www.zabbix.com/documentation/8.0/en/manual/api/reference/hostinterface/object),
and [OpenTelemetry guide](https://www.zabbix.com/documentation/8.0/en/manual/installation/guides/more/monitor_opentelemetry)
define the supported concepts. Later 8.0 documentation may include minor
release changes; exact feature behavior must be tested against the pinned
8.0.0 deployment before a new production dependency is introduced.

Production notifications remain disabled. No CEP rule, JSON item, MCP server,
APM service, maintenance period, or Zabbix dashboard was created in production
by this assessment. The collection register is a repeatable source slice, not
completed dashboard, vendor-capability, or alert acceptance.

## Validation

At source commit `495b6d2`, the isolated clean checkout reproduced the
register byte for byte, passed the 33 focused capability and offline dashboard
checks, passed the root CI workflow's safe communications unit gate and eight
safe integration tests, and passed Ruff lint and format checks on the four new
Python files. Browser rendering, vendor OID support, and live alert delivery
remain separate acceptance gates.
