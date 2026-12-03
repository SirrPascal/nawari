#!/usr/bin/env python3
"""Commission the approved, initially held Zabbix 8 mobile policy.

Run on mon-grafana01. Credentials are read from the protected server env file;
the generated local user's initial password is written only to a protected file.
"""

import argparse
import json
import os
from pathlib import Path
import secrets
import string
import urllib.request


API = "http://127.0.0.1:8080/api_jsonrpc.php"
MOBILE_GROUP = "Nawari Mobile Operators"
MOBILE_ROLE = "Nawari Mobile Operator"
MOBILE_MEDIA = "Observability Mobile Alerts"
MOBILE_ACTION = "Observability Mobile Incident Notifications"
COMM_GROUPS = (
    "Avaya Infrastructure",
    "Voice / Session Border Controllers",
    "Voice Infrastructure",
    "Voice and Communications",
)


def read_env(path):
    return dict(
        line.split("=", 1)
        for line in Path(path).read_text().splitlines()
        if line and not line.startswith("#") and "=" in line
    )


class Zabbix:
    def __init__(self, url, username, password):
        self.url = url
        self.token = None
        self.token = self.call("user.login", {"username": username, "password": password})

    def call(self, method, params):
        payload = json.dumps(
            {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
        ).encode()
        headers = {"Content-Type": "application/json-rpc"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = urllib.request.Request(self.url, payload, headers)
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.load(response)
        if "error" in result:
            raise RuntimeError(f"{method}: {result['error']['message']}: {result['error']['data']}")
        return result["result"]


def by_name(api, method, name):
    matches = api.call(method, {"output": "extend", "filter": {"name": name}})
    if len(matches) > 1:
        raise RuntimeError(f"Duplicate {name} objects")
    return matches[0] if matches else None


def commission(api, create_user, handoff):
    assert api.call("apiinfo.version", {}) == "8.0.0"
    groups = api.call(
        "hostgroup.get", {"output": ["groupid", "name"], "filter": {"name": list(COMM_GROUPS)}}
    )
    if {group["name"] for group in groups} != set(COMM_GROUPS):
        raise RuntimeError("Communication host group IDs differ from approved scope")
    rights = [{"id": group["groupid"], "permission": 2} for group in groups]

    role = by_name(api, "role.get", MOBILE_ROLE)
    if not role:
        role_id = api.call(
            "role.create",
            {
                "name": MOBILE_ROLE,
                "type": 1,
                "rules": {
                    "ui.default_access": 0,
                    "services.read.mode": 0,
                    "services.write.mode": 0,
                    "modules.default_access": 0,
                    "api.access": 0,
                    "actions.default_access": 0,
                    "actions": [{"name": "acknowledge_problems", "status": 1}],
                    "devices.access": 1,
                    "devices.actions.default_access": 0,
                    "devices.actions": [{"name": "manage_own", "status": 1}],
                },
            },
        )["roleids"][0]
    else:
        role_id = role["roleid"]
    # The default_access switches govern new entries; Zabbix seeds existing
    # UI pages, modules, and actions as enabled. Disable those explicitly.
    detailed_role = api.call(
        "role.get", {"roleids": [role_id], "output": "extend", "selectRules": "extend"}
    )[0]
    current_rules = detailed_role["rules"]
    api.call(
        "role.update",
        {
            "roleid": role_id,
            "rules": {
                "ui.default_access": 0,
                "ui": [
                    {
                        "name": item["name"],
                        "status": 1 if item["name"] == "monitoring.problems" else 0,
                    }
                    for item in current_rules["ui"]
                ],
                "modules.default_access": 0,
                "modules": [
                    {"moduleid": item["moduleid"], "status": 0} for item in current_rules["modules"]
                ],
                "api.access": 0,
                "actions.default_access": 0,
                "actions": [
                    {
                        "name": item["name"],
                        "status": 1
                        if item["name"] in ("acknowledge_problems", "add_problem_comments")
                        else 0,
                    }
                    for item in current_rules["actions"]
                ],
                "devices.access": 1,
                "devices.actions.default_access": 0,
                "devices.actions": [{"name": "manage_own", "status": 1}],
            },
        },
    )

    usergroup = by_name(api, "usergroup.get", MOBILE_GROUP)
    if not usergroup:
        group_id = api.call("usergroup.create", {"name": MOBILE_GROUP, "hostgroup_rights": rights})[
            "usrgrpids"
        ][0]
    else:
        group_id = usergroup["usrgrpid"]
        api.call("usergroup.update", {"usrgrpid": group_id, "hostgroup_rights": rights})

    media = by_name(api, "mediatype.get", MOBILE_MEDIA)
    if not media:
        native = api.call("mediatype.get", {"output": "extend", "filter": {"type": 5}})
        if len(native) != 1:
            raise RuntimeError("Expected exactly one native push media type")
        api.call(
            "mediatype.update",
            {
                "mediatypeid": native[0]["mediatypeid"],
                "name": MOBILE_MEDIA,
                "status": 0,
                "description": "Native Zabbix 8 mobile push via approved Bridge Adapter",
                "message_templates": [
                    {
                        "eventsource": 0,
                        "recovery": 0,
                        "subject": "{EVENT.NAME}",
                        "message": "{EVENT.DATE} {EVENT.TIME} | {HOST.NAME} | {EVENT.NAME} | {EVENT.SEVERITY}",
                    },
                    {
                        "eventsource": 0,
                        "recovery": 1,
                        "subject": "Resolved: {EVENT.NAME}",
                        "message": "{EVENT.RECOVERY.DATE} {EVENT.RECOVERY.TIME} | {HOST.NAME} | {EVENT.NAME}",
                    },
                    {
                        "eventsource": 0,
                        "recovery": 2,
                        "subject": "Updated: {EVENT.NAME}",
                        "message": "{EVENT.UPDATE.DATE} {EVENT.UPDATE.TIME} | {HOST.NAME} | {EVENT.NAME}",
                    },
                ],
            },
        )
        media = by_name(api, "mediatype.get", MOBILE_MEDIA)
    if str(media["type"]) != "5" or str(media["status"]) != "0":
        raise RuntimeError("Mobile media is not enabled native push")

    action = by_name(api, "action.get", MOBILE_ACTION)
    if not action:
        api.call(
            "action.create",
            {
                "name": MOBILE_ACTION,
                "eventsource": 0,
                "status": 1,
                "esc_period": "1m",
                "pause_suppressed": 1,
                "pause_symptoms": 1,
                "filter": {
                    "evaltype": 0,
                    "conditions": [
                        {
                            "conditiontype": 26,
                            "operator": 0,
                            "value": "nawari_mobile",
                            "value2": "approved",
                        },
                    ],
                },
                "operations": [
                    {
                        "operationtype": 0,
                        "opmessage": {"default_msg": 1, "mediatypeid": media["mediatypeid"]},
                        "opmessage_grp": [{"usrgrpid": group_id}],
                    }
                ],
                "recovery_operations": [{"operationtype": 11, "opmessage": {"default_msg": 1}}],
                "update_operations": [{"operationtype": 12, "opmessage": {"default_msg": 1}}],
            },
        )
        action = by_name(api, "action.get", MOBILE_ACTION)
    if str(action["status"]) != "1":
        raise RuntimeError("Mobile action must remain disabled")
    observed_action = api.call(
        "action.get",
        {
            "actionids": [action["actionid"]],
            "output": ["actionid", "status", "eventsource"],
            "selectFilter": "extend",
            "selectOperations": "extend",
        },
    )[0]
    action_conditions = observed_action["filter"]["conditions"]
    if (
        str(observed_action["eventsource"]) != "0"
        or len(action_conditions) != 1
        or str(action_conditions[0]["conditiontype"]) != "26"
        or action_conditions[0]["value"] != "nawari_mobile"
        or action_conditions[0]["value2"] != "approved"
        or len(observed_action["operations"]) != 1
        or {
            recipient["usrgrpid"]
            for recipient in observed_action["operations"][0].get("opmessage_grp", [])
        }
        != {group_id}
        or str(observed_action["operations"][0]["opmessage"]["mediatypeid"])
        != str(media["mediatypeid"])
    ):
        raise RuntimeError("Existing mobile action differs from held configuration")

    if create_user:
        users = api.call(
            "user.get", {"output": "extend", "filter": {"username": "pascal.gathungu"}}
        )
        if users:
            raise RuntimeError("Pascal account already exists; refusing to reset password")
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
        password = "".join(secrets.choice(alphabet) for _ in range(40))
        handoff.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(handoff, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(
                fd,
                (
                    "Zabbix username: pascal.gathungu\nInitial password: "
                    + password
                    + "\nChange it after first sign-in.\n"
                ).encode(),
            )
            os.fsync(fd)
        finally:
            os.close(fd)
        api.call(
            "user.create",
            {
                "username": "pascal.gathungu",
                "name": "Pascal",
                "surname": "Gathungu",
                "passwd": password,
                "roleid": role_id,
                "usrgrps": [{"usrgrpid": group_id}],
            },
        )

    print(
        json.dumps(
            {
                "version": "8.0.0",
                "roleid": role_id,
                "usrgrpid": group_id,
                "mediatypeid": media["mediatypeid"],
                "actionid": action["actionid"],
                "action_status": action["status"],
                "pascal_created": bool(create_user),
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=API)
    parser.add_argument("--env", default="/opt/nawari/.env")
    parser.add_argument("--create-pascal", action="store_true")
    parser.add_argument("--handoff", type=Path)
    args = parser.parse_args()
    if args.create_pascal and not args.handoff:
        parser.error("--create-pascal requires --handoff")
    credentials = read_env(args.env)
    commission(
        Zabbix(args.api, credentials["ZBX_API_USER"], credentials["ZBX_API_PASSWORD"]),
        args.create_pascal,
        args.handoff,
    )
