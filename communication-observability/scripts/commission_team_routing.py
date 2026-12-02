#!/usr/bin/env python3
"""Create scoped, held Zabbix 8 team notification policy.

Actions deliberately require an explicit qualified trigger tag and stay disabled
until recipient enrollment and isolated delivery tests are complete.
"""

import argparse
import json

from commission_zabbix_mobile import API, Zabbix, read_env


HOST_GROUPS = ("Network Infrastructure", "Voice and Communications",
               "Monitoring Infrastructure")
USER_GROUPS = ("Network Operations", "Communications Operations",
               "Observability Administrators")
ACTIONS = ("Network Incident Notifications",
           "Communications Incident Notifications",
           "Monitoring Infrastructure Incidents")


def one_by_name(api, method, name):
    found = api.call(method, {"output": "extend", "filter": {"name": name}})
    if len(found) > 1:
        raise RuntimeError("Duplicate object: " + name)
    return found[0] if found else None


def build_action(name, host_group_id, user_group_id, media_type_id, reminder):
    """Build one held action from the qualified incident contract."""
    problem_steps = [{"operationtype": 0, "esc_step_from": 1,
                      "esc_step_to": 1, "opmessage": {
                          "default_msg": 1, "mediatypeid": media_type_id},
                      "opmessage_grp": [{"usrgrpid": user_group_id}]}]
    if reminder:
        problem_steps.append({"operationtype": 0, "esc_step_from": 2,
                              "esc_step_to": 2, "evaltype": 1,
                              "opconditions": [{"conditiontype": 14,
                                                "operator": 0, "value": "0"}],
                              "opmessage": {"default_msg": 1,
                                            "mediatypeid": media_type_id},
                              "opmessage_grp": [{"usrgrpid": user_group_id}]})
    return {
        "name": name, "eventsource": 0, "status": 1,
        "esc_period": "30m", "pause_suppressed": 1,
        "pause_symptoms": 1, "notify_if_canceled": 0,
        "filter": {"evaltype": 1, "conditions": [
            {"conditiontype": 0, "operator": 0, "value": host_group_id},
            {"conditiontype": 4, "operator": 5, "value": "4"},
            {"conditiontype": 26, "operator": 0,
             "value": "nawari_notification", "value2": "approved"},
        ]},
        "operations": problem_steps,
        "recovery_operations": [{"operationtype": 0,
                                 "opmessage": {"default_msg": 1,
                                               "mediatypeid": media_type_id},
                                 "opmessage_grp": [{"usrgrpid": user_group_id}]}],
        "update_operations": [{"operationtype": 12,
                               "opmessage": {"default_msg": 1,
                                             "mediatypeid": media_type_id}}],
    }


def main(api):
    groups = {}
    for name in HOST_GROUPS:
        group = one_by_name(api, "hostgroup.get", name)
        if not group:
            raise RuntimeError("Missing host group: " + name)
        groups[name] = group["groupid"]
    media = one_by_name(api, "mediatype.get", "Observability Mobile Alerts")
    if not media or str(media["type"]) != "5" or str(media["status"]) != "0":
        raise RuntimeError("Native mobile media is unavailable")

    users = {}
    for index, name in enumerate(USER_GROUPS):
        group = one_by_name(api, "usergroup.get", name)
        rights = [{"id": groups[host], "permission": 3 if index == 2 else 2}
                  for host in (HOST_GROUPS if index == 2 else (HOST_GROUPS[index],))]
        if group:
            # Refuse to alter a pre-existing team group's rights or members.
            existing = api.call("usergroup.get", {"usrgrpids": [group["usrgrpid"]],
                                                  "output": "extend",
                                                  "selectHostGroupRights": "extend",
                                                  "selectUsers": ["userid"]})[0]
            actual = {(r["id"], str(r["permission"]))
                      for r in existing["hostgroup_rights"]}
            if actual != {(r["id"], str(r["permission"])) for r in rights}:
                raise RuntimeError("Pre-existing rights differ: " + name)
            users[name] = group["usrgrpid"]
        else:
            users[name] = api.call("usergroup.create", {
                "name": name, "hostgroup_rights": rights})["usrgrpids"][0]

    actions = {}
    for index, name in enumerate(ACTIONS):
        action = one_by_name(api, "action.get", name)
        if action and str(action["status"]) != "1":
            raise RuntimeError("Action unexpectedly enabled: " + name)
        desired = build_action(name, groups[HOST_GROUPS[index]],
                               users[USER_GROUPS[index]], media["mediatypeid"],
                               index < 2)
        if action:
            desired["actionid"] = action["actionid"]
            api.call("action.update", desired)
            action_id = action["actionid"]
        else:
            action_id = api.call("action.create", desired)["actionids"][0]
        actions[name] = action_id

        observed = api.call("action.get", {"actionids": [action_id],
            "output": ["actionid", "status", "eventsource"],
            "selectFilter": "extend", "selectOperations": "extend",
            "selectRecoveryOperations": "extend",
            "selectUpdateOperations": "extend"})[0]
        conditions = {(c["conditiontype"], c["value"], c["value2"])
                      for c in observed["filter"]["conditions"]}
        expected = {("0", str(groups[HOST_GROUPS[index]]), ""),
                    ("4", "4", ""),
                    ("26", "nawari_notification", "approved")}
        operations = observed["operations"]
        if (str(observed["status"]) != "1" or str(observed["eventsource"]) != "0"
                or conditions != expected or str(observed["filter"]["evaltype"]) != "1"
                or len(operations) != len(desired["operations"])
                or any({recipient["usrgrpid"] for recipient in op.get("opmessage_grp", [])}
                       != {users[USER_GROUPS[index]]} or
                       str(op["opmessage"]["mediatypeid"]) != str(media["mediatypeid"])
                       for op in operations)
                or len(observed["recovery_operations"]) != 1
                or len(observed["update_operations"]) != 1
                or any(str(op["opmessage"].get("mediatypeid"))
                       != str(media["mediatypeid"])
                       for op in observed["recovery_operations"]
                       + observed["update_operations"])):
            raise RuntimeError("Action verification failed: " + name)

    enabled = api.call("action.get", {"output": ["actionid"],
                                       "filter": {"eventsource": 0, "status": 0}})
    if enabled:
        raise RuntimeError("Production notification hold was breached")
    print(json.dumps({"hostgroups": groups, "usergroups": users,
                      "actions": actions, "enabled_trigger_actions": len(enabled)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=API)
    parser.add_argument("--env", default="/opt/nawari/.env")
    args = parser.parse_args()
    env = read_env(args.env)
    main(Zabbix(args.api, env["ZBX_API_USER"], env["ZBX_API_PASSWORD"]))
