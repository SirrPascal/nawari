"""Contract for held, team-scoped native Zabbix notification actions."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from commission_team_routing import build_action


def test_team_action_requires_approval_and_high_severity_on_all_mobile_messages():
    action = build_action("Communications Incident Notifications", "39", "19", "104", True)

    assert action["status"] == 1
    assert action["filter"] == {"evaltype": 1, "conditions": [
        {"conditiontype": 0, "operator": 0, "value": "39"},
        {"conditiontype": 4, "operator": 5, "value": "4"},
        {"conditiontype": 26, "operator": 0,
         "value": "nawari_notification", "value2": "approved"},
    ]}
    assert len(action["operations"]) == 2
    for operation in (action["operations"] + action["recovery_operations"]
                      + action["update_operations"]):
        assert operation["opmessage"]["mediatypeid"] == "104"
    assert action["recovery_operations"][0]["operationtype"] == 0
    assert action["recovery_operations"][0]["opmessage_grp"] == [{"usrgrpid": "19"}]
    assert action["operations"][1]["opconditions"] == [
        {"conditiontype": 14, "operator": 0, "value": "0"}]
