# Production alerting assessment

Assessment time was 30 November 2026 at 08:13 EAT. It used read-only queries of
the Zabbix database on `mon-grafana01 (10.2.1.58)`, against active Zabbix
problem events and their referenced item history. Timestamps below are the most
recent queried item values in EAT. A missing sample means no retained value was
found at assessment time, rather than a numeric zero. Observations describe
monitoring evidence, not an independent test of device or service operation.

## Alerting architecture

Zabbix is the only production problem detector. It has 16 unresolved problems.
The only trigger action is disabled, all media types are disabled, and no alert
delivery attempt was recorded in the prior 14 days. Grafana has no managed alert
rules. Alertmanager exposes only a `shadow-only` receiver. The running Nawari
API does not contain the enterprise email module.

The provisioned action remains disabled until the M365 sender is commissioned,
an explicit test recipient is approved, and problem and recovery delivery have
been observed at that mailbox.

## Open problems

| Event | Severity | Device or service | Source and latest observation | Assessment |
| --- | --- | --- | --- | --- |
| 3825 | Disaster | Safaricom SIP Carrier Interconnect (Primary) | `icmpping[10.2.156.100]=0`, 08:13, 60-second poll. `sip.trunk.options_status`, DNS, error-rate, RTT and certificate items had no retained samples. | SIP service state is unknown. Reclassify the ICMP rule as a warning. Keep OPTIONS failure as the service-outage signal once it is reporting. |
| 5367 | Disaster | Hdq-AVSBC (10.2.156.131) | `icmpping=0` at 08:13:38, 60-second poll. `net.tcp.service[https,{HOST.CONN},443]=1` at 08:13:57. | Management service is reachable. Reclassify the ICMP rule as a warning. |
| 536 | High | Pascal's MacBook Pro (Local) | `endpoint.nem.dns.success=0` at 08:13:12 and `endpoint.nem.gateway.reachable=1` at 08:13:07. | Current DNS-resolution fault. Verify the selected corporate resolver and endpoint DNS configuration. |
| 5364, 5365 | High | SIPAVSBCE2 (10.2.156.132) | `ifOperStatus.3=2` and `ifOperStatus.5=2`, both at 08:13:45, 60-second poll. | Current interface state. Confirm whether the interfaces are expected to be administratively unused before suppressing. |
| 5494, 5497 | High | Hdq-AVBRZ (10.2.156.51) | `icmppingloss=100` and SNMP availability `=0`, both at 08:13, 60-second poll. | Device or monitoring-path failure. Treat as unknown device state until an independent service check exists. |
| 6810 | High | KQCARGO_ENTRANCE_C_SW1 | `icmpping=0` at 08:13, 60-second poll. | Current reachability failure. Verify a management or service probe before declaring device outage. |
| 3829 | Average | Nawari Voice Synthetic Probe | connected-duration item `=3.05s` at 08:13, below trigger threshold `5s`. | Current synthetic-call quality or call-flow failure. Inspect the latest synthetic run and its SIP/AMI evidence. |
| 5011 | Average | Zabbix server | configuration-cache item `=82.3636%` at 08:12, above threshold `75%` over 10 minutes. | Current capacity issue. Increase cache only after checking server memory headroom. |
| 943 | Warning | DESKTOP-2O6LHQ6 | `agent.ping` had no retained sample at 08:13. The trigger has a 15-minute `nodata` window. | Endpoint telemetry absent. Device state is unknown. |
| 3497 | Warning | Zabbix server | disk read wait `=5.6667ms`, write wait `=59.7083ms` at 08:13. Trigger persists for 15 minutes. | Current write-latency degradation. Check the storage path and database I/O. |
| 3834, 5392 | Warning | SIPAVSBCE2 (10.2.156.132) and Hdq-AVSBC (10.2.156.131) | `avaya.sbce.ems.active_calls` had no retained sample at 08:13 for each device. | Telemetry collection failure. It must not imply service outage. |
| 3861 | Warning | Avaya CMS and WFO Recording (HQ-APP) | `avaya.cms.sla_pct` had no retained sample at 08:13. | Contact-centre feed state is unknown. |
| 4376 | Warning | Avaya Communication Manager VIP | `avaya.cm.call_rate.completed` had no retained sample at 08:13. | Performance feed state is unknown. |

## Trigger changes

| Former rule | Revised rule | Reason |
| --- | --- | --- |
| `Avaya SBCE: Appliance Unreachable`, Disaster, `total_outage` | `Avaya SBCE: ICMP Reachability Failed`, Warning, `degradation` | ICMP alone cannot establish SBCE or SIP-service state. |
| `SIP Trunk: Endpoint Unreachable`, Disaster, `total_outage` | `SIP Trunk: ICMP Reachability Failed`, Warning, `degradation` | ICMP alone cannot establish carrier SIP or call-service state. |

HTTPS failure remains a High management-interface condition. Three consecutive
failed SIP OPTIONS probes remain a High service-outage condition. The SIP
OPTIONS item has no production samples, so it requires telemetry commissioning
before it can support a service claim.

## Notification commissioning gate

- Deploy a Nawari API image that contains `enterprise_email.py`.
- Verify M365 app authorization for `network.alerts@kenya-airways.com`.
- Record an explicitly approved test mailbox outside source control.
- Send one controlled problem and recovery notification to that mailbox.
- Verify recipient delivery, recovery correlation, retries, failure audit logs,
  maintenance suppression, and duplicate-routing behavior.
- Keep Zabbix production actions disabled until the preceding evidence exists.

## Rollback

Restore the two trigger definitions and the action export from the prior
versioned Git revision, import them through the approved Zabbix workflow, then
verify that trigger IDs, host-template links, and active problem history remain
intact. This does not delete problems, history, or device telemetry.
