"""Incident Escalation Engine for Nawari Centralized Alerting.

Handles policy-driven tiered escalation (Tier 1 -> Tier 2 -> On-call manager),
incident acknowledgement, timeouts, and state-machine transitions.
"""

from __future__ import annotations
import json
import time
import uuid
from typing import Dict, Any, List, Optional


DEFAULT_ESCALATION_POLICIES = [
    {
        "policy_id": "policy_enterprise_critical",
        "name": "Enterprise Critical Infrastructure Escalation",
        "tenant": "default",
        "domain": "all",
        "severity_trigger": "critical",
        "ack_timeout_seconds": 900,  # 15 minutes
        "tier1_target": "noc-tier1-oncall@nawari.internal",
        "tier2_target": "senior-neteng-tier2@nawari.internal",
        "manager_target": "incident-commander@nawari.internal",
    },
    {
        "policy_id": "policy_voice_assurance",
        "name": "Avaya Core Voice Service Degradation",
        "tenant": "default",
        "domain": "voice_assurance",
        "severity_trigger": "critical",
        "ack_timeout_seconds": 600,  # 10 minutes
        "tier1_target": "telecom-ops-tier1@nawari.internal",
        "tier2_target": "voice-architect-tier2@nawari.internal",
        "manager_target": "voice-service-owner@nawari.internal",
    },
]


