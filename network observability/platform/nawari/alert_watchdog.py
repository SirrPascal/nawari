"""Alert Watchdog and Independent Emergency Fallback Architecture.

Implements the Alertmanager Dead-Man's Switch (Watchdog) receiver and verifies
the independent autonomous Zabbix emergency action (action_total_outage.yaml)
to ensure monitoring is never silently blind if the central platform fails.
"""

from __future__ import annotations
import json
from pathlib import Path
from typing import Dict, Any, Optional


class AlertWatchdog:
    """Monitors heartbeat pulses from Alertmanager Watchdog."""

    def __init__(self, store, heartbeat_timeout_seconds: int = 300):
        self.store = store
        self.heartbeat_timeout_seconds = heartbeat_timeout_seconds

    def record_pulse(self, source: str = "alertmanager", details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Record an incoming watchdog heartbeat pulse."""
        now = self.store.clock()
        with self.store.db.transaction() as session:
            session.execute(
                """
                INSERT INTO platform_deep_health_checks (
                    check_id, timestamp, component, status, latency_ms, details_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (check_id) DO UPDATE SET
                    timestamp=excluded.timestamp, details_json=excluded.details_json
                WHERE excluded.timestamp > platform_deep_health_checks.timestamp
                """,
                ("watchdog_heartbeat", now, "alertmanager_watchdog", "healthy", 0.0,
                 json.dumps({"source": source, "last_pulse": now, "details": details})),
            )
        return {"status": "healthy", "last_heartbeat_at": now, "source": source}

    def check_health(self) -> Dict[str, Any]:
        """Use the last persisted pulse across worker and process restarts."""
        with self.store.db.transaction() as session:
            last = session.one(
                "SELECT timestamp FROM platform_deep_health_checks WHERE check_id=?",
                ("watchdog_heartbeat",),
            )
        elapsed = max(0, self.store.clock() - last["timestamp"]) if last else None
        is_alive = elapsed is not None and elapsed <= self.heartbeat_timeout_seconds
        if elapsed is None:
            message = "No watchdog pulse has been received."
        else:
            message = "Watchdog pulse active." if is_alive else f"Watchdog pulse expired! Last pulse was {elapsed:.1f}s ago."
        return {
            "component": "alerting_watchdog",
            "status": "healthy" if is_alive else "unhealthy",
            "last_heartbeat_seconds_ago": round(elapsed, 1) if elapsed is not None else None,
            "timeout_seconds": self.heartbeat_timeout_seconds,
            "message": message,
        }


class IndependentEmergencyFallbackVerifier:
    """Verifies that Zabbix autonomous emergency alerting remains configured and intact.

    If Nawari central server or database crashes, Zabbix direct actions must continue
    notifying critical on-call engineers without relying on Nawari.
    """

    @staticmethod
    def verify_zabbix_emergency_action() -> Dict[str, Any]:
        workspace_root = Path(__file__).resolve().parents[3]
        path = (workspace_root / "communication-observability" / "provisioning" / "zabbix"
                / "actions" / "action_total_outage.yaml")
        specification_found = path.is_file()
        return {
            "independent_fallback_ready": None,
            "action_file": str(path) if specification_found else None,
            "specification_found": specification_found,
            "verified": False,
            "summary": ("Local Zabbix action specification found. Notification delivery is unverified."
                        if specification_found else "Independent fallback action specification is unavailable."),
        }
