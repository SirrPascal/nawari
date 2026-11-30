# Phase C dashboard release gate

**Assessment time:** 30 November 2026, 17:09 EAT

**Accepted revision:** `5678b47`

**Production mutation:** bounded Grafana dashboard rollout

## Decision

Phase C dashboard rollout is **operationally accepted**. The user explicitly authorized a bounded
override of the dirty-checkout abort condition. The rollout changed only the canonical Grafana
dashboard tree and dashboard provider configuration; the pre-existing 14 tracked modifications
and nine untracked server entries were left untouched.

The active tree contains 29 valid dashboards with 29 unique UIDs. Grafana 11.6 loaded all of them,
the reusable device dashboard exposes 14 standardized device selections, and the two deprecated
copied SBCE UIDs are absent.

## Candidate evidence

- Clean checkout: `/tmp/nawari-clean-verify` at `5678b47`.
- Safe communications unit suite: all selected CI tests passed.
- Dashboard checks: 24 passed; six explicitly configured live-only tests skipped.
- JSON validation: 29 files, 29 unique UIDs.
- CI now executes the reusable-device, UID, provider, query-isolation, missing-data, and navigation
  contracts.
- Clean release artifact: `grafana-dashboards-8eedf66.tar.gz`.
- Release SHA-256: `99a11a9adf3043a11d2716340655f1908f68cea1db69a9e72c0f33ef97e0dfe6`.
- Final reusable-dashboard SHA-256: `6db53a4446a3cc6f63bf2ec92ce872cf305cb3c5a90961ab91942c577bc1a8ab`.

## Read-only production baseline

| Check | Observation |
| --- | --- |
| Host | `mon-grafana01` |
| Grafana | Running and healthy |
| Active dashboard files | 28 |
| Active mount | `/opt/nawari/docker/grafana/dashboards` read-only in the container |
| Free disk | Approximately 99 GiB |
| Available memory | Approximately 5.4 GiB |
| Deployment backup | `phase-c-dashboard-predeploy-20261130T164912` |
| Server Git state | 14 tracked modifications; nine untracked entries |

## Live metric contract verification

Zabbix 7.4 was queried read-only at 11:43 EAT. The response included source identity, item name,
value, unit, observation timestamp, and age. Representative current evidence was:

| Entity | Evidence |
| --- | --- |
| Hdq-AVSBC (10.2.156.131) | Reachability `0`, observed 40 seconds earlier; management HTTPS item exists and was separately sampled; CPU/RAM have no observation timestamp and must render missing |
| SIPAVSBCE2 (10.2.156.132) | CPU 4%, age 33 seconds; RAM 22.985%, age five seconds; ICMP reachable |
| Hdq-AVSMGR (10.2.156.21) | CPU 10%, RAM 63.191%, ICMP reachable; observations less than 40 seconds old |
| Hdq-AVSM1 (10.2.156.22) | CPU 2%, RAM 92.269%, ICMP reachable; SIP items configured but unsampled |
| DR-AVSM2 (10.2.156.24) | CPU 2%, RAM 82.799%, ICMP reachable; SIP items configured but unsampled |
| Hdq-AVAADS (10.2.156.33) | CPU 2%, RAM 81.833%, ICMP reachable |
| Hdq-AVAWG (10.2.156.48) | CPU 2%, RAM 85.685%, ICMP reachable |
| CM-VIP (10.2.156.30) | ICMP, HTTPS, and SIP TLS service evidence all sampled within 31 seconds |
| Safaricom SIP service | One fresh item; other SIP checks remain unsampled and must not be promoted to appliance health |
| CMS/WFO service | No retained samples |
| Nawari synthetic probe | 15 of 16 items fresh; SIP status 200 observed 14 seconds earlier |

`Hdq-AVBRZ (10.2.156.51)` was not present as a production Zabbix host. Its candidate selection
uses an unconfigured sentinel and cannot match another host accidentally.

## Production acceptance

- Grafana, Zabbix server, Zabbix web, and Loki remained running and healthy.
- Grafana API returned 29 dashboards and 29 unique UIDs.
- Authenticated browser checks passed for `.132`, `.131`, and the capability-specific resource
  gauge dashboard without rendered panel errors.
- `.132` returned CPU 9% and RAM 23.156% with current timestamps at final acceptance.
- `.131` returned reachability `0`, management HTTPS `1`, and no CPU samples. Missing CPU, RAM,
  uptime, storage, interface, and optional service telemetry rendered as an explicit missing state,
  not zero or a panel error.
- CPU/RAM gauges remain available on `nawari-avaya-resources` for resource-capable devices; the
  universal detail view links to them while preserving device and time context.
- Final acceptance evidence and before/after checksums are retained in the deployment backup.

Rollback restores `active-grafana-files.tar.gz` and `grafana.db.before` from the deployment backup,
then waits for the existing file provider to rescan. No persistent Docker volume was removed or
recreated during deployment.
