"""Alert Ownership Registry and Inhibition Rules for Nawari Centralized Alerting.

Defines authoritative detection ownership across monitoring systems to eliminate
duplicate alerting, redundant paging, and contradictory alert states.
"""

from __future__ import annotations
import json
import time
from typing import Dict, Any, List, Optional


DEFAULT_OWNERSHIP_MATRIX = [
    {
        "domain": "network_hardware",
        "owner_system": "zabbix",
        "description": "Physical switch, router, power supply, fan, temperature and chassis faults",
        "dedup_window_seconds": 300,
        "priority": 10,
    },
    {
        "domain": "network_link",
        "owner_system": "zabbix",
        "description": "SNMP interface oper/admin status, carrier transitions, port errors",
        "dedup_window_seconds": 300,
        "priority": 10,
    },
    {
        "domain": "endpoint_host",
        "owner_system": "netdata",
        "description": "Laptop/server OS CPU, memory, disk, network queues, WiFi signal/link quality",
        "dedup_window_seconds": 300,
        "priority": 10,
    },
    {
        "domain": "voice_assurance",
        "owner_system": "synthetic_runner",
        "description": "Active synthetic SIP calling, RTP media stream, MOS score, dial tone verification",
        "dedup_window_seconds": 180,
        "priority": 20,
    },
    {
        "domain": "voice_signaling",
        "owner_system": "loki",
        "description": "SIP protocol errors, registration failure bursts, 503 Service Unavailable log spikes",
        "dedup_window_seconds": 300,
        "priority": 15,
    },
    {
        "domain": "cluster_metrics",
        "owner_system": "mimir",
        "description": "Aggregated cross-host SLIs, error budget burn rates, high-percentile latency",
        "dedup_window_seconds": 300,
        "priority": 10,
    },
    {
        "domain": "historical_trends",
        "owner_system": "solarwinds_standby",
        "description": "Long-term capacity planning, multi-week WAN link trend anomalies",
        "dedup_window_seconds": 600,
        "priority": 5,
    },
]

DEFAULT_INHIBITION_RULES = [
    {
        "rule_id": "inhibit_interface_on_device_down",
        "source_match_domain": "network_hardware",
        "source_match_severity": "critical",
        "target_match_domain": "network_link",
        "target_match_severity": "warning",
        "equal_labels": ["device_id"],
        "description": "Inhibit interface-down warnings when the entire switch/device is down or unreachable",
    },
    {
        "rule_id": "inhibit_trunk_on_session_manager_down",
        "source_match_domain": "voice_signaling",
        "source_match_severity": "critical",
        "target_match_domain": "voice_assurance",
        "target_match_severity": "warning",
        "equal_labels": ["core_node"],
        "description": "Inhibit synthetic trunk failures when the upstream Session Manager core is down",
    },
]


class AlertOwnershipRegistry:
    """Manages alert ownership definitions, suppression windows, and inhibition rules."""

    def __init__(self, store):
        self.store = store
        self._initialize_defaults()

    def _initialize_defaults(self):
        """Seed default ownership matrix and inhibition rules if not present."""
        with self.store.db.transaction() as session:
            for item in DEFAULT_OWNERSHIP_MATRIX:
                session.execute(
                    """
                    INSERT INTO alert_ownership_registry (
                        domain, owner_system, description, dedup_window_seconds, priority, enabled, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (domain) DO NOTHING
                    """,
                    (
                        item["domain"],
                        item["owner_system"],
                        item["description"],
                        item["dedup_window_seconds"],
                        item["priority"],
                        True,
                        time.time(),
                    ),
                )
            for rule in DEFAULT_INHIBITION_RULES:
                session.execute(
                    """
                    INSERT INTO alert_inhibition_rules (
                        rule_id, source_match_domain, source_match_severity,
                        target_match_domain, target_match_severity, equal_labels_json, description, enabled
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (rule_id) DO NOTHING
                    """,
                    (
                        rule["rule_id"],
                        rule["source_match_domain"],
                        rule["source_match_severity"],
                        rule["target_match_domain"],
                        rule["target_match_severity"],
                        json.dumps(rule["equal_labels"]),
                        rule["description"],
                        True,
                    ),
                )

    def get_ownership(self, domain: str) -> Optional[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            row = session.first(
                "SELECT * FROM alert_ownership_registry WHERE domain = ? AND enabled = TRUE",
                (domain,),
            )
            return dict(row) if row else None

    def list_ownership(self) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            rows = session.all("SELECT * FROM alert_ownership_registry ORDER BY priority DESC, domain ASC")
            return [dict(r) for r in rows]

    def validate_detection_authority(self, domain: str, source_system: str) -> Dict[str, Any]:
        """Validate if the reporting source system is authoritative for this domain."""
        owner = self.get_ownership(domain)
        if not owner:
            return {
                "authoritative": True,
                "reason": f"No explicit ownership constraint defined for domain '{domain}'; accepting provisionally.",
                "owner_system": source_system,
            }

        is_auth = (owner["owner_system"].lower() == source_system.lower())
        return {
            "authoritative": is_auth,
            "owner_system": owner["owner_system"],
            "reporting_system": source_system,
            "dedup_window_seconds": owner["dedup_window_seconds"],
            "reason": "Source matches authoritative detector." if is_auth else f"Source '{source_system}' is non-authoritative; authoritative owner is '{owner['owner_system']}'.",
        }

    def list_inhibition_rules(self) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            rows = session.all("SELECT * FROM alert_inhibition_rules WHERE enabled = TRUE")
            res = []
            for r in rows:
                item = dict(r)
                item["equal_labels"] = json.loads(item.get("equal_labels_json", "[]"))
                res.append(item)
            return res

    def check_inhibition(self, alert_domain: str, alert_severity: str, labels: Dict[str, str], active_alerts: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Check if an incoming alert should be inhibited by an already active higher-priority alert."""
        rules = self.list_inhibition_rules()
        for rule in rules:
            if rule["target_match_domain"] == alert_domain and rule["target_match_severity"].lower() == alert_severity.lower():
                for active in active_alerts:
                    if active.get("domain") == rule["source_match_domain"] and active.get("severity", "").lower() == rule["source_match_severity"].lower():
                        equal_labels = rule.get("equal_labels", [])
                        match = True
                        for l in equal_labels:
                            if labels.get(l) != active.get("labels", {}).get(l):
                                match = False
                                break
                        if match and equal_labels:
                            return {
                                "inhibited": True,
                                "rule_id": rule["rule_id"],
                                "inhibited_by_alert_id": active.get("alert_id") or active.get("event_id"),
                                "description": rule["description"],
                            }
        return None
