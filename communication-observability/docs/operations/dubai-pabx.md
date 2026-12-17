# Dubai PABX dashboard release

The GS-03 artifact publishes nine definitions inside **Voice & Communications → Dubai PABX**. Use the existing parent nawari-folder-voice-comms and the single child nawari-dubai-pabx. The numbered suite preserves the seven original dashboard UIDs, 104 panels and 166 query targets. The two existing support views add five panels. Each link retains the selected time range where Grafana supports it. Use only aggregate SIP evidence and restricted log fields. Do not grant new viewer rights, expose raw call data or create another parent.

| View | UID suffix after nawari-dubai- | Panels | Targets |
|---|---|---:|---:|
| 01 — Infrastructure Overview | uc | 22 | 36 |
| 02 — SNMP Events and Notifications | events | 13 | 17 |
| 03 — System and Application Logs | logs | 10 | 10 |
| 04 — Telephony Services | services | 18 | 35 |
| 05 — Call and Media Analytics | wp04 | 12 | 28 |
| 06 — Synthetic Voice Monitoring | wp05 | 13 | 19 |
| 07 — Unified Service Assurance | wp06 | 16 | 21 |

Executive overview (overview) and Collection health (collection) are supporting views. The infrastructure UID occurs once. The version-controlled JSON in provisioning/grandstream/polling/GS-03.json uses placeholders resolved from the protected site. Resolve the Loki UID against the deployed service and preserve the canonical host group, visible name and interface. Check folder inheritance, duplicate titles and UID ownership before importing. Use the [delivery workflow](../deployment/cicd-pipeline.md) and never overwrite another owner. Repeated execution must preserve already accepted IDs. On failure withdraw only new IDs whose exact content and ownership match the attempt.

Publishing a dashboard does not start a collector, create an alert, authorize a call or enable notifications. Require consecutive supported history for GS-01 and GS-02 before publication. For GS-03 verify every dashboard in the production browser, use current and historical queries and inspect every panel for correct units, host isolation and missing measurements. Document absent streams separately. Do not accept unsupported integrations on the strength of a rendered graph. Check the communications overview, existing Avaya dashboards, other folder owners and ingestion before and after release.


## Current release scope

GS-001 groups GS-01 ICMP, GS-02 SNMPv3 and GS-03 Grafana. The deployment checks consecutive ICMP results, loss and delay, uptime, CPU, interface status, discovery rules, template ownership, trigger isolation and nine dashboard readbacks. The templates intentionally create no triggers. Threshold and routing activation remain out of scope. The lack of measured link speed must not become a utilization percentage.

GS-002 covers GS-04 traps and GS-05 syslog. GS-003 covers GS-07 PostgreSQL storage, GS-06 HTTP CDR delivery and GS-08 CDR analytics. These identifiers are distinct from GS-02 and GS-03. Their transport, TLS, appliance and call prerequisites are unresolved. Their dashboard definitions can be published while data remains missing.
