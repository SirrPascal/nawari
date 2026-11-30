import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "docker/grafana/dashboards/voice_and_communications"


def test_sbce_current_checks_share_compact_rows_with_neutral_missing_state():
    model = json.loads((ROOT / "avaya_sbce_operational_health.json").read_text())
    panels = {p["id"]: p for p in model["panels"]}
    for ids in ((11, 3, 4, 20), (12, 14, 13, 15)):
        cells = [panels[i]["gridPos"] for i in ids]
        assert {g["w"] for g in cells} == {6}
        assert len({g["y"] for g in cells}) == 1
    assert panels[11]["options"]["colorMode"] == "none"


def test_device_details_match_selected_identity_and_capabilities():
    source = json.loads((ROOT / "avaya_sbce_operational_health.json").read_text())
    for hostid, host, resources in [(11037, "Hdq-AVSBC-10.2.156.131-SBC", False),
                                    (10864, "SIPAVSBCE2-10.2.156.132-SBC", True)]:
        detail = json.loads((ROOT / f"sbce-{hostid}.json").read_text())
        targets = [t for p in detail["panels"] for t in p.get("targets", [])]
        assert targets and {t["host"]["filter"] for t in targets} == {host}
        gauges = [p for p in detail["panels"] if p["type"] == "gauge"]
        assert len(gauges) == (2 if resources else 0)
        for gauge in gauges:
            assert any(p["type"] == "timeseries" and p["targets"] == gauge["targets"]
                       for p in detail["panels"])
        panels = [p for p in source["panels"] if p["type"] == "stat"
                  and p["targets"][0]["host"]["filter"] == host]
        assert panels
        for panel in panels:
            url = panel["fieldConfig"]["defaults"]["links"][0]["url"]
            assert url.startswith(f"/d/{detail['uid']}/")
            assert "${__from}" in url and "${__to}" in url


def test_communication_overview_offers_exact_sbce_device_selection():
    overview = json.loads((ROOT / "nawari_communication_overview.json").read_text())
    links = {link["url"]: link for link in overview["links"]}
    for hostid, label in ((11037, "Hdq-AVSBC (10.2.156.131)"),
                          (10864, "SIPAVSBCE2 (10.2.156.132)")):
        link = links[f"/d/nawari-sbce-{hostid}/details"]
        assert link["title"] == label
        assert link["keepTime"] is True
