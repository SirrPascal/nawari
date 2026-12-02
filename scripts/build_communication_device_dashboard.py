#!/usr/bin/env python3
"""Build the reusable Communication device dashboard from canonical profiles."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
PROFILE_PATH = ROOT / "communication-observability/config/communication-device-profiles.json"
OUTPUT = ROOT / "docker/grafana/dashboards/voice_and_communications/communication_device_details.json"
OVERVIEW = ROOT / "docker/grafana/dashboards/voice_and_communications/nawari_communication_overview.json"
DATASOURCE = {"type": "alexanderzobnin-zabbix-datasource", "uid": "PA67C5EADE9207728"}
GROUP_FILTER = "/Avaya Infrastructure|Voice Infrastructure|Voice \\/ Session Border Controllers/"
HOST_FILTER = "/^${device:regex}$/"


NAVIGATION = [
    ("Overview", "/d/nawari-comm-overview"),
    ("Topology", "/d/nawari-network-topology"),
    ("Incidents", "/d/nawari-net-incident"),
    ("Devices", "/d/nawari-avaya-fleet-overview"),
    ("Telecommunications", "/d/nawari-cm-ha-ops"),
    ("Troubleshooting", "/d/nawari-voice-intelligence"),
    ("Capability", "/d/nawari-avaya-capability-live"),
]
NAVIGATION_UIDS = {
    "nawari-comm-overview",
    "nawari-network-topology",
    "nawari-net-incident",
    "nawari-avaya-fleet-overview",
    "nawari-communication-device-details",
    "nawari-interface-health",
    "nawari-cm-ha-ops",
    "nawari-voice-service-assurance",
    "nawari-voice-intelligence",
    "nawari-sw-cisco-logs",
    "nawari-net-coverage",
    "nawari-avaya-capability-live",
}


def target(item_filter: str) -> dict:
    return {
        "datasource": DATASOURCE,
        "group": {"filter": GROUP_FILTER},
        "host": {"filter": HOST_FILTER},
        "application": {"filter": ""},
        "item": {"filter": item_filter},
        "options": {
            "showDisabledItems": False,
            "disableDataAlignment": True,
            "useZabbixValueMapping": False,
            "useTrends": "default",
        },
        "mode": 0,
        "refId": "A",
        "resultFormat": "time_series",
    }


def panel(
    panel_id: int,
    title: str,
    panel_type: str,
    grid: tuple[int, int, int, int],
    item_filter: str | None = None,
    *,
    unit: str = "none",
    current: bool = False,
    description: str,
) -> dict:
    x, y, w, h = grid
    model = {
        "id": panel_id,
        "title": title,
        "type": panel_type,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "description": description,
        "datasource": DATASOURCE,
        "targets": [target(item_filter)] if item_filter else [],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "noValue": "No recent sample" if current else "No sample in range",
                "color": {"mode": "palette-classic-by-name"},
                "custom": {"spanNulls": False} if panel_type == "timeseries" else {},
                "links": [],
            },
            "overrides": [],
        },
        "options": {},
    }
    if current:
        model["timeFrom"] = "5m"
        model["hideTimeOverride"] = True
        if panel_type == "timeseries":
            model["options"] = {
                "legend": {
                    "displayMode": "list",
                    "placement": "bottom",
                    "showLegend": True,
                },
                "tooltip": {"mode": "multi"},
            }
            model["fieldConfig"]["defaults"]["displayName"] = (
                "${__field.labels.host} | ${__field.labels.item}"
            )
        elif panel_type == "gauge":
            model["options"] = {
                "orientation": "auto",
                "showThresholdLabels": False,
                "showThresholdMarkers": False,
                "reduceOptions": {
                    "calcs": ["lastNotNull"],
                    "fields": "",
                    "values": False,
                },
            }
        else:
            model["options"] = {
                "reduceOptions": {
                    "calcs": ["lastNotNull"],
                    "fields": "",
                    "values": False,
                },
                "colorMode": "value",
                "graphMode": "none",
                "textMode": "auto",
            }
    elif panel_type == "timeseries":
        model["options"] = {
            "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
            "tooltip": {"mode": "multi"},
        }
        model["fieldConfig"]["defaults"]["displayName"] = (
            "${__field.labels.host} | ${__field.labels.item}"
        )
    return model


def links() -> list[dict]:
    return [
        {
            "asDropdown": False,
            "icon": "dashboard",
            "includeVars": True,
            "keepTime": True,
            "tags": [],
            "targetBlank": False,
            "title": title,
            "type": "link",
            "url": url,
        }
        for title, url in NAVIGATION
    ]


def build_dashboard(profiles: dict) -> dict:
    devices = profiles["devices"]
    options = [
        {
            "selected": index == 0,
            "text": device["display_name"],
            "value": device["zabbix_host"],
        }
        for index, device in enumerate(devices)
    ]
    variable = {
        "name": "device",
        "label": "Device",
        "type": "custom",
        "query": ",".join(f"{item['text']} : {item['value']}" for item in options),
        "current": options[0],
        "options": options,
        "includeAll": False,
        "multi": False,
        "hide": 0,
        "skipUrlSync": False,
    }
    availability = "/^(ICMP ping|SBCE Appliance Reachability|VIP Fast Reachability.*)$/"
    management = "/(HTTPS.*(Availability|Reachability)|Management Interface Reachability)/"
    cpu = "/^(Appliance CPU utilization|.* Host CPU Utilization)$/"
    memory = "/^(Appliance memory utilization|.* Active Memory Utilization)$/"
    uptime = "/(System uptime|System Uptime|Host Uptime)$/"
    interfaces = "/(Interface .* (Inbound|Outbound) Traffic|Interface .*: Bits (received|sent))/"
    packet_loss = "/^(ICMP packet loss|VIP Fast Packet Loss.*)$/"
    interface_errors = "/^Interface .*: (Inbound|Outbound) errors$/"
    interface_discards = "/^Interface .*: (Inbound|Outbound) packets discarded$/"
    telecom_state = "/^(SIP Entity State.*|SIP (TCP|TLS) Service Availability.*|Synthetic SIP OPTIONS Probe Status|Gateway CM Registration State|H.323 TCP Service Availability.*)$/"
    ha_role = "/.* Server Operational Role$/"
    filesystem_percent = "/^Appliance root filesystem space utilization$/"
    filesystem_used = "/Root Filesystem Used Space$/"

    coverage_lines = [
        f"| {d['display_name']} | {d['device_type']} | "
        f"[Open selected device](/d/nawari-communication-device-details/view?"
        f"${{__url_time_range}}&var-device={quote(d['zabbix_host'], safe='')}) |"
        for d in devices
    ]
    coverage = "\n".join(
        [
            "### Monitoring capability",
            "[Open the refreshed Avaya capability dashboard](/d/nawari-avaya-capability-live/view?${__url_time_range}). It displays the latest successful collection time, failures, freshness, coverage, and qualification for all 14 entities.",
            "This list is navigation only. Use the timestamped live view for collection state; missing measurements remain missing.",
            "| Device | Type | Detail |",
            "| --- | --- | --- |",
            *coverage_lines,
        ]
    )

    panels = [
        {
            "id": 1,
            "title": "",
            "type": "text",
            "gridPos": {"x": 0, "y": 0, "w": 24, "h": 3},
            "options": {
                "mode": "markdown",
                "content": "# ${device:text}\nDevice health, resources, interfaces, incidents, and monitoring coverage. Time and device context are preserved by dashboard links.",
            },
            "transparent": True,
        },
        panel(2, "${device:text} · ICMP reachability", "stat", (0, 3, 6, 4), availability, current=True, description="Latest ICMP observation from Zabbix. ICMP is distinct from management, SNMP, SIP, and functional service health."),
        panel(3, "${device:text} · Management HTTPS", "stat", (6, 3, 6, 4), management, current=True, description="Latest verified HTTPS management observation. No sample does not mean the device is down."),
        panel(4, "${device:text} · Uptime", "timeseries", (12, 3, 6, 4), uptime, unit="s", description="Timestamped device uptime observations where the selected device exposes a supported uptime item."),
        panel(5, "${device:text} · CPU", "timeseries", (0, 7, 6, 5), cpu, unit="percent", current=True, description="Recent verified CPU utilization. Unsupported or stale telemetry remains No recent sample. Open the resource dashboard for the capability-specific gauge."),
        panel(6, "${device:text} · RAM", "timeseries", (6, 7, 6, 5), memory, unit="percent", current=True, description="Recent verified active-memory utilization. Unsupported or stale telemetry remains No recent sample. Open the resource dashboard for the capability-specific gauge."),
        panel(7, "${device:text} · CPU history", "timeseries", (0, 12, 12, 8), cpu, unit="percent", description="Historical CPU utilization for only the selected device and dashboard time range."),
        panel(8, "${device:text} · RAM history", "timeseries", (12, 12, 12, 8), memory, unit="percent", description="Historical memory utilization for only the selected device and dashboard time range."),
        panel(9, "${device:text} · Interface traffic", "timeseries", (0, 20, 24, 8), interfaces, unit="bps", description="Verified inbound and outbound interface rates for only the selected device. Missing interface telemetry remains an explicit gap."),
        panel(12, "${device:text} · Availability history", "timeseries", (0, 28, 12, 6), availability, description="Timestamped ICMP or equivalent device-reachability observations for only the selected device. Management and functional service availability remain separate."),
        panel(13, "${device:text} · Packet loss", "timeseries", (12, 28, 12, 6), packet_loss, unit="percent", description="Timestamped ICMP packet-loss evidence where configured. This is network reachability evidence, not RTP media quality."),
        panel(14, "${device:text} · Interface errors", "timeseries", (0, 34, 12, 6), interface_errors, unit="ops", description="Verified inbound and outbound interface error rates for the selected device."),
        panel(15, "${device:text} · Interface discards", "timeseries", (12, 34, 12, 6), interface_discards, unit="pps", description="Verified inbound and outbound interface discard rates for the selected device."),
        panel(16, "${device:text} · Telecommunications state", "timeseries", (0, 40, 8, 4), telecom_state, description="Timestamped SIP, H.323, registration, or entity state where the selected profile exposes it. Missing evidence remains missing."),
        panel(17, "${device:text} · HA role", "timeseries", (8, 40, 8, 4), ha_role, description="Timestamped Communication Manager operational role. This is not inferred from reachability."),
        panel(18, "${device:text} · Root filesystem", "timeseries", (16, 40, 8, 4), filesystem_percent, unit="percent", current=True, description="Recent appliance root-filesystem utilization percentage where available. Missing telemetry remains No recent sample."),
        panel(19, "${device:text} · Root filesystem used", "timeseries", (0, 44, 24, 6), filesystem_used, unit="bytes", description="Timestamped root-filesystem used bytes for supported application hosts."),
        {
            "id": 10,
            "title": "${device:text} · Active incidents",
            "type": "alexanderzobnin-zabbix-triggers-panel",
            "gridPos": {"x": 0, "y": 50, "w": 24, "h": 8},
            "description": "Current Zabbix problems scoped to the selected device. This panel does not infer service health from ICMP alone.",
            "datasource": DATASOURCE,
            "targets": [
                {
                    "datasource": DATASOURCE,
                    "group": {"filter": GROUP_FILTER},
                    "host": {"filter": HOST_FILTER},
                    "application": {"filter": ""},
                    "options": {"acknowledged": 2, "hosts": True, "minSeverity": 0, "useTimeRange": False},
                    "queryType": "5",
                    "refId": "A",
                    "resultFormat": "problems",
                }
            ],
            "options": {"showActions": False, "showProblems": "problems", "showTags": True},
            "fieldConfig": {"defaults": {"noValue": "No active incident evidence"}, "overrides": []},
        },
        {
            "id": 11,
            "title": "Monitoring coverage and known gaps",
            "type": "text",
            "gridPos": {"x": 0, "y": 58, "w": 24, "h": 13},
            "options": {"mode": "markdown", "content": coverage},
        },
    ]
    resource_url = (
        "/d/nawari-avaya-resources/view?${__url_time_range}&var-device=${device}"
    )
    for resource_panel in (panels[4], panels[5], panels[6], panels[7]):
        resource_panel["fieldConfig"]["defaults"]["links"] = [
            {
                "title": "Open CPU and RAM gauges",
                "url": resource_url,
                "targetBlank": False,
            }
        ]

    return {
        "annotations": {"list": []},
        "editable": True,
        "fiscalYearStartMonth": 0,
        "graphTooltip": 1,
        "id": None,
        "links": links(),
        "panels": panels,
        "refresh": "1m",
        "schemaVersion": 40,
        "tags": ["nawari", "communication", "device-details", "phase-c"],
        "templating": {"list": [variable]},
        "time": {"from": "now-6h", "to": "now"},
        "timezone": "browser",
        "title": "Communication | Individual Device Details",
        "uid": "nawari-communication-device-details",
        "version": 1,
    }


def update_overview(profiles: dict) -> None:
    dashboard = json.loads(OVERVIEW.read_text())
    retained = [
        link
        for link in dashboard.get("links", [])
        if not link.get("url", "").startswith("/d/nawari-sbce-")
        and link.get("title") not in {device["display_name"] for device in profiles["devices"]}
    ]
    device_links = []
    for device in profiles["devices"]:
        device_links.append(
            {
                "asDropdown": False,
                "icon": "dashboard",
                "includeVars": True,
                "keepTime": True,
                "tags": [],
                "targetBlank": False,
                "title": device["display_name"],
                "tooltip": f"Open isolated monitoring for {device['display_name']}",
                "type": "link",
                "url": "/d/nawari-communication-device-details/details?var-device="
                + quote(device["zabbix_host"], safe=""),
            }
        )
    dashboard["links"] = retained + device_links
    OVERVIEW.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False) + "\n")


def update_navigation() -> None:
    navigation_titles = {title for title, _ in NAVIGATION}
    for path in (ROOT / "docker/grafana/dashboards").rglob("*.json"):
        dashboard = json.loads(path.read_text())
        if dashboard.get("uid") not in NAVIGATION_UIDS:
            continue
        retained = [
            link
            for link in dashboard.get("links", [])
            if link.get("title") not in navigation_titles
        ]
        dashboard["links"] = links() + retained
        path.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False) + "\n")


def main() -> None:
    profiles = json.loads(PROFILE_PATH.read_text())
    OUTPUT.write_text(json.dumps(build_dashboard(profiles), indent=2, ensure_ascii=False) + "\n")
    update_overview(profiles)
    update_navigation()


if __name__ == "__main__":
    main()
