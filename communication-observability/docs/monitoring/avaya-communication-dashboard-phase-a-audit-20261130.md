# Avaya and Communication Observability dashboard Phase A audit

**Audit date:** 30 November 2026, Africa/Nairobi

**Production target:** `mon-grafana01 (10.2.1.58)`

**Deployed dashboard revision:** `429335a`

**Scope:** Avaya infrastructure and Communication Observability only

**Production changes during this audit:** none

## Decision

Phase B was **not ready for approval at the time of this audit**. The deployed JSON was
structurally valid and the Grafana, Zabbix, Loki and HOMER data sources reported healthy
connections, but the Phase A browser harness did not capture dashboard panels. All 72
required captures reached their target dashboard and showed dashboard navigation. The
same run recorded a `grafana-lokiexplore-app` preload 404 while resolving
`react/jsx-runtime`.

Subsequent reproduction with valid authentication showed that panels can render while the
same plugin error is present. The original harness also selected the obsolete
`[data-panelid]` DOM attribute. The Phase A evidence therefore establishes two concurrent
defects—an incompatible optional plugin and an invalid render-detection selector—but does
not establish that the plugin caused the blank captures. Layout, typography, contrast and
click behavior remained unverified by this Phase A run.

The audit also found no implemented device-specific drill-down contract, divergent source
files sharing production UIDs, one HOMER table that ignores the selected time range, and
material live telemetry gaps. These must be addressed before a device-details experience
can be represented accurately.

## Evidence set

- [Active dashboard inventory](../../evidence/dashboard-audit-20261130/active-dashboard-inventory.json)
- [Raw active panel matrix](../../evidence/dashboard-audit-20261130/active-panel-matrix.json)
- [Complete panel audit matrix, JSON](../../evidence/dashboard-audit-20261130/panel-audit-matrix.json)
- [Complete panel audit matrix, CSV](../../evidence/dashboard-audit-20261130/panel-audit-matrix.csv)
- [Browser result summary](../../evidence/dashboard-audit-20261130/browser-summary.json)
- [72 light/dark screenshots](../../evidence/dashboard-audit-20261130/screenshots/)
- [Grafana 11.6 feasibility research](../research/grafana-11-6-avaya-dashboard-capability-audit.md)

The browser set covers all nine deployed scoped dashboards at `1280×800`, `1440×900`,
`1920×1080` and `2560×1440`, in light and dark themes. A representative failure is
[`nawari-comm-overview__dark__1440x900.png`](../../evidence/dashboard-audit-20261130/screenshots/nawari-comm-overview__dark__1440x900.png).

## Active production dashboard inventory

| UID | Current title | Purpose | Panels | Variables | Refresh |
| --- | --- | --- | ---: | --- | --- |
| `nawari-comm-overview` | Avaya \| Platform Status, MOS & Alarms | General communication awareness | 16 | None | 30s |
| `nawari-avaya-fleet-overview` | Avaya \| Availability & Resources | Avaya fleet availability and management checks | 13 | None | Manual |
| `nawari-sbce-health` | Avaya SBCE \| Reachability, CPU, RAM & Traffic | Two-SBCE operational health | 22 | None | Manual |
| `nawari-avaya-resources` | Avaya Servers \| CPU, Memory & Uptime | Selectable server resources | 14 | `device` | 1m |
| `nawari-avaya-apps` | Avaya Apps \| SMGR, AADS, AWG & Breeze | Application-server health | 13 | None | Manual |
| `nawari-cm-ha-ops` | Avaya CM & SM \| HA Roles, VIP & SIP Ports | CM/SM HA and signaling checks | 15 | None | Manual |
| `nawari-voice-service-assurance` | Voice \| Synthetic MOS & HOMER SIP Traces | Synthetic voice and call traces | 19 | None | 10s |
| `nawari-voice-intelligence` | Voice \| HOMER SIP, VIP Loss & Synthetic | SIP capture and synthetic evidence | 17 | None | Manual |
| `nawari-voice-correlation` | Voice & Endpoints \| Latency, Loss & SBCE | Endpoint/voice correlation | 14 | `group`, `endpoint` | 10s |

