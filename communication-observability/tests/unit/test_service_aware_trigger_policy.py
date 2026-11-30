"""Service-aware classification checks for native Zabbix trigger exports."""

from pathlib import Path

import yaml


TEMPLATES = Path(__file__).resolve().parents[2] / "provisioning" / "zabbix" / "templates"
ACTIONS = Path(__file__).resolve().parents[2] / "provisioning" / "zabbix" / "actions"


def _triggers(template_name: str) -> dict[str, dict]:
    data = yaml.safe_load((TEMPLATES / template_name).read_text())
    triggers = {}
    for template in data["zabbix_export"]["templates"]:
        for item in template.get("items", []):
            for trigger in item.get("triggers", []):
                triggers[trigger["name"]] = trigger
    return triggers


def _tags(trigger: dict) -> dict[str, str]:
    return {tag["tag"]: tag["value"] for tag in trigger.get("tags", [])}


def test_icmp_failures_are_reachability_warnings_not_service_outages():
    sbce = _triggers("nawari_avaya_sbce.yaml")["Avaya SBCE: ICMP Reachability Failed"]
    trunk = _triggers("template_nawari_sip_trunk.yaml")["SIP Trunk: ICMP Reachability Failed"]

    for trigger in (sbce, trunk):
        assert trigger["priority"] == "WARNING"
        assert _tags(trigger)["notification_class"] == "degradation"
        assert "ICMP" in trigger["description"]
        assert "does not establish" in trigger["description"].lower()


def test_service_outage_requires_the_configured_service_check():
    sbce = _triggers("nawari_avaya_sbce.yaml")["Avaya SBCE: Management Interface Unreachable"]
    trunk = _triggers("template_nawari_sip_trunk.yaml")["SIP Trunk: Consecutive OPTIONS Probe Failures"]

    assert sbce["priority"] == "HIGH"
    assert "https" in sbce["expression"].lower()
    assert _tags(sbce)["notification_class"] == "degradation"

    assert trunk["priority"] == "HIGH"
    assert "options_status" in trunk["expression"]
    assert _tags(trunk)["notification_class"] == "service_outage"


def test_notification_action_stays_disabled_until_delivery_is_commissioned():
    action = yaml.safe_load(
        (ACTIONS / "action_communication_alerting.yaml").read_text()
    )["zabbix_export"]["actions"][0]

    assert action["status"] == "DISABLED"
    assert action["recovery_operations"]
