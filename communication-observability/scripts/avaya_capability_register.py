#!/usr/bin/env python3
"""Build a dated Avaya collection register from read-only Zabbix metadata.

The input snapshot contains item configuration and timestamps, never item values,
SNMP credentials, or API tokens. Vendor support and alert qualification require
separate evidence and are intentionally left unverified here.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re


CAPABILITIES = {
    "availability": re.compile(
        r"\b(icmp|ping|reachability|service availability)\b", re.I
    ),
    "resources": re.compile(
        r"\b(cpu|memory|load average|swap|uptime|sockets)\b", re.I
    ),
    "storage": re.compile(r"\b(disk|filesystem|storage)\b", re.I),
    "interfaces": re.compile(
        r"\b(interface|traffic|gigabit port|port .* operational|errors|discards)\b",
        re.I,
    ),
    "sip": re.compile(
        r"\b(sip|h\.323|call|registration|trunk|codec|jitter|license)\b", re.I
    ),
    "ha_role": re.compile(
        r"\b(ha |role|duplication|standby|failover|active owner)\b", re.I
    ),
    "management": re.compile(r"\b(https|management|snmp agent)\b", re.I),
}
EVENT_DRIVEN_TYPES = {"2", "17"}  # Zabbix trapper and SNMP trap.
SNMP_TYPE = "20"


def interval_seconds(delay: str) -> int | None:
    match = re.fullmatch(r"(\d+)([smhd]?)", str(delay))
    if not match:
        return None
    amount = int(match.group(1))
    return amount * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[
        match.group(2)
    ]


def classify_capabilities(item: dict) -> list[str]:
    result = [
        name for name, pattern in CAPABILITIES.items()
        if pattern.search(item.get("name", ""))
    ]
    if str(item.get("type")) == "17":
        result.append("traps")
    return result


def assess_item(item: dict, now: int, snmp_availability: str) -> dict:
    kind = str(item.get("type", ""))
    event_driven = kind in EVENT_DRIVEN_TYPES
    clock = int(item.get("lastclock") or 0)
    interval = interval_seconds(item.get("delay", ""))
    if str(item.get("status")) != "0":
        status = "NOT CONFIGURED"
    elif str(item.get("state")) == "1":
        status = "COLLECTION FAILED"
    elif kind == SNMP_TYPE and snmp_availability == "2":
        status = "COLLECTION FAILED"
    elif not clock:
        status = "CONFIGURED UNSAMPLED"
    elif not event_driven and now - clock > max(900, 3 * (interval or 0)):
        status = "STALE"
    else:
        status = "COLLECTING"
    return {
        "itemid": str(item["itemid"]),
        "name": item["name"],
        "type": kind,
        "configured": str(item.get("status")) == "0",
        "capabilities": classify_capabilities(item),
        "collection_mode": "event_driven" if event_driven else "polling",
        "expected_poll_seconds": None if event_driven else interval,
        "status": status,
        "last_success_utc": (
            datetime.fromtimestamp(clock, timezone.utc).isoformat()
            if clock else None
        ),
        "vendor_support": "UNVERIFIED",
        "alert_readiness": "UNVERIFIED",
    }


def build_register(profile: dict, snapshot: dict) -> dict:
    observed = datetime.fromisoformat(snapshot["observed_at_utc"])
    if observed.tzinfo is None:
        raise ValueError("Snapshot time must include a UTC offset")
    now = int(observed.timestamp())
    hosts = {str(host["hostid"]): host for host in snapshot["hosts"]}
    hosts_by_ip: dict[str, dict[str, dict]] = {}
    for host in snapshot["hosts"]:
        for interface in host.get("interfaces", []):
            hosts_by_ip.setdefault(interface.get("ip", ""), {})[
                str(host["hostid"])
            ] = host
    items_by_host: dict[str, list[dict]] = {}
    for item in snapshot["items"]:
        items_by_host.setdefault(str(item["hostid"]), []).append(item)

    rows = []
    for device in profile["devices"]:
        source_id = str(device["source_id"]) if device.get("source_id") else None
        host = hosts.get(source_id) if source_id else None
        # A stale profile ID must not silently select a different appliance.
        interfaces = host.get("interfaces", []) if host else []
        if interfaces and device["ip"] not in {i.get("ip") for i in interfaces}:
            host = None
            interfaces = []
        if host is None:
            candidates = list(hosts_by_ip.get(device["ip"], {}).values())
            if len(candidates) == 1:
                host = candidates[0]
                interfaces = host.get("interfaces", [])
        is_vip = device["device_type"] == "Virtual service"
        snmp = [i for i in interfaces if str(i.get("type")) == "2"]
        availability = str(snmp[0].get("available", "0")) if snmp else "0"
        if not snmp:
            snmp_status = "NOT CONFIGURED"
        else:
            snmp_status = {"1": "AVAILABLE", "2": "UNAVAILABLE"}.get(
                availability, "UNKNOWN"
            )
        assessed = [
            assess_item(item, now, availability)
            for item in items_by_host.get(str(host["hostid"]), []) if
            str(item.get("status")) == "0"
        ] if host else []
        configured = sorted({
            capability for item in assessed
            for capability in item["capabilities"]
        })
        profile_caps = set(device.get("capabilities", []))
        counts = Counter(item["status"] for item in assessed)
        polling = [item for item in assessed
                   if item["collection_mode"] == "polling"]
        fresh_polling = [item for item in polling
                         if item["status"] == "COLLECTING"]
        clocks = [
            item["last_success_utc"] for item in assessed
            if item["last_success_utc"]
        ]
        rows.append({
            "source_id": source_id,
            "observed_host_id": str(host["hostid"]) if host else None,
            "display_name": device["display_name"],
            "ip": device["ip"],
            "device_type": device["device_type"],
            "entity_kind": "virtual_service" if is_vip else "appliance",
            "zabbix_host": host["host"] if host else None,
            "configured_capabilities": configured,
            "configured_classification_basis": "item_name_heuristic",
            "profile_capabilities": sorted(profile_caps),
            "configured_profile_drift": (
                not set(configured) <= profile_caps
                or bool(host and source_id != str(host["hostid"]))
            ),
            "supported_capabilities": [],
            "support_status": "UNVERIFIED",
            "snmp_interface": snmp_status,
            "snmp_applicability": "NOT APPLICABLE" if is_vip else "UNVERIFIED",
            "snmp_item_count": sum(
                item["type"] == SNMP_TYPE for item in assessed
            ),
            "virtual_endpoint_snmp_mismatch": bool(
                is_vip and any(item["type"] == SNMP_TYPE for item in assessed)
            ),
            "snmp_error_kind": snmp[0].get("error_kind") if snmp else None,
            "collection": dict(sorted(counts.items())),
            "polling_fresh": len(fresh_polling),
            "polling_configured": len(polling),
            "collection_coverage": (
                round(len(fresh_polling) / len(polling), 3)
                if polling else None
            ),
            "last_success_utc": max(clocks) if clocks else None,
            "alert_readiness": "UNVERIFIED",
            "items": assessed,
        })
    return {
        "observed_at_utc": observed.astimezone(timezone.utc).isoformat(),
        "source": "production Zabbix item and interface metadata",
        "devices": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_register(
        json.loads(args.profile.read_text()),
        json.loads(args.snapshot.read_text()),
    )
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
