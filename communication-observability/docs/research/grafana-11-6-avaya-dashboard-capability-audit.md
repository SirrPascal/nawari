# Grafana 11.6 capability audit for Phase A Avaya dashboards

**Audit date:** 2026-11-30

**Scope:** Technical feasibility of native Grafana 11.6 dashboard behavior for the Phase A Avaya / Communication Observability dashboard audit. This is a source and configuration review only; it is not server-side operational acceptance.

## Executive finding

Grafana 11.6 can implement the intended Phase A interactions without a custom panel plugin: dashboard, panel, and field-level data links; URL-synchronized dashboard variables; preservation of dashboard time context; native gauge and state-timeline panels; and standard panel inspection/zoom interactions are documented capabilities. The material limitation is not Grafana itself but the current dashboard contract: most Avaya dashboards expose no device variable, most panels expose no data link, and none of the audited communication dashboards uses a state timeline. A reliable device drill-down therefore requires a shared target-variable contract and a source field whose value is the canonical target identifier.

The repository pins production Grafana to `grafana/grafana:11.6.0` and the development image to `nawari-grafana:11.6.0-zabbix-6.10.2` ([production compose](../../docker/compose.prod.yaml), [development compose](../../docker/compose.yaml)). Findings below use Grafana's official documentation; URLs are version-pinned to the 11.6 documentation where possible.

## Capability and repository evidence

