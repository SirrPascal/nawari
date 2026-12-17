from pathlib import Path
import json

import yaml


def test_dev_provider_reads_the_release_definitions_for_shared_uids():
    root = Path(__file__).resolve().parents[1]
    compose = root / "communication-observability/docker/compose.dev.yaml"
    grafana = yaml.safe_load(compose.read_text())["services"]["grafana"]
    mounts = grafana.get("volumes", [])
    for uid in ("nawari-comm-overview", "nawari-sbce-health", "nawari-avaya-resources",
                "nawari-voice-correlation", "nawari-voice-intelligence", "nawari-voice-service-assurance"):
        source, = [p for p in (root / "docker/grafana/dashboards").glob("*/*.json")
                   if json.loads(p.read_text())["uid"] == uid]
        destination = "/var/lib/grafana/dashboards/communication_observability/" + source.name
        assert any(m.endswith(":" + destination + ":ro") and
                   (compose.parent / m.split(":")[0]).resolve() == source for m in mounts), uid


def test_production_mounts_only_the_canonical_release_dashboard_tree():
    root = Path(__file__).resolve().parents[1]
    compose = root / "communication-observability/docker/compose.prod.yaml"
    grafana = yaml.safe_load(compose.read_text())["services"]["grafana"]
    mounts = grafana.get("volumes", [])
    dashboard_mount, = [m for m in mounts if m.split(":")[1] == "/var/lib/grafana/dashboards"]
    provider_mount, = [m for m in mounts if m.split(":")[1] == "/etc/grafana/provisioning/dashboards"]
    assert (compose.parent / dashboard_mount.split(":")[0]).resolve() == root / "docker/grafana/dashboards"
    assert (compose.parent / provider_mount.split(":")[0]).resolve() == root / "docker/grafana/provisioning/dashboards"

    deploy = "\n".join(
        path.read_text() for path in (root / "communication-observability/scripts/deploy").iterdir()
        if path.suffix in {".sh", ".py"}
    )
    assert "nawari-dubai-pabx" in deploy
    assert "nawari-comm-overview" not in deploy
    assert "communication-observability/docker/grafana/dashboards" not in deploy
    assert "cp -r" not in deploy
