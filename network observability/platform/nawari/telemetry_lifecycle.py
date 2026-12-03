"""Telemetry Retention Policies and Lifecycle Management for Nawari.

Automates scheduled pruning of expired logs, metrics, traces, and audit logs
according to enterprise data-governance standards.
"""

from __future__ import annotations
import time
from typing import Dict, Any, List


DEFAULT_RETENTION_POLICIES = [
    {"telemetry_type": "canonical_telemetry_events", "retention_days": 14, "max_records": 1000000},
    {"telemetry_type": "agent_buffer_journal", "retention_days": 7, "max_records": 500000},
    {"telemetry_type": "shadow_delivery_receipts", "retention_days": 30, "max_records": 200000},
    {"telemetry_type": "security_audit_logs", "retention_days": 90, "max_records": 5000000},
]


class TelemetryLifecycleManager:
    """Manages retention thresholds and automated cleanup jobs."""

    def __init__(self, store):
        self.store = store
        self._initialize_policies()

    def _initialize_policies(self):
        with self.store.db.transaction() as session:
            for p in DEFAULT_RETENTION_POLICIES:
                session.execute(
                    """
                    INSERT INTO telemetry_retention_policies (
                        telemetry_type, retention_days, max_records, last_pruned_at
                    ) VALUES (?, ?, ?, 0)
                    ON CONFLICT (telemetry_type) DO NOTHING
                    """,
                    (p["telemetry_type"], p["retention_days"], p["max_records"]),
                )

    def prune_expired_telemetry(self) -> Dict[str, Any]:
        """Execute pruning cycle across managed telemetry tables."""
        now = time.time()
        pruned_summary = {}

        with self.store.db.transaction() as session:
            policies = session.all("SELECT * FROM telemetry_retention_policies")
            for pol in policies:
                table = pol["telemetry_type"]
                days = pol["retention_days"]
                cutoff = now - (days * 86400.0)

                deleted = 0
                if table == "canonical_telemetry_events":
                    res = session.execute(
                        "DELETE FROM canonical_telemetry_events WHERE event_timestamp < ?",
                        (cutoff,),
                    )
                    deleted = getattr(res, "rowcount", 0) or 0
                elif table == "agent_buffer_journal":
                    res = session.execute(
                        "DELETE FROM agent_buffer_journal WHERE buffered_at < ? AND status = 'replayed'",
                        (cutoff,),
                    )
                    deleted = getattr(res, "rowcount", 0) or 0
                elif table == "shadow_delivery_receipts":
                    res = session.execute(
                        "DELETE FROM shadow_delivery_receipts WHERE received_at < ?",
                        (cutoff,),
                    )
                    deleted = getattr(res, "rowcount", 0) or 0

                session.execute(
                    "UPDATE telemetry_retention_policies SET last_pruned_at = ? WHERE telemetry_type = ?",
                    (now, table),
                )
                pruned_summary[table] = {"deleted_rows": deleted, "retention_days": days}

        return {
            "cycle_completed_at": now,
            "pruned": pruned_summary,
            "status": "success",
        }

    def list_policies(self) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            rows = session.all("SELECT * FROM telemetry_retention_policies")
            return [dict(r) for r in rows]
