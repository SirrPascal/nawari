"""The communication overview must not present unqualified CM HA as live health."""

import json
from pathlib import Path

import yaml


DASHBOARD = (
    Path(__file__).resolve().parents[2]
    / "docker/grafana/dashboards/communication_observability/nawari_communication_overview.json"
)
LEGACY_DASHBOARD = (
    Path(__file__).resolve().parents[3]
    / "docker/grafana/dashboards/voice_and_communications/nawari_communication_overview.json"
)


def test_alarm_panel_excludes_legacy_fabricated_cm_duplication_health():
    for path in (DASHBOARD, LEGACY_DASHBOARD):
        dashboard = json.loads(path.read_text())
        panel = next(panel for panel in dashboard["panels"] if panel["id"] == 3)

        assert "CM" not in panel["title"]
        assert "duplication_health" not in json.dumps(panel["targets"])
        assert "guarantee" not in panel["description"].lower()
        assert "does not measure" in panel["description"].lower()
        assert len(panel["targets"]) == 1
        assert panel["fieldConfig"]["defaults"]["color"]["mode"] == "fixed"
        assert "thresholds" not in panel["fieldConfig"]["defaults"]


def test_availability_and_mos_panels_exclude_unqualified_cm_role_items():
    for path in (DASHBOARD, LEGACY_DASHBOARD):
        dashboard = json.loads(path.read_text())
        availability = next(panel for panel in dashboard["panels"] if panel["id"] == 2)
        mos = next(panel for panel in dashboard["panels"] if panel["id"] == 13)

        assert "active_node_id" not in json.dumps(availability["targets"])
        assert "TLS certificate" not in availability["description"]
        assert availability["options"]["colorMode"] == "none"
        assert "mappings" not in availability["fieldConfig"]["defaults"]
        assert mos["targets"] == []
        assert "NOT INSTRUMENTED" in mos["title"]


def test_development_compose_serves_corrected_release_overview():
    compose = yaml.safe_load((DASHBOARD.parents[3] / "compose.dev.yaml").read_text())
    mounts = compose["services"]["grafana"]["volumes"]
    destination = (
        "/var/lib/grafana/dashboards/communication_observability/nawari_communication_overview.json"
    )
    sources = [
        (DASHBOARD.parents[3] / mount.split(":")[0]).resolve()
        for mount in mounts
        if mount.split(":")[1] == destination
    ]

    assert sources == [LEGACY_DASHBOARD]
    canonical = json.loads(DASHBOARD.read_text())
    release = json.loads(LEGACY_DASHBOARD.read_text())
    for panel_id in (2, 3, 13):
        left = next(panel for panel in canonical["panels"] if panel["id"] == panel_id)
        right = next(panel for panel in release["panels"] if panel["id"] == panel_id)
        for key in ("title", "description", "targets", "fieldConfig", "options"):
            assert right[key] == left[key]