The set contains 143 panel objects: 47 stats, 38 time series, 22 rows, 11 tables,
9 gauges, 4 bar gauges, 3 state timelines, 2 Zabbix problem panels, 6 text panels
and 1 histogram.

## Repository inventory and source ownership

The communications workstream contains 12 additional dashboard files under
`communication-observability/docker/grafana/dashboards/communication_observability`.
Six are category dashboards not currently present in the active production provider:

- `nawari-communication-manager`
- `nawari-session-manager`
- `nawari-g450-gateway`
- `nawari-cms-contact-centre`
- `nawari-sip-trunks`
- `nawari-recording-wfo`

The other six reuse active production UIDs but have different JSON content:
`nawari-comm-overview`, `nawari-sbce-health`, `nawari-voice-correlation`,
`nawari-voice-intelligence`, `nawari-voice-service-assurance` and
`nawari-avaya-resources`. This is an unsafe dual-source condition. The production provider
currently reads the root `docker/grafana/dashboards` hierarchy, not the communications
workstream hierarchy. Phase B must designate one canonical source and archive or generate
the other representation without allowing two divergent files to own one UID.

## Critical and high-priority findings

### P0 — Phase A browser acceptance harness is invalid

Every required capture reached the correct dashboard URL and retained `from=now-24h` and
`to=now`. The top-level dashboard links were visible, but the capture harness did not find
panels using its selected DOM attribute. The repeated console failure was:

`Could not load plugin ... grafana-lokiexplore-app ... react/jsx-runtime ... 404 Not Found`

The plugin failure is a real Grafana frontend defect, but later authenticated reproduction
proved it was not sufficient to prevent panels from rendering. Update the selector,
isolate or repair the optional plugin, and retest. Light/dark contrast, dimensions,
typography, scrolling, legend readability and click interactions remain **unverified** by
this Phase A evidence, not passed.

### P0 — Duplicate production UIDs have divergent source definitions

Six active UIDs have different definitions in the root release tree and the communications
workstream. A future deployment from the wrong provider can silently overwrite an accepted
dashboard while retaining its URL. Consolidate ownership before making layout changes.

### P1 — Device drill-down is not implemented

The active set has 28 static dashboard links, all preserving time, but every one sets
`includeVars: false`. Only one field data link exists, and it opens a HOMER ladder by
`call_id`. There are no device, interface, incident or problem-row data links. General
overview, fleet, resource-ranking, availability and problem surfaces therefore cannot open
the exact selected device. The `More Dashboards` link in the fleet dashboard has an empty
URL.

Only `nawari-avaya-resources` has a `device` variable suitable as an initial target. The
other device dashboards use hard-coded host expressions. Grafana cannot infer that a visible
name, technical Zabbix host, management IP and inventory record identify the same device.

### P1 — One HOMER table ignores historical selection

Panel 18, `Recent Synthetic Call Traces [AVTEST / HOMER 7]`, orders the newest 25 rows but
contains no `$__timeFilter(create_date)`. It can show current records while an engineer is
investigating an older time window. The two HOMER tables in `nawari-voice-intelligence`
correctly contain a time filter, but do not expose call-ladder links despite selecting
`call_id`.

### P1 — Live telemetry is capability-dependent and incomplete

The device-detail design cannot be populated uniformly:

- `SIPAVSBCE2 (10.2.156.132)` has fresh CPU, memory, interface and availability samples.
- `Hdq-AVSBC (10.2.156.131)` has fresh management evidence but no retained CPU, RAM,
  storage, interface, SIP or call samples. Its HTTPS evidence and ICMP state must remain
  separate.
- Session Manager and several application servers have fresh host-resource telemetry, but
  SIP entity items have no samples.
- Communication Manager call and media counters have no samples.
- CMS/WFO call and storage items have no samples.
- SBCE EMS call counters have no samples.
- The Safaricom carrier has ICMP history but no SIP service samples.
- The synthetic probe has fresh call, SIP and media measurements. These must remain labeled
  synthetic and must not be attributed to an appliance.

### P1 — Active incident surfaces are not investigation entry points

The overview and SBCE problem panels have no device links and no explicit display-name/IP
mapping. Incident rows cannot open a device module with the problem time range. The same
gap exists in fleet and application tables.

