"""Passive macOS endpoint context and external path request compatibility.

Inspects native Darwin / macOS network facilities:
- Hostname, Darwin OS version, hardware UUID, and serial number
- Active routing interface, default gateway IP, IPv4/IPv6 addresses, MAC address
- DNS resolver addresses from System Configuration framework
- Real Wi-Fi telemetry (SSID, PHY mode, channel, RSSI, noise, SNR, transmit rate)
- Local Netdata child agent presence and streaming GUID
- Zabbix-owned path request delegation and historical run comparison
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple

from . import contracts
from . import identity


logger = logging.getLogger("nawari.macbook")


def run_cmd(cmd: List[str], timeout: float = 3.0) -> str:
    """Safely runs a local system command with strict bounds."""
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.stdout.strip()
    except Exception as e:
        logger.debug("Command failed %s: %s", cmd, e)
        return ""


def get_macbook_hardware_info() -> Dict[str, Any]:
    """Collects hardware identity from macOS IOPlatformExpertDevice and sysctl."""
    hostname = socket.gethostname()
    os_name = "macOS"
    os_version = platform.mac_ver()[0] or "unknown"
    kernel_version = platform.release()
    arch = platform.machine()

    ioreg = run_cmd(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], timeout=2.0)
    uuid_match = re.search(r'\"IOPlatformUUID\"\s*=\s*\"([^\"]+)\"', ioreg)
    chassis_uuid = uuid_match.group(1) if uuid_match else None

    serial_match = re.search(r'\"IOPlatformSerialNumber\"\s*=\s*\"([^\"]+)\"', ioreg)
    serial_number = serial_match.group(1) if serial_match else None

    model = run_cmd(["sysctl", "-n", "hw.model"], timeout=1.0).strip() or "Apple Mac"

    return {
        "hostname": hostname,
        "os_name": os_name,
        "os_version": os_version,
        "kernel_version": kernel_version,
        "architecture": arch,
        "model": model,
        "chassis_uuid": chassis_uuid,
        "serial_number": serial_number,
    }


def get_macbook_network_context() -> Dict[str, Any]:
    """Collects real network configuration from macOS routing table, ifconfig, and scutil."""
    # 1. Default Route & Gateway
    route_out = run_cmd(["route", "-n", "get", "default"], timeout=2.0)
    gw_match = re.search(r'gateway:\s*(\S+)', route_out)
    iface_match = re.search(r'interface:\s*(\S+)', route_out)
    gateway_ip = gw_match.group(1) if gw_match else None
    active_interface = iface_match.group(1) if iface_match else None

    # 2. Interface properties from ifconfig
    ifcfg = run_cmd(["ifconfig", active_interface], timeout=2.0) if active_interface else ""
    ipv4_match = re.search(r'inet\s+(\d+\.\d+\.\d+\.\d+)', ifcfg)
    ipv4_address = ipv4_match.group(1) if ipv4_match else None

    netmask_match = re.search(r'netmask\s+(0x[0-9a-fA-F]+)', ifcfg)
    netmask = netmask_match.group(1) if netmask_match else None

    ipv6_match = re.search(r'inet6\s+([0-9a-fA-F:]+)(?:%[a-zA-Z0-9]+)?\s+prefixlen', ifcfg)
    ipv6_address = ipv6_match.group(1) if ipv6_match else None

    # MAC Address: check ifconfig ether or networksetup
    mac_match = re.search(r'ether\s+([0-9a-fA-F:]{17})', ifcfg)
    mac_address = mac_match.group(1).lower() if mac_match else None

    # Interface Type: check hardware ports
    hw_ports = run_cmd(["networksetup", "-listallhardwareports"], timeout=2.0)
    iface_type = "OTHER"
    ethernet = []
    for block in re.split(r"\n\s*\n", hw_ports):
        device = re.search(r"(?m)^Device:\s*(en\d+)\s*$", block)
        if device is None:
            continue
        name = device.group(1)
        port = re.search(r"(?m)^Hardware Port:\s*(.+)$", block)
        hardware_name = port.group(1).casefold() if port else ""
        is_ethernet = "ethernet" in hardware_name
        if name == active_interface:
            if "wi-fi" in hardware_name or "airport" in hardware_name:
                iface_type = "WIFI"
            elif is_ethernet:
                iface_type = "ETHERNET"
        if is_ethernet:
            reading = ifcfg if name == active_interface else run_cmd(["ifconfig", name], timeout=1.0)
            link = re.search(r"(?m)^\s*status:\s*(active|inactive)\s*$", reading)
            media = re.search(r"(?m)^\s*media:\s*(.+)$", reading)
            ethernet.append({"interface": name, "state": link.group(1) if link else "unknown",
                             "media": media.group(1) if media and link and link.group(1) == "active" else None})

    # 3. DNS Resolvers from scutil --dns
    dns_out = run_cmd(["scutil", "--dns"], timeout=2.0)
    resolvers = list(dict.fromkeys(re.findall(r'nameserver\[\d+\]\s*:\s*(\S+)', dns_out)))

    return {
        "active_interface": active_interface,
        "interface_type": iface_type,
        "ip_address": ipv4_address,
        "ipv6_address": ipv6_address,
        "netmask": netmask,
        "mac_address": mac_address,
        "gateway_ip": gateway_ip,
        "dns_resolvers": resolvers,
        "ethernet": ethernet,
    }


def get_macbook_wifi_telemetry() -> Dict[str, Any]:
    """Extracts genuine Wi-Fi RF telemetry from system_profiler SPAirPortDataType."""
    out = run_cmd(["system_profiler", "SPAirPortDataType"], timeout=5.0)
    cur_net = re.search(r'Current Network Information:\s*\n\s*([^\n:]+):((?:\n\s{14,}[^\n]+)+)', out)
    if not cur_net:
        return {
            "connected": False,
            "ssid": None,
            "bssid": None,
            "bssid_privacy_note": "BSSID restricted by macOS CoreWLAN location privacy",
            "phy_mode": None,
            "channel": None,
            "security": None,
            "rssi_dbm": None,
            "noise_dbm": None,
            "snr_db": None,
            "tx_rate_mbps": None,
            "mcs_index": None,
        }

    device = re.search(r"(?m)^\s+(en\d+):\s*$", out)
    ipconfig = run_cmd(["ipconfig", "getsummary", device.group(1)], timeout=1) if device else ""
    bssid = re.search(r"(?im)^\s*BSSID\s*:\s*((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\s*$", ipconfig)
    ssid = cur_net.group(1).strip()
    if ssid.lower() in {"<redacted>", "<hidden>", "redacted"}:
        ssid = None
    block = cur_net.group(2)

    phy_m = re.search(r'PHY Mode:\s*([^\n]+)', block)
    chan_m = re.search(r'Channel:\s*([^\n]+)', block)
    sec_m = re.search(r'Security:\s*([^\n]+)', block)
    sig_m = re.search(r'Signal / Noise:\s*([-\d]+)\s*dBm\s*/\s*([-\d]+)\s*dBm', block)
    rate_m = re.search(r'Transmit Rate:\s*([^\n]+)', block)
    mcs_m = re.search(r'MCS Index:\s*([^\n]+)', block)

    rssi = int(sig_m.group(1)) if sig_m else None
    noise = int(sig_m.group(2)) if sig_m else None
    snr = (rssi - noise) if (rssi is not None and noise is not None) else None

    tx_rate = None
    if rate_m:
        try:
            tx_rate = float(rate_m.group(1).strip().split()[0])
        except (ValueError, IndexError):
            pass

    mcs = None
    if mcs_m:
        try:
            mcs = int(mcs_m.group(1).strip())
        except (ValueError, IndexError):
            pass

    return {
        "connected": True,
        "ssid": ssid,
        "identity_state": "available" if ssid else "permission_required",
        "bssid": bssid.group(1).lower() if bssid and bssid.group(1) != "00:00:00:00:00:00" else None,
        "bssid_privacy_note": None if bssid else "macOS did not expose the BSSID to this process",
        "phy_mode": phy_m.group(1).strip() if phy_m else None,
        "channel": chan_m.group(1).strip() if chan_m else None,
        "security": sec_m.group(1).strip() if sec_m else None,
        "rssi_dbm": rssi,
        "noise_dbm": noise,
        "snr_db": snr,
        "tx_rate_mbps": tx_rate,
        "mcs_index": mcs,
    }


def get_macbook_netdata_status(url: str = "http://127.0.0.1:19999/api/v1/info") -> Dict[str, Any]:
    """Queries local host Netdata child agent to report telemetry streaming status."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Nawari-MacBook-Monitor/1.0"})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return {
                "available": True,
                "version": data.get("version"),
                "machine_guid": data.get("uid"),
                "hosts_available": data.get("hosts-available", 1),
                "mirrored_hosts": data.get("mirrored_hosts", []),
                "error": None,
            }
    except Exception as e:
        return {
            "available": False,
            "version": None,
            "machine_guid": None,
            "hosts_available": 0,
            "mirrored_hosts": [],
            "error": str(e),
        }


