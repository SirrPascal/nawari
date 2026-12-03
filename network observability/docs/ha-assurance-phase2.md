# HA assurance phase 2: observed capabilities and integrity gate

Observed **3 December 2026, 09:27–09:35 EAT**. All production checks were read-only. This HA workstream runs in the Nawari network platform and has no dependency on Open WebUI, Ollama, or MCP.

## Production finding: CM HA values are not authoritative

Zabbix 8.0.0 is running on `mon-grafana01`. Host `10866` (`Hdq-AVCM-VIP`) has enabled trapper items for active CM (`94458`), duplication (`94459`, `94483`), standby readiness (`94460`), active node (`94482`), active owner (`94452`), and failover duration (`94461`). Physical CM hosts `11244` and `11245` also have trapper role and duplication-link items. The latest CM role, duplication, and readiness samples inspected were from **2 December 2026, 13:56:02 EAT**. They were stale at assessment; active owner had no inspected string history. VIP reachability was also stale.

The server has a cron entry invoking `/opt/nawari/scripts/push_vip_ownership_telemetry.py` every minute while discarding stdout and stderr. The server script's SHA-256 is `9fc6c9cb45d52eef8a9527d6d7d899a618ad708fdc8eab0d51d57f0e140164dc`; the untracked development copy differs. Both copies disable TLS certificate verification. The server script compares the TLS certificate fingerprint at the VIP with `.26` and `.27`, then **hardcodes** `Synchronized (Duplicated Pair)`, duplication health `1`, `Standby Ready`, duplication-link `1`, failover duration `0.0`, and a DR role. Certificate matching can suggest VIP ownership; it cannot prove those other states. It also cannot establish the physical identity of a node without a validated certificate and inventory binding. TCP 443 was reachable on `.26`, `.27`, and `.30` during a bounded check, so the reason samples stopped remains unproven. Do not restart this sender or interpret its old values as current HA health.

The existing Communication Overview dashboard text calls duplication health a guarantee of synchronized call state. That claim is unsupported by this collector. The served dashboard and provisioning ownership need the normal server-first dashboard audit before an authorized correction is released. Until then, mark CM duplication, standby, failover duration, and DR readiness **unknown/unverified** in reports and do not enable triggers or notification rules from these fields.

## Capability register

| Technology | Existing evidence | Current assessment | Next verified source |
| --- | --- | --- | --- |
| Avaya CM duplex and VIP | VIP, physical CM hosts, trapper role/duplication items; samples stale and collector manufactures several values | **Unknown**; no verified current readiness | Validated CM management/duplication telemetry, independent service probe, collector provenance |
| Avaya SBCE pair | Hosts `10864` and `11037` expose generic appliance and management reachability; role/sync items not established | **Uninstrumented for HA** | Approved EMS/API/MIB/trap evidence and physical identity reconciliation |
| FortiGate HA | Disabled host `10904` has HA discovery, mode, member, sync, and serial item definitions | **Configured, not collecting** | Confirm host ownership and authorization, enable only through separate change gate, inspect samples |
| Cisco HSRP/VRRP and stacks | No live group confirmed by this audit; existing codebase has StackWise templates outside this branch | **Unverified** | Inventory-confirmed peers, vendor-specific role/member/heartbeat telemetry |
| Wireless controllers | No HA group confirmed | **Unverified** | Controller inventory and supported HA/SSO telemetry |
| WAN/SD-WAN and SIP carriers | Redundancy exists in service models, but no physical/group role mapping confirmed here | **Unverified** | Circuit/trunk identity, path state, service probes, failover event source |
| Avaya Session Manager and DR | Candidate redundant service instances are documented; current role/replication evidence not established | **Unverified** | Supported service and replication telemetry, DR-specific readiness check |

Similar names, generic reachability, and VIP response are not proof of HA membership or readiness. No new group is asserted from those clues.

## Implemented source behavior

- `CanonicalInventoryManager.register_ha_cluster` now registers metadata as `uninstrumented`, with no observation timestamp. It refuses operational health assertions during registration. Fresh databases use that schema default. Read APIs mask old asserted health as `unknown` until a separate evidence-backed assessment path exists. The existing production database has **not** been migrated or changed.
- `nawari.ha_assurance.classify_ha_group` is independent of AI. It requires distinct member IDs in an approved set derived from `verified_physical_member_ids`, fresh source-identified evidence, near-simultaneous role observations, and explicit sync/service state. It exposes separate current service, synchronization, and redundancy statuses plus a sourced failover event. Trusted per-metric polling intervals are supplied as backend policy keyed by source ID; an interval in device evidence cannot extend its own freshness. No production inventory mapping with distinct hardware serials has been verified, so no live group can be marked healthy by this code today.
- `nawari.ha_zabbix.ReadOnlyHAItems` queries only pre-approved host/item keys through the existing read-only Zabbix connector, bounds responses to 100 items, and labels stale, disabled, unsupported, or unverified trapper observations. It is tested with sanitized fixtures; no production token or live API connection has been added.

## Required administrator actions and release boundary

1. Under the production review gate, capture the cron owner, script backup, Zabbix sender results, and current dashboard provisioning owner. Replace the unvalidated TLS fingerprint probe and remove fabricated CM duplication/readiness/DR output; do not merely restart it.
2. Supply an approved CA and hostname/identity binding for CM TLS if certificate ownership remains useful. Establish independent vendor-supported duplication, standby, and DR checks. Confirm exact item keys, polling intervals, supported state, timestamps, and source identities through the Zabbix API.
3. Reconcile the disabled FortiGate and other physical inventory before expanding HA groups. Audit Avaya SBCE EMS/MIB/API support; do not invent OIDs.
4. Build a dashboard and triggers only from qualified evidence. Propose loss-of-redundancy, stale telemetry, and service-outage rules with debounce and dependencies; keep all production notifications disabled.
5. Review a database migration for the already deployed PostgreSQL table default after backup/restore proof. Current code masks unverified legacy statuses without touching production storage.

**Production decision: NO-GO for HA health claims, alert activation, and AI deployment.** The independent HA source slice is ready for review, not operational acceptance.
