# Production host ownership and team routing, 2 December 2026

## Applied state

The user authorized production restructuring and specified that Pascal Gathungu is Super Admin and belongs to both teams. Network team members named were George Oyoo, Jonathan Mwai, and James Ngugi; Communications members named were Mercy Vaati, John Gacomo, and Robinson Wainaina. The user requested Zabbix accounts `ISNOC` and `ISCOMMS`. These names are a team roster, not evidence that individual Zabbix accounts or mobile devices exist.

Before-state snapshots and a validated PostgreSQL custom dump are protected on `mon-grafana01` at `/opt/nawari/backups/hostgroup-restructure-20261202`. The dump passed `pg_restore --list`; `SHA256SUMS` verified it and the API snapshots. The repository has the non-secret [original 465-host snapshot](../../../network%20observability/inventory/hostgroup-restructure-20261202/ownership-before.csv) and [approved ownership map](../../../network%20observability/inventory/hostgroup-restructure-20261202/ownership-approved.csv) and [before](../../../network%20observability/inventory/hostgroup-restructure-20261202/hostgroups-before.csv) / [final](../../../network%20observability/inventory/hostgroup-restructure-20261202/hostgroups-final.csv) host-group inventories.

| Ownership | Hosts | Enabled | Result |
| --- | ---: | ---: | --- |
| Network Infrastructure, ID 45 | 418 | 80 | New group populated, including the three endpoints approved by the user. |
| Voice and Communications, existing ID 39 | 27 | 17 | Five missing hosts added. |
| Monitoring Infrastructure, ID 46 | 1 | 1 | Existing Zabbix server classified. |
| Ownership pending | 19 | 0 | Nineteen disabled server/application hosts retained in existing groups without team routing, as directed by the user. |

The 19 server/application hosts include directory, DNS, ISE, ERP, and other business applications; the user directed that they remain unassigned. The three endpoints retain their discovery groups alongside Network Infrastructure. No host belongs to both team ownership groups. All 446 classified hosts have verified `domain` and `owner` tags. Existing site, vendor, role, inventory, and other tags were preserved. No unverified criticality or site tag was invented. Host IDs, enabled/disabled state, templates, interfaces, items, triggers, history, and trends were not recreated.

| User group | Host rights | Members in production |
| --- | --- | --- |
| Network Operations, ID 18 | Read on Network Infrastructure only | `pascal.gathungu`, `ISNOC` |
| Communications Operations, ID 19 | Read on Voice and Communications only | `pascal.gathungu`, `ISCOMMS` |
| Observability Administrators, ID 20 | Read/write on the three ownership groups | `pascal.gathungu`; standard Zabbix administrators group also remains. |

Pascal's account now has the standard Super Admin role and belongs to both operations groups plus Observability Administrators, so his effective host access is unrestricted regardless of group rights. `ISNOC` and `ISCOMMS` use the `Nawari Team Operator` role (ID 7): Problems, Hosts, Latest data, Dashboards, acknowledge/comment, own-device management; API, modules, and other actions disabled. Both initial local passwords are held only in protected server files under `/home/admin.comms/.nawari/zabbix-mobile-credentials/` (mode 0600), and both logins succeeded. Shared team accounts do not provide per-person action attribution. Individual named team members were not provisioned because no individual account credentials or enrollment decisions were supplied.

| Held trigger action | ID | Condition | Recipient | Media |
| --- | ---: | --- | --- | --- |
| Network Incident Notifications | 10 | Group 45 AND `nawari_notification=approved` | Group 18 | Native mobile push 104 |
| Communications Incident Notifications | 11 | Group 39 AND `nawari_notification=approved` | Group 19 | Native mobile push 104 |
| Monitoring Infrastructure Incidents | 12 | Group 46 AND `nawari_notification=approved` | Group 20 | Native mobile push 104 |

All three actions have maintenance suppression, problem, recovery, and update operations and remain **disabled**. Network and Communications have a second step after 30 minutes only while unacknowledged. The older generic mobile action 9 is also disabled. The qualifying tag is not yet present on enabled-host triggers; it is a deliberate commissioning gate, not a claim that the baseline has approved those triggers. Zero trigger actions are enabled, zero active escalations were found, and no push or email was sent. There are 494 triggers on enabled hosts, no cross-domain multi-host trigger, and no host in both team ownership groups. Live Zabbix had no commissioned Microsoft Graph email media type at this inspection, so email was not added to the team actions.

## Legacy dependency register

Two empty legacy groups were deleted: `DNS and Network Security Services` (ID 41) and `Cloud and External Applications` (ID 42). Twenty-nine groups existed before the migration, thirty-one after adding the ownership groups, and twenty-nine now. The existing `Voice and Communications` group was reused. The remaining legacy groups have live references or unresolved source dependencies:

