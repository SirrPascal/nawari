# Avaya and Communication Observability Phase B progress

**Checkpoint:** 30 November 2026, Africa/Nairobi

**Baseline:** `33045f3`

**Environment changed:** development and isolated staging only

**Production changes:** none

## Current decision

Phase B is partially implemented and **is not yet operationally accepted**. The first
device-centric vertical slice is functionally verified in development, but production
deployment remains blocked by incomplete source consolidation, incomplete remediation of
the 143-panel inventory, and the required server telemetry-chain and rollback checks.

The Phase A blank-canvas diagnosis has been corrected. Authenticated reproduction rendered
panels while the `grafana-lokiexplore-app` preload error was present. The old harness used
an obsolete `[data-panelid]` selector. Development now disables the incompatible optional
plugin, and the replacement Playwright check waits for a visible panel title.

## Work-package status

| Package | Status | Implemented evidence | Remaining work |
| --- | --- | --- | --- |
| B.1 rendering | Partial | 88 successful staging captures; zero browser errors; optional Explore app disabled in development | Repair or safely disable the plugin in the release environment and validate authenticated production rendering |
| B.2 source ownership | Implemented, awaiting server verification | Development and production Compose mount the canonical root tree; rollout rejects duplicate UIDs and any noncanonical active mount | Reconcile legacy writers and verify the mount on the target server |
| B.3 historical accuracy | Complete in source | HOMER query is bounded by `$__timeFilter(create_date)` and `captureId = 'nawari-avtest-lab'`; behavior test excludes old and foreign rows | Validate against production HOMER after deployment |
| B.4 device capability | Partial | All 14 known device targets and three service entities are now tracked; `.131` and `.132` model different verified resource capability | Revalidate live freshness for the 12 non-SBCE targets and resolve the Breeze source ID |
| B.5 navigation | Partial | Communication Overview and SBCE status surfaces link to exact `.131` or `.132` modules and preserve the selected time range | Extend tested selection to the remaining device categories and interfaces where supported |
| B.6 device modules | Partial | `.132` has CPU/RAM gauges and matching histories; `.131` honestly reports resource collection coverage without fabricated gauges | Validate `.132` values/units/freshness on the server and implement other devices only where retained samples exist |
| B.7 visualization | Partial | Compact current-state rows and neutral missing-sample text implemented on the first dashboard group | Complete all 31 oversized-panel remediations and full typography/contrast review |
| B.8 telecom diagnostics | Pending | Existing scoped diagnostics preserved | Complete verified SIP, call, carrier and HOMER interaction improvements |
| B.9 Avaya logs | Investigated, blocked | Loki evidence exposes only `source=solarwinds`; no attributable Avaya stream | Obtain device/relay forwarding evidence and a supported origin identity before implementing panels |
| B.10 availability/data quality | Partial | ICMP and HTTPS remain distinct; absent resource samples remain distinct from zero | Add freshness/collector/coverage fields consistently and validate historical availability semantics |
| B.11 justified improvements | Pending | No speculative panels added | Evaluate only after capability and source gaps are closed |
| B.12 validation | Partial | 11 dashboards × 2 themes × 4 viewports = 88 captures; title visibility 279–436 ms | Add interaction/performance assertions and repeat against the release artifact and production telemetry |

No package is operationally complete end to end. All 12 Phase B packages therefore still
require either implementation or release-environment acceptance, followed by Phase C.

## Implemented commits

| Commit | Change |
| --- | --- |
| `6bffd83` | Bound synthetic HOMER traces to selected time and capture source |
| `7330a10` | Used canonical Avaya dashboard sources in development and isolated the incompatible Explore app |
| `49b6c39` | Added `.131` and `.132` SBCE detail modules and scoped navigation |
| `bea10c5` | Compacted Avaya status rows and made missing SBCE samples neutral |
| `186e8bd` | Made SBCE drill-down URLs route-independent and retained the selected range |
| `b4e18fb` | Tracked the two provenance modules required by clean checkouts |
| `6f3b558` | Corrected live Zabbix query identities and made live acceptance explicitly configured |
| `79994f0` | Enforced the canonical dashboard tree in the production Compose and rollout path |

## Validation

- `pytest -q tests/test_sbce_device_views.py tests/test_dashboard_operational_accuracy.py tests/test_avaya_dev_provider.py`: **21 passed** after adding general-overview device selection.
- The preceding 20-test slice also passed in a clean detached checkout at `3ab27a5`.
- All **30** release dashboard JSON files parsed successfully in that clean checkout.
- The merged development Compose model validated with required secrets supplied as test
  values; its canonical per-file mounts and disabled optional plugin were present.
- Playwright staging run: **88 captures, 0 browser errors**, covering 11 dashboards,
  light/dark themes, and widths 1280, 1440, 1920 and 2560.
- Representative screenshots include `nawari-sbce-health-light-1280.png`,
  `nawari-sbce-10864-light-1280.png`, and `nawari-sbce-11037-light-1280.png`.
- The isolated preview intentionally had no Zabbix API token. It proves rendering and layout,
  not live metric accuracy or operational acceptance.

The previous clean-checkout blockers are resolved. A detached checkout at `b4e18fb` passed
all 39 deterministic root tests when the explicitly live Grafana acceptance file was
excluded. The six live checks then passed against the read-only production endpoints after
their four stale host/item filters were corrected. The default suite now reports 39 passed
and six skipped; live checks require explicit endpoint and authentication environment
variables and no longer embed a production address or credential.

## Review

The delegated Standards and Spec review agents could not run because the reviewer service
reported a usage limit. A manual two-axis review found no additional defect in the focused
slice after correcting the relative SBCE URLs:

- **Standards:** focused behavior tests pass; Compose resolves; JSON parses; queries are
  bounded; missing data is not coerced to zero; only scoped files were committed.
- **Spec:** the first `.131`/`.132` capability and navigation slice is implemented, but
  general-overview selection, fleet-wide capability coverage, the remaining sizing matrix,
  interactions, live telemetry and production acceptance remain explicitly incomplete.

## Architecture decisions

1. `docker/grafana/dashboards` is the canonical release tree for shared dashboard UIDs.
2. Development uses read-only per-file bindings for the six conflicting UIDs, preserving
   the divergent user files until their generators can be reconciled safely.
3. Device modules are capability-driven. `.131` does not receive CPU/RAM panels until
   retained measurements exist; `.132` receives gauges and identical-query histories.
4. Missing observations use explicit text and neutral presentation, never numeric zero.
5. Device links are root-relative Grafana URLs and preserve the selected absolute time range.

## Release blockers

- Reconcile all writers that can recreate the six divergent UID definitions.
- Complete individual navigation and isolated monitoring for the 12 non-SBCE device targets.
- Complete the remaining audited panel remediations.
- Back up active dashboards and record the running Grafana image, plugins, mounts and dirty state.
- Validate Zabbix → Grafana values, units, timestamps, freshness and missing-data behavior on
  actual server data.
- Validate HOMER filtering against the production database.
- Confirm rollback restores the prior dashboard set without changing persistent volumes.

Production readiness: **blocked**. No notification, trigger, synthetic-call, device, or
production dashboard change was made by this checkpoint.
