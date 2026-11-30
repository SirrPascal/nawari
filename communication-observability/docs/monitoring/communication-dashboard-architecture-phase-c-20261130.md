# Communication observability dashboard architecture — Phase C

**Decision date:** 30 November 2026
**Release state:** implementation candidate; production acceptance is recorded separately

## Decision

Phase C retains the provisioned Grafana dashboards as stable operational entry points and adds
one reusable `Communication | Individual Device Details` dashboard. A canonical device profile
manifest drives its 14 selectable device identities, capability statements, and exact Zabbix
host filters. Every displayed device identity uses `Name (IP address)`.

The two copied SBCE detail dashboards are deprecated. The reusable dashboard preserves the
selected device and time range, isolates every Zabbix query to that device, and represents absent
or stale measurements as `No recent sample` rather than zero.

## Logical information architecture

| Logical view | Stable Grafana destination | Purpose |
| --- | --- | --- |
| Overview | `nawari-comm-overview` | Fleet and service entry point |
| Topology | `nawari-network-topology` | Infrastructure relationships |
| Incidents and availability | `nawari-net-incident` | Active problems and availability evidence |
| Device inventory | `nawari-avaya-fleet-overview` | Device comparison and selection |
| Individual device details | `nawari-communication-device-details` | Isolated health, resources, interfaces, history, and incidents |
| Interfaces | `nawari-interface-health` | Traffic and error investigation |
| Avaya infrastructure | `nawari-avaya-fleet-overview`, `nawari-cm-ha-ops` | Application fleet and CM HA evidence |
| SIP trunks | `nawari-cm-ha-ops`, `nawari-voice-intelligence` | Signalling and carrier-service evidence |
| Call and media quality | `nawari-voice-service-assurance` | Call and media assurance |
| Synthetic tests | `nawari-voice-service-assurance` | Probe results kept separate from appliance state |
| SIP and HOMER investigation | `nawari-voice-intelligence` | Session-level troubleshooting |
| Logs and events | `nawari-sw-cisco-logs` | Source-attributed log investigation; Avaya gaps remain explicit |
| Monitoring coverage | `nawari-net-coverage` | Source, freshness, and missing-data coverage |

Six context-preserving links appear on the principal investigation dashboards: Overview,
Topology, Incidents, Devices, Telecommunications, and Troubleshooting. This logical grouping
does not replace stable UIDs or bookmarks and requires no speculative Grafana frontend changes.

## Data and identity contract

- `communication-device-profiles.json` is the maintained device and capability source.
- Dashboard JSON defines presentation and query contracts; it is not proof that a measurement
  currently exists.
- Zabbix history is the source for device identity, observation timestamp, numeric value, unit,
  freshness, and missing state.
- Every device target uses the anchored host filter `/^${device:regex}$/`.
- CPU and RAM current panels use a five-minute observation window and `lastNotNull`.
- Historical panels honor the selected dashboard range.
- Unsupported, stale, or unconfigured telemetry is never synthesized as zero.
- `Hdq-AVBRZ (10.2.156.51)` deliberately maps to an unconfigured sentinel until an authoritative
  Zabbix host is commissioned; it cannot accidentally match another host.
- Safaricom SIP, CMS/WFO, and the Nawari synthetic probe remain classified as services and are
  not presented as device resource telemetry.

## Production evidence required

Operational acceptance requires all of the following against the deployed revision:

1. Grafana loads 29 unique dashboard UIDs from the canonical provisioned tree.
2. The reusable dashboard exposes exactly 14 `Name (IP address)` selections.
3. Grafana API models and rendered panels retain the selected host and time range.
4. Direct Zabbix history confirms identity, timestamp, value, unit, and freshness for supported
   profiles; missing profiles remain visibly missing.
5. The `.131` SBCE shows HTTPS management evidence without being called offline, while absent
   CPU, RAM, and interface observations remain missing.
6. The `.132` SBCE and supported application hosts show fresh CPU and RAM values from their exact
   items.
7. A fresh backup, immutable release checksum, rollback procedure, and post-deployment checksum
   are retained.

Passing source tests or loading JSON alone establishes functional completeness, not operational
acceptance.

## Migration and rollback

The release removes `nawari-sbce-10864` and `nawari-sbce-11037` from provisioning and replaces
their overview links with preselected links to `nawari-communication-device-details`. Before the
production copy, back up the active dashboard tree and Grafana database. Rollback restores both
artifacts and lets the existing file provider rescan them; no persistent Docker volume is removed
or recreated.
