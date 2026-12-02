#!/usr/bin/env python3
"""Export non-secret live host-group references before a deletion decision.

This is a conservative gate. External clients and historical source files need
separate review even when every API/Grafana column is zero.
"""

import argparse
import csv
import json
from pathlib import Path

from commission_zabbix_mobile import API, Zabbix, read_env


def referenced_group_ids(value):
    """Find explicit group IDs and group-selector widget values."""
    if isinstance(value, dict):
        if str(value.get("name", "")).startswith("groupids") and "value" in value:
            yield str(value["value"])
        for key, child in value.items():
            if key == "groupid":
                yield str(child)
            elif key == "groupids" and isinstance(child, list):
                yield from (str(item) for item in child)
            else:
                yield from referenced_group_ids(child)
    elif isinstance(value, list):
        for child in value:
            yield from referenced_group_ids(child)


def collect_rows(api, dashboards):
    if not dashboards.is_dir():
        raise RuntimeError("Served Grafana dashboard directory is unavailable")
    served = list(dashboards.rglob("*.json"))
    if len(served) < 29:
        raise RuntimeError("Served Grafana dashboard inventory is incomplete")
    dashboard_texts = [path.read_text(errors="replace") for path in served]

    groups = api.call("hostgroup.get", {"output": ["groupid", "name", "flags"],
                                        "selectHosts": ["hostid"]})
    usergroups = api.call("usergroup.get", {"output": ["usrgrpid", "name"],
                                              "selectHostGroupRights": "extend"})
    actions = api.call("action.get", {"output": ["actionid", "name", "eventsource", "status"],
                                      "selectFilter": "extend", "selectOperations": "extend"})
    prototypes = api.call("hostprototype.get", {"output": ["hostid", "host"],
                                                  "selectGroupLinks": "extend",
                                                  "selectGroupPrototypes": "extend"})
    maintenance = api.call("maintenance.get", {"output": ["maintenanceid", "name"],
                                                "selectGroups": ["groupid"]})
    scripts = api.call("script.get", {"output": ["scriptid", "name", "groupid"]})
    other_methods = {
        "network_maps": ("map.get", {"output": "extend", "selectSelements": "extend"}),
        "native_dashboards": ("dashboard.get", {"output": "extend", "selectPages": "extend"}),
        "scheduled_reports": ("report.get", {"output": "extend"}),
        "services": ("service.get", {"output": "extend"}),
        "event_correlations": ("correlation.get", {"output": "extend",
                                                  "selectFilter": "extend"}),
        "discovery_rules": ("drule.get", {"output": "extend",
                                         "selectDChecks": "extend"}),
    }
    other = {name: api.call(method, params)
             for name, (method, params) in other_methods.items()}

    rows = []
    for group in sorted(groups, key=lambda row: int(row["groupid"])):
        group_id = str(group["groupid"])
        rights = sum(group_id == str(right["id"])
                     for usergroup in usergroups
                     for right in usergroup.get("hostgroup_rights", []))
        action_filters = sum(
            str(condition.get("conditiontype")) == "0"
            and str(condition.get("value")) == group_id
            for action in actions
            for condition in action.get("filter", {}).get("conditions", [])
        )
        discovery_ops = sum(group_id in referenced_group_ids(operation.get("opgroup", []))
                            for action in actions for operation in action.get("operations", []))
        prototype_links = sum(group_id in referenced_group_ids(prototype.get("groupLinks", []))
                              for prototype in prototypes)
        maintenance_refs = sum(group_id in referenced_group_ids(item.get("groups", []))
                               for item in maintenance)
        script_refs = sum(str(script.get("groupid")) == group_id for script in scripts)
        row = {
            "groupid": group_id,
            "name": group["name"],
            "host_count": len(group.get("hosts", [])),
            "usergroup_rights": rights,
            "action_filters": action_filters,
            "discovery_group_ops": discovery_ops,
            "host_prototype_links": prototype_links,
            "maintenance_refs": maintenance_refs,
            "script_refs": script_refs,
            "served_grafana_files": sum(group["name"] in text for text in dashboard_texts),
        }
        for name, objects in other.items():
            row[name] = sum(group_id in referenced_group_ids(obj)
                            or group["name"] in json.dumps(obj)
                            for obj in objects)
        rows.append(row)
    return rows, len(served)


def main(api, dashboards, output):
    rows, served_count = collect_rows(api, dashboards)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    output.chmod(0o600)
    print(f"Audited {len(rows)} host groups and {served_count} served Grafana JSON files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--dashboards", type=Path,
                        default=Path("/opt/nawari/docker/grafana/dashboards"))
    parser.add_argument("--api", default=API)
    parser.add_argument("--env", default="/opt/nawari/.env")
    args = parser.parse_args()
    env = read_env(args.env)
    main(Zabbix(args.api, env["ZBX_API_USER"], env["ZBX_API_PASSWORD"]),
         args.dashboards, args.output)
