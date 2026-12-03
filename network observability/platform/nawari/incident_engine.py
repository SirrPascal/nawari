"""Nawari Incident Correlation & AI Investigation Tooling Engine.

Implements Package J:
- Deterministic cross-source incident grouping (Zabbix problems + Netdata telemetry).
- Explainable fault-domain candidate classification (endpoint, local_access, dns, routing, wan, internet, application, unknown).
- Evidence-grounded blast-radius attribution.
- Schema-validated, sandboxed, read-only AI investigation tools.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

from . import contracts, identity, topology


# -------------------------------------------------------------------------
# Fault Domain Categories
# -------------------------------------------------------------------------
FAULT_DOMAINS = {
    "endpoint",       # Device CPU/RAM, local driver, adapter fault
    "local_access",   # Switchport, Wi-Fi AP association, Ethernet link
    "dns",            # Internal or recursive resolver timeout/NXDOMAIN
    "routing",        # Default gateway, routing table, next-hop failure
    "wan",            # Inter-site IPsec tunnel, MPLS, SD-WAN degradation
    "internet",       # External public transit or ISP outage
    "application",    # HTTP 5xx, backend service or TLS handshake failure
    "unknown",        # Insufficient evidence to establish candidate domain
}

INCIDENT_STATES = {"new", "investigating", "identified", "mitigating", "resolved", "closed"}


@dataclasses.dataclass
class IncidentObservation:
    observation_id: str
    source: str          # zabbix_problem, netdata_metric, probe_failure, syslog
    entity_id: str       # device_id or endpoint_id
    title: str
    severity: int        # 1 (info), 2 (warning), 3 (average), 4 (high), 5 (disaster)
    observed_at: float
    details: Dict[str, Any] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class CorrelatedIncident:
    tenant: str
    incident_id: str
    title: str
    suspected_domain: str
    severity: int
    state: str
    root_cause_entity_id: Optional[str]
    affected_endpoints: List[str]
    affected_infrastructure: List[str]
    observations: List[IncidentObservation]
    opened_at: float
    updated_at: float
    evidence_summary: str
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tenant": self.tenant,
            "incident_id": self.incident_id,
            "title": self.title,
            "suspected_domain": self.suspected_domain,
            "severity": self.severity,
            "state": self.state,
            "root_cause_entity_id": self.root_cause_entity_id,
            "affected_endpoints": self.affected_endpoints,
            "affected_infrastructure": self.affected_infrastructure,
            "observation_count": len(self.observations),
            "opened_at": self.opened_at,
            "updated_at": self.updated_at,
            "evidence_summary": self.evidence_summary,
            "confidence": round(self.confidence, 2),
        }


class IncidentCorrelationEngine:
    """Groups co-occurring operational alerts and telemetry anomalies into explainable incidents."""

    def __init__(self, store: Any, correlation_window_seconds: float = 300.0):
        self.store = store
        self.correlation_window_seconds = correlation_window_seconds

    def correlate_active_events(
        self,
        tenant: str,
        now: Optional[float] = None,
    ) -> List[CorrelatedIncident]:
        """Correlates active Zabbix problems and endpoint anomalies into unified incidents."""
        contracts.identifier(tenant)
        if now is None:
            now = self.store.clock() if hasattr(self.store, "clock") else time.time()

        # 1. Fetch active infrastructure problems from network devices
        with self.store.db.transaction() as s:
            dev_rows = s.all(
                "SELECT device_id, name, device_role, health_status, health_details, updated_at "
                "FROM network_devices WHERE tenant=? AND health_status IN ('critical', 'warning', 'unreachable')",
                (tenant,),
            )

        incidents: List[CorrelatedIncident] = []
        clustered_devices: Set[str] = set()

        for dev in dev_rows:
            dev_id = dev["device_id"]
            if dev_id in clustered_devices:
                continue

            health_details = json.loads(dev["health_details"]) if isinstance(dev["health_details"], str) else (dev["health_details"] or {})
            role = dev["device_role"]
            health = dev["health_status"]

            # Compute blast radius to identify downstream dependents (with multi-hop propagation)
            blast = self.store.compute_blast_radius(tenant, dev_id, timestamp=now)
            all_downstream_devs: List[str] = []
            queue = [d["device_id"] for d in blast.get("affected_downstream_devices", [])]
            visited_devs = {dev_id}
            affected_eps = [e["endpoint_id"] for e in blast.get("affected_endpoints", [])]

            while queue:
                curr_dev_id = queue.pop(0)
                if curr_dev_id in visited_devs:
                    continue
                visited_devs.add(curr_dev_id)
                all_downstream_devs.append(curr_dev_id)
                d_blast = self.store.compute_blast_radius(tenant, curr_dev_id, timestamp=now)
                for ep in d_blast.get("affected_endpoints", []):
                    if ep["endpoint_id"] not in affected_eps:
                        affected_eps.append(ep["endpoint_id"])
                for sub_d in d_blast.get("affected_downstream_devices", []):
                    sub_id = sub_d["device_id"]
                    if sub_id not in visited_devs:
                        queue.append(sub_id)

            # Mark clustered infrastructure
            clustered_devices.add(dev_id)
            clustered_devices.update(all_downstream_devs)

            # Determine suspected fault domain
            if role in ("access_switch", "wireless_ap"):
                domain = "local_access"
            elif role in ("core_switch", "distribution_switch", "router"):
                domain = "routing"
            elif role == "firewall":
                domain = "wan" if "wan" in dev.get("name", "").lower() else "routing"
            elif health == "unreachable":
                diag = health_details.get("reachability_diagnosis", {})
                if diag.get("collector_network_limitation"):
                    domain = "unknown"
                else:
                    domain = "local_access"
            else:
                domain = "unknown"

            sev = 4 if health == "critical" else (3 if health == "unreachable" else 2)
            reason = health_details.get("health_reason", f"{dev['name']} reported {health}")

            obs = [
                IncidentObservation(
                    observation_id=f"obs-{dev_id}-{int(now)}",
                    source="zabbix_snmp",
                    entity_id=dev_id,
                    title=f"Device {dev['name']} in {health} state: {reason}",
                    severity=sev,
                    observed_at=float(dev.get("updated_at") or now),
                    details=health_details,
                )
            ]

            inc_id = f"inc-{hashlib.sha256(f'{tenant}:{dev_id}:{int(now // 300)}'.encode()).hexdigest()[:12]}"
            incidents.append(
                CorrelatedIncident(
                    tenant=tenant,
                    incident_id=inc_id,
                    title=f"Infrastructure degradation: {dev['name']} ({role}) affecting {len(affected_eps)} endpoints",
                    suspected_domain=domain,
                    severity=sev,
                    state="investigating",
                    root_cause_entity_id=dev_id,
                    affected_endpoints=affected_eps,
                    affected_infrastructure=[dev_id] + all_downstream_devs,
                    observations=obs,
                    opened_at=now,
                    updated_at=now,
                    evidence_summary=f"Primary fault identified on {dev['name']}; {len(all_downstream_devs)} downstream devices and {len(affected_eps)} endpoints depend on this node.",
                    confidence=0.92 if blast.get("direct_affected_device_count", 0) > 0 else 0.75,
                )
            )

        return incidents

    def sync_and_persist_incidents(self, tenant: str, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """Continuously correlates active alerts and persists deduplicated incidents to storage."""
        contracts.identifier(tenant)
        if now is None:
            now = self.store.clock() if hasattr(self.store, "clock") else time.time()

        active_incidents = self.correlate_active_events(tenant, now=now)
        active_root_causes = {inc.root_cause_entity_id for inc in active_incidents if inc.root_cause_entity_id}

        with self.store.db.transaction() as s:
            # 1. Update or Insert active incidents
            for inc in active_incidents:
                existing = s.one(
                    "SELECT * FROM persistent_incidents WHERE tenant=? AND root_cause_entity_id=? AND state IN ('investigating', 'mitigated')",
                    (tenant, inc.root_cause_entity_id),
                )
                if existing:
                    # Update existing incident
                    s.execute(
                        "UPDATE persistent_incidents SET updated_at=?, affected_endpoints_json=?, affected_infrastructure_json=?, evidence_summary=?, confidence=? "
                        "WHERE tenant=? AND incident_id=?",
                        (
                            now,
                            json.dumps(inc.affected_endpoints),
                            json.dumps(inc.affected_infrastructure),
                            inc.evidence_summary,
                            inc.confidence,
                            tenant,
                            existing["incident_id"],
                        ),
                    )
                    inc.incident_id = existing["incident_id"]
                else:
                    # Insert new incident
                    s.execute(
                        "INSERT INTO persistent_incidents(tenant, incident_id, title, suspected_domain, severity, state, root_cause_entity_id, "
                        "affected_endpoints_json, affected_infrastructure_json, evidence_summary, confidence, opened_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            tenant,
                            inc.incident_id,
                            inc.title,
                            inc.suspected_domain,
                            inc.severity,
                            inc.state,
                            inc.root_cause_entity_id,
                            json.dumps(inc.affected_endpoints),
                            json.dumps(inc.affected_infrastructure),
                            inc.evidence_summary,
                            inc.confidence,
                            now,
                            now,
                        ),
                    )
                    # Insert timeline event
                    event_id = f"ev-{uuid.uuid4().hex[:12]}"
                    s.execute(
                        "INSERT INTO incident_timeline(event_id, tenant, incident_id, event_time, event_type, description, data_json) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (event_id, tenant, inc.incident_id, now, "incident_opened", f"Incident opened: {inc.title}", json.dumps({"severity": inc.severity})),
                    )

                # Store observations
                for obs in inc.observations:
                    s.execute(
                        "INSERT INTO incident_observations(observation_id, tenant, incident_id, source, entity_id, title, severity, observed_at, details_json) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT (observation_id) DO NOTHING",
                        (
                            obs.observation_id,
                            tenant,
                            inc.incident_id,
                            obs.source,
                            obs.entity_id,
                            obs.title,
                            obs.severity,
                            obs.observed_at,
                            json.dumps(obs.details),
                        ),
                    )

            # 2. Auto-resolve recovered incidents
            active_alert_entities = {row["entity_id"] for row in s.all("SELECT DISTINCT entity_id FROM active_alerts WHERE tenant=?", (tenant,))}
            open_incidents = s.all(
                "SELECT incident_id, root_cause_entity_id, title FROM persistent_incidents WHERE tenant=? AND state='investigating'",
                (tenant,),
            )
            for o_inc in open_incidents:
                rc_id = o_inc["root_cause_entity_id"]
                if rc_id and rc_id not in active_root_causes and rc_id not in active_alert_entities:
                    # Root cause is no longer degraded -> resolve incident
                    s.execute(
                        "UPDATE persistent_incidents SET state='resolved', resolved_at=?, updated_at=? WHERE tenant=? AND incident_id=?",
                        (now, now, tenant, o_inc["incident_id"]),
                    )
                    event_id = f"ev-{uuid.uuid4().hex[:12]}"
                    s.execute(
                        "INSERT INTO incident_timeline(event_id, tenant, incident_id, event_time, event_type, description, data_json) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (event_id, tenant, o_inc["incident_id"], now, "incident_resolved", f"Automated recovery: Root cause {rc_id} returned to normal.", "{}"),
                    )

        return [inc.to_dict() for inc in active_incidents]

    def list_incidents(self, tenant: str, state: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Queries persistent incidents with filtering and summary metrics."""
        contracts.identifier(tenant)
        with self.store.db.transaction() as s:
            if state:
                rows = s.all(
                    "SELECT * FROM persistent_incidents WHERE tenant=? AND state=? ORDER BY opened_at DESC LIMIT ?",
                    (tenant, state, limit),
                )
            else:
                rows = s.all(
                    "SELECT * FROM persistent_incidents WHERE tenant=? ORDER BY opened_at DESC LIMIT ?",
                    (tenant, limit),
                )

        result = []
        for r in rows:
            result.append({
                "incident_id": r["incident_id"],
                "tenant": r["tenant"],
                "title": r["title"],
                "suspected_domain": r["suspected_domain"],
                "severity": r["severity"],
                "state": r["state"],
                "root_cause_entity_id": r["root_cause_entity_id"],
                "affected_endpoints": json.loads(r["affected_endpoints_json"]),
                "affected_infrastructure": json.loads(r["affected_infrastructure_json"]),
                "evidence_summary": r["evidence_summary"],
                "confidence": r["confidence"],
                "opened_at": r["opened_at"],
                "updated_at": r["updated_at"],
                "resolved_at": r["resolved_at"],
            })
        return result

    def get_incident_details(self, tenant: str, incident_id: str) -> Optional[Dict[str, Any]]:
        """Fetches full incident dossier including observations and historical timeline."""
        contracts.identifier(tenant)
        contracts.identifier(incident_id)

        with self.store.db.transaction() as s:
            inc = s.one("SELECT * FROM persistent_incidents WHERE tenant=? AND incident_id=?", (tenant, incident_id))
            if not inc:
                return None
            obs = s.all(
                "SELECT * FROM incident_observations WHERE tenant=? AND incident_id=? ORDER BY observed_at ASC",
                (tenant, incident_id),
            )
            timeline = s.all(
                "SELECT * FROM incident_timeline WHERE tenant=? AND incident_id=? ORDER BY event_time ASC",
                (tenant, incident_id),
            )

        corr = None
        if hasattr(self.store, "get_trace_correlation"):
            try:
                corr = self.store.get_trace_correlation(tenant, "incident", incident_id)
            except Exception:
                corr = None

        inc_trace_id = inc.get("trace_id") or (corr["trace_id"] if corr else None)
        inc_traceparent = (corr["traceparent"] if corr else None) or (f"00-{inc_trace_id}-0000000000000000-01" if inc_trace_id else None)

        return {
            "incident": {
                "incident_id": inc["incident_id"],
                "tenant": inc["tenant"],
                "title": inc["title"],
                "suspected_domain": inc["suspected_domain"],
                "severity": inc["severity"],
                "state": inc["state"],
                "root_cause_entity_id": inc["root_cause_entity_id"],
                "affected_endpoints": json.loads(inc["affected_endpoints_json"]),
                "affected_infrastructure": json.loads(inc["affected_infrastructure_json"]),
                "evidence_summary": inc["evidence_summary"],
                "confidence": inc["confidence"],
                "opened_at": inc["opened_at"],
                "updated_at": inc["updated_at"],
                "resolved_at": inc["resolved_at"],
                "trace_id": inc_trace_id,
                "traceparent": inc_traceparent,
            },
            "observations": [
                {
                    "observation_id": o["observation_id"],
                    "source": o["source"],
                    "entity_id": o["entity_id"],
                    "title": o["title"],
                    "severity": o["severity"],
                    "observed_at": o["observed_at"],
                    "details": json.loads(o["details_json"]),
                }
                for o in obs
            ],
            "timeline": [
                {
                    "event_id": t["event_id"],
                    "event_time": t["event_time"],
                    "event_type": t["event_type"],
                    "description": t["description"],
                    "data": json.loads(t["data_json"]),
                }
                for t in timeline
            ],
        }


