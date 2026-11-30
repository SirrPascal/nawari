# Production alerting assessment

Assessment time was 30 November 2026 at 08:13 EAT. It used read-only queries of
the Zabbix database on `mon-grafana01 (10.2.1.58)`. Observations below describe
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

| Severity | Device or service | Observation | Assessment |
| --- | --- | --- | --- |
| Disaster | Safaricom SIP Carrier Interconnect (Primary) | ICMP to `10.2.156.100` has been 0 on a one-minute poll. SIP OPTIONS, DNS, error-rate, RTT and certificate telemetry have no samples. | SIP service state is unknown. Reclassify the ICMP rule as a warning. Keep OPTIONS failure as the service-outage signal once it is reporting. |
| Disaster | Hdq-AVSBC (10.2.156.131) | ICMP has been 0. HTTPS on port 443 was 1 twenty seconds later. | Management service is reachable. Reclassify the ICMP rule as a warning. |
| High | Pascal's MacBook Pro (Local) | DNS result was 0 while the gateway result was 1. | Current DNS-resolution fault. Verify the selected corporate resolver and endpoint DNS configuration. |
| High | SIPAVSBCE2 (10.2.156.132) | Interfaces M2 and A2 each report operational state 2, down. | Current interface state. Confirm whether the interfaces are expected to be administratively unused before suppressing. |
| High | Hdq-AVBRZ (10.2.156.51) | SNMP availability is 0 and ICMP loss is 100%. | Device or monitoring-path failure. Treat as unknown device state until an independent service check exists. |
| High | KQCARGO_ENTRANCE_C_SW1 | ICMP is 0 on a one-minute poll. | Current reachability failure. Verify a management or service probe before declaring device outage. |
| Average | Nawari Voice Synthetic Probe | Connected duration is 3.05 seconds, below the five-second criterion. | Current synthetic-call quality or call-flow failure. Inspect the latest synthetic run and its SIP/AMI evidence. |
| Average | Zabbix server | Configuration cache is 82.36%, above the configured 75% threshold. | Current capacity issue. Increase cache only after checking server memory headroom. |
| Warning | DESKTOP-2O6LHQ6 | `agent.ping` has no retained sample and the trigger uses a 15-minute `nodata` window. | Endpoint telemetry absent. Device state is unknown. |
| Warning | Zabbix server | Disk write wait is 59.71ms, while read wait is 5.67ms. The trigger persists for 15 minutes. | Current write-latency degradation. Check the storage path and database I/O. |
| Warning | SIPAVSBCE2 (10.2.156.132) and Hdq-AVSBC (10.2.156.131) | `avaya.sbce.ems.active_calls` has no samples. | Telemetry collection failure. It must not imply service outage. |
| Warning | Avaya CMS and WFO Recording (HQ-APP) | `avaya.cms.sla_pct` has no samples. | Contact-centre feed state is unknown. |
| Warning | Avaya Communication Manager VIP | `avaya.cm.call_rate.completed` has no samples. | Performance feed state is unknown. |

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
