#!/usr/bin/env python3
"""Add verified operational ownership groups without removing legacy references.

The CSV is a captured production inventory, not a vendor-name classifier.
Run dry-run first. Apply requires the same host IDs and original group sets.
"""

import argparse
import collections
import csv
import json
from pathlib import Path

from commission_zabbix_mobile import API, Zabbix, read_env


TARGETS = ("Network Infrastructure", "Voice and Communications", "Monitoring Infrastructure")


def load_manifest(path):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 465 or len({row["hostid"] for row in rows}) != len(rows):
        raise RuntimeError("Unexpected host inventory size or duplicate ID")
    expected = {
        "Network Infrastructure": 418,
        "Voice and Communications": 27,
        "Monitoring Infrastructure": 1,
        "Ownership Pending": 19,
    }
    if dict(collections.Counter(row["target"] for row in rows)) != expected:
        raise RuntimeError("Ownership counts differ from reviewed inventory")
    return rows


def main(api, rows, mode):
    live = api.call(
        "host.get",
        {"output": ["hostid", "host", "status"], "selectHostGroups": ["groupid", "name"]},
    )
    hosts = {host["hostid"]: host for host in live}
    if set(hosts) != {row["hostid"] for row in rows}:
        raise RuntimeError("Live host inventory changed after the snapshot")
    groups = {
        group["name"]: group["groupid"]
        for group in api.call("hostgroup.get", {"output": ["groupid", "name"]})
    }
    for row in rows:
        host = hosts[row["hostid"]]
        original = set(row["source_groups"].split(";"))
        current = {group["name"] for group in host["hostgroups"]}
        allowed = original | ({row["target"]} if row["target"] in TARGETS else set())
        if host["host"] != row["host"] or host["status"] != row["status"]:
            raise RuntimeError("Host identity or status drift: " + row["hostid"])
        if current not in (original, allowed):
            raise RuntimeError("Group membership drift: " + row["hostid"])

    if mode == "dry-run":
        print(
            json.dumps(
                {
                    "mode": mode,
                    "hosts": len(rows),
                    "ownership": dict(collections.Counter(row["target"] for row in rows)),
                    "groups_to_create": [name for name in TARGETS if name not in groups],
                }
            )
        )
        return

    if mode == "apply":
        for name in TARGETS:
            if name not in groups:
                groups[name] = api.call("hostgroup.create", {"name": name})["groupids"][0]
        for name in TARGETS:
            ids = [
                row["hostid"]
                for row in rows
                if row["target"] == name
                and name not in {group["name"] for group in hosts[row["hostid"]]["hostgroups"]}
            ]
            if ids:
                api.call(
                    "hostgroup.massadd",
                    {
                        "groups": [{"groupid": groups[name]}],
                        "hosts": [{"hostid": item} for item in ids],
                    },
                )
            print(name, "added", len(ids), "total", sum(row["target"] == name for row in rows))
    elif mode == "rollback":
        for name in TARGETS:
            if name not in groups:
                continue
            ids = [
                row["hostid"]
                for row in rows
                if row["target"] == name
                and name not in row["source_groups"].split(";")
                and name in {group["name"] for group in hosts[row["hostid"]]["hostgroups"]}
            ]
            if ids:
                api.call("hostgroup.massremove", {"groupids": [groups[name]], "hostids": ids})
            print(name, "removed", len(ids))

    after = {
        host["hostid"]: host
        for host in api.call(
            "host.get",
            {"output": ["hostid", "host", "status"], "selectHostGroups": ["groupid", "name"]},
        )
    }
    for row in rows:
        actual = {group["name"] for group in after[row["hostid"]]["hostgroups"]}
        expected = set(row["source_groups"].split(";"))
        if mode == "apply" and row["target"] in TARGETS:
            expected.add(row["target"])
        if actual != expected:
            raise RuntimeError("Post-change group mismatch: " + row["hostid"])
    print("verified", len(after), "host identities and memberships")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("dry-run", "apply", "rollback"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--api", default=API)
    parser.add_argument("--env", default="/opt/nawari/.env")
    args = parser.parse_args()
    env = read_env(args.env)
    main(
        Zabbix(args.api, env["ZBX_API_USER"], env["ZBX_API_PASSWORD"]),
        load_manifest(args.manifest),
        args.mode,
    )
