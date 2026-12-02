#!/usr/bin/env python3
"""Add only verified domain/owner tags to classified production hosts."""

import argparse
import csv
import json
from pathlib import Path

from commission_zabbix_mobile import API, Zabbix, read_env


VALUES = {
    "Network Infrastructure": ("network", "network-ops"),
    "Voice and Communications": ("communications", "communications-ops"),
    "Monitoring Infrastructure": ("monitoring", "platform-admin"),
}


def main(api, manifest, mode):
    with manifest.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 465 or len({row["hostid"] for row in rows}) != len(rows):
        raise RuntimeError("Unexpected inventory size or duplicate host ID")
    live = api.call("host.get", {"output": ["hostid", "host", "status"],
                                 "selectTags": ["tag", "value"],
                                 "selectHostGroups": ["groupid", "name"]})
    hosts = {host["hostid"]: host for host in live}
    if set(hosts) != {row["hostid"] for row in rows}:
        raise RuntimeError("Live host inventory changed after the snapshot")
    changes = []
    for row in rows:
        if row["target"] not in VALUES:
            continue
        host = hosts[row["hostid"]]
        if host["host"] != row["host"] or host["status"] != row["status"]:
            raise RuntimeError("Host identity drift: " + row["hostid"])
        if row["target"] not in {g["name"] for g in host["hostgroups"]}:
            raise RuntimeError("Ownership group missing: " + row["hostid"])
        tags = [{"tag": tag["tag"], "value": tag["value"]}
                for tag in host["tags"]]
        intended = dict(zip(("domain", "owner"), VALUES[row["target"]]))
        existing = {key: [tag["value"] for tag in tags if tag["tag"] == key]
                    for key in intended}
        if any(any(value != intended[key] for value in values)
               for key, values in existing.items()):
            raise RuntimeError("Conflicting ownership tag: " + row["hostid"])
        missing = [{"tag": key, "value": value} for key, value in intended.items()
                   if not existing[key]]
        if missing:
            changes.append({"hostid": row["hostid"], "tags": tags + missing})
    print(json.dumps({"mode": mode, "candidate_hosts": len(changes)}))
    if mode == "apply":
        for index in range(0, len(changes), 25):
            api.call("host.update", changes[index:index + 25])
        verify = {host["hostid"]: host for host in api.call(
            "host.get", {"output": ["hostid"], "selectTags": ["tag", "value"]})}
        for row in rows:
            if row["target"] not in VALUES:
                continue
            actual = {(tag["tag"], tag["value"])
                      for tag in verify[row["hostid"]]["tags"]}
            expected = set(zip(("domain", "owner"), VALUES[row["target"]]))
            if not expected <= actual or any(
                tag["tag"] in {"domain", "owner"}
                and (tag["tag"], tag["value"]) not in expected
                for tag in verify[row["hostid"]]["tags"]
            ):
                raise RuntimeError("Tag verification failed: " + row["hostid"])
        print("verified", sum(row["target"] in VALUES for row in rows),
              "classified hosts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("dry-run", "apply"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--api", default=API)
    parser.add_argument("--env", default="/opt/nawari/.env")
    args = parser.parse_args()
    env = read_env(args.env)
    main(Zabbix(args.api, env["ZBX_API_USER"], env["ZBX_API_PASSWORD"]),
         args.manifest, args.mode)