def compute_digital_experience_model(
    wifi_metrics: Optional[Dict[str, Any]] = None,
    gateway_metrics: Optional[Dict[str, Any]] = None,
    dns_metrics: Optional[Dict[str, Any]] = None,
    path_metrics: Optional[Dict[str, Any]] = None,
    app_metrics: Optional[Dict[str, Any]] = None,
    interface_type: str = "WIFI",
    now: Optional[float] = None,
    freshness_threshold_s: float = 300.0,
) -> Dict[str, Any]:
    """Computes a normalized 5-dimension Digital Experience Score.

    Five calibrated dimensions and weights:
    1. Wi-Fi RF Health (20%): RSSI, SNR, Channel noise, TX rate (100% baseline if wired Ethernet).
    2. Gateway Performance (25%): RTT and packet loss to default gateway router.
    3. DNS Performance (20%): Resolver query latency and successful record retrieval.
    4. Network Path Health (20%): Transit path packet loss, latency, and route stability.
    5. Application Performance (15%): HTTP TTFB and synthetic probe availability.

    Rules:
    - Data must have freshness < 300s to count as an active dimension.
    - At least 2 active dimensions are required to compute a composite score.
    - If < 2 active dimensions are present, returns score=None and status='insufficient_telemetry'.
    - Weights of active dimensions are normalized so the composite score is always on a 0-100 scale.
    """
    ts = now or time.time()
    dimensions: Dict[str, Any] = {}
    active_weights_sum = 0.0
    weighted_score_sum = 0.0

    # 1. Wi-Fi RF Health (Weight: 0.20)
    w_rf_weight = 0.20
    if interface_type == "ETHERNET":
        dim_score = 100.0
        dimensions["wifi_rf"] = {
            "name": "Wi-Fi RF Health",
            "weight": w_rf_weight,
            "score": dim_score,
            "status": "healthy",
            "details": "Wired Ethernet interface in use (lossless RF baseline)",
            "active": True,
        }
        active_weights_sum += w_rf_weight
        weighted_score_sum += dim_score * w_rf_weight
    elif wifi_metrics and wifi_metrics.get("connected"):
        rssi = wifi_metrics.get("rssi_dbm")
        snr = wifi_metrics.get("snr_db")
        tx_rate = wifi_metrics.get("tx_rate_mbps")

        subscores = []
        if rssi is not None:
            if rssi >= -60:
                s_rssi = 100.0
            elif rssi >= -70:
                s_rssi = 85.0
            elif rssi >= -80:
                s_rssi = 60.0
            elif rssi >= -85:
                s_rssi = 35.0
            else:
                s_rssi = 15.0
            subscores.append(s_rssi)

        if snr is not None:
            if snr >= 35:
                s_snr = 100.0
            elif snr >= 25:
                s_snr = 85.0
            elif snr >= 15:
                s_snr = 60.0
            else:
                s_snr = 25.0
            subscores.append(s_snr)

        if tx_rate is not None:
            if tx_rate >= 300.0:
                s_tx = 100.0
            elif tx_rate >= 100.0:
                s_tx = 85.0
            elif tx_rate >= 50.0:
                s_tx = 60.0
            else:
                s_tx = 35.0
            subscores.append(s_tx)

        if subscores:
            dim_score = round(sum(subscores) / len(subscores), 1)
            st = "healthy" if dim_score >= 80 else ("degraded" if dim_score >= 50 else "failing")
            dimensions["wifi_rf"] = {
                "name": "Wi-Fi RF Health",
                "weight": w_rf_weight,
                "score": dim_score,
                "status": st,
                "details": f"RSSI: {rssi} dBm, SNR: {snr} dB, Tx Rate: {tx_rate} Mbps",
                "active": True,
            }
            active_weights_sum += w_rf_weight
            weighted_score_sum += dim_score * w_rf_weight
        else:
            dimensions["wifi_rf"] = {"name": "Wi-Fi RF Health", "weight": w_rf_weight, "score": None, "status": "no_data", "active": False}
    else:
        dimensions["wifi_rf"] = {"name": "Wi-Fi RF Health", "weight": w_rf_weight, "score": None, "status": "disconnected", "active": False}

    # 2. Gateway Performance (Weight: 0.25)
    gw_weight = 0.25
    if gateway_metrics and (ts - gateway_metrics.get("tested_at", ts)) <= freshness_threshold_s:
        gw_rtt = gateway_metrics.get("rtt_ms")
        gw_loss = float(gateway_metrics.get("loss_pct", 0.0))
        if gw_loss > 10.0:
            dim_score = 0.0
        else:
            loss_score = max(0.0, 100.0 - (gw_loss * 10.0))
            if gw_rtt is None:
                rtt_score = 50.0
            elif gw_rtt <= 5.0:
                rtt_score = 100.0
            elif gw_rtt <= 15.0:
                rtt_score = 85.0
            elif gw_rtt <= 30.0:
                rtt_score = 60.0
            else:
                rtt_score = max(10.0, 100.0 - (gw_rtt * 2.0))
            dim_score = round(0.5 * loss_score + 0.5 * rtt_score, 1)

        st = "healthy" if dim_score >= 80 else ("degraded" if dim_score >= 50 else "failing")
        dimensions["gateway"] = {
            "name": "Gateway Performance",
            "weight": gw_weight,
            "score": dim_score,
            "status": st,
            "details": f"RTT: {gw_rtt} ms, Loss: {gw_loss}%",
            "active": True,
        }
        active_weights_sum += gw_weight
        weighted_score_sum += dim_score * gw_weight
    else:
        dimensions["gateway"] = {"name": "Gateway Performance", "weight": gw_weight, "score": None, "status": "stale_or_missing", "active": False}

    # 3. DNS Performance (Weight: 0.20)
    dns_weight = 0.20
    if dns_metrics and (ts - dns_metrics.get("tested_at", ts)) <= freshness_threshold_s:
        success = dns_metrics.get("success", False)
        dns_ms = dns_metrics.get("dns_lookup_ms")
        if not success:
            dim_score = 0.0
        elif dns_ms is None:
            dim_score = 50.0
        elif dns_ms <= 15.0:
            dim_score = 100.0
        elif dns_ms <= 40.0:
            dim_score = 85.0
        elif dns_ms <= 100.0:
            dim_score = 60.0
        else:
            dim_score = max(10.0, 100.0 - (dns_ms * 0.5))
        st = "healthy" if dim_score >= 80 else ("degraded" if dim_score >= 50 else "failing")
        dimensions["dns"] = {
            "name": "DNS Performance",
            "weight": dns_weight,
            "score": dim_score,
            "status": st,
            "details": f"Lookup latency: {dns_ms} ms, Success: {success}",
            "active": True,
        }
        active_weights_sum += dns_weight
        weighted_score_sum += dim_score * dns_weight
    else:
        dimensions["dns"] = {"name": "DNS Performance", "weight": dns_weight, "score": None, "status": "stale_or_missing", "active": False}

    # 4. Network Path Health (Weight: 0.20)
    path_weight = 0.20
    if path_metrics and (ts - path_metrics.get("tested_at", ts)) <= freshness_threshold_s:
        p_rtt = path_metrics.get("rtt_ms")
        p_loss = float(path_metrics.get("loss_pct", 0.0))
        p_reached = path_metrics.get("destination_reached", True)

        if not p_reached and p_loss >= 50.0:
            dim_score = 0.0
        else:
            loss_score = max(0.0, 100.0 - (p_loss * 3.5))
            if p_rtt is None:
                rtt_score = 50.0
            elif p_rtt <= 30.0:
                rtt_score = 100.0
            elif p_rtt <= 60.0:
                rtt_score = 85.0
            elif p_rtt <= 120.0:
                rtt_score = 60.0
            else:
                rtt_score = max(10.0, 100.0 - (p_rtt * 0.4))
            dim_score = round(0.6 * loss_score + 0.4 * rtt_score, 1)

        st = "healthy" if dim_score >= 80 else ("degraded" if dim_score >= 50 else "failing")
        dimensions["path"] = {
            "name": "Network Path Health",
            "weight": path_weight,
            "score": dim_score,
            "status": st,
            "details": f"Path RTT: {p_rtt} ms, Loss: {p_loss}%, Reached: {p_reached}",
            "active": True,
        }
        active_weights_sum += path_weight
        weighted_score_sum += dim_score * path_weight
    else:
        dimensions["path"] = {"name": "Network Path Health", "weight": path_weight, "score": None, "status": "stale_or_missing", "active": False}

    # 5. Application Performance (Weight: 0.15)
    app_weight = 0.15
    if app_metrics and (ts - app_metrics.get("tested_at", ts)) <= freshness_threshold_s:
        app_success = app_metrics.get("success", app_metrics.get("available", False))
        ttfb = app_metrics.get("ttfb_ms")
        http_st = app_metrics.get("http_status", 200)

        if not app_success or (http_st and http_st >= 500):
            dim_score = 10.0
        elif http_st and http_st >= 400:
            dim_score = 40.0
        elif ttfb is None:
            dim_score = 70.0
        elif ttfb <= 150.0:
            dim_score = 100.0
        elif ttfb <= 350.0:
            dim_score = 85.0
        elif ttfb <= 750.0:
            dim_score = 60.0
        else:
            dim_score = max(20.0, 100.0 - (ttfb * 0.08))
        st = "healthy" if dim_score >= 80 else ("degraded" if dim_score >= 50 else "failing")
        dimensions["application"] = {
            "name": "Application Performance",
            "weight": app_weight,
            "score": dim_score,
            "status": st,
            "details": f"TTFB: {ttfb} ms, HTTP Status: {http_st}",
            "active": True,
        }
        active_weights_sum += app_weight
        weighted_score_sum += dim_score * app_weight
    else:
        dimensions["application"] = {"name": "Application Performance", "weight": app_weight, "score": None, "status": "stale_or_missing", "active": False}

    active_count = sum(1 for d in dimensions.values() if d.get("active"))
    if active_count < 2 or active_weights_sum <= 0.0:
        return {
            "composite_score": None,
            "status": "insufficient_telemetry",
            "active_dimension_count": active_count,
            "dimensions": dimensions,
            "evaluated_at": ts,
        }

    composite = round(weighted_score_sum / active_weights_sum)
    composite = max(0, min(100, int(composite)))
    overall_status = "healthy" if composite >= 85 else ("degraded" if composite >= 60 else "failing")

    return {
        "composite_score": composite,
        "status": overall_status,
        "active_dimension_count": active_count,
        "dimensions": dimensions,
        "evaluated_at": ts,
    }