class EscalationEngine:
    """Manages escalation lifecycle for Nawari persistent incidents."""

    def __init__(self, store):
        self.store = store
        self._initialize_default_policies()

    def _initialize_default_policies(self):
        with self.store.db.transaction() as session:
            for p in DEFAULT_ESCALATION_POLICIES:
                session.execute(
                    """
                    INSERT INTO escalation_policies (
                        policy_id, name, tenant, domain, severity_trigger,
                        ack_timeout_seconds, tier1_target, tier2_target, manager_target, enabled, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (policy_id) DO NOTHING
                    """,
                    (
                        p["policy_id"],
                        p["name"],
                        p["tenant"],
                        p["domain"],
                        p["severity_trigger"],
                        p["ack_timeout_seconds"],
                        p["tier1_target"],
                        p["tier2_target"],
                        p["manager_target"],
                        True,
                        time.time(),
                    ),
                )

    def list_policies(self, tenant: str = "default") -> List[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            rows = session.all(
                "SELECT * FROM escalation_policies WHERE tenant = ? AND enabled = TRUE",
                (tenant,),
            )
            return [dict(r) for r in rows]

    def trigger_escalation(self, incident_id: str, severity: str, domain: str = "network", tenant: str = "default") -> Optional[Dict[str, Any]]:
        """Evaluate matching escalation policy and initiate Tier 1 escalation."""
        policies = self.list_policies(tenant)
        matching_policy = None
        for p in policies:
            if p["severity_trigger"].lower() == severity.lower() and (p["domain"] == "all" or p["domain"] == domain):
                matching_policy = p
                break

        if not matching_policy:
            return None

        now = time.time()
        escalation_id = f"esc-{uuid.uuid4().hex[:12]}"

        with self.store.db.transaction() as session:
            # Check if an escalation already exists for this incident
            existing = session.first("SELECT * FROM incident_escalations WHERE incident_id = ?", (incident_id,))
            if existing:
                return dict(existing)

            session.execute(
                """
                INSERT INTO incident_escalations (
                    escalation_id, incident_id, policy_id, current_tier, state,
                    escalated_at, last_tier_advanced_at, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    escalation_id,
                    incident_id,
                    matching_policy["policy_id"],
                    1,
                    "escalating",
                    now,
                    now,
                    f"Initiated Tier 1 paging to {matching_policy['tier1_target']}",
                ),
            )

            # Record in notification outbox
            outbox_id = f"notif-esc-{uuid.uuid4().hex[:12]}"
            session.execute(
                """
                INSERT INTO notification_outbox (
                    notification_id, tenant, incident_id, destination,
                    channel, state, payload_json, attempts, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    outbox_id,
                    tenant,
                    incident_id,
                    matching_policy["tier1_target"],
                    "shadow_pager",
                    "shadow_suppressed",
                    json.dumps({
                        "tier": 1,
                        "policy_name": matching_policy["name"],
                        "incident_id": incident_id,
                        "target": matching_policy["tier1_target"],
                        "escalated_at": now,
                    }),
                    now,
                ),
            )

        return {
            "escalation_id": escalation_id,
            "incident_id": incident_id,
            "policy_id": matching_policy["policy_id"],
            "current_tier": 1,
            "target": matching_policy["tier1_target"],
            "state": "escalating",
        }

    def acknowledge_incident(self, incident_id: str, acknowledged_by: str, notes: str = "") -> Dict[str, Any]:
        """Acknowledge an incident, freezing further escalation advancement."""
        now = time.time()
        with self.store.db.transaction() as session:
            esc = session.first("SELECT * FROM incident_escalations WHERE incident_id = ?", (incident_id,))
            if not esc:
                return {"status": "error", "message": f"No active escalation found for incident {incident_id}"}

            session.execute(
                """
                UPDATE incident_escalations
                SET state = 'acknowledged',
                    acknowledged_at = ?,
                    acknowledged_by = ?,
                    notes = ?
                WHERE incident_id = ?
                """,
                (now, acknowledged_by, notes or f"Acknowledged by {acknowledged_by}", incident_id),
            )

            # Update incident timestamp in persistent_incidents as well
            session.execute(
                "UPDATE persistent_incidents SET updated_at = ? WHERE incident_id = ?",
                (now, incident_id),
            )

        return {
            "status": "success",
            "incident_id": incident_id,
            "acknowledged_by": acknowledged_by,
            "acknowledged_at": now,
            "state": "acknowledged",
        }

    def resolve_escalation(self, incident_id: str) -> None:
        """Mark escalation as resolved upon incident resolution."""
        now = time.time()
        with self.store.db.transaction() as session:
            session.execute(
                "UPDATE incident_escalations SET state = 'resolved' WHERE incident_id = ? AND state != 'resolved'",
                (incident_id,),
            )

    def advance_escalations(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """Periodic scan: advances unacknowledged escalating incidents to the next tier if timeout expired."""
        now = now or time.time()
        advanced = []
        with self.store.db.transaction() as session:
            escalating = session.all(
                """
                SELECT e.*, p.ack_timeout_seconds, p.tier2_target, p.manager_target, p.name as policy_name, p.tenant
                FROM incident_escalations e
                JOIN escalation_policies p ON e.policy_id = p.policy_id
                WHERE e.state = 'escalating'
                """
            )
            for row in escalating:
                item = dict(row)
                timeout = item["ack_timeout_seconds"]
                elapsed = now - item["last_tier_advanced_at"]

                if elapsed >= timeout:
                    curr_tier = item["current_tier"]
                    next_tier = curr_tier + 1
                    next_target = None
                    new_state = "escalating"

                    if curr_tier == 1:
                        next_target = item["tier2_target"]
                    elif curr_tier == 2:
                        next_target = item["manager_target"]
                    else:
                        new_state = "timed_out"

                    if next_target and new_state == "escalating":
                        session.execute(
                            """
                            UPDATE incident_escalations
                            SET current_tier = ?,
                                last_tier_advanced_at = ?,
                                notes = ?
                            WHERE escalation_id = ?
                            """,
                            (next_tier, now, f"Advanced to Tier {next_tier} ({next_target}) after {elapsed:.0f}s unacked", item["escalation_id"]),
                        )
                        # Queue notification to outbox
                        outbox_id = f"notif-esc-{uuid.uuid4().hex[:12]}"
                        session.execute(
                            """
                            INSERT INTO notification_outbox (
                                notification_id, tenant, incident_id, destination,
                                channel, state, payload_json, attempts, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                            """,
                            (
                                outbox_id,
                                item["tenant"],
                                item["incident_id"],
                                next_target,
                                "shadow_pager",
                                "shadow_suppressed",
                                json.dumps({
                                    "tier": next_tier,
                                    "policy_name": item["policy_name"],
                                    "incident_id": item["incident_id"],
                                    "target": next_target,
                                    "escalated_at": now,
                                }),
                                now,
                            ),
                        )
                        advanced.append({
                            "incident_id": item["incident_id"],
                            "advanced_to_tier": next_tier,
                            "target": next_target,
                        })
                    elif new_state == "timed_out":
                        session.execute(
                            "UPDATE incident_escalations SET state = 'timed_out' WHERE escalation_id = ?",
                            (item["escalation_id"],),
                        )
        return advanced

    def get_escalation_status(self, incident_id: str) -> Optional[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            row = session.first(
                """
                SELECT e.*, p.name as policy_name, p.tier1_target, p.tier2_target, p.manager_target
                FROM incident_escalations e
                JOIN escalation_policies p ON e.policy_id = p.policy_id
                WHERE e.incident_id = ?
                """,
                (incident_id,),
            )
            return dict(row) if row else None
