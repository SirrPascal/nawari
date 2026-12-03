"""Pure Zabbix endpoint projection. No probes, guessed identities or synthetic samples."""
from __future__ import annotations

import csv
import json
import math
import re


def normalize_platform(os_family=None, os_name=None, os_version=None):
    """Return a stable platform label and a non-contradictory version."""
    family = str(os_family or "").strip()
    name = str(os_name or "").strip()
    version = str(os_version or "").strip()
    evidence = " ".join((family, name)).lower()
    if any(token in evidence for token in ("darwin", "macos", "mac os", "os x")):
        platform = "macOS"
        conflicts = "windows" in version.lower()
    elif "windows" in evidence:
        platform = "Windows"
        conflicts = any(token in version.lower() for token in ("darwin", "macos", "mac os"))
    elif "linux" in evidence:
        platform = "Linux"
        conflicts = "windows" in version.lower() or "darwin" in version.lower()
    else:
        platform = "Unknown"
        conflicts = False
    generic = version.lower() in {"", "unknown", "windows", "darwin", "macos", "mac os x", "linux"}
    return {"platform": platform, "version": None if conflicts or generic else version or None,
            "version_state": "conflicting" if conflicts else "unavailable" if generic else "measured"}


def project_endpoint(tenant, endpoint_id, host, items, problems, *, now, source_instance="primary"):
    observations = {}
    for key, item in items.items():
        try:
            clock = float(item.get("lastclock") or 0)
        except (TypeError, ValueError):
            clock = 0
        if not math.isfinite(clock):
            clock = 0
        delay = str(item.get("delay") or "60s").split(";", 1)[0]
        match = re.fullmatch(r"(\d+)([smhdw]?)", delay)
        interval = int(match[1]) * {"":1,"s":1,"m":60,"h":3600,"d":86400,"w":604800}[match[2]] if match else 60
        stale_after = max(300, 2 * interval)
        state = ("unsupported" if str(item.get("state", "0")) != "0" else
                 "not_measured" if clock <= 0 else "invalid_clock" if clock > now + 60 else
                 "stale" if now - clock > stale_after else "measured")
        observations[key] = {"item_id": str(item.get("itemid", "")), "host_id": str(host["hostid"]),
                             "key": key, "value_type": str(item.get("value_type", "")), "unit": item.get("units") or None,
                             "observed_at": clock or None, "age_seconds": max(0, now-clock) if clock else None,
                             "stale_after_seconds": stale_after, "state": state, "value": item.get("lastvalue") if state == "measured" else None,
                             "error": item.get("error") or None, "vantage": "endpoint", "source": "zabbix", "source_instance": source_instance}

    def value(*keys):
        for key in keys:
            sample = observations.get(key, {})
            if sample.get("state") == "measured":
                return sample.get("value")
        return None

    def number(*keys):
        try:
            result = float(value(*keys))
            return result if math.isfinite(result) else None
        except (ValueError, TypeError):
            return None

    def percent(*keys):
        measured = number(*keys)
        return measured if measured is not None and 0 <= measured <= 100 else None

    try:
        raw = json.loads(value("nawari.nem.all") or "{}")
        if not isinstance(raw, dict):
            raw = {}
    except (ValueError, TypeError):
        raw = {}
    def structured(key, expected):
        try:
            parsed = json.loads(value(key) or "null")
            return parsed if isinstance(parsed, expected) else expected()
        except (ValueError, TypeError):
            return expected()

    interface_context = structured("nawari.macos.interfaces.context", list)
    filesystems = structured("vfs.fs.get", list)
    if not filesystems:
        # Official master items intentionally retain zero history. Their per-volume
        # dependent data items still provide actual source observations.
        filesystems = [data for key in items if key.startswith("vfs.fs.dependent[") and key.endswith(",data]")
                       for data in [structured(key, dict)] if data]
    identity = raw.get("identity") or {}
    network = raw.get("network") or {}
    wifi = raw.get("wifi") or {}
    gateway = raw.get("gateway") or {}
    dns = raw.get("dns") or {}
    service = raw.get("service") or {}
    # Dedicated master items have independent clocks and must not borrow the
    # context item's timestamp or freshness. Legacy all-in-one payloads remain readable.
    channel_meta = {}
    for section, key in (("gateway", "nawari.nem.gateway"), ("dns", "nawari.nem.dns"), ("service", "nawari.nem.service"), ("identity", "nawari.endpoint.identity")):
        sample = observations.get(key)
        if sample is not None:
            data = structured(key, dict)
            if section == "gateway": gateway = data
            elif section == "dns": dns = data
            elif section == "service": service = data
            else: identity = data
            channel_meta[section] = sample
    master = observations.get("nawari.nem.all", {})
    observed_at = master.get("observed_at")
    source_state = master.get("state", "not_measured")
    # Collection time and Zabbix ingestion clock are distinct; never replace either with request time.
    collected_at = raw.get("timestamp")
    if not isinstance(collected_at, (float, int)) or not math.isfinite(collected_at):
        collected_at = None
    payload_valid = collected_at is not None and collected_at <= now + 60 and now - collected_at <= 300
    if raw and not payload_valid:
        raw = {}; network = {}; wifi = {}
        if "identity" not in channel_meta: identity = {}
        if "gateway" not in channel_meta: gateway = {}
        if "dns" not in channel_meta: dns = {}
        if "service" not in channel_meta: service = {}
        source_state = "stale" if collected_at is not None and collected_at <= now else "not_measured"
    connected = wifi.get("connected")
    if connected is None and wifi.get("state") in ("connected", "disconnected"):
        connected = wifi["state"] == "connected"
    rf_available = connected is True
    iface_type = network.get("interface_type") or "UNKNOWN"
    wifi_metrics = {**wifi, "state": wifi.get("state") or "unknown", "connected": connected,
                    "interface_type": iface_type, "ssid": wifi.get("ssid") if rf_available else None,
                    "bssid": wifi.get("bssid") if rf_available else None,
                    "signal_quality_pct": wifi.get("signal_pct") if rf_available else None,
                    "rssi_dbm": wifi.get("rssi_dbm") if rf_available else None,
                    "noise_dbm": wifi.get("noise_dbm") if rf_available else None,
                    "channel": wifi.get("channel") if rf_available else None,
                    "phy_mode": wifi.get("radio_type") if rf_available else None,
                    "tested_at": collected_at, "freshness_seconds": master.get("age_seconds")}
    network_context = {"active_interface": network.get("active_interface"), "interface_type": iface_type,
                       "ip_address": network.get("active_ip"), "gateway_ip": network.get("default_gateway_ip") or gateway.get("gateway_ip"),
                       "dns_resolvers": network.get("dns_resolvers") or network.get("dns_servers") or ([dns["server_ip"]] if dns.get("server_ip") else []),
                       "vpn_active": network.get("vpn_active"), "interfaces": network.get("interfaces") or interface_context,
                       "routes": network.get("routes") or []}
    sample_age = master.get("age_seconds")
    gateway_metrics = {**gateway, "state": "unknown" if gateway.get("reachable") is None else "reachable" if gateway["reachable"] else "unreachable",
                       "tested_at": channel_meta.get("gateway", {}).get("observed_at", collected_at), "freshness_seconds": channel_meta.get("gateway", {}).get("age_seconds", sample_age)}
    gateway_metrics["rtt_ms"] = gateway.get("rtt_ms") if gateway.get("reachable") is True else None
    gateway_metrics["source_interface"] = gateway.get("source_interface") or gateway.get("interface") or network.get("active_interface")
    gateway_metrics["probe_type"] = gateway.get("probe_type") or "icmp_echo"
    dns_metrics = {**dns, "dns_lookup_ms": dns.get("latency_ms"), "state": "unknown" if dns.get("success") is None else "healthy" if dns["success"] else "failing",
                   "tested_at": channel_meta.get("dns", {}).get("observed_at", collected_at), "freshness_seconds": channel_meta.get("dns", {}).get("age_seconds", sample_age)}
    service_metrics = {**service, "tcp_connect_ms": service.get("connect_duration_ms", service.get("rtt_ms")) if service.get("connected") is True else None,
                       "tcp_connect_rtt_ms": None, "state": "unknown" if service.get("connected") is None else "healthy" if service["connected"] else "failing",
                       "tested_at": channel_meta.get("service", {}).get("observed_at", collected_at), "freshness_seconds": channel_meta.get("service", {}).get("age_seconds", sample_age)}
    source_clocks = [s["observed_at"] for s in observations.values() if s["state"] == "measured"]
    ping = observations.get("agent.ping", {})
    status = ("connected" if str(ping.get("value")) == "1" and ping.get("age_seconds", 999999) is not None and ping["age_seconds"] <= 180
              else "stale" if ping.get("observed_at") else "unknown")
    agent_type = value("agent.variant")
    agent_type = "zabbix_agent2" if str(agent_type) == "2" else "zabbix_agent" if str(agent_type) == "1" else "zabbix"
    common = {"tenant": tenant, "endpoint_id": endpoint_id, "hostname": host.get("host"), "status": status,
              "telemetry_source": agent_type, "generated_at": now, "observed_at": max(source_clocks) if source_clocks else None,
              "source_host_id": str(host["hostid"]), "source_instance": source_instance, "observations": observations}
    platform = normalize_platform(identity.get("os_family"), identity.get("os_name") or value("system.sw.os", "system.uname"), identity.get("os_version"))
    architecture = identity.get("native_architecture") or identity.get("native_os_arch") or identity.get("architecture")
    common.update(platform=platform["platform"], os_version=platform["version"],
                  os_version_state=platform["version_state"], architecture=architecture)
    experience = {**common, "operating_state": status, "experience_score": None,
                  "measured_channels_count": sum(bool(v) for v in (gateway, dns, wifi, service)), "total_channels_count": 4,
                  "network_context": network_context, "wifi_metrics": wifi_metrics, "gateway_metrics": gateway_metrics,
                  "dns_metrics": dns_metrics, "service_metrics": service_metrics, "http_metrics": None,
                  "latest_path_test": None, "connections": raw.get("connections") or {},
                  "context_state": source_state, "netdata_agent": {"type": agent_type, "version": value("agent.version"), "status": status}}
    interfaces_by_name = {entry.get("name") or entry.get("interface_name"): dict(entry) for entry in network_context["interfaces"] if isinstance(entry, dict)}
    for key, sample in observations.items():
        if not key.startswith(("net.if.in[", "net.if.out[")) or not key.endswith("]"):
            continue
        try:
            args = next(csv.reader([key.split("[", 1)[1][:-1]]))
        except (csv.Error, StopIteration):
            continue
        if not args:
            continue
        name = args[0]
        iface = interfaces_by_name.setdefault(name, {"name": name})
        direction = "in" if key.startswith("net.if.in[") else "out"
        mode = args[1] if len(args) > 1 else "bytes"
        if mode == "bytes" and sample["unit"] == "bps":
            iface[direction + "_bps"] = number(key)
            iface[direction + "_source"] = {k: sample[k] for k in ("item_id", "observed_at", "state", "unit")}
        elif mode == "bytes" and sample["unit"] == "B":
            iface[direction + "_bytes"] = number(key)
        elif mode == "packets":
            iface[direction + ("_packets_per_second" if sample["unit"] == "pps" else "_packets")] = number(key)
        elif mode in {"errors", "dropped"}:
            iface[direction + "_" + mode] = number(key)
    for interface in interfaces_by_name.values():
        speed = interface.get("negotiated_link_speed_bps")
        if isinstance(speed, (int,float)) and math.isfinite(speed) and speed > 0:
            for direction in ("in", "out"):
                traffic = interface.get(direction+"_bps")
                utilization = 100*traffic/speed if isinstance(traffic,(int,float)) and math.isfinite(traffic) else None
                interface[direction+"_utilization_pct"] = utilization if utilization is not None and 0<=utilization<=100 else None
    active_interface = interfaces_by_name.get(network.get("active_interface")) or {}
    if network_context["interface_type"] in {"UNKNOWN", None} and active_interface.get("type"):
        network_context["interface_type"] = active_interface["type"]
        wifi_metrics["interface_type"] = active_interface["type"]
    addresses = active_interface.get("addresses") or []
    if not network_context["ip_address"] and addresses:
        network_context["ip_address"] = next((address for address in addresses if ":" not in address), None)
    ram_used = number("vm.memory.size[used]")
    ram_total = number("vm.memory.size[total]")
    ram_available = number("vm.memory.size[available]")
    # total-available is non-available RAM, not an alias for OS used memory.
    alarms = [{"alarm_id": p.get("eventid"), "name": p.get("name"), "chart": "zabbix.trigger", "family": "zabbix",
               "status": "critical" if int(p.get("severity") or 0) >= 4 else "warning", "info": p.get("name"), "value": p.get("value")} for p in problems]
    telemetry = {**common, "node": {"hostname": host.get("host"), "agent_version": value("agent.version"),
                 "agent_type": agent_type, "os_name": None if platform["platform"] == "Unknown" else platform["platform"], "os_version": platform["version"], "architecture": architecture,
                 "cores": number("system.cpu.num", "nawari.cpu.logical_count", 'wmi.get[root/cimv2,"Select NumberOfLogicalProcessors from Win32_ComputerSystem"]'), "ram_total_gb": ram_total / 1024**3 if ram_total is not None else None},
                 "cloud": {"claimed": None, "streams_to": None}, "database_engine": {"disk_quota_mb": None, "metrics_count": len(observations)},
                 "kpis": {"cpu_utilization_pct": percent("system.cpu.util", "system.cpu.util[]", "system.cpu.util[all]", "nawari.cpu.util") ,
                          "ram_used_gb": ram_used / 1024**3 if ram_used is not None else None,
                          "ram_available_gib": ram_available / 1024**3 if ram_available is not None else None,
                          "net_in_mbps": active_interface["in_bps"] / 1e6 if active_interface.get("in_bps") is not None else None,
                          "net_out_mbps": active_interface["out_bps"] / 1e6 if active_interface.get("out_bps") is not None else None, "disk_used_gib": None,
                          "active_alarm_count": len(problems) if len(problems) < 50 else None, "max_anomaly_rate_pct": None,
                          "network_interface": network.get("active_interface"), "gateway_rtt_ms": gateway_metrics["rtt_ms"],
                          "wifi_signal_pct": wifi_metrics["signal_quality_pct"]}, "alarms": alarms, "alarms_partial": len(problems) >= 50, "anomalies": [],
                 "interfaces": list(interfaces_by_name.values()), "filesystems": filesystems,
                 "disk_io": structured("nawari.macos.resources", dict).get("disk_io") or [],
                 "swap": structured("nawari.macos.resources", dict).get("swap"),
                 "process_count": structured("nawari.macos.resources", dict).get("process_count"),
                 "processes": structured("nawari.macos.resources", dict).get("processes") or [],
                 "lifecycle": structured("nawari.macos.resources", dict).get("lifecycle") or {},
                 "cpu_per_core_pct": [entry if isinstance(entry, (int,float)) and math.isfinite(entry) and 0 <= entry <= 100 else None
                                      for entry in structured("nawari.macos.resources", dict).get("cpu_per_core_pct", [])]}
    volumes = []
    seen_volumes = set()
    for fs in filesystems:
        if not isinstance(fs, dict):
            continue
        volume_id = fs.get("fsname") or fs.get("mountpoint") or fs.get("name")
        if volume_id in seen_volumes:
            continue
        seen_volumes.add(volume_id)
        used_pct = (fs.get("bytes") or {}).get("pused") if isinstance(fs.get("bytes"), dict) else fs.get("used_pct")
        volumes.append({"volume": volume_id, "mountpoint": fs.get("mountpoint"), "used_pct": used_pct})
    swap = telemetry.get("swap") or {}
    experience["resource_health"] = {
        "cpu_utilization_pct": telemetry["kpis"].get("cpu_utilization_pct"),
        "ram_used_gb": telemetry["kpis"].get("ram_used_gb"),
        "ram_total_gb": telemetry["node"].get("ram_total_gb"),
        "swap_utilization_pct": swap.get("utilization_pct"),
        "filesystems": volumes,
        "observed_at": telemetry.get("observed_at"),
        "provenance": "zabbix",
    }
    experience["identity"] = {"platform": platform["platform"], "os_version": platform["version"],
                              "os_version_state": platform["version_state"], "architecture": architecture,
                              "source_host_id": str(host["hostid"])}
    experience["interfaces"] = list(interfaces_by_name.values())
    experience["gateway_metrics"]["provenance"] = "zabbix"
    experience["dns_metrics"]["provenance"] = "zabbix"
    experience["wifi_metrics"]["provenance"] = "zabbix"
    experience["service_metrics"]["provenance"] = "zabbix"
    experience["unavailable_reasons"] = {
        "vpn": None if network.get("vpn_active") is not None else "vpn_observation_not_collected",
        "path": "no_retained_path_execution",
        "rum": "optional_browser_instrumentation_not_configured",
    }
    return {"telemetry": telemetry, "experience": experience,
            "context": {**common, "network": network_context, "wifi": wifi_metrics, "connections": raw.get("connections") or {}, "context_state": source_state}}