| Area | Grafana 11.6 native capability | Current Nawari evidence | Phase A implication |
|---|---|---|---|
| Data links | Grafana supports dashboard links, panel links, and data links. Data links can carry field/series values, template variables, and time-range variables to dashboards or external resources. A field-specific drill-down belongs in a data link; a whole-panel destination belongs in a panel link. [Manage dashboard links](https://grafana.com/docs/grafana/v11.6/dashboards/build-dashboards/manage-dashboard-links/) and [Configure data links](https://grafana.com/docs/grafana/v11.6/panels-visualizations/configure-data-links/) | Across the 12 JSON files under [`communication_observability`](../../docker/grafana/dashboards/communication_observability/), only three field data links were found: two in `nawari_sip_trunks_signaling.json` and one in `nawari-voice-service-assurance.json`. They link a `call_id` to the Nawari/HOMER ladder API. No panel links were found. | Native device drill-down is feasible, but must be added deliberately to the source field (for example `${__data.fields.device}`) or panel. Existing SIP links prove the JSON pattern but do not establish a device contract. |
| Variables and URL state | Dashboard variables can be query, custom, text, constant, data-source, or interval variables. URL values use `var-<name>=<value>`; multiple values repeat the parameter. Variables used in queries update panels when the selection changes. [Add variables](https://grafana.com/docs/grafana/v11.6/dashboards/variables/add-template-variables/) and [Dashboard URL variables](https://grafana.com/docs/grafana/v11.6/dashboards/build-dashboards/create-dashboard-url-variables/) | Only `avaya_server_hardware_resources.json` defines `device`; `endpoint_voice_correlation.json` defines `group` and `endpoint`. The other 10 audited dashboards have empty `templating.list` arrays. `device.skipUrlSync` is `false`, so it can receive and emit `var-device` URL state. | Standardize a target parameter such as `var-device=<canonical Zabbix host name>` before adding links. A URL variable only filters panels whose queries actually reference that variable; it is not automatic cross-dashboard identity resolution. |
| Time-range preservation | Dashboard links can include the current time range (`keepTime` in the classic JSON model). For manually composed links, `$__url_time_range` expands to `from=...&to=...`; `$__from` and `$__to` are available separately. URL `from` and `to` accept epoch milliseconds or relative values. [Built-in variables](https://grafana.com/docs/grafana/v11.6/dashboards/variables/built-in-variables/) and [Manage dashboard links](https://grafana.com/docs/grafana/v11.6/dashboards/build-dashboards/manage-dashboard-links/) | The three top-level links in each of `nawari_communication_overview.json`, `avaya_sbce_operational_health.json`, `endpoint_voice_correlation.json`, `nawari-voice-service-assurance.json`, and `nawari_voice_intelligence.json` use `keepTime: true`. Their `includeVars` values are `false`. | Existing navigation preserves time but intentionally drops variable context. A device drill-down should either set `includeVars: true` where source and target share names, or explicitly compose `?var-device=...&${__url_time_range}` for field-specific links. Separator placement (`?` versus `&`) remains the dashboard author's responsibility. |
| Panel interactions | The panel menu provides View, Edit, Explore, Inspect, share, JSON/query inspection, and panel time settings. Time series, state timeline, status history, heatmap, and candlestick support click-drag zoom; supported time-oriented panels also pan and double-click to zoom out, changing the dashboard time range. [Panel overview](https://grafana.com/docs/grafana/v11.6/panels-visualizations/panel-overview/) | Current dashboards use native `stat`, `gauge`, `timeseries`, `table`, `piechart`, and row panels. These inherit the native menu/inspection behavior; zoom/pan applies only to the documented time-oriented visualizations, not every panel. | Do not describe a gauge/stat click as time-range zoom. Use data/panel links for navigation and preserve zoom interactions on time-oriented panels. Panel Inspector is suitable for operator evidence but does not create a durable audit record by itself. |
| State timeline | State timeline is designed for entity states over time and works best with state-changing data formatted as a table. It can merge consecutive equal values, apply value mappings, paginate series, attach data links, and pan/zoom the dashboard time range. [State timeline](https://grafana.com/docs/grafana/v11.6/panels-visualizations/visualizations/state-timeline/) | No `state-timeline` panel exists in the 12 audited communication-dashboard JSON files. Several dashboards display latest state through `stat` panels, but that is not historical state-transition visualization. | Native support is sufficient for reachability, HA role, link state, and alarm-state history if queries return timestamped state transitions or samples. A latest-only query cannot reconstruct past transitions; telemetry retention and value mapping are prerequisites. |
| Gauges | Gauge is a single-value visualization over a defined or calculated min/max range. It accepts numeric fields, supports reducers, units, thresholds, value mappings, repeat options, and contextual data links. By default it reduces multiple rows and shows the last row while deriving range from the full dataset unless min/max are explicitly configured. [Gauge](https://grafana.com/docs/grafana/v11.6/panels-visualizations/visualizations/gauge/) | Thirteen gauge panels exist across the audited set (CMS 2, Session Manager 2, Voice Service Assurance 2, Communication Overview 3, Voice Intelligence 1, Recording/WFO 3). The authoritative result should be regenerated from the release revision before acceptance. | Gauges are native and appropriate for bounded CPU, RAM, MOS, utilization, and latency-with-SLO views. Phase A should set units and explicit meaningful min/max/thresholds; auto-derived ranges can make device-to-device comparisons misleading. Null/missing-data text should remain distinct from a healthy zero. |
| Theme support | Grafana user preferences provide light and dark interface themes. Native panels inherit Grafana's theme, but configured field/threshold colors are dashboard semantics and still require visual verification in both modes. [User preferences](https://grafana.com/docs/grafana/v11.6/administration/user-management/user-preferences/) | Seven audited JSON files contain legacy/classic `"style": "dark"`; five leave `style` unset. Several panels use named colors such as `semi-dark-blue`. | Prefer theme-compatible native colors and test both modes. Do not treat a JSON `style` value as proof that all text, mappings, annotations, or threshold colors meet contrast requirements. Theme acceptance is visual and cannot be established from static JSON alone. |
| Provisioning | File providers poll or watch their path based on `updateIntervalSeconds`. With `allowUiUpdates: true`, UI saves go to Grafana's database, not back to the provisioning file. A later file update overwrites the database dashboard regardless of the JSON `version`. Removing a provisioning source deletes its database dashboard unless `disableDeletion: true`. Stable UIDs provide reusable URLs. [Provision Grafana](https://grafana.com/docs/grafana/v11.6/administration/provisioning/) | [`dashboards.yaml`](../../docker/grafana/provisioning/dashboards/dashboards.yaml) configures the communications provider with `updateIntervalSeconds: 30`, `allowUiUpdates: true`, `disableDeletion: false`, and a read-only bind-mounted dashboard directory. | Git/file JSON remains the release source of truth. UI edits are useful for prototyping but are not durable and can be overwritten within the next file reconciliation. Deletion of a source JSON is operationally meaningful. Preserve UIDs and review provisioning diffs as release changes. |

## Device drill-down: feasible contract and limits

A minimal native contract is:

```text
source field value: canonical device identifier
source data link: /d/<target-uid>?var-device=${__data.fields.device}&${__url_time_range}
target variable: device (URL sync enabled)
target queries: explicitly reference $device using the data source's supported syntax
```

This preserves a selected row/field's identity and current time window. Grafana does **not** natively infer that an Avaya display label, IP address, Zabbix host name, and inventory UUID refer to the same device. It also does not validate that the target variable contains the passed value. Those are Nawari identity-model and query-contract responsibilities.

The current `avaya_server_hardware_resources.json` variable is the closest target: it is named `device`, is URL-synchronized, and queries Zabbix host groups. Its saved default is a specific SBCE host. Before relying on it for general Avaya drill-down, validate on the actual 11.6/Zabbix 6.10.2 runtime that every supported Avaya node is returned and that every target panel query applies `$device`. Static JSON proves configuration intent, not returned values.

Other practical native limits:

- Dashboard links can forward current variables only when the destination uses matching variable names and compatible values. Current top-level links set `includeVars: false`.
- A field data link needs a field available after query transformations. If the canonical ID is removed, renamed, or only embedded in a display label, the link cannot reliably recover it.
- State timelines require historical state data. Grafana visualization cannot manufacture observation time, freshness, or missing intervals from a latest-value response.
- Data links are navigation, not authorization. The destination dashboard/API still enforces its own access controls.
- A hard-coded host URL, such as the current SIP ladder links to `https://10.2.1.58:18443`, is environment-specific and is not portable provisioning merely because Grafana can render it.

## Phase A recommendation

1. Adopt one cross-dashboard device key and one variable name (`device` is already present) and document whether its value is a Zabbix host name, inventory ID, or another stable key.
2. Add one end-to-end slice first: an overview table/stat field → device resource dashboard using a field data link with `var-device` and `$__url_time_range`.
3. Verify the target query actually filters every panel, including missing/unknown-device behavior. Do not infer filtering from the variable control merely appearing.
4. Use state timeline only where timestamped state history exists; retain stat/gauge for current bounded values.
5. Treat provisioned JSON as authoritative. Export any accepted UI prototype back into the repository before release review.
6. Perform light/dark visual checks and runtime click-through checks on Grafana 11.6.0. Static review establishes feasibility, not operational acceptance.

## Reproducible repository checks

The audit inventory can be regenerated without contacting external services:

```sh
for file in communication-observability/docker/grafana/dashboards/communication_observability/*.json; do
  jq -r '[input_filename, .uid, (.templating.list | length), (.links | length),
    ([.panels[]? | select(.type == "state-timeline")] | length),
    ([.panels[]? | select(.type == "gauge")] | length),
    ([.panels[]? | .fieldConfig.defaults.links[]?] | length)] | @tsv' "$file"
done
```

Because the working tree was already heavily modified at audit time, counts and examples above describe the 2026-11-30 working tree, not a clean release checkout. Per the Nawari engineering gate, regenerate this inventory from the approved revision in `/tmp/nawari-clean-verify` before using it as release evidence.
