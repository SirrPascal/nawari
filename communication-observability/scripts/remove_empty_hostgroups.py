#!/usr/bin/env python3
"""Delete only the two audited, empty legacy category groups.

Requires a fresh non-secret API/Grafana reference audit and a verified protected
database dump. No host, item, trigger, or active action is changed.
"""

import argparse
import csv
import hashlib
import json
from pathlib import Path

from audit_hostgroup_references import collect_rows
from commission_zabbix_mobile import API, Zabbix, read_env


TARGETS = {
    "DNS and Network Security Services",
    "Cloud and External Applications",
}
IDENTITY_COLUMNS = {"groupid", "name"}


def verify_backup(directory):
    checksum_line = (directory / "SHA256SUMS-legacy-delete").read_text().strip()
    expected, filename = checksum_line.split(maxsplit=1)
    if filename != "before-legacy-delete.dump":
        raise RuntimeError("Unexpected backup filename")
    digest = hashlib.sha256((directory / filename).read_bytes()).hexdigest()
    if digest != expected:
        raise RuntimeError("Protected backup checksum mismatch")


def main(api, audit_path, backup_dir, dashboards, mode):
    verify_backup(backup_dir)
    with audit_path.open(newline="") as stream:
        audit = {row["name"]: row for row in csv.DictReader(stream)}
    if not TARGETS <= set(audit):
        raise RuntimeError("Required groups absent from pre-deletion audit")
    live_rows, _ = collect_rows(api, dashboards)
    live = {row["name"]: row for row in live_rows}
    for name in TARGETS:
        if name not in live or audit[name]["groupid"] != live[name]["groupid"]:
            raise RuntimeError("Target group identity changed: " + name)
        fields = set(live[name]) - IDENTITY_COLUMNS
        if not fields <= set(audit[name]):
            raise RuntimeError("Pre-deletion audit lacks live reference fields")
        if any(int(audit[name][column]) or int(live[name][column]) for column in fields):
            raise RuntimeError("Group has an audited or current reference: " + name)
    groups = api.call(
        "hostgroup.get",
        {
            "output": ["groupid", "name"],
            "filter": {"name": list(TARGETS)},
            "selectHosts": ["hostid"],
        },
    )
    if len(groups) != len(TARGETS) or any(
        group["hosts"] or str(group["groupid"]) != live[group["name"]]["groupid"]
        for group in groups
    ):
        raise RuntimeError("Target group set or host count changed")
    if (
        str(
            api.call("action.get", {"countOutput": True, "filter": {"eventsource": 0, "status": 0}})
        )
        != "0"
    ):
        raise RuntimeError("Notification hold changed")
    hosts_before = api.call("host.get", {"countOutput": True})
    print(
        json.dumps(
            {
                "mode": mode,
                "groups": {group["name"]: group["groupid"] for group in groups},
                "hosts_before": hosts_before,
            }
        )
    )
    if mode == "apply":
        api.call("hostgroup.delete", [group["groupid"] for group in groups])
        remaining = api.call(
            "hostgroup.get", {"output": ["groupid"], "filter": {"name": list(TARGETS)}}
        )
        hosts_after = api.call("host.get", {"countOutput": True})
        if remaining or hosts_after != hosts_before:
            raise RuntimeError("Post-deletion verification failed")
        print(json.dumps({"deleted": sorted(TARGETS), "hosts_after": hosts_after}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("dry-run", "apply"))
    parser.add_argument("audit", type=Path)
    parser.add_argument("backup_dir", type=Path)
    parser.add_argument(
        "--dashboards", type=Path, default=Path("/opt/nawari/docker/grafana/dashboards")
    )
    parser.add_argument("--api", default=API)
    parser.add_argument("--env", default="/opt/nawari/.env")
    args = parser.parse_args()
    env = read_env(args.env)
    main(
        Zabbix(args.api, env["ZBX_API_USER"], env["ZBX_API_PASSWORD"]),
        args.audit,
        args.backup_dir,
        args.dashboards,
        args.mode,
    )