### P2 — Sizing and density require redesign

Static review found 31 stat/gauge panels wider or taller than the initial sizing guidance.
Examples include eight-column, six-row single stats in the overview, 12-column SBCE health
stats and gauges, and eight-row current-value stats in Voice Intelligence. The overview
allocates many large panels to isolated synthetic or host-specific values instead of a
compact operational summary and investigation tables.

### P2 — Query scope and refresh load are inconsistent

The Avaya fleet dashboard issues 57 targets using many hard-coded host filters and no device
variable. Voice Service Assurance refreshes 16 targets every 10 seconds, while Voice
Correlation refreshes 18 every 10 seconds. A device module should query one selected device;
general dashboards should use bounded aggregate queries and operationally justified refresh
rates.

## Actual component and data-source status

| Component | Observed state | Scoped use or limitation |
| --- | --- | --- |
| Grafana 11.6.0 | Container and database healthy | Panel frontend blocked by plugin preload failure |
| Zabbix 7.4 / Zabbix plugin 6.10.2 | Data-source health OK | Authoritative device/item history and problems |
| HOMER PostgreSQL | Connection OK; 67,646 rows, 17,884 in prior 24h at audit time | SIP/call investigation available; query identity and time filtering still required |
| Loki 3.5.5 | Healthy | Current labels expose only `source=solarwinds`; no Avaya device-log source established |
| Alloy 1.11.0 | Running | No evidence in this audit of an Avaya log pipeline into Loki |
| Asterisk/AVTEST | Healthy container | Synthetic evidence only; no live calls were initiated during audit |
| Netdata Parent | Healthy | No scoped Grafana data source or proven Avaya mapping |
| Mimir | Not deployed as a current Grafana data source | Do not propose Mimir-backed Avaya panels yet |
| Tempo | Plugin present, but no deployed Tempo data source/container observed | No supported Avaya trace drill-down yet |

## Device capability matrix

`Fresh` means at least one retained sample was observed within 15 minutes of the 09:36 EAT
query. `Missing` means configured items existed but no retained sample was found. `—` means
the classified item set did not establish that capability.

| Device | IP | CPU / RAM / storage | Interfaces | Availability | SIP / calls / media | Logs/events | Audit conclusion |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Hdq-AVSBC | 10.2.156.131 | Missing / Missing / Missing | Missing | Partial fresh | Missing / Missing / — | Missing | Show management evidence and coverage gaps only |
| SIPAVSBCE2 | 10.2.156.132 | Fresh / Fresh / — | Fresh, 54 sampled items | Fresh | SIP missing / calls missing / — | Recent | Full host-resource module feasible; service panels remain gated |
| Hdq-AVEMS | 10.2.156.38 | — | — | Fresh | — | Missing | Management-only module |
| CM VIP | 10.2.156.30 | — | — | Fresh | SIP/port checks fresh; call/media missing | Missing | Separate VIP reachability from call service |
| Hdq-AVCM1 | 10.2.156.26 | — | — | Fresh | — | Missing | HA/availability module only with current data |
| Hdq-AVCM2 | 10.2.156.27 | — | — | Fresh | — | Missing | HA/availability module only with current data |
| DR-AVCM1 | 10.2.156.28 | — | — | Fresh | — | Missing | HA/availability module only with current data |
| Hdq-AVSM1 | 10.2.156.22 | Fresh / Fresh / Fresh | Fresh | Fresh | SIP missing | Stale | Host resources feasible; flag SIP/log coverage gaps |
| DR-AVSM2 | 10.2.156.24 | Fresh / Fresh / Fresh | Fresh | Fresh | SIP missing | Stale | Host resources feasible; flag SIP/log coverage gaps |
| Hdq-AVSMGR | 10.2.156.21 | Fresh / Fresh / Fresh | Fresh | Fresh | — | Stale | Host-resource module feasible |
| Hdq-AVAADS | 10.2.156.33 | Fresh / Fresh / Fresh | Fresh | Fresh | — | Missing | Host-resource module feasible |
| Hdq-AVAWG | 10.2.156.48 | Fresh / Fresh / Fresh | Fresh | Fresh | — | Missing | Host-resource module feasible |
| Hdq-AVBRZ | 10.2.156.51 | Missing / Missing / — | — | Partial fresh | — | Missing | Unknown/degraded monitoring state; no resource claims |
| DRv-AVG450-002 | 10.2.156.50 | — | Partial; one unsupported item | Fresh | SIP missing | — | Availability/interface module; no invented capacity gauges |
| CMS/WFO | 127.0.0.1 | — / — / Missing | — | — | Calls missing | — | Placeholder/configuration gap, not operational telemetry |
| Voice Synthetic Probe | 127.0.0.1 | Not applicable | Not applicable | — | Fresh synthetic SIP/call/media | — | Service-probe module only |
| Safaricom carrier primary | externally monitored | Not applicable | Not applicable | ICMP fresh | SIP missing | — | Carrier service state unknown |

