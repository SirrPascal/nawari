# CM HA telemetry integrity: bounded P0 production mitigation

**3 December 2026, Africa/Nairobi.** The user approved a bounded production change on `mon-grafana01`: preserve backups, disable the legacy CM sender cron, deploy the corrected Communication Overview JSON, and verify health. New CM collection, Zabbix item retirement, HA triggers, and production notifications were outside this authorization.

## Baseline and cause

- Production checkout: `25bf5b5`, with 34 pre-existing dirty paths. The affected served dashboard was under the untracked root `docker/` release tree; the collector script was also untracked. No checkout reset or broad deployment was used.
- The `admin.comms` crontab ran `/opt/nawari/scripts/push_vip_ownership_telemetry.py` every minute, redirecting both output streams to `/dev/null`. Script SHA-256: `9fc6c9cb45d52eef8a9527d6d7d899a618ad708fdc8eab0d51d57f0e140164dc`.
- That script disables TLS validation, publishes hardcoded healthy duplication/readiness/link/DR/failover values, catches every exception, and ignores the `zabbix_sender` return code. The precise reason collection stopped is not recoverable from its discarded output. The cron service was active. A read-only PostgreSQL query found all six affected VIP items (`94458`, `94459`, `94460`, `94461`, `94482`, `94483`) last observed at **2 December 2026, 13:56:02 EAT** (clock `1796208962`). These historical HA values are unqualified; they were retained.
- Grafana's provider reads `/var/lib/grafana/dashboards/voice_and_communications` from `/opt/nawari/docker/grafana/dashboards`. The served dashboard UID was `nawari-comm-overview`; old file SHA-256 `e2713a7bc79a4863bd627569b900e83d8ed40595f5c691ecde6fde4dd53aaebd`. Panels 2, 3, and 13 targeted legacy `VIP`, `CM_SYNC`, and `CM_ROLE` items.

## Applied delta

1. Created and verified a restricted backup at `/home/admin.comms/.nawari/cm-ha-p0-20261203-jhFDCJTd` (directory mode `700`, backup files mode `600`). It contains the previous crontab, collector, served dashboard, and dashboard-provider YAML. Source and backup copies were compared before change. This path is on the server only.
2. Removed exactly the old collector line from the `admin.comms` crontab after confirming the crontab matched the backup. The collector file remains on disk for audit but is no longer scheduled. The new TLS collector in Git was **not** installed or published because approved CA, hostname, certificate pins, and physical identity bindings are pending.
3. Atomically installed the reviewed release dashboard JSON at `/opt/nawari/docker/grafana/dashboards/voice_and_communications/nawari_communication_overview.json`. New SHA-256: `0e18282f286b9d100f2375c9b4dc0893ccbc3e29c3ba6c1f038fdc2db907630d`, from Git commit `f8d662ca6808b921d39267e1932506156f2a8c71`. The same hash was verified inside the Grafana container. No containers were restarted.

## Verification and rollback

- `crontab -l` no longer contains the legacy collector. The protected backup is owned by `admin.comms` and remains mode `700`.
- Grafana `/api/health` returned database `ok`. The authenticated state was unnecessary for this read-only check: the local Grafana API returned dashboard UID `nawari-comm-overview`, version 7, with panel 2 targeting only `SM`, `SBCE`, `G450`, and `PROBE` and no health coloring; panel 3 targeting only `SM_ALARM`; panel 13 with no target. Both Grafana and Zabbix containers remained healthy.
- The browser UI tool could not open its browser access host, so visual rendering and live panel query inspection remain unverified. The canonical communications dashboard in the server checkout was not modified; the production provider serves the corrected root release file. Reconciliation of the duplicate source and any server-only CM cluster dashboard remains open.
- A post-change read-only query showed all six legacy VIP item clocks still at `1796208962`; no new hardcoded HA sample was observed. Zabbix host interfaces bind `Hdq-AVCM1` to `10.2.156.26`, `Hdq-AVCM2` to `10.2.156.27`, and `Hdq-AVCM-VIP` to `10.2.156.30`, but **none** of these three Zabbix host-inventory rows has a physical serial recorded. IP/host labels alone do not satisfy the deterministic classifier's physical identity gate.
- To roll back a **dashboard-only** regression, restore the backed-up `overview.before.json` to the served path and verify its hash, Grafana API, and container health. Do **not** restore the old collector cron: doing so would resume fabricated HA assertions. If the new dashboard has a defect, retain the cron hold and keep CM HA unknown while correcting the panel.

**Status:** P0 publication stopped and served overview corrected. Full dashboard operational acceptance remains open pending browser and live query validation. CM HA readiness, native HA notifications, and AI commissioning remain **NO-GO** pending authoritative evidence. Production notification hold unchanged.

For CM HA commissioning, the Avaya administrator must provide the installed CM release/build, verified CM1/CM2 hardware serials and their approved inventory binding, the trusted CA chain and DNS identities for `.26`, `.27`, `.28`, and `.30`, and the vendor-supported read-only duplication/standby/DR status interface for that release. These inputs must be verified against the appliances before any new owner publication or healthy redundancy assertion. No certificate pin, serial, or HA state was inferred from the host names.
