"""SBCE drill-down links reach the selected device in a served dashboard."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse


DASHBOARDS = (
    Path(__file__).resolve().parents[3] / "docker/grafana/dashboards/voice_and_communications"
)
SBCE = DASHBOARDS / "avaya_sbce_operational_health.json"
DETAIL = DASHBOARDS / "communication_device_details.json"


def test_sbce_drilldowns_resolve_to_existing_device_details():
    sbce = json.loads(SBCE.read_text())
    detail = json.loads(DETAIL.read_text())
    device_values = {entry["value"] for entry in detail["templating"]["list"][0]["options"]}
    expected = {
        "11037": "Hdq-AVSBC-10.2.156.131-SBC",
        "10864": "SIPAVSBCE2-10.2.156.132-SBC",
    }

    links = [
        link
        for panel in sbce["panels"]
        for link in panel.get("fieldConfig", {}).get("defaults", {}).get("links", [])
        if link.get("title", "").startswith("Open ")
    ]
    assert len(links) == 9, "SBCE panels need all nine device-specific drill-downs"
    for link in links:
        url = urlparse(link["url"])
        params = parse_qs(url.query)
        assert url.path.startswith(f"/d/{detail['uid']}/")
        assert params["var-device"][0] in device_values
        assert (
            params["var-device"][0]
            == expected["11037" if "Hdq-AVSBC" in link["title"] else "10864"]
        )
        assert params["from"] == ["${__from}"]
        assert params["to"] == ["${__to}"]
