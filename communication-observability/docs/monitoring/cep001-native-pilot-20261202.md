# CEP-001 — isolated connectivity recurrence pilot

Status on 2 December 2026: **source implemented and tested offline; native staging
and production deployment not performed**. The local Zabbix frontend is 7.4,
so it cannot create/read back a Zabbix 8 CEP rule. The local pinned AMD64
`nawari-zabbix-graph:dev` server reports 8.0.0 and contains the
`cep_get_events` symbol, but this is not a successful native rule execution.
Corporate production was unavailable for this development pass.

The source-controlled [disabled native CEP rule](../../provisioning/zabbix/cep/cep001_connectivity_recurrence.json)
is a `ceprule.create` parameter object. It requires a controlled trigger
with `nawari_cep_pilot=connectivity` and
`nawari_cep_stream=<stable trigger identity>`; it groups by host and
stream tag. The pattern matches three distinct **resolved** problem events
within a 30-minute window. It sets `nawari_cep_recurrence` and closes that
window to avoid repeating the same match every second. It does not discard,
close, suppress, reprioritize, or approve events for notification.
`status=1` keeps the rule disabled in an API-created staging import.
No production trigger currently carries its pilot tag.

The [offline replay](../../evidence/cep/20261202/cep001_history_replay.json)
used the retained [incident register](../../evidence/baseline/20261202-phase2/incident-register.csv)
and exact `ICMP Ping: Unavailable by ICMP ping` trigger names. It covered 221
problem events across 29 host/trigger streams and identified two candidate
30-minute windows. Those candidates were on
`cisco-switch-10.134.1.5` and `cisco-switch-10.2.20.4`. This is a
candidate count from historic timestamps, not Zabbix CEP output or a claim
that those incidents had independent service impact. No notification reduction
is claimed because the rule performs no suppression.

The replay separates streams by host and trigger ID and counts only events
whose recovery occurred while their problem event remained inside the
30-minute start-time window. One sustained open outage is therefore not
labelled as recurrence. It cannot establish that all three resolved outages
were *short*; incident duration must be qualified separately before using
this label for operational escalation.

## Native staging acceptance

1. Use an isolated Zabbix 8.0.0 web/server/database stack and confirm
   `apiinfo.version=8.0.0`, `ceprule.get`, CEP worker health, and zero
   notification actions on the pilot host.
2. Create a dedicated pilot host and trapper trigger. Apply only the two
   pilot tags above, with the stream tag fixed per trigger. Do not apply
   `nawari_notification=approved`.
3. Submit the disabled rule through `ceprule.create` and read it back
   through `ceprule.get`. Confirm filter, 30-minute host/stream grouping,
   script, ordered tag and close-window operations, and disabled status.
4. Enable only in the isolated stack. Generate two resolved cycles, a
   sustained open problem, then a third resolved cycle. Inspect CEP errors,
   event tags, event IDs, window closure, problem/recovery linkage, and
   independent-host isolation. Repeat with an unrelated trigger.
5. Preserve the disabled source and zero production notification actions.
   Promotion needs a measured false-correlation review and the production
   deployment review gate. Rollback is disabling the CEP rule by its verified
   ID; never delete incident history.

CEP-002 collection-failure grouping and CEP-003 topology dependency
suppression are not included in this rule. They require verified monitoring
causes and network topology, respectively. SNMP failure must not turn missing
CPU/RAM samples into resource incidents, and temporal proximity does not
prove an upstream cause.

References: [Zabbix CEP manual](https://www.zabbix.com/documentation/8.0/en/manual/events/complex_event_processing),
[CEP rule API object](https://www.zabbix.com/documentation/8.0/en/manual/api/reference/ceprule/object),
[CEP create API](https://www.zabbix.com/documentation/8.0/en/manual/api/reference/ceprule/create).
