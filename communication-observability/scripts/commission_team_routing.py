#!/usr/bin/env python3
"""Create scoped, held Zabbix 8 team notification policy.

Actions deliberately require an explicit qualified trigger tag and stay disabled
until recipient enrollment and isolated delivery tests are complete.
"""

import argparse
import json

from commission_zabbix_mobile import API, Zabbix, read_env


HOST_GROUPS = ("Network Infrastructure", "Voice and Communications", "Monitoring Infrastructure")
HOST_GROUP_IDS = ("45", "39", "46")
USER_GROUPS = ("Network Operations", "Communications Operations", "Observability Administrators")
USER_GROUP_IDS = ("18", "19", "20")
ACTIONS = (
    "Network Incident Notifications",
    "Communications Incident Notifications",
    "Monitoring Infrastructure Incidents",
)
ACTION_IDS = ("10", "11", "12")
MOBILE_MEDIA_ID = "104"
HIGH_SEVERITY = "4"


def one_by_name(api, method, name):
    found = api.call(method, {"output": "extend", "filter": {"name": name}})
    if len(found) > 1:
        raise RuntimeError("Duplicate object: " + name)
    return found[0] if found else None


def build_action(name, host_group_id, user_group_id, media_type_id, reminder):
    """Build one held action from the qualified incident contract."""
    problem_steps = [
        {
            "operationtype": 0,
            "esc_step_from": 1,
            "esc_step_to": 1,
            "esc_period": "0",
            "opmessage": {"default_msg": 1, "mediatypeid": media_type_id},
            "opmessage_grp": [{"usrgrpid": user_group_id}],
            "opmessage_usr": [],
        }
    ]
    if reminder:
        problem_steps.append(
            {
                "operationtype": 0,
                "esc_step_from": 2,
                "esc_step_to": 2,
                "esc_period": "0",
                "evaltype": 1,
                "opconditions": [{"conditiontype": 14, "operator": 0, "value": "0"}],
                "opmessage": {"default_msg": 1, "mediatypeid": media_type_id},
                "opmessage_grp": [{"usrgrpid": user_group_id}],
                "opmessage_usr": [],
            }
        )
    return {
        "name": name,
        "eventsource": 0,
        "status": 1,
        "esc_period": "30m",
        "pause_suppressed": 1,
        "pause_symptoms": 1,
        "notify_if_canceled": 0,
        "filter": {
            "evaltype": 1,
            "conditions": [
                {"conditiontype": 0, "operator": 0, "value": host_group_id},
                {"conditiontype": 4, "operator": 5, "value": HIGH_SEVERITY},
                {
                    "conditiontype": 26,
                    "operator": 0,
                    "value": "nawari_notification",
                    "value2": "approved",
                },
            ],
        },
        "operations": problem_steps,
        "recovery_operations": [
            {
                "operationtype": 0,
                "opmessage": {"default_msg": 1, "mediatypeid": media_type_id},
                "opmessage_grp": [{"usrgrpid": user_group_id}],
                "opmessage_usr": [],
            }
        ],
        "update_operations": [
            {
                "operationtype": 0,
                "opmessage": {"default_msg": 1, "mediatypeid": media_type_id},
                "opmessage_grp": [{"usrgrpid": user_group_id}],
                "opmessage_usr": [],
            }
        ],
    }


def verify_action(observed, desired):
    """Reject changed eligibility or delivery semantics after API reconciliation."""

    def condition_key(condition):
        return tuple(
            str(condition.get(key, "")) for key in ("conditiontype", "operator", "value", "value2")
        )

    def operation_key(operation, kind):
        return (
            str(operation["operationtype"]),
            str(operation.get("esc_step_from", "")) if kind == "operations" else "",
            str(operation.get("esc_step_to", "")) if kind == "operations" else "",
            str(operation.get("esc_period", "0")) if kind == "operations" else "",
            str(operation.get("evaltype", "")) if operation.get("opconditions") else "",
            tuple(
                sorted(condition_key(condition) for condition in operation.get("opconditions", []))
            ),
            tuple(
                sorted(
                    str(recipient["usrgrpid"]) for recipient in operation.get("opmessage_grp", [])
                )
            ),
            tuple(
                sorted(str(recipient["userid"]) for recipient in operation.get("opmessage_usr", []))
            ),
            str(operation["opmessage"]["mediatypeid"]),
            str(operation["opmessage"]["default_msg"]),
        )

    metadata = (
        "status",
        "eventsource",
        "esc_period",
        "pause_suppressed",
        "pause_symptoms",
        "notify_if_canceled",
    )
    if (
        any(str(observed.get(key)) != str(desired[key]) for key in metadata)
        or str(observed["filter"]["evaltype"]) != str(desired["filter"]["evaltype"])
        or {condition_key(c) for c in observed["filter"]["conditions"]}
        != {condition_key(c) for c in desired["filter"]["conditions"]}
        or any(
            sorted(operation_key(op, key) for op in observed[key])
            != sorted(operation_key(op, key) for op in desired[key])
            for key in ("operations", "recovery_operations", "update_operations")
        )
    ):
        raise RuntimeError("Action verification failed: " + desired["name"])


