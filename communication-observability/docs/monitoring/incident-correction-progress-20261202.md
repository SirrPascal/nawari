# Incident correction progress — 2 December 2026

Environment: `mon-grafana01` (`10.2.1.58`), Zabbix 8.0.0, Grafana 11.6.0. Times below are Africa/Nairobi. This follows the [production audit](unified-incident-production-audit-20261202.md).

## Applied dashboard correction

The nine SBCE details links now use the provisioned `nawari-communication-device-details` dashboard UID, retain `${__from}` and `${__to}`, and pass the exact selected `var-device` host. Source commit `9c48ee3` passed the focused navigation and SBCE tests in an isolated clean checkout. The served source is `/opt/nawari/docker/grafana/dashboards/voice_and_communications/avaya_sbce_operational_health.json`, SHA-256 `98533857539132eee5c5d2644de23fa329ae7b4cee6ce85a32b0eb83b6610a03`. Its protected rollback copy is `/opt/nawari/backups/sbce-links-20261202/avaya_sbce_operational_health.before.json`, SHA-256 `45338814d90fcb7dcd02e2d7f7c15bdcc98cf5f3dd4d915349e34fb214cf8092`.

The Grafana API loaded dashboard version 7 with all nine corrected links and the target UID present. At 18:24 EAT, the Grafana container was running and healthy, and `/api/health` returned database `ok`, version `11.6.0`. Browser visual acceptance remains open because the browser access host was unavailable. The similarly named file under `/opt/nawari/communication-observability/docker/grafana/dashboards/communication_observability/` is not the mounted Grafana dashboard source.

## Held native action correction

Source commit `0be9f29` begins the correction to `commission_team_routing.py` so the three team actions require host group AND `nawari_notification=approved` AND severity at least High (`4`). The subsequent review tightened verification and changed both recovery and update to explicit send-message operations to the same team group and native mobile media. This avoids broad "notify all involved" behavior when email media is later added. Focused tests passed; the review follow-up is still awaiting a clean-checkout run. No trigger was tagged, no action was enabled, and no notification was sent.

Production API readback at approximately 18:24 EAT still showed disabled actions 3, 9, 10, 11 and 12. Actions 10–12 still have the former group-and-tag filter without a severity condition. The production `/opt/nawari/communication-observability/scripts/commission_team_routing.py` is **untracked** and the server Git checkout has 34 local changes. The deployment review gate requires identification of server changes and rollback evidence before this source or the three actions are changed. Focused development verification passed; the broader functional gate and production action correction remain open.

## SBCE telemetry finding

At 18:20 EAT, host `10864` (`10.2.156.132`) returned fresh SNMP memory values: total `8,200,966,144` B, available `554,389,504` B, cached `5,852,860,416` B, buffers `0` B. The `vm.memory.util` calculated item is explicitly `100*(total-available-cached-buffers)/total`. Its last value was `21.4092%` at 18:20:13 EAT, sampled just before the constituent values at 18:20:45. The metric represents memory in use **excluding reclaimable cache and buffers**; it must not be described as `100*(total-available)/total` or used for an urgent alert without a qualified threshold. The source SNMP OIDs are UCD-SNMP memory OIDs under `1.3.6.1.4.1.2021.4`, multiplied by 1024 to bytes. The total item last sampled at 18:02:45 EAT and is expected to be stable; poll interval should be confirmed before setting a freshness alert.

The server routes both `.131` and `.132` via `10.2.1.1` on `ens192` with source `10.2.1.58`. Zabbix interface 165 for `.132` is available; interface 338 for `.131` reports `Cannot connect to "10.2.156.131:161": Timeout.` This narrows the fault to the destination-specific SNMP path, service, ACL, or appliance state, but does not distinguish them. `.131` CPU, memory, and uptime remain missing; no `.132` value should fill those gaps. A packet-path or appliance-side SNMP check is still required, without weakening SNMPv3.

## Outstanding commissioning gates

The current Graph candidate in the dirty development checkout uses `network.alerts@kenya-airways.com`; the latest commissioning instruction names `Zabbix.Alerts@kenya-airways.com`. Earlier Exchange evidence identified `Network.Alerts` as a mail-enabled security group, and the app-only `/users/Network.Alerts/sendMail` request failed with 404. The actual mailbox identity and scoped `Application Mail.Send` grant for `Zabbix.Alerts` have not been verified. OAuth token acquisition alone does not establish send authorization. Production still has the historical SMTP script, with no Graph script media commissioned. Do not send mail or enable Graph routing until the sender and scoped grant are verified and a controlled test is ready.

Grafana still has no production alert rule. The external incident adapter, its isolated lifecycle test, mobile phone enrollment/receipt, and full 14-device browser acceptance remain open. Preserve the production notification hold throughout these steps. HOMER laboratory capture must not be treated as production traffic.