- `Network Devices` appears in nine repository Grafana dashboard JSON files and five of 29 served Grafana JSON files. `Voice Infrastructure` appears in 39 repository files and ten served files; `Avaya Infrastructure` appears in 24 repository files and ten served files; `Voice / Session Border Controllers` appears in one served file. Current dashboard definitions and their served copies must be reconciled before these groups can be removed.
- Discovery/autoregistration actions refer to `Linux servers` and both endpoint groups; two endpoint actions are enabled. Forty-seven host prototypes link to `Applications`, `Databases`, or `Virtual machines`. Existing service and audit user groups retain rights on several technical/legacy groups.
- Empty groups such as `Edge SBC` still occur in provisioning host definitions and baseline dashboards. Other empty category groups occur in bulk onboarding. Removing them before updating the owning automation would allow recreation or break references.
- `Zabbix servers` still owns the platform host; the new monitoring group was added without removing this health and dashboard reference. The 19 ambiguous server/application hosts retain `Servers and Infrastructure Services`; endpoints retain their discovery groups.

The new ownership groups therefore define notification and RBAC boundaries while legacy groups remain compatibility references. The canonical `host_groups.yaml` and seven development Avaya host specifications now include the operational group; the server had a different five-host Avaya file, so its five existing specifications were patched in place after a protected backup. That server-only file difference remains to reconcile. `execute_zabbix_bulk_onboarding.py` and `onboard_candidates_to_zabbix.py` were inspected and patched in the local working tree to require verified `operational_owner` evidence and protected API tokens. They were already untracked historical files, are absent from `/opt/nawari`, and are not included in this controlled release. Their ownership, SQL safety, and future execution path must be resolved before they become authoritative automation. The local bulk script no longer creates the two deleted groups, and a server source scan found no active configuration references to either label; those local historical edits are not part of the deployed release.

## Validation and rollback

After the change, the API still returned 465 monitored-host objects: 99 enabled and 366 disabled. Items remained 43,417 and triggers 15,884. Zabbix server, web, Bridge, Grafana, and PostgreSQL containers remained healthy; communication and network ICMP samples continued to arrive in the upgraded database at 14:14–14:15 UTC. The target action filters and recipients were read back through the API. Three mobile device records were observed under the original `Admin` account (two active, one unactivated); team account enrollment and actual push delivery remain untested.

The [migration script](../../scripts/restructure_hostgroups.py) supports dry-run, apply, and rollback against the approved ownership map. The [reference audit](../../../network%20observability/inventory/hostgroup-restructure-20261202/hostgroup-reference-audit-predelete.csv) and [final audit](../../../network%20observability/inventory/hostgroup-restructure-20261202/hostgroup-reference-audit-final.csv) enumerate live Zabbix and served Grafana dependencies for every group. The [removed-group register](../../../network%20observability/inventory/hostgroup-restructure-20261202/removed-groups.csv) records IDs and recovery evidence. The protected original snapshot and its checksum remain unchanged; the approved map has a separate checksum. Rollback removes only the newly added ownership memberships and verifies every original membership; it does not delete hosts, items, groups, or history. The fresh database dump provides a broader recovery point. Before deleting groups 41 and 42, a second protected `before-legacy-delete.dump` passed archive listing and SHA-256 checks, and deletion was rehearsed in isolated staging. Both groups had zero hosts, user rights, actions, discovery operations, host prototypes, maintenance, Zabbix global scripts, and served Grafana references; the production API confirmed both absent after deletion with host count unchanged. Recreating them would allocate new IDs, so restore the protected dump if exact IDs are required. Before rollback, disable the new team actions (already held), account for any later changes, and preserve post-change telemetry. Team routing and group rights can be removed through supported Zabbix APIs if needed.

## Remaining acceptance

1. Keep the 19 server/application hosts unassigned until the user changes that decision. The three endpoints are now approved Network Operations assets.
2. The user deferred phone enrollment. When ready, enroll authorized devices for `ISNOC` and `ISCOMMS`, then validate effective UI visibility and actual mobile receipt, recovery, update, acknowledgement, and revocation with controlled test events. The current two active devices belong to `Admin`, not the team accounts.
3. Qualify specific triggers using the historical baseline; add the approved tag only after reviewing each trigger's identity, freshness, thresholds, persistence, dependencies, and multi-host behavior. Keep actions disabled until the separate notification cutover is approved.
4. Migrate live Grafana, provisioning, discovery, and integration references, then delete only groups proved unused. Review Grafana's shared datasource permissions separately from Zabbix RBAC.
5. Commission Graph email media separately; no team email route was activated by this migration.
