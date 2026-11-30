# Avaya log collection feasibility

**Assessment date:** 30 November 2026

**Production changes:** none

## Finding

The current evidence does not establish an attributable Avaya device-log path into Loki.
The audited Loki label inventory exposed 52 streams over 48 hours, all with
`source=solarwinds`. The receiver observed transport sender `10.2.156.61` for 296 records,
but transport sender alone does not prove the originating device or application. None of
the audited Avaya management IPs appeared as a receiver transport sender.

The local Alloy configuration reads a lab file and forwards it to Loki. It is not an Avaya
syslog receiver or a production forwarding definition. Existing onboarding documentation
describes desired syslog coverage, but labels it as requiring live verification; it is not
evidence of an operating per-device pipeline.

## Safe implementation boundary

Nawari can reuse the existing rsyslog → Alloy → Loki architecture once the origin contract
is established. A supported integration must preserve, or derive from a trusted relay
field, at least:

- canonical device identity and source IP;
- source timestamp separately from receive and ingest timestamps;
- relay/collector identity;
- facility, severity, application and message;
- parse failures and dropped-record counters.

No Avaya log dashboard is implemented in this phase because populating it with SolarWinds
records or unclassified relay traffic would misattribute evidence.

## Blockers and next evidence

The voice and log platform owners must confirm the affected appliances' supported remote
syslog/export capability, current destinations, protocol/port, relay transformation, and an
origin field that survives forwarding. A controlled non-production record should then be
traced from device or approved fixture through rsyslog, Alloy, Loki labels and Grafana.

Production Avaya syslog destinations must not be changed without separate authorization.
