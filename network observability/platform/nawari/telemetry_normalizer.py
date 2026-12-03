"""Telemetry Normalization and Canonical Event Engine for Nawari.

Normalizes syslog messages, SNMP traps, Netdata alerts, voice quality metrics,
and synthetic test outputs into a single canonical event schema with explicit
event, observation, and ingestion timestamp separation and late-arriving event handling.
"""

from __future__ import annotations
import json
import time
import uuid
from typing import Dict, Any, List, Optional


class TelemetryNormalizer:
    """Normalizes heterogeneous monitoring events into CanonicalTelemetryEvent schema."""

    def __init__(self, store):
        self.store = store

    def normalize_and_ingest(
        self,
        source_system: str,
        source_id: str,
        entity_id: str,
        domain: str,
        severity: str,
        event_type: str,
        message: str,
        event_timestamp: Optional[float] = None,
        observed_timestamp: Optional[float] = None,
        attributes: Optional[Dict[str, Any]] = None,
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Normalize an incoming event and record it with complete temporal provenance."""
        now = time.time()
        ev_ts = event_timestamp or now
        obs_ts = observed_timestamp or ev_ts
        ing_ts = now

        # Check if event is delayed (> 300 seconds behind ingestion time)
        is_delayed = (ing_ts - ev_ts) > 300.0

        # Validate severity
        valid_sevs = {"critical", "warning", "info", "debug"}
        sev = severity.lower() if severity.lower() in valid_sevs else "info"

        event_id = f"ev-{uuid.uuid4().hex[:12]}"
        attr_dict = attributes or {}

        with self.store.db.transaction() as session:
            session.execute(
                """
                INSERT INTO canonical_telemetry_events (
                    event_id, event_timestamp, observed_timestamp, ingestion_timestamp,
                    source_system, source_id, entity_id, domain, severity, event_type,
                    message, attributes_json, correlation_id, is_delayed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    ev_ts,
                    obs_ts,
                    ing_ts,
                    source_system,
                    source_id,
                    entity_id,
                    domain,
                    sev,
                    event_type,
                    message,
                    json.dumps(attr_dict),
                    correlation_id,
                    1 if is_delayed else 0,
                    now,
                ),
            )

        return {
            "event_id": event_id,
            "event_timestamp": ev_ts,
            "ingestion_timestamp": ing_ts,
            "lag_ms": round((ing_ts - ev_ts) * 1000.0, 2),
            "is_delayed": is_delayed,
            "domain": domain,
            "severity": sev,
            "status": "ingested",
        }

    def correlate_delayed_events(self, window_seconds: float = 3600.0) -> List[Dict[str, Any]]:
        """Link delayed events to matching active or recently closed incidents."""
        now = time.time()
        correlated = []
        with self.store.db.transaction() as session:
            delayed_events = session.all(
                """
                SELECT * FROM canonical_telemetry_events
                WHERE is_delayed = 1 AND correlation_id IS NULL
                ORDER BY event_timestamp DESC LIMIT 100
                """
            )
            for ev in delayed_events:
                ev_data = dict(ev)
                entity = ev_data["entity_id"]
                domain = ev_data["domain"]

                # Search for active incident matching entity or domain
                inc = session.first(
                    """
                    SELECT incident_id FROM persistent_incidents
                    WHERE (device_id = ? OR suspected_domain = ?)
                      AND created_at <= ? AND (resolved_at IS NULL OR resolved_at >= ?)
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (entity, domain, ev_data["event_timestamp"] + 600, ev_data["event_timestamp"] - 600),
                )
                if inc:
                    session.execute(
                        "UPDATE canonical_telemetry_events SET correlation_id = ? WHERE event_id = ?",
                        (inc["incident_id"], ev_data["event_id"]),
                    )
                    correlated.append({
                        "event_id": ev_data["event_id"],
                        "correlated_incident_id": inc["incident_id"],
                    })
        return correlated

    def list_events(self, entity_id: Optional[str] = None, domain: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            query = "SELECT * FROM canonical_telemetry_events WHERE 1=1"
            params = []
            if entity_id:
                query += " AND entity_id = ?"
                params.append(entity_id)
            if domain:
                query += " AND domain = ?"
                params.append(domain)
            query += " ORDER BY event_timestamp DESC LIMIT ?"
            params.append(limit)

            rows = session.all(query, tuple(params))
            res = []
            for r in rows:
                item = dict(r)
                item["attributes"] = json.loads(item.get("attributes_json", "{}"))
                res.append(item)
            return res
