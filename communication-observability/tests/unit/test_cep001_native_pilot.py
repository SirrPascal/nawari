"""The native CEP pilot labels recurrence without affecting notifications."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest


RULE = (
    Path(__file__).resolve().parents[2]
    / "provisioning/zabbix/cep/cep001_connectivity_recurrence.json"
)


def load_rule():
    return json.loads(RULE.read_text())


def pattern_result(events):
    if not shutil.which("node"):
        pytest.skip("Node.js is required to execute the embedded CEP JavaScript")
    rule = load_rule()
    script = """
const payload = JSON.parse(process.argv[1]);
const result = Function('cep_get_events', payload.script)(
  () => payload.events
);
process.stdout.write(JSON.stringify(result));
"""
    result = subprocess.run(
        ["node", "-e", script, json.dumps({"script": rule["window"]["script"], "events": events})],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def test_native_rule_is_isolated_disabled_and_non_suppressing():
    rule = load_rule()
    assert rule["status"] == 1
    assert rule["stop"] == 0
    assert rule["window_type"] == 4
    assert rule["filter"] == {
        "evaltype": 1,
        "conditions": [
            {"type": 26, "operator": 0, "tag": "nawari_cep_pilot", "tag_value": "connectivity"}
        ],
    }
    assert rule["window"]["duration"] == "30m"
    assert rule["window"]["group_by_host"] == 1
    assert rule["window"]["group_by_tags"] == 1
    assert rule["window"]["tags"] == "nawari_cep_stream"
    assert [operation["type"] for operation in rule["operations"]] == [12, 18]
    assert all(operation["execute_when"] == 4 for operation in rule["operations"])
    assert "nawari_notification" not in RULE.read_text()


def test_pattern_requires_three_distinct_resolved_problems():
    resolved = [{"eventid": str(i), "is_open": False, "is_copied": False} for i in range(3)]
    assert pattern_result(resolved[:2]) is False
    assert pattern_result(resolved) is True
    assert (
        pattern_result([*resolved[:2], {"eventid": "2", "is_open": True, "is_copied": False}])
        is False
    )
    assert (
        pattern_result([*resolved[:2], {"eventid": "2", "is_open": False, "is_copied": True}])
        is False
    )


def test_one_sustained_outage_cannot_be_classified_as_recurrence():
    assert pattern_result([{"eventid": "outage", "is_open": True, "is_copied": False}]) is False
