"""Contract for held, team-scoped native Zabbix notification actions."""

import sys
from copy import deepcopy
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from commission_team_routing import build_action, main, verify_action


def test_team_action_requires_approval_and_high_severity_on_all_mobile_messages():
    action = build_action("Communications Incident Notifications", "39", "19", "104", True)

    assert action["status"] == 1
    assert action["filter"] == {
        "evaltype": 1,
        "conditions": [
            {"conditiontype": 0, "operator": 0, "value": "39"},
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
    for operation in (
        action["operations"] + action["recovery_operations"] + action["update_operations"]
    ):
        assert operation["opmessage"]["mediatypeid"] == "104"
    assert action["recovery_operations"][0]["operationtype"] == 0
    assert action["recovery_operations"][0]["opmessage_grp"] == [{"usrgrpid": "19"}]
    assert action["update_operations"][0]["operationtype"] == 0
    assert action["update_operations"][0]["opmessage_grp"] == [{"usrgrpid": "19"}]
    assert action["operations"][1]["opconditions"] == [
        {"conditiontype": 14, "operator": 0, "value": "0"}
    ]


def test_commissioning_refuses_to_mutate_if_any_trigger_action_is_enabled():
    class EnabledActionAPI:
        def call(self, method, params):
            assert method == "action.get"
            assert params["filter"] == {"eventsource": 0, "status": 0}
            return [{"actionid": "3"}]

    with pytest.raises(RuntimeError, match="hold was breached"):
        main(EnabledActionAPI())


def test_action_readback_rejects_weakened_severity_and_reminder():
    desired = build_action("Communications Incident Notifications", "39", "19", "104", True)
    verify_action(deepcopy(desired), desired)
    for mutate in (
        lambda action: action["filter"]["conditions"][1].update(operator=6),
        lambda action: action["operations"][1].update(esc_step_from=3),
        lambda action: action["operations"][0].update(esc_period="5m"),
        lambda action: action["operations"][1]["opconditions"][0].update(value="1"),
        lambda action: action["operations"][0]["opmessage_usr"].append({"userid": "42"}),
        lambda action: action["recovery_operations"][0].update(operationtype=11),
        lambda action: action["update_operations"][0]["opmessage"].update(mediatypeid="0"),
    ):
        observed = deepcopy(desired)
        mutate(observed)
        with pytest.raises(RuntimeError, match="verification failed"):
            verify_action(observed, desired)


def test_production_reconciliation_refuses_changed_identity_before_writes():
    calls = []

    class DriftAPI:
        def call(self, method, params):
            calls.append(method)
            if method == "action.get":
                return []
            if method == "hostgroup.get":
                return [{"groupid": "999", "name": "Network Infrastructure"}]
            raise AssertionError(method)

    with pytest.raises(RuntimeError, match="Host group identity differs"):
        main(DriftAPI())
    assert all(not method.endswith((".create", ".update")) for method in calls)
