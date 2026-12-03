import json
from pathlib import Path
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_ROOT = ROOT / "docker/grafana/dashboards"
VOICE_ROOT = DASHBOARD_ROOT / "voice_and_communications"
PROFILE_PATH = ROOT / "communication-observability/config/communication-device-profiles.json"


def load_dashboard(uid: str) -> dict:
    for path in DASHBOARD_ROOT.rglob("*.json"):
        dashboard = json.loads(path.read_text())
        if dashboard.get("uid") == uid:
            return dashboard
    raise AssertionError(f"dashboard {uid} not found")


def test_reusable_device_details_covers_all_14_canonical_devices() -> None:
    profiles = json.loads(PROFILE_PATH.read_text())
    devices = profiles["devices"]
    assert len(devices) == 14
    assert len({device["display_name"] for device in devices}) == 14
    assert len({device["ip"] for device in devices}) == 14
    assert all(device["ip"] in device["display_name"] for device in devices)
    assert all("coverage" not in device for device in devices)
    assert {device["monitoring_configuration"] for device in devices} <= {
        "configured",
        "partial",
        "not_configured",
    }

    dashboard = load_dashboard("nawari-communication-device-details")
    variable, = [
        item for item in dashboard["templating"]["list"] if item["name"] == "device"
    ]
    assert variable["type"] == "custom"
    assert len(variable["options"]) == 14
    assert {option["text"] for option in variable["options"]} == {
        device["display_name"] for device in devices
    }
    assert {option["value"] for option in variable["options"]} == {
        device["zabbix_host"] for device in devices
    }
    coverage_panel, = [panel for panel in dashboard["panels"] if panel["id"] == 11]
    content = coverage_panel["options"]["content"]
    assert "nawari-avaya-capability-live" in content
    assert "| Device | Type | Detail |" in content
    assert "Configured capabilities | Configuration" not in content


def test_device_details_queries_only_the_selected_device_and_preserves_missing_data() -> None:
    dashboard = load_dashboard("nawari-communication-device-details")
    targets = [target for panel in dashboard["panels"] for target in panel.get("targets", [])]
    assert targets
    assert {target["host"]["filter"] for target in targets} == {
        "/^${device:regex}$/"
    }
    assert all(
        target.get("resultFormat") == "time_series"
        for target in targets
        if target.get("queryType") != "5"
    )

    resource_panels = [
        panel for panel in dashboard["panels"] if panel["id"] in (5, 6)
    ]
    assert {panel["title"] for panel in resource_panels} == {
        "${device:text} · CPU",
        "${device:text} · RAM",
    }
    for resource_panel in resource_panels:
        assert resource_panel["type"] == "timeseries"
        defaults = resource_panel["fieldConfig"]["defaults"]
        assert defaults["unit"] == "percent"
        assert defaults["noValue"] == "No recent sample"
        assert resource_panel["timeFrom"] == "5m"
        link, = defaults["links"]
        assert link["url"].startswith("/d/nawari-avaya-resources/")
        assert "${__url_time_range}" in link["url"]
        assert "var-device=${device}" in link["url"]
        assert any(
            panel["type"] == "timeseries"
            and panel["id"] in (7, 8)
            and panel["targets"] == resource_panel["targets"]
            for panel in dashboard["panels"]
        )

    capability_dashboard = load_dashboard("nawari-avaya-resources")
    gauges = [
        panel for panel in capability_dashboard["panels"]
        if panel["type"] == "gauge"
    ]
    assert {panel["title"] for panel in gauges} >= {
        "CPU Utilization",
        "RAM Utilization",
    }

    reachability, = [panel for panel in dashboard["panels"] if panel["id"] == 2]
    assert "VIP Fast Reachability.*" in reachability["targets"][0]["item"]["filter"]

    titles = {panel["title"] for panel in dashboard["panels"]}
    for suffix in (
        "Availability history",
        "Packet loss",
        "Interface errors",
        "Interface discards",
        "Telecommunications state",
        "HA role",
        "Root filesystem",
        "Root filesystem used",
    ):
        assert f"${{device:text}} · {suffix}" in titles

    interface_traffic, = [panel for panel in dashboard["panels"] if panel["id"] == 9]
    assert "Interface .*: Bits" in interface_traffic["targets"][0]["item"]["filter"]
    for panel_id in (4, 5, 6, 16, 17, 18):
        panel, = [item for item in dashboard["panels"] if item["id"] == panel_id]
        assert panel["type"] == "timeseries"


def test_all_14_device_links_open_the_reusable_context_with_time_and_variables() -> None:
    profiles = json.loads(PROFILE_PATH.read_text())["devices"]
    overview = load_dashboard("nawari-comm-overview")
    links = {link["title"]: link for link in overview["links"]}

    for device in profiles:
        link = links[device["display_name"]]
        assert link["url"].startswith(
            "/d/nawari-communication-device-details/details?var-device="
        )
        assert device["zabbix_host"] in unquote(link["url"])
        assert link["keepTime"] is True
        assert link["includeVars"] is True


def test_deprecated_per_sbce_dashboard_copies_are_removed() -> None:
    assert not (VOICE_ROOT / "sbce-10864.json").exists()
    assert not (VOICE_ROOT / "sbce-11037.json").exists()


def test_investigation_dashboards_share_context_preserving_navigation() -> None:
    required = {
        "Overview",
        "Topology",
        "Incidents",
        "Devices",
        "Telecommunications",
        "Troubleshooting",
    }
    for uid in (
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
    ):
        dashboard = load_dashboard(uid)
        navigation = {
            link["title"]: link
            for link in dashboard.get("links", [])
            if link.get("title") in required
        }
        assert set(navigation) == required, uid
        assert all(link["keepTime"] for link in navigation.values()), uid
        assert all(link["includeVars"] for link in navigation.values()), uid