def compute_experience_score(rtt_ms: Optional[float], loss_pct: float, rssi_dbm: Optional[int]) -> int:
    """Computes a normalized 0-100 Digital Experience Score based on real loss, latency, and Wi-Fi RF quality."""
    score = 100.0

    # Packet loss penalty (up to 70 pts)
    if loss_pct > 0.0:
        score -= min(70.0, loss_pct * 3.5)

    # Latency penalty (up to 20 pts)
    if rtt_ms is not None:
        if rtt_ms > 100.0:
            score -= min(20.0, (rtt_ms - 100.0) * 0.2)
        elif rtt_ms > 40.0:
            score -= (rtt_ms - 40.0) * 0.15

    # Wi-Fi RSSI penalty (up to 25 pts)
    if rssi_dbm is not None:
        if rssi_dbm < -80:
            score -= 25.0
        elif rssi_dbm < -72:
            score -= 10.0
        elif rssi_dbm < -65:
            score -= 3.0

    return max(0, min(100, int(round(score))))


class MacBookExperienceManager:
    """Manages MacBook registration, real-time context extraction, path tracing, and experience telemetry."""

    def __init__(self, store):
        self.store = store

    def reconcile_macbook(self, tenant: str = "default") -> Dict[str, Any]:
        """Collects native MacBook properties and reconciles the host into Nawari canonical endpoint registry."""
        contracts.identifier(tenant)
        hw = get_macbook_hardware_info()
        net = get_macbook_network_context()
        wifi = get_macbook_wifi_telemetry()
        nd = get_macbook_netdata_status()

        if nd.get("machine_guid"):
            source_sys = "netdata_guid"
            source_id = nd["machine_guid"]
        else:
            source_sys = "nawari_agent_id"
            source_id = hw.get("chassis_uuid") or hw["hostname"]
        now = self.store.clock()

        # Build interface observation
        iface_obs = []
        if net.get("ip_address"):
            iface_obs.append(
                identity.NetworkInterfaceObservation(
                    interface_name=net.get("active_interface") or "en0",
                    interface_type=net.get("interface_type") or "WIFI",
                    ip_address=net["ip_address"],
                    mac_address=net.get("mac_address"),
                    subnet_mask=net.get("netmask"),
                    gateway_ip=net.get("gateway_ip"),
                    ssid=wifi.get("ssid"),
                    bssid=wifi.get("bssid") if wifi.get("bssid") and wifi["bssid"] != "unavailable" else None,
                )
            )

        obs = identity.EndpointObservation(
            tenant=tenant,
            hostname=hw["hostname"],
            source_system=source_sys,
            source_identifier=source_id,
            device_kind="laptop",
            os_family=hw["os_name"],
            os_version=hw["os_version"],
            site_id=os.getenv("NAWARI_LOCAL_ENDPOINT_SITE", "external-development"),
            routing_domain_id="default",
            trust_level=identity.TRUST_LEVEL_ENROLLMENT,
            authoritative=True,
            hardware=identity.DeviceHardwareIdentity(
                serial_number=hw.get("serial_number"),
                chassis_uuid=hw.get("chassis_uuid"),
                mac_address=net.get("mac_address"),
            ),
            interfaces=iface_obs,
            observed_at=now,
        )

        recon_res = self.store.reconcile_endpoint(obs)
        endpoint_id = recon_res.endpoint_id

        # Update metadata tags / notes if needed
        return {
            "endpoint_id": endpoint_id,
            "status": recon_res.status,
            "details": recon_res.details,
            "hostname": hw["hostname"],
            "model": hw["model"],
            "os_version": hw["os_version"],
            "active_interface": net["active_interface"],
            "ip_address": net["ip_address"],
            "gateway_ip": net["gateway_ip"],
            "dns_resolvers": net["dns_resolvers"],
            "wifi": wifi,
            "netdata": nd,
        }

    def get_macbook_network_summary(self, tenant: str, endpoint_id: str) -> Dict[str, Any]:
        """Returns comprehensive real-time network context for the MacBook endpoint."""
        hw = get_macbook_hardware_info()
        net = get_macbook_network_context()
        wifi = get_macbook_wifi_telemetry()
        nd = get_macbook_netdata_status()

        return {
            "tenant": tenant,
            "endpoint_id": endpoint_id,
            "hostname": hw["hostname"],
            "model": hw["model"],
            "os_name": hw["os_name"],
            "os_version": hw["os_version"],
            "hardware_uuid": hw["chassis_uuid"],
            "serial_number": hw["serial_number"],
            "network": net,
            "wifi": wifi,
            "netdata": nd,
            "observed_at": self.store.clock(),
        }

    def execute_path_probe(self, tenant, endpoint_id, target=None):
        """Request only a preconfigured external path check for this endpoint."""
        from urllib.parse import urlsplit
        with self.store.db.transaction() as session:
            rows = session.all("SELECT b.test_id,d.target FROM external_check_bindings b "
                              "JOIN test_definitions d ON d.tenant=b.tenant AND d.test_id=b.test_id "
                              "WHERE b.tenant=? AND b.location_id=? AND d.test_type='path' AND d.enabled=TRUE",
                               (tenant,endpoint_id))
        row = next((row for row in rows if target is None or target in {row['target'],urlsplit(row['target']).hostname}),None)
        if not row:
            raise ValueError("zabbix_endpoint_path_check_not_configured")
        return self.store.execute_synthetic_test(tenant, row["test_id"])

    def get_experience_overview(self, tenant: str, endpoint_id: str) -> Dict[str, Any]:
        """Aggregates endpoint health, Wi-Fi telemetry, latest path probe, and calculates 5-Dimension Experience Score."""
        net_summary = self.get_macbook_network_summary(tenant, endpoint_id)
        wifi = net_summary["wifi"]
        net = net_summary["network"]
        now = self.store.clock()

        latest_runs = self.store.get_endpoint_path_history(tenant, endpoint_id, limit=1)["runs"]
        latest_run = latest_runs[0] if latest_runs else None
        path_raw = latest_run["raw_metrics"] if latest_run else {}
        dest = path_raw.get("resolved_target_ip")

        assurance = self.store.endpoint_assurance(tenant, endpoint_id)
        recent_tests = assurance["tests"] if assurance else []
        latest_service = recent_tests[0] if recent_tests else None
        dns_metrics = None
        if latest_service:
            phase = latest_service["payload"].get("phases", {}).get("dns", {})
            if phase.get("state") in {"performed", "failed"}:
                dns_metrics = {"success": phase["state"] == "performed", "dns_lookup_ms": phase.get("duration_ms"),
                               "tested_at": latest_service["observed_at"]}

        echo = latest_service["payload"].get("icmp", {}) if latest_service else {}
        path_metrics = None
        if echo.get("loss_pct") is not None:
            path_metrics = {"rtt_ms": echo.get("rtt_ms"), "loss_pct": echo["loss_pct"],
                            "destination_reached": bool(echo.get("received")), "tested_at": latest_service["observed_at"]}

        # Direct operating status based on Netdata agent reporting state and probe freshness
        operating_status = "connected" if net_summary.get("netdata", {}).get("available") else "stale"
        if not wifi.get("connected") and net.get("interface_type") != "ETHERNET":
            operating_status = "degraded"

        return {
            "tenant": tenant,
            "endpoint_id": endpoint_id,
            "hostname": net_summary["hostname"],
            "status": operating_status,
            "operating_state": operating_status,
            "experience_score": None,  # Retired: All calculated health scores removed
            "network_context": net,
            "wifi_metrics": wifi,
            "gateway_metrics": {
                "gateway_ip": net.get("gateway_ip"),
                "rtt_ms": path_metrics.get("rtt_ms") if path_metrics else None,
                "loss_pct": path_metrics.get("loss_pct") if path_metrics else None,
                "reachable": path_metrics.get("destination_reached") if path_metrics else None,
                "tested_at": path_metrics.get("tested_at") if path_metrics else now,
            },
            "dns_metrics": dns_metrics,
            "service_metrics": None,
            "http_metrics": None,
            "latest_path_test": {
                "target": dest,
                "rtt_ms": latest_run.get("rtt_ms") if latest_run else None,
                "packet_loss_pct": None,
                "status": latest_run.get("status") if latest_run else "unknown",
                "tested_at": latest_run.get("scheduled_at") if latest_run else None,
            },
            "netdata_agent": net_summary["netdata"],
            "generated_at": now,
        }

    def compare_path_runs(self, tenant: str, run_a_id: str, run_b_id: str) -> Dict[str, Any]:
        """Compares two historical path runs hop-by-hop and evaluates topology and latency shifts."""
        run_a = self.store.synthetic_engine.get_run_details(tenant, run_a_id)
        run_b = self.store.synthetic_engine.get_run_details(tenant, run_b_id)

        if not run_a or not run_b or run_a["agent_id"] != run_b["agent_id"]:
            raise ValueError("one_or_both_runs_not_found")

        hops_a = {h["hop_position"]: h for h in run_a.get("path_hops", [])}
        hops_b = {h["hop_position"]: h for h in run_b.get("path_hops", [])}

        all_positions = sorted(set(hops_a.keys()) | set(hops_b.keys()))
        hop_diffs = []
        path_diverged = False
        max_latency_delta = 0.0

        for pos in all_positions:
            ha = hops_a.get(pos)
            hb = hops_b.get(pos)

            ip_a = ha.get("hop_ip") if ha else None
            ip_b = hb.get("hop_ip") if hb else None
            rtt_a = ha.get("rtt_ms") if ha else None
            rtt_b = hb.get("rtt_ms") if hb else None

            delta_ms = None
            if ip_a and ip_a == ip_b and rtt_a is not None and rtt_b is not None:
                delta_ms = round(rtt_b - rtt_a, 2)
                if abs(delta_ms) > max_latency_delta:
                    max_latency_delta = abs(delta_ms)

            ip_changed = ip_a != ip_b
            if ip_changed:
                path_diverged = True

            hop_diffs.append({
                "hop_position": pos,
                "hop_ip_a": ip_a,
                "hop_ip_b": ip_b,
                "rtt_ms_a": rtt_a,
                "rtt_ms_b": rtt_b,
                "delta_ms": delta_ms,
                "ip_changed": ip_changed,
                "responded_a": ha.get("responded", False) if ha else False,
                "responded_b": hb.get("responded", False) if hb else False,
            })

        loss_a = (run_a.get("result") or {}).get("packet_loss_pct")
        loss_b = (run_b.get("result") or {}).get("packet_loss_pct")

        return {
            "tenant": tenant,
            "run_a": {
                "run_id": run_a_id,
                "scheduled_at": run_a["scheduled_at"],
                "target": run_a.get("test_id"),
                "rtt_ms": run_a.get("result", {}).get("rtt_ms") if run_a.get("result") else None,
                "packet_loss_pct": loss_a,
                "hop_count": len(hops_a),
            },
            "run_b": {
                "run_id": run_b_id,
                "scheduled_at": run_b["scheduled_at"],
                "target": run_b.get("test_id"),
                "rtt_ms": run_b.get("result", {}).get("rtt_ms") if run_b.get("result") else None,
                "packet_loss_pct": loss_b,
                "hop_count": len(hops_b),
            },
            "path_diverged": path_diverged,
            "max_latency_delta_ms": max_latency_delta,
            "loss_delta_pct": round(loss_b - loss_a, 2) if loss_a is not None and loss_b is not None else None,
            "hop_comparisons": hop_diffs,
        }
