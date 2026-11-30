# Phase C dashboard release gate

**Assessment time:** 30 November 2026, 11:43 EAT

**Candidate revision:** `8eedf66`

**Production mutation:** none

## Decision

The dashboard source slice is functionally complete, but production deployment is **NO-GO**.
The target `/opt/nawari` checkout has 14 tracked modifications and nine untracked entries. The
documented production gate names uncommitted server changes as an abort condition. The candidate
was therefore not copied into the active Grafana mount and the running 28-dashboard set remains
unchanged.

Grafana was healthy and capacity was adequate at the gate check. The blocker is change ownership
and release-state integrity, not compute or storage capacity.

## Candidate evidence

- Clean checkout: `/tmp/nawari-clean-verify` at `8eedf66`.
- Safe communications unit suite: all selected CI tests passed.
- Dashboard checks: 24 passed; six explicitly configured live-only tests skipped.
- JSON validation: 29 files, 29 unique UIDs.
- CI now executes the reusable-device, UID, provider, query-isolation, missing-data, and navigation
  contracts.
- Release artifact: `grafana-dashboards-8eedf66.tar.gz`.
- SHA-256: `08ff258989fbba1aadb40c7c1998ae5d93eeea46172abbea91b17ffa36b63d95`.

## Read-only production baseline

| Check | Observation |
| --- | --- |
| Host | `mon-grafana01` |
| Grafana | Running and healthy |
| Active dashboard files | 28 |
| Active mount | `/opt/nawari/docker/grafana/dashboards` read-only in the container |
| Free disk | Approximately 99 GiB |
| Available memory | Approximately 5.4 GiB |
| Existing backup | `grafana-release-predeploy-20261130T090326` |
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

## Unblocking requirements

1. Reconcile or formally preserve every server-side tracked and untracked change so
   `/opt/nawari` no longer violates the deployment abort condition.
2. Create a fresh predeployment dashboard-tree and Grafana-database backup after reconciliation.
3. Verify the release artifact checksum on the server before touching the active mount.
4. Deploy the canonical 29-dashboard tree, let the file provider rescan it, and verify 29 unique
   UIDs through the Grafana API and authenticated browser rendering.
5. Re-run the Zabbix-to-Grafana value, unit, timestamp, freshness, and missing-state checks.
6. Roll back immediately if Grafana health, ingestion, UID uniqueness, links, permissions, or
   telemetry rendering regress.

Phase C production acceptance cannot be recorded until these steps pass on the deployed revision.
