"""The staged capability refresh must stay private and file-provisioned."""

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[3]
SERVICE = (
    ROOT / "communication-observability/deploy/systemd/nawari-avaya-capability-refresh.service"
)
TIMER = ROOT / "communication-observability/deploy/systemd/nawari-avaya-capability-refresh.timer"
OVERLAY = ROOT / "communication-observability/docker/compose.avaya-capability-live.yaml"
PROVIDER = ROOT / "docker/grafana/provisioning/dashboards/avaya_capability_live.yaml"


def test_timer_has_five_minute_bounded_refresh():
    service = SERVICE.read_text()
    timer = TIMER.read_text()
    assert "OnCalendar=*:0/5" in timer
    assert "RuntimeMaxSec=120" in service
    assert "ProtectSystem=strict" in service
    assert "NoNewPrivileges=yes" in service
    assert "--token-file ${NAWARI_ZABBIX_API_TOKEN_FILE}" in service
    assert "EnvironmentFile=/etc/nawari/avaya-capability.env" in service
    assert "ZBX_API_PASSWORD" not in service


def test_dashboard_has_dedicated_read_only_runtime_mount():
    overlay = yaml.safe_load(OVERLAY.read_text())
    volumes = overlay["services"]["grafana"]["volumes"]
    assert len(volumes) == 1
    assert volumes[0].endswith(":/var/lib/grafana/dashboards/avaya_capability_live:ro")
    assert volumes[0].startswith("${NAWARI_AVAYA_CAPABILITY_GRAFANA_DIR:?")
    provider = yaml.safe_load(PROVIDER.read_text())["providers"][0]
    assert provider["folderUid"] == "nawari-folder-voice-comms"
    assert provider["options"]["path"] == ("/var/lib/grafana/dashboards/avaya_capability_live")
