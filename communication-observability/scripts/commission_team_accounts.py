#!/usr/bin/env python3
"""Create the requested team accounts and assign Pascal both teams and Super Admin.

Initial passwords are generated on the server and never printed or copied to Git.
"""

import argparse
import json
import os
from pathlib import Path
import secrets
import string

from commission_zabbix_mobile import API, Zabbix, read_env


def one(api, method, name, field="name"):
    found = api.call(method, {"output": "extend", "filter": {field: name}})
    if len(found) > 1:
        raise RuntimeError("Duplicate " + name)
    return found[0] if found else None


def password_file(directory, username):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / (username + "-initial.txt")
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    password = "".join(secrets.choice(alphabet) for _ in range(40))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(
            fd,
            (
                f"Zabbix username: {username}\nInitial password: {password}\n"
                "Change it after first sign-in.\n"
            ).encode(),
        )
        os.fsync(fd)
    finally:
        os.close(fd)
    return password


def main(api, directory):
    role = one(api, "role.get", "Nawari Team Operator")
    if not role:
        role_id = api.call(
            "role.create",
            {
                "name": "Nawari Team Operator",
                "type": 1,
                "rules": {
                    "ui.default_access": 0,
                    "api.access": 0,
                    "modules.default_access": 0,
                    "actions.default_access": 0,
                    "devices.access": 1,
                    "devices.actions.default_access": 0,
                    "devices.actions": [{"name": "manage_own", "status": 1}],
                },
            },
        )["roleids"][0]
    else:
        role_id = role["roleid"]
        consumers = api.call("user.get", {"output": ["username"], "filter": {"roleid": role_id}})
        if any(user["username"] not in {"ISNOC", "ISCOMMS"} for user in consumers):
            raise RuntimeError("Team role is shared with an unexpected user")
    rules = api.call(
        "role.get", {"roleids": [role_id], "output": "extend", "selectRules": "extend"}
    )[0]["rules"]
    allowed_ui = {
        "monitoring.dashboard",
        "monitoring.problems",
        "monitoring.hosts",
        "monitoring.latest_data",
    }
    allowed_actions = {"acknowledge_problems", "add_problem_comments"}
    api.call(
        "role.update",
        {
            "roleid": role_id,
            "rules": {
                "ui.default_access": 0,
                "ui": [
                    {"name": row["name"], "status": int(row["name"] in allowed_ui)}
                    for row in rules["ui"]
                ],
                "modules.default_access": 0,
                "modules": [{"moduleid": row["moduleid"], "status": 0} for row in rules["modules"]],
                "api.access": 0,
                "actions.default_access": 0,
                "actions": [
                    {"name": row["name"], "status": int(row["name"] in allowed_actions)}
                    for row in rules["actions"]
                ],
                "devices.access": 1,
                "devices.actions.default_access": 0,
                "devices.actions": [{"name": "manage_own", "status": 1}],
            },
        },
    )

    group_ids = {}
    for name in (
        "Network Operations",
        "Communications Operations",
        "Observability Administrators",
        "Zabbix administrators",
    ):
        group = one(api, "usergroup.get", name)
        if not group:
            raise RuntimeError("Missing user group: " + name)
        group_ids[name] = group["usrgrpid"]
    superadmin = one(api, "role.get", "Super admin role")
    if not superadmin or str(superadmin["type"]) != "3":
        raise RuntimeError("Super Admin role not identified")
    pascal = one(api, "user.get", "pascal.gathungu", "username")
    if not pascal:
        raise RuntimeError("Pascal account missing")
    api.call(
        "user.update",
        {
            "userid": pascal["userid"],
            "roleid": superadmin["roleid"],
            "usrgrps": [
                {"usrgrpid": group_ids[name]}
                for name in (
                    "Network Operations",
                    "Communications Operations",
                    "Observability Administrators",
                    "Zabbix administrators",
                )
            ],
        },
    )

    created = []
    for username, name, group in (
        ("ISNOC", "Network Operations", "Network Operations"),
        ("ISCOMMS", "Communications Operations", "Communications Operations"),
    ):
        existing = one(api, "user.get", username, "username")
        if existing:
            details = api.call(
                "user.get",
                {
                    "userids": [existing["userid"]],
                    "output": ["userid", "roleid"],
                    "selectUsrgrps": ["usrgrpid"],
                },
            )[0]
            actual_groups = {group["usrgrpid"] for group in details["usrgrps"]}
            if str(details["roleid"]) != str(role_id) or actual_groups != {group_ids[group]}:
                raise RuntimeError("Existing team account has unexpected access: " + username)
            continue
        password = password_file(directory, username)
        api.call(
            "user.create",
            {
                "username": username,
                "name": name,
                "passwd": password,
                "roleid": role_id,
                "usrgrps": [{"usrgrpid": group_ids[group]}],
            },
        )
        created.append(username)

    print(
        json.dumps(
            {
                "team_roleid": role_id,
                "pascal_roleid": superadmin["roleid"],
                "team_groupids": {
                    name: group_ids[name]
                    for name in ("Network Operations", "Communications Operations")
                },
                "accounts_created": created,
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=API)
    parser.add_argument("--env", default="/opt/nawari/.env")
    parser.add_argument("--handoff-dir", type=Path, required=True)
    args = parser.parse_args()
    env = read_env(args.env)
    main(Zabbix(args.api, env["ZBX_API_USER"], env["ZBX_API_PASSWORD"]), args.handoff_dir)