## Proposed dashboard hierarchy

1. **Communication Overview** — compact current service and fleet awareness, active
   incidents and coverage gaps. No per-device metric overload.
2. **Avaya Fleet** — one row per canonical device with management state, monitoring state,
   freshness, significant resource condition and active incident count.
3. **Category modules** — SBCE, CM/SM, application servers, media gateways, carriers and
   synthetic assurance, each using only supported telemetry.
4. **Device detail** — opened from the exact selected row/field, preserving time and
   canonical identity. Use compact current stats/gauges, corresponding historical series,
   interface tables, problems and available service evidence.
5. **Transaction investigation** — HOMER call ladder and synthetic-call evidence using the
   selected `call_id`, time range and source classification.

## Device navigation contract

The recommended durable contract is:

```text
canonical inventory device ID
  -> verified Zabbix host ID / technical host mapping
  -> display label "Device name (management IP)"
  -> data link /d/<category-detail-uid>?var-device=<stable-value>&from=<from>&to=<to>
```

The visible name and IP are presentation fields, not the sole identity key. For the first
native Grafana slice, standardize `device` as the URL-synchronized variable and make every
target query reference it. Add the canonical identifier as a retained hidden field before
transformations, then use that field in links. Do not try to recover identity from a formatted
label after transformations.

Classic Grafana dashboards cannot reliably hide arbitrary panels according to an external
capability registry. The practical native design is a small number of category-specific
detail dashboards with verified variables and honest no-data/coverage states. A truly dynamic
capability-composed module would require Grafana Scenes or an application plugin and should
only be considered after the native approach is proven.

## Phase B implementation priorities

1. Repair the Grafana frontend/plugin preload failure and repeat all 72 captures.
2. Declare the root deployed dashboard tree as canonical or migrate it into one owned source;
   eliminate divergent duplicate UIDs.
3. Establish the canonical device/host mapping and shared `device` variable contract.
4. Implement one end-to-end slice: fleet row → correct device/category module, retaining
   time range and device identity.
5. Correct the unbounded HOMER synthetic trace query and add call-ladder links where
   `call_id` is present.
6. Add device/problem/interface links to all supported tables and incident surfaces.
7. Redesign the overview and oversized current-value panels using the sizing guidance.
8. Build CPU/RAM/storage gauges and matching histories only for devices with verified data.
9. Add freshness and coverage fields, ensuring missing data remains distinct from zero or
   unavailable service.
10. Re-run query, performance, light/dark, navigation and representative-device acceptance
    before production deployment.

## Explicitly deferred or unsupported

- Carrier CPU/RAM/storage without an authorized carrier telemetry source.
- `.131` SBCE resource graphs until samples exist.
- CM call/media graphs, CMS/WFO performance and SBCE EMS call panels until collection is
  commissioned.
- Avaya device logs in Loki until source identity and ingestion are established.
- Mimir/Tempo-backed Avaya features without deployed data sources and retained telemetry.
- Dynamic per-device panel composition until a native category-module approach is validated.
- Any notification, trigger, synthetic-call or device configuration change in this work
  package.

## Approval recommendation

Approve Phase B only after a corrected browser harness verifies rendered panels and the
canonical source and device-identity contracts are accepted. The first implementation
should be a narrow, testable device-navigation slice, not a simultaneous redesign of every
dashboard.