# -------------------------------------------------------------------------
# Sandboxed Read-Only AI Investigation Tools
# -------------------------------------------------------------------------
class AIInvestigationToolProvider:
    """Provides structured, permission-enforced, read-only investigation tools for AI diagnostic reasoning."""

    def __init__(self, store: Any, netdata_bridge: Optional[Any] = None):
        self.store = store
        self._netdata_bridge = netdata_bridge

    @property
    def netdata_bridge(self) -> Any:
        if self._netdata_bridge is not None:
            return self._netdata_bridge
        if hasattr(self.store, "netdata_bridge") and self.store.netdata_bridge:
            return self.store.netdata_bridge
        from .netdata_live_bridge import NetdataLiveBridge
        self._netdata_bridge = NetdataLiveBridge()
        return self._netdata_bridge

    def get_endpoint_identity(self, tenant: str, endpoint_id: str) -> Dict[str, Any]:
        """Tool: Inspects canonical hardware identity, active interfaces, and enrollment trust level."""
        contracts.identifier(tenant)
        contracts.identifier(endpoint_id)
        ep = self.store.get_endpoint(tenant, endpoint_id)
        if not ep:
            return {"error": "endpoint_not_found", "endpoint_id": endpoint_id}

        return {
            "endpoint_id": ep["endpoint_id"],
            "hostname": ep["primary_hostname"],
            "display_name": ep["display_name"],
            "device_kind": ep["device_kind"],
            "os_family": ep["os_family"],
            "os_version": ep["os_version"],
            "site_id": ep["site_id"],
            "lifecycle_state": ep["lifecycle_state"],
            "trust_level": ep["trust_level"],
            "authoritative_source": ep["authoritative_source"],
            "serial_number": ep.get("serial_number"),
            "chassis_uuid": ep.get("chassis_uuid"),
            "active_interfaces": len(ep.get("network_observations", [])),
            "conflict_count": len(ep.get("conflicts", [])),
        }

    def get_endpoint_attachment(self, tenant: str, endpoint_id: str, timestamp: Optional[float] = None) -> Dict[str, Any]:
        """Tool: Resolves multi-hop path and network infrastructure attachment for an endpoint."""
        contracts.identifier(tenant)
        contracts.identifier(endpoint_id)
        if timestamp is None:
            timestamp = self.store.clock() if hasattr(self.store, "clock") else time.time()

        topo = self.store.get_endpoint_topology(tenant, endpoint_id, timestamp=timestamp)
        if "error" in topo:
            return topo

        hops_summary = []
        for h in topo.get("hops", []):
            hops_summary.append({
                "hop_name": h["node"],
                "entity_id": h["entity_id"],
                "role": h.get("role", "unknown"),
                "health": h.get("health", "healthy"),
                "predicate": h.get("predicate", "connected"),
                "confidence": h.get("confidence", 1.0),
            })

        return {
            "endpoint_id": endpoint_id,
            "timestamp": timestamp,
            "total_hops": topo.get("total_hops", 0),
            "access_layer": topo.get("access_layer"),
            "path": hops_summary,
        }

    def get_device_health(self, tenant: str, device_id: str) -> Dict[str, Any]:
        """Tool: Retrieves verified infrastructure health, reachability diagnosis, and active problems."""
        contracts.identifier(tenant)
        contracts.identifier(device_id)

        with self.store.db.transaction() as s:
            dev = s.one("SELECT * FROM network_devices WHERE tenant=? AND device_id=?", (tenant, device_id))
            if not dev:
                return {"error": "device_not_found", "device_id": device_id}

            ifaces = s.all("SELECT * FROM network_interfaces WHERE tenant=? AND device_id=?", (tenant, device_id))

        h_details = json.loads(dev["health_details"]) if isinstance(dev["health_details"], str) else (dev["health_details"] or {})

        return {
            "device_id": dev["device_id"],
            "name": dev["name"],
            "role": dev["device_role"],
            "site_id": dev["site_id"],
            "management_ip": dev.get("management_ip"),
            "health_status": dev["health_status"],
            "health_reason": h_details.get("health_reason", "normal"),
            "reachability_diagnosis": h_details.get("reachability_diagnosis", {}),
            "total_interfaces": len(ifaces),
            "interfaces_down": sum(1 for i in ifaces if i.get("oper_status") == "down"),
            "observed_at": dev.get("last_seen_at"),
        }

    def get_topology_evidence(self, tenant: str, subject_id: str, object_id: str) -> Dict[str, Any]:
        """Tool: Inspects evidence, provenance, and verification state of a link between two entities."""
        contracts.identifier(tenant)
        contracts.identifier(subject_id)
        contracts.identifier(object_id)

        with self.store.db.transaction() as s:
            rel = s.one(
                "SELECT * FROM topology_relationships "
                "WHERE tenant=? AND ((subject_id=? AND object_id=?) OR (subject_id=? AND object_id=?)) "
                "ORDER BY confidence DESC LIMIT 1",
                (tenant, subject_id, object_id, object_id, subject_id),
            )
            if not rel:
                return {"error": "relationship_not_found", "evidence": "no_connection_discovered"}

        attrs = json.loads(rel["attributes"]) if isinstance(rel["attributes"], str) else (rel["attributes"] or {})
        return {
            "relationship_id": rel["relationship_id"],
            "subject_id": rel["subject_id"],
            "object_id": rel["object_id"],
            "predicate": rel["predicate"],
            "relationship_class": rel["relationship_class"],
            "provenance_source": rel["provenance_source"],
            "confidence": rel["confidence"],
            "bidirectional_confirmed": attrs.get("bidirectional_confirmed", False),
            "is_synthetic": attrs.get("is_synthetic", False),
            "local_port": attrs.get("local_port") or attrs.get("local_port_num"),
            "remote_port": attrs.get("remote_port"),
            "local_interface_id": attrs.get("local_interface_id"),
            "remote_interface_id": attrs.get("remote_interface_id"),
            "first_observed": rel["first_observed"],
            "last_observed": rel["last_observed"],
            "valid_until": rel["valid_until"],
        }

    def query_metrics_history(
        self,
        tenant: str,
        query: str,
        start_time: float,
        end_time: float,
        step_seconds: int = 15,
        mimir_url: str = "http://127.0.0.1:19009",
    ) -> Dict[str, Any]:
        """Tool: Bounded, read-only Prometheus/Mimir metric queries for performance and degradation evidence."""
        contracts.identifier(tenant)
        if end_time < start_time:
            raise ValueError("end_time_must_be_greater_than_start_time")
        if end_time - start_time > 86400.0:
            raise ValueError("time_range_exceeds_maximum_window_24h")
        step = max(10, min(step_seconds, 3600))

        params = urllib.parse.urlencode({
            "query": query,
            "start": str(start_time),
            "end": str(end_time),
            "step": f"{step}s",
        })
        req_url = f"{mimir_url}/prometheus/api/v1/query_range?{params}"
        req = urllib.request.Request(req_url, headers={"X-Scope-OrgID": tenant, "User-Agent": "Nawari-AI-Investigator/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                data = json.loads(resp.read().decode())
                return {
                    "status": "success",
                    "tenant": tenant,
                    "query": query,
                    "result_type": data.get("data", {}).get("resultType"),
                    "series_count": len(data.get("data", {}).get("result", [])),
                    "results": data.get("data", {}).get("result", []),
                }
        except Exception as e:
            return {"status": "error", "tenant": tenant, "query": query, "message": str(e)}

    def query_diagnostic_logs(
        self,
        tenant: str,
        query: str,
        start_time: float,
        end_time: float,
        limit: int = 50,
        loki_url: str = "http://127.0.0.1:13100",
    ) -> Dict[str, Any]:
        """Tool: Bounded, read-only Grafana-Loki log queries with automatic sensitive attribute redaction."""
        contracts.identifier(tenant)
        if end_time - start_time > 86400.0:
            raise ValueError("time_range_exceeds_maximum_window_24h")
        bounded_limit = max(1, min(limit, 100))

        params = urllib.parse.urlencode({
            "query": query,
            "start": str(int(start_time * 1e9)),
            "end": str(int(end_time * 1e9)),
            "limit": str(bounded_limit),
        })
        req_url = f"{loki_url}/loki/api/v1/query_range?{params}"
        req = urllib.request.Request(req_url, headers={"X-Scope-OrgID": tenant, "User-Agent": "Nawari-AI-Investigator/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                data = json.loads(resp.read().decode())
                raw_streams = data.get("data", {}).get("result", [])
                redacted_streams = []
                for s in raw_streams:
                    stream_labels = s.get("stream", {})
                    values = []
                    for ts, line in s.get("values", []):
                        clean_line = re.sub(r"(?i)(password|secret|bearer|token)\s*[:=]\s*([^\s,]+)", r"\1=[REDACTED]", line)
                        values.append([ts, clean_line])
                    redacted_streams.append({"stream": stream_labels, "values": values})

                return {
                    "status": "success",
                    "tenant": tenant,
                    "query": query,
                    "stream_count": len(redacted_streams),
                    "streams": redacted_streams,
                }
        except Exception as e:
            return {"status": "error", "tenant": tenant, "query": query, "message": str(e)}

    def query_netdata_alerts(self, tenant: str, endpoint_id: str) -> Dict[str, Any]:
        """Tool: Inspects active alerts and health alarms raised by the endpoint's Netdata Agent."""
        contracts.identifier(tenant)
        contracts.identifier(endpoint_id)
        ep = self.store.get_endpoint(tenant, endpoint_id)
        if not ep:
            return {"error": "endpoint_not_found", "endpoint_id": endpoint_id}

        try:
            res = self.netdata_bridge.mcp_query("list_raised_alerts", {}, tenant=tenant)
            alerts = res.get("alerts", []) if isinstance(res, dict) else []
            return {
                "endpoint_id": endpoint_id,
                "status": "ok",
                "active_alerts_count": len(alerts),
                "alerts": alerts,
            }
        except Exception as e:
            return {"endpoint_id": endpoint_id, "status": "unavailable", "error": str(e), "alerts": []}

    def query_netdata_anomalies(self, tenant: str, endpoint_id: str, window_seconds: int = 1800) -> Dict[str, Any]:
        """Tool: Queries Netdata ML engine for anomalous metrics over the evaluation window."""
        contracts.identifier(tenant)
        contracts.identifier(endpoint_id)
        ep = self.store.get_endpoint(tenant, endpoint_id)
        if not ep:
            return {"error": "endpoint_not_found", "endpoint_id": endpoint_id}

        window = max(60, min(window_seconds, 86400))
        try:
            res = self.netdata_bridge.mcp_query("find_anomalous_metrics", {"after": -window, "before": 0}, tenant=tenant)
            results = res.get("results", []) if isinstance(res, dict) else []
            anomalies = []
            for r in results[:10]:
                anomalies.append({
                    "anomaly_rate_pct": round(float(r[0]), 2),
                    "metric_context": r[7],
                    "dimension": r[9],
                    "samples": int(r[4]),
                    "anomalous_samples": int(r[5]),
                })
            max_rate = max((a["anomaly_rate_pct"] for a in anomalies), default=0.0)
            return {
                "endpoint_id": endpoint_id,
                "status": "ok",
                "window_seconds": window,
                "max_anomaly_rate_pct": max_rate,
                "anomalies_count": len(anomalies),
                "top_anomalies": anomalies,
            }
        except Exception as e:
            return {"endpoint_id": endpoint_id, "status": "unavailable", "error": str(e), "top_anomalies": []}

    def query_netdata_correlations(
        self, tenant: str, endpoint_id: str, target_metric: str, window_seconds: int = 1800
    ) -> Dict[str, Any]:
        """Tool: Finds metrics correlated with the target metric using Netdata Pearson correlation."""
        contracts.identifier(tenant)
        contracts.identifier(endpoint_id)
        ep = self.store.get_endpoint(tenant, endpoint_id)
        if not ep:
            return {"error": "endpoint_not_found", "endpoint_id": endpoint_id}

        window = max(60, min(window_seconds, 86400))
        try:
            res = self.netdata_bridge.mcp_query(
                "find_correlated_metrics",
                {"metric_context": target_metric, "after": -window, "before": 0},
                tenant=tenant,
            )
            return {
                "endpoint_id": endpoint_id,
                "target_metric": target_metric,
                "status": "ok",
                "correlations": res.get("results", []) if isinstance(res, dict) else [],
            }
        except Exception as e:
            return {"endpoint_id": endpoint_id, "target_metric": target_metric, "status": "unavailable", "error": str(e), "correlations": []}

    def query_netdata_sensors(self, tenant: str, endpoint_id: str) -> Dict[str, Any]:
        """Tool: Inspects live hardware sensors (temperatures, voltages, fans) from the host."""
        contracts.identifier(tenant)
        contracts.identifier(endpoint_id)
        ep = self.store.get_endpoint(tenant, endpoint_id)
        if not ep:
            return {"error": "endpoint_not_found", "endpoint_id": endpoint_id}

        try:
            res = self.netdata_bridge.mcp_query("execute_function", {"name": "sensors"}, tenant=tenant)
            return {
                "endpoint_id": endpoint_id,
                "status": "ok",
                "sensors": res,
            }
        except Exception as e:
            return {"endpoint_id": endpoint_id, "status": "unavailable", "error": str(e)}


# -------------------------------------------------------------------------
# Diagnostic Reasoning & Investigation Orchestration Layer
# -------------------------------------------------------------------------
@dataclasses.dataclass
class DiagnosticHypothesis:
    fault_domain: str
    confidence: float
    evidence_items: List[str]
    root_cause_entity: Optional[str] = None
    reasoning: str = ""
    evidence_category: str = "supported_inference"  # observed, supported_inference, candidate_hypothesis, inconclusive

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fault_domain": self.fault_domain,
            "confidence": round(self.confidence, 2),
            "evidence_category": self.evidence_category,
            "evidence_items": self.evidence_items,
            "root_cause_entity": self.root_cause_entity,
            "reasoning": self.reasoning,
        }


@dataclasses.dataclass
class DiagnosticReport:
    incident_id: str
    tenant: str
    timestamp: float
    top_hypothesis: DiagnosticHypothesis
    all_hypotheses: List[DiagnosticHypothesis]
    evidence_citations: List[Dict[str, Any]]
    explanation: str
    uncertainty_notes: List[str]
    recommended_checks: List[str]


class InvestigationOrchestrator:
    """Coordinates tool execution across network layers to produce grounded, explainable diagnostic reports."""

    def __init__(self, tool_provider: AIInvestigationToolProvider):
        self.tools = tool_provider

    def investigate_incident(self, tenant: str, incident: Dict[str, Any]) -> DiagnosticReport:
        """Executes multi-layer diagnostic reasoning over an incident and its topology attachments."""
        contracts.identifier(tenant)
        inc_id = incident.get("incident_id", "unknown")
        rc_id = incident.get("root_cause_entity_id")
        domain = incident.get("suspected_domain", "unknown")

        citations: List[Dict[str, Any]] = []
        uncertainties: List[str] = []
        recommendations: List[str] = []

        # 1. Investigate root cause infrastructure node
        dev_health = None
        if rc_id:
            dev_health = self.tools.get_device_health(tenant, rc_id)
            if "error" not in dev_health:
                citations.append({
                    "layer": "L2/L3 Infrastructure",
                    "entity_id": rc_id,
                    "finding": f"Device {dev_health['name']} ({dev_health['role']}) health: {dev_health['health_status']}",
                    "details": dev_health.get("health_reason"),
                })

        # 2. Check path evidence for affected endpoints
        affected_eps = incident.get("affected_endpoints", [])
        sample_ep = None
        if affected_eps:
            sample_ep = affected_eps[0]
            att = self.tools.get_endpoint_attachment(tenant, sample_ep)
            if "error" not in att:
                citations.append({
                    "layer": "L2/L3 Path Resolution",
                    "entity_id": sample_ep,
                    "finding": f"Endpoint resolves through {att.get('total_hops', 0)} network hops to core",
                    "details": f"Access layer: {att.get('access_layer', {}).get('node', 'unknown')}",
                })

        # 3. Contextual Netdata Host & ML Intelligence (selective invocation)
        endpoint_target = sample_ep or (rc_id if rc_id and ("laptop" in rc_id or "mac" in rc_id or "endpoint" in rc_id) else None)
        if endpoint_target:
            alerts_data = self.tools.query_netdata_alerts(tenant, endpoint_target)
            if alerts_data.get("active_alerts_count", 0) > 0:
                for a in alerts_data["alerts"][:2]:
                    citations.append({
                        "layer": "Host Agent Health",
                        "entity_id": endpoint_target,
                        "finding": f"Active Netdata alarm: {a.get('name', 'alarm')} ({a.get('status', 'warning')})",
                        "details": a.get("info") or f"Value: {a.get('value')} on {a.get('chart')}",
                    })

            # Check degradation duration for ML anomaly discovery
            duration_s = (incident.get("updated_at") or time.time()) - (incident.get("opened_at") or time.time())
            if duration_s >= 300.0 or incident.get("severity") in ("critical", "high"):
                anomalies_data = self.tools.query_netdata_anomalies(tenant, endpoint_target, window_seconds=1800)
                if anomalies_data.get("max_anomaly_rate_pct", 0) > 5.0 and anomalies_data.get("top_anomalies"):
                    top_anom = anomalies_data["top_anomalies"][0]
                    citations.append({
                        "layer": "Host Machine Learning",
                        "entity_id": endpoint_target,
                        "finding": f"Netdata ML detected {top_anom['anomaly_rate_pct']}% anomaly rate on {top_anom['metric_context']}.{top_anom['dimension']}",
                        "details": f"Anomalous samples: {top_anom['anomalous_samples']}/{top_anom['samples']} in 30m window",
                    })

                    # If metric spiked, query metric correlations
                    corr_data = self.tools.query_netdata_correlations(tenant, endpoint_target, top_anom["metric_context"], window_seconds=1800)
                    if corr_data.get("correlations"):
                        citations.append({
                            "layer": "Host Correlation Analysis",
                            "entity_id": endpoint_target,
                            "finding": f"Correlated metric co-occurrence with {top_anom['metric_context']}",
                            "details": f"Correlated metric clusters: {len(corr_data['correlations'])} metrics identified",
                        })

            # CRITICAL: Preserve uncertainty regarding correlation vs causation!
            uncertainties.append(
                "Metric correlation co-occurrence from host agent ML represents temporal association, not physical causation. Independent network verification required before attributing link failure to host workload."
            )

        # 4. Score hypotheses based on collected evidence
        hypotheses: List[DiagnosticHypothesis] = []
        if domain == "endpoint":
            hypotheses.append(DiagnosticHypothesis(
                fault_domain="endpoint",
                confidence=0.82 if endpoint_target and any(c["layer"].startswith("Host") for c in citations) else 0.65,
                evidence_items=[c["finding"] for c in citations],
                root_cause_entity=endpoint_target or rc_id,
                reasoning=f"Host resource exhaustion or local daemon degradation on {endpoint_target or rc_id}.",
                evidence_category="supported_inference" if citations else "candidate_hypothesis",
            ))
            recommendations.append(f"Inspect local process table and adapter queue health on {endpoint_target or rc_id}.")
        elif domain == "routing":
            hypotheses.append(DiagnosticHypothesis(
                fault_domain="routing",
                confidence=0.88 if dev_health and dev_health.get("health_status") == "critical" else 0.70,
                evidence_items=[c["finding"] for c in citations],
                root_cause_entity=rc_id,
                reasoning=f"Active degradation on core/routing node {rc_id} affects downstream access segments.",
                evidence_category="observed" if dev_health and dev_health.get("health_status") == "critical" else "supported_inference",
            ))
            recommendations.append(f"Inspect ASIC counters and BGP/OSPF peer statuses on {rc_id}.")
        elif domain == "local_access":
            hypotheses.append(DiagnosticHypothesis(
                fault_domain="local_access",
                confidence=0.85,
                evidence_items=[c["finding"] for c in citations],
                root_cause_entity=rc_id,
                reasoning=f"Access switch or AP {rc_id} indicates localized physical port or radio impairment.",
                evidence_category="supported_inference",
            ))
            recommendations.append(f"Check link negotiation and Wi-Fi interference on {rc_id}.")
        elif domain == "wan":
            hypotheses.append(DiagnosticHypothesis(
                fault_domain="wan",
                confidence=0.80,
                evidence_items=[c["finding"] for c in citations],
                root_cause_entity=rc_id,
                reasoning=f"Edge firewall or WAN gateway {rc_id} exhibits packet loss or transit queueing.",
                evidence_category="supported_inference",
            ))
            recommendations.append("Inspect ISP transit circuit and NAT session table capacity.")
        else:
            hypotheses.append(DiagnosticHypothesis(
                fault_domain="unknown",
                confidence=0.40,
                evidence_items=[c["finding"] for c in citations],
                root_cause_entity=rc_id,
                reasoning="Monitoring path limitation or insufficient telemetry to isolate single fault domain.",
                evidence_category="inconclusive",
            ))
            uncertainties.append("Out-of-band monitoring route unavailable; device reachability failure cannot be distinguished from network partition.")

        top_h = max(hypotheses, key=lambda h: h.confidence)
        cat_str = top_h.evidence_category.replace("_", " ").title()
        explanation = (
            f"Diagnosis: Suspected {top_h.fault_domain.upper()} domain issue. "
            f"Primary fault localized to node {top_h.root_cause_entity or 'unidentified'} [Evidence: {cat_str}] with {int(top_h.confidence * 100)}% confidence. "
            f"Evidence: {'; '.join(top_h.evidence_items)}. "
            f"Note: Read-only automated analysis; no state modifications performed."
        )

        return DiagnosticReport(
            incident_id=inc_id,
            tenant=tenant,
            timestamp=incident.get("updated_at", time.time()),
            top_hypothesis=top_h,
            all_hypotheses=hypotheses,
            evidence_citations=citations,
            explanation=explanation,
            uncertainty_notes=uncertainties,
            recommended_checks=recommendations,
        )
