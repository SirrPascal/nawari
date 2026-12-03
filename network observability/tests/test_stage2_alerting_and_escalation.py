"""Unit and Integration Tests for Stage 2: Alerting Reliability, Escalation, and Watchdog."""

import json
import tempfile
import time
from pathlib import Path
import pytest

import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "platform"))
from nawari.store import Store
from nawari.alert_ownership import AlertOwnershipRegistry
from nawari.alert_escalation import EscalationEngine
from nawari.notification_adapters import TeamsAdaptiveCardAdapter, EmailNotificationAdapter, NotificationDispatcher
from nawari.alert_watchdog import AlertWatchdog, IndependentEmergencyFallbackVerifier


@pytest.fixture
def store():
    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        s = Store(tmp.name)
        yield s


def test_alert_ownership_authority(store):
    registry = AlertOwnershipRegistry(store)

    # Zabbix is authoritative for network_hardware
    res1 = registry.validate_detection_authority("network_hardware", "zabbix")
    assert res1["authoritative"] is True
    assert res1["owner_system"] == "zabbix"

    # Netdata is NOT authoritative for network_hardware
    res2 = registry.validate_detection_authority("network_hardware", "netdata")
    assert res2["authoritative"] is False
    assert "non-authoritative" in res2["reason"]

    # Netdata IS authoritative for endpoint_host
    res3 = registry.validate_detection_authority("endpoint_host", "netdata")
    assert res3["authoritative"] is True


def test_alert_inhibition_rule(store):
    registry = AlertOwnershipRegistry(store)
    active_alerts = [
        {
            "alert_id": "alt-core-01",
            "domain": "network_hardware",
            "severity": "critical",
            "labels": {"device_id": "switch-core-01"},
        }
    ]

    # Incoming interface down on the same switch should be inhibited
    inhibited = registry.check_inhibition(
        alert_domain="network_link",
        alert_severity="warning",
        labels={"device_id": "switch-core-01"},
        active_alerts=active_alerts,
    )
    assert inhibited is not None
    assert inhibited["inhibited"] is True
    assert inhibited["rule_id"] == "inhibit_interface_on_device_down"

    # Incoming interface down on a DIFFERENT switch should NOT be inhibited
    not_inhibited = registry.check_inhibition(
        alert_domain="network_link",
        alert_severity="warning",
        labels={"device_id": "switch-access-09"},
        active_alerts=active_alerts,
    )
    assert not_inhibited is None


def test_escalation_lifecycle_and_acknowledgement(store):
    esc_engine = EscalationEngine(store)

    # 1. Trigger escalation for critical incident
    inc_id = "inc-test-critical-001"
    esc = esc_engine.trigger_escalation(inc_id, severity="critical", domain="network")
    assert esc is not None
    assert esc["current_tier"] == 1
    assert esc["state"] == "escalating"

    # 2. Advance escalation after timeout
    future_time = time.time() + 1000  # Past 900s timeout
    advanced = esc_engine.advance_escalations(now=future_time)
    assert len(advanced) == 1
    assert advanced[0]["incident_id"] == inc_id
    assert advanced[0]["advanced_to_tier"] == 2

    # 3. Acknowledge incident
    ack_res = esc_engine.acknowledge_incident(inc_id, acknowledged_by="lead_sre_operator", notes="Investigating uplink flapping")
    assert ack_res["status"] == "success"
    assert ack_res["state"] == "acknowledged"

    # 4. Advance escalation again - should NOT advance acknowledged incident
    further_adv = esc_engine.advance_escalations(now=future_time + 5000)
    assert len(further_adv) == 0


def test_teams_adaptive_card_formatting():
    incident = {
        "incident_id": "INC-TEST-99",
        "severity": "CRITICAL",
        "title": "Avaya Core SBC SIP Trunk Dropped",
        "suspected_domain": "voice_assurance",
        "tenant": "enterprise-hq",
        "device_id": "avaya-sbce-01",
        "state": "active",
        "root_cause_summary": "Carrier SIP 503 Service Unavailable burst",
    }
    card = TeamsAdaptiveCardAdapter.format_card(incident)
    assert card["type"] == "message"
    adaptive = card["attachments"][0]["content"]
    assert adaptive["type"] == "AdaptiveCard"
    body_text = json.dumps(adaptive["body"])
    assert "INC-TEST-99" in body_text
    assert "avaya-sbce-01" in body_text
    assert "CRITICAL" in body_text


def test_notification_dispatcher_shadow_safety(store):
    dispatcher = NotificationDispatcher(store, is_shadow_mode=True)
    incident = {
        "incident_id": "INC-SHADOW-123",
        "severity": "warning",
        "title": "High CPU utilization on access-sw-04",
        "suspected_domain": "network",
    }
    res = dispatcher.dispatch_teams(incident)
    assert res["status"] == "delivered_shadow"
    assert res["shadow_mode"] is True
    assert "receipt_id" in res

    # Verify shadow delivery receipt was recorded
    with store.db.transaction() as session:
        row = session.first("SELECT * FROM shadow_delivery_receipts WHERE receipt_id = ?", (res["receipt_id"],))
        assert row is not None
        assert row["incident_id"] == "INC-SHADOW-123"


def test_alertmanager_watchdog_and_fallback(store):
    watchdog = AlertWatchdog(store, heartbeat_timeout_seconds=300)

    assert watchdog.check_health()["status"] == "unhealthy"

    # Record pulse
    pulse = watchdog.record_pulse(source="alertmanager_v0350")
    assert pulse["status"] == "healthy"

    # Health check
    health = AlertWatchdog(store).check_health()
    assert health["status"] == "healthy"
    assert health["last_heartbeat_seconds_ago"] < 5.0

    # Fallback verification
    fallback = IndependentEmergencyFallbackVerifier.verify_zabbix_emergency_action()
    assert fallback["specification_found"] is True
    assert fallback["independent_fallback_ready"] is None
    assert fallback["verified"] is False
