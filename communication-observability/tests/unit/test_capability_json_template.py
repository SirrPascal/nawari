"""Native Zabbix 8 JSON pilot has typed dependent items and no live actions."""

from pathlib import Path

import yaml


TEMPLATE = (
    Path(__file__).resolve().parents[2]
    / "provisioning/zabbix/templates/template_nawari_capability_json.yaml"
)


def test_json_master_and_dependent_fields_are_consistent():
    export = yaml.safe_load(TEMPLATE.read_text())["zabbix_export"]
    assert export["version"] == "8.0"
    template = export["templates"][0]
    assert "triggers" not in template
    items = {item["key"]: item for item in template["items"]}
    master_key = "nawari.capability.snapshot"
    master = items[master_key]
    assert master["type"] == "TRAP"
    assert master["value_type"] == "JSON"
    assert "triggers" not in master

    fields = {
        "observed_at_utc": "CHAR",
        "refreshed_at_utc": "CHAR",
        "entity_count": "UNSIGNED",
        "polling_configured": "UNSIGNED",
        "polling_fresh": "UNSIGNED",
        "polling_failed": "UNSIGNED",
        "polling_stale": "UNSIGNED",
        "polling_unsampled": "UNSIGNED",
        "event_driven_configured": "UNSIGNED",
        "event_driven_unsampled": "UNSIGNED",
        "refresh_duration_ms": "FLOAT",
        "refresh_status": "CHAR",
        "source_age_seconds": "UNSIGNED",
    }
    assert set(items) == {master_key} | {f"nawari.capability.{field}" for field in fields}
    for field, value_type in fields.items():
        item = items[f"nawari.capability.{field}"]
        assert item["type"] == "DEPENDENT"
        assert item["value_type"] == value_type
        assert item["master_item"] == {"key": master_key}
        assert item["preprocessing"] == [{"type": "JSONPATH", "parameters": [f"$.{field}"]}]
        assert "triggers" not in item