def assert_notification_hold(api):
    enabled = api.call(
        "action.get", {"output": ["actionid"], "filter": {"eventsource": 0, "status": 0}}
    )
    if enabled:
        raise RuntimeError("Production notification hold was breached")
    return len(enabled)


def main(api):
    assert_notification_hold(api)
    groups = {}
    for index, name in enumerate(HOST_GROUPS):
        group = one_by_name(api, "hostgroup.get", name)
        if not group or str(group["groupid"]) != HOST_GROUP_IDS[index]:
            raise RuntimeError("Host group identity differs: " + name)
        groups[name] = group["groupid"]
    media = one_by_name(api, "mediatype.get", "Observability Mobile Alerts")
    if (
        not media
        or str(media["mediatypeid"]) != MOBILE_MEDIA_ID
        or str(media["type"]) != "5"
        or str(media["status"]) != "0"
    ):
        raise RuntimeError("Native mobile media is unavailable")

    users = {}
    for index, name in enumerate(USER_GROUPS):
        group = one_by_name(api, "usergroup.get", name)
        rights = [
            {"id": groups[host], "permission": 3 if index == 2 else 2}
            for host in (HOST_GROUPS if index == 2 else (HOST_GROUPS[index],))
        ]
        if not group or str(group["usrgrpid"]) != USER_GROUP_IDS[index]:
            raise RuntimeError("User group identity differs: " + name)
        existing = api.call(
            "usergroup.get",
            {
                "usrgrpids": [group["usrgrpid"]],
                "output": "extend",
                "selectHostGroupRights": "extend",
                "selectUsers": ["userid"],
            },
        )[0]
        actual = {(r["id"], str(r["permission"])) for r in existing["hostgroup_rights"]}
        if actual != {(r["id"], str(r["permission"])) for r in rights}:
            raise RuntimeError("Pre-existing rights differ: " + name)
        users[name] = group["usrgrpid"]

    preflight_actions = {}
    for index, name in enumerate(ACTIONS):
        action = one_by_name(api, "action.get", name)
        if (
            not action
            or str(action["actionid"]) != ACTION_IDS[index]
            or str(action["status"]) != "1"
        ):
            raise RuntimeError("Held action identity differs: " + name)
        preflight_actions[name] = action

    actions = {}
    for index, name in enumerate(ACTIONS):
        action = preflight_actions[name]
        desired = build_action(
            name,
            groups[HOST_GROUPS[index]],
            users[USER_GROUPS[index]],
            media["mediatypeid"],
            index < 2,
        )
        desired["actionid"] = action["actionid"]
        api.call("action.update", desired)
        action_id = action["actionid"]
        actions[name] = action_id

        observed = api.call(
            "action.get",
            {
                "actionids": [action_id],
                "output": [
                    "actionid",
                    "status",
                    "eventsource",
                    "esc_period",
                    "pause_suppressed",
                    "pause_symptoms",
                    "notify_if_canceled",
                ],
                "selectFilter": "extend",
                "selectOperations": "extend",
                "selectRecoveryOperations": "extend",
                "selectUpdateOperations": "extend",
            },
        )[0]
        verify_action(observed, desired)

    enabled_count = assert_notification_hold(api)
    print(
        json.dumps(
            {
                "hostgroups": groups,
                "usergroups": users,
                "actions": actions,
                "enabled_trigger_actions": enabled_count,
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=API)
    parser.add_argument("--env", default="/opt/nawari/.env")
    args = parser.parse_args()
    env = read_env(args.env)
    main(Zabbix(args.api, env["ZBX_API_USER"], env["ZBX_API_PASSWORD"]))
