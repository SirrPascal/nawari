"""Authoritative Source Ownership Precedence Matrix for Nawari.

Defines source precedence rules across infrastructure attributes so multiple
systems reporting overlapping data (Zabbix vs Netdata vs LLDP) resolve deterministically.
"""

from __future__ import annotations
from typing import Dict, Any, List, Optional


DEFAULT_SOURCE_PRECEDENCE = [
    {
        "attribute_name": "device_operational_status",
        "primary_source": "zabbix",
        "secondary_source": "solarwinds",
        "tertiary_source": "netdata",
        "description": "Physical switch/router up/down state authoritative in Zabbix SNMP",
    },
    {
        "attribute_name": "interface_status",
        "primary_source": "zabbix",
        "secondary_source": "netdata",
        "tertiary_source": "cisco_cli",
        "description": "Port admin/oper status and bandwidth utilization authoritative in Zabbix",
    },
    {
        "attribute_name": "physical_topology_links",
        "primary_source": "lldp",
        "secondary_source": "cdp",
        "tertiary_source": "bridge_fdb",
        "description": "L2 switch-to-switch links authoritative via LLDP/CDP MIB tables",
    },
    {
        "attribute_name": "endpoint_os_telemetry",
        "primary_source": "netdata",
        "secondary_source": "macbook_collector",
        "tertiary_source": "zabbix_agent",
        "description": "Real-time CPU/RAM/WiFi metrics authoritative via Netdata child agents",
    },
    {
        "attribute_name": "voice_assurance_mos",
        "primary_source": "avtest",
        "secondary_source": "rtcp_xr",
        "tertiary_source": "cdr_records",
        "description": "Active synthetic SIP call quality and MOS authoritative via AVTEST synthetic probe",
    },
    {
        "attribute_name": "incident_root_cause",
        "primary_source": "nawari_engine",
        "secondary_source": "zabbix_triggers",
        "tertiary_source": "manual_noc",
        "description": "Correlated incident root-cause attribution authoritative in Nawari correlation engine",
    },
]


class SourceOwnershipMatrix:
    """Manages attribute precedence and source authority rules."""

    def __init__(self, store):
        self.store = store
        self._initialize_defaults()

    def _initialize_defaults(self):
        with self.store.db.transaction() as session:
            for item in DEFAULT_SOURCE_PRECEDENCE:
                session.execute(
                    """
                    INSERT INTO source_precedence_rules (
                        attribute_name, primary_source, secondary_source, tertiary_source, description
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (attribute_name) DO NOTHING
                    """,
                    (
                        item["attribute_name"],
                        item["primary_source"],
                        item.get("secondary_source"),
                        item.get("tertiary_source"),
                        item["description"],
                    ),
                )

    def get_precedence(self, attribute_name: str) -> Optional[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            row = session.first("SELECT * FROM source_precedence_rules WHERE attribute_name = ?", (attribute_name,))
            return dict(row) if row else None

    def list_rules(self) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            rows = session.all("SELECT * FROM source_precedence_rules ORDER BY attribute_name ASC")
            return [dict(r) for r in rows]

    def resolve_authoritative_value(self, attribute_name: str, candidate_reports: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Given multiple candidate values reported by different systems, resolve the authoritative one."""
        precedence = self.get_precedence(attribute_name)
        if not candidate_reports:
            return {'resolved_value':None,'authoritative_source':'unavailable','confidence':0,
                    'reason':'No source observations available.'}
        if not precedence:
            # Default to latest report
            sorted_by_time = sorted(candidate_reports, key=lambda x: x.get("observed_at", 0), reverse=True)
            return {
                "resolved_value": sorted_by_time[0].get("value"),
                "authoritative_source": sorted_by_time[0].get("source_system", "unknown"),
                "confidence": 0.8,
                "reason": "Resolved by latest observation time (no precedence rule).",
            }

        priority_order = [
            precedence["primary_source"].lower(),
            (precedence["secondary_source"] or "").lower(),
            (precedence["tertiary_source"] or "").lower(),
        ]

        for source in priority_order:
            if not source:
                continue
            for rep in candidate_reports:
                if rep.get("source_system", "").lower() == source:
                    return {
                        "resolved_value": rep.get("value"),
                        "authoritative_source": rep.get("source_system"),
                        "confidence": 1.0 if source == precedence["primary_source"].lower() else 0.85,
                        "reason": f"Resolved by primary/secondary source precedence for '{attribute_name}'.",
                    }

        # Fallback to first available
        return {
            "resolved_value": candidate_reports[0].get("value"),
            "authoritative_source": candidate_reports[0].get("source_system"),
            "confidence": 0.5,
            "reason": "Resolved by fallback to first candidate.",
        }
