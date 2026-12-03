"""Plan Zabbix Geomap changes; apply and roll them back only on a disposable instance."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from .contracts import identifier
from .dem import NoRedirect
from .geography import ENVIRONMENTS, HOST_ID
from .store import Store

TITLE = "Kenya Airways — Global Infrastructure and Service Health"
INVENTORY = ("location_lat", "location_lon")
LAB_GROUP = "Nawari Geomap Isolated"
READ = {"apiinfo.version", "host.get", "hostgroup.get", "dashboard.get"}
WRITE = {"host.update", "dashboard.create", "dashboard.delete"}


class Zabbix:
    def __init__(self, api, token, *, isolated=False):
        parsed = urlsplit(api)
        if (parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or not parsed.path.endswith("/api_jsonrpc.php")
                or (parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "::1"})):
            raise ValueError("invalid_zabbix_api_url")
        if isolated and (parsed.hostname not in {"127.0.0.1", "::1"} or parsed.port != 18874):
            raise ValueError("writes_require_disposable_zabbix_at_port_18874")
        self.api, self.token, self.isolated = api, token, isolated

    def call(self, method, params):
        if method not in READ and (not self.isolated or method not in WRITE):
            raise ValueError("zabbix_method_denied")
        headers = {"Content-Type": "application/json-rpc"}
        if method != "apiinfo.version":
            headers["Authorization"] = f"Bearer {self.token}"
        body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode()
        with build_opener(NoRedirect()).open(Request(self.api, body, headers), timeout=10) as response:
            result = json.load(response)
        if "error" in result:
            raise RuntimeError(f"{method}: {result['error'].get('message')} {result['error'].get('data')}")
        return result["result"]


def field(kind, name, value):
    return {"type": kind, "name": name, "value": value}


def make_dashboard(host_ids, group=None):
    if not host_ids or any(not HOST_ID.fullmatch(host) for host in host_ids):
        raise ValueError("explicit_hosts_required")
    scope = [field(3, f"hostids.{index}", host) for index, host in enumerate(host_ids)]
    refs = [field(1, "reference", "NWGEO")]

    def problems(name, reference, x, y, width, mode=3, tag=None):
        fields = scope + [field(0, "show", mode), field(1, "reference", reference)]
        if tag:
            fields += [field(1, "tags.0.tag", "nawari_scope"), field(0, "tags.0.operator", 1),
                       field(1, "tags.0.value", tag)]
        return {"type": "problems", "name": name, "x": x, "y": y, "width": width, "height": 6,
                "view_mode": 0, "fields": fields}

    widgets = [
        {"type": "geomap", "name": "Infrastructure by approved site", "x": 0, "y": 0, "width": 48,
         "height": 10, "view_mode": 0, "fields": scope + refs},
        problems("Active problems on mapped hosts", "NWPRB", 0, 10, 48),
        problems("WAN and service monitoring problems", "NWSVC", 0, 16, 24, tag="service"),
        problems("Synthetic check problems", "NWSYN", 24, 16, 24, tag="synthetic"),
        problems("Recent infrastructure problems", "NWREC", 0, 22, 48, mode=1),
    ]
    if group:
        widgets[1]["width"] = 33
        widgets.append({"type": "hostavail", "name": "Mapped host availability", "x": 33, "y": 10, "width": 15,
                        "height": 6, "view_mode": 0, "fields": [field(2, "groupids.0", group)]})
    return {"name": TITLE, "private": 1, "pages": [{"name": "Infrastructure and service evidence", "widgets": widgets}]}


def existing_dashboard(client, **filters):
    return client.call("dashboard.get", {"output": "extend", "selectPages": "extend", **filters})


def existing_hosts(client, ids=None, group=None):
    scope = {"groupids": [group]} if group else {"hostids": ids}
    return {row["hostid"]: row for row in client.call("host.get", {
        "output": ["hostid", "host", "inventory_mode", "status"], "selectInventory": list(INVENTORY), **scope,
    })}


def coordinates(host):
    inventory = host.get("inventory") or {}
    return {key: str(inventory.get(key, "")) for key in INVENTORY}


def plan(store, tenant, instance, environment, client, *, isolated=False, availability_group=None):
    identifier(tenant)
    identifier(instance)
    if environment not in ENVIRONMENTS or (isolated and environment not in {"lab", "synthetic_lab", "fixture"}):
        raise ValueError("invalid_geomap_environment")
    if availability_group and (isolated or not HOST_ID.fullmatch(availability_group)):
        raise ValueError("invalid_availability_group")
    version = client.call("apiinfo.version", {})
    if not version.startswith("7.4."):
        raise ValueError("geomap_payload_requires_zabbix_7_4")
    with store.db.transaction() as session:
        approved = session.all(
            "SELECT g.site_id,g.latitude,g.longitude,g.provenance,g.precision,m.host_id FROM site_zabbix_hosts m "
            "JOIN site_geography g ON g.tenant=m.tenant AND g.site_id=m.site_id "
            "WHERE m.tenant=? AND m.instance_id=? AND g.environment=? ORDER BY m.host_id",
            (tenant, instance, environment),
        )
    ids = [entry["host_id"] for entry in approved]
    if not ids or len(ids) > 250:
        raise ValueError("geomap_requires_1_to_250_approved_host_mappings")
    group = None
    if isolated:
        groups = client.call("hostgroup.get", {"output": ["groupid"], "filter": {"name": [LAB_GROUP]}})
        if len(groups) != 1:
            raise ValueError("isolated_host_group_required")
        group = groups[0]["groupid"]
    hosts = existing_hosts(client, ids, group)
    changes, blocked = [], []
    for row in approved:
        host_id = row["host_id"]
        host = hosts.get(host_id)
        if not host or str(host["inventory_mode"]) != "0" or str(host["status"]) != "0":
            blocked.append({"hostid": host_id, "site_id": row["site_id"],
                            "reason": "host_must_be_monitored_with_manual_inventory_and_in_scope"})
            continue
        changes.append({"hostid": host_id, "site_id": row["site_id"], "provenance": row["provenance"],
                        "precision": row["precision"], "before": coordinates(host),
                        "after": {"location_lat": str(row["latitude"]), "location_lon": str(row["longitude"])}})
    eligible = [row["hostid"] for row in changes]
    group = group if group and set(hosts) == set(eligible) else None
    if availability_group and set(existing_hosts(client, group=availability_group)) == set(eligible):
        group = availability_group
    existing = existing_dashboard(client, filter={"name": [TITLE]})
    return {"api": client.api, "tenant": tenant, "instance": instance, "environment": environment,
            "version": version, "changes": changes, "blocked": blocked, "dashboard_collision": bool(existing),
            "dashboard": make_dashboard(eligible, group) if eligible else None}


def fingerprint(dashboard):
    return hashlib.sha256(json.dumps(dashboard, sort_keys=True).encode()).hexdigest()


def save_private(path, value, *, new=False):
    if new:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            json.dump(value, stream, indent=2)
    else:
        temporary = path.with_suffix(path.suffix + ".tmp")
        save_private(temporary, value, new=True)
        temporary.replace(path)


def rollback(client, journal):
    if not client.isolated or journal["api"] != client.api:
        raise ValueError("rollback_requires_original_isolated_instance")
    conflicts = []
    dashboard_id = journal.get("dashboard_id")
    if dashboard_id:
        rows = existing_dashboard(client, dashboardids=[dashboard_id])
        if rows and fingerprint(rows[0]) == journal.get("dashboard_fingerprint"):
            client.call("dashboard.delete", [dashboard_id])
        elif rows:
            conflicts.append("dashboard_changed")
    for change in reversed(journal["changes"]):
        host_id = change["hostid"]
        host = existing_hosts(client, [host_id]).get(host_id)
        if not host or str(host["inventory_mode"]) != "0":
            conflicts.append(f"inventory_mode_or_host_changed:{host_id}")
            continue
        current = coordinates(host)
        if current == change["after"] and current != change["before"]:
            client.call("host.update", {"hostid": host_id, "inventory": change["before"]})
        elif current != change["before"]:
            conflicts.append(f"coordinates_changed:{host_id}")
    return {"conflicts": conflicts}


def apply(client, proposed, path):
    if (not client.isolated or proposed["api"] != client.api or proposed["blocked"]
            or proposed["dashboard_collision"] or not proposed["dashboard"]):
        raise ValueError("cannot_safely_apply_geomap_plan")
    changes = proposed["changes"]
    journal = {"api": client.api, "changes": changes}
    save_private(path, journal, new=True)
    try:
        for change in changes:
            key = change["hostid"]
            host = existing_hosts(client, [key]).get(key)
            if not host or str(host["inventory_mode"]) != "0" or coordinates(host) != change["before"]:
                raise ValueError(f"inventory_changed_after_plan:{key}")
            if change["before"] != change["after"]:
                client.call("host.update", {"hostid": key, "inventory": change["after"]})
        if existing_dashboard(client, filter={"name": [TITLE]}):
            raise ValueError("dashboard_name_collision")
        key = client.call("dashboard.create", proposed["dashboard"])["dashboardids"][0]
        journal["dashboard_id"] = key
        save_private(path, journal)
        rows = existing_dashboard(client, dashboardids=[key])
        journal["dashboard_fingerprint"] = fingerprint(rows[0])
        save_private(path, journal)
    except Exception:
        rollback(client, journal)
        raise
    return {"dashboard_id": key, "mapped_hosts": len(changes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "apply-isolated", "rollback-isolated"))
    parser.add_argument("--api", required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--database")
    parser.add_argument("--tenant")
    parser.add_argument("--instance")
    parser.add_argument("--environment", choices=sorted(ENVIRONMENTS))
    parser.add_argument("--availability-group", help="Read-only plan: optional host group ID matching the approved hosts")
    parser.add_argument("--journal", type=Path)
    args = parser.parse_args()
    isolated = args.action != "plan"
    if isolated and not args.journal:
        parser.error("isolated writes require a rollback journal")
    if args.token_file.stat().st_mode & 0o077:
        parser.error("token file must be private")
    client = Zabbix(args.api, args.token_file.read_text().strip(), isolated=isolated)
    if args.action == "rollback-isolated":
        result = rollback(client, json.loads(args.journal.read_text()))
    else:
        if not all((args.database, args.tenant, args.instance, args.environment)):
            parser.error("database, tenant, instance and environment are required")
        proposed = plan(Store(args.database, migrate=False), args.tenant, args.instance, args.environment, client,
                        isolated=isolated, availability_group=args.availability_group)
        result = apply(client, proposed, args.journal) if isolated else proposed
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
