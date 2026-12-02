#!/usr/bin/env python3
"""Export non-secret Zabbix metadata for the scoped Avaya capability register."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path


HOST_FIELDS = ("hostid", "host", "name", "status")
INTERFACE_FIELDS = ("type", "ip", "available")
ITEM_FIELDS = (
    "itemid",
    "hostid",
    "name",
    "type",
    "status",
    "state",
    "lastclock",
    "delay",
)


def error_kind(message: str) -> str | None:
    if not message:
        return None
    lower = message.lower()
    if "timeout" in lower:
        return "timeout"
    if any(
        term in lower
        for term in ("authentication", "authorization", "unknown user", "wrong digest")
    ):
        return "authentication"
    return "other"


def collect(api, profile: dict, observed_at_utc: str | None = None) -> dict:
    """Read every host for exact-IP matching; export only allowlisted fields."""
    expected_ips = {device["ip"] for device in profile["devices"]}
    if len(expected_ips) != len(profile["devices"]):
        raise ValueError("Duplicate device IP in capability profile")
    hosts = api.call(
        "host.get",
        {
            "output": list(HOST_FIELDS),
            "selectInterfaces": [*INTERFACE_FIELDS, "error"],
        },
    )
    matched: dict[str, list[dict]] = {ip: [] for ip in expected_ips}
    for host in hosts:
        for ip in {interface.get("ip") for interface in host.get("interfaces", [])}:
            if ip in matched:
                matched[ip].append(host)
    if any(len(candidates) > 1 for candidates in matched.values()):
        raise ValueError("Ambiguous Avaya host identity for a scoped IP")

    selected = []
    for device in profile["devices"]:
        candidates = matched[device["ip"]]
        if not candidates:
            continue
        host = candidates[0]
        selected.append(
            {
                **{key: host.get(key) for key in HOST_FIELDS},
                "interfaces": [
                    {
                        **{key: interface.get(key) for key in INTERFACE_FIELDS},
                        "error_kind": error_kind(interface.get("error", "")),
                    }
                    for interface in host.get("interfaces", [])
                ],
            }
        )
    ids = [host["hostid"] for host in selected]
    raw_items = api.call("item.get", {"hostids": ids, "output": list(ITEM_FIELDS)}) if ids else []
    items = [{key: item.get(key) for key in ITEM_FIELDS} for item in raw_items]
    timestamp = observed_at_utc or datetime.now(timezone.utc).isoformat()
    if datetime.fromisoformat(timestamp).tzinfo is None:
        raise ValueError("Observation time must include a UTC offset")
    return {
        "observed_at_utc": timestamp,
        "hosts": selected,
        "items": items,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", type=Path)
    parser.add_argument("--env", default="/opt/nawari/.env")
    parser.add_argument("--api", default="http://127.0.0.1:8080/api_jsonrpc.php")
    args = parser.parse_args()
    from commission_zabbix_mobile import Zabbix, read_env

    environment = read_env(args.env)
    api = Zabbix(args.api, environment["ZBX_API_USER"], environment["ZBX_API_PASSWORD"])
    snapshot = collect(api, json.loads(args.profile.read_text()))
    print(json.dumps(snapshot, separators=(",", ":")))


if __name__ == "__main__":
    main()
