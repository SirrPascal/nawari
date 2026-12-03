"""The held Graph channel must share native team's incident eligibility."""

from pathlib import Path

import yaml


TEMPLATE = (
    Path(__file__).resolve().parents[2]
    / "provisioning/zabbix/actions/action_graph_email_team_template.yaml"
)


def test_graph_email_action_matches_qualified_mobile_contract():
    action = yaml.safe_load(TEMPLATE.read_text())
    assert action["status"] == 1
    assert action["esc_period"] == "30m"
    assert action["pause_suppressed"] == action["pause_symptoms"] == 1
    assert action["filter"] == {
        "evaltype": 1,
        "conditions": [
            {"conditiontype": 0, "operator": 0, "value": "__HOST_GROUP_ID__"},
            {"conditiontype": 4, "operator": 5, "value": "4"},
            {
                "conditiontype": 26,
                "operator": 0,
                "value": "nawari_notification",
                "value2": "approved",
            },
        ],
    }
    assert len(action["operations"]) == 2
    assert action["operations"][1]["opconditions"] == [
        {"conditiontype": 14, "operator": 0, "value": "0"}
    ]
    for operation in (
        action["operations"] + action["recovery_operations"] + action["update_operations"]
    ):
        assert operation["operationtype"] == 0
        assert operation["opmessage"]["mediatypeid"] == "__GRAPH_MEDIA_ID__"
        assert operation["opmessage_grp"] == [{"usrgrpid": "__RECIPIENT_GROUP_ID__"}]
        assert operation["opmessage_usr"] == []
