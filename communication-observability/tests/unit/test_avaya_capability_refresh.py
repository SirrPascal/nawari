"""A failed refresh must remain visible without erasing the last good state."""

import json
import stat
from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from avaya_capability_refresh import refresh_once, render_dashboard, summarize  # noqa: E402


PROFILE = {
    "devices": [
        {
            "source_id": "11243",
            "display_name": "Hdq-AVBRZ (10.2.156.51)",
            "ip": "10.2.156.51",
            "zabbix_host": "Hdq-AVBRZ",
            "device_type": "Application server",
            "capabilities": ["availability"],
        },
    ]
}
SNAPSHOT = {
    "observed_at_utc": "2026-12-02T16:00:00+00:00",
    "hosts": [
        {
            "hostid": "11243",
            "host": "avaya-brz-01",
            "interfaces": [
                {"type": "2", "ip": "10.2.156.51", "available": "2", "error_kind": "timeout"}
            ],
        }
    ],
    "items": [
        {
            "itemid": "1",
            "hostid": "11243",
            "name": "Host CPU Utilization",
            "type": "20",
            "status": "0",
            "state": "0",
            "lastclock": "0",
            "delay": "1m",
        },
        {
            "itemid": "2",
            "hostid": "11243",
            "name": "Enterprise Alarms",
            "type": "17",
            "status": "0",
            "state": "0",
            "lastclock": "0",
            "delay": "0",
        },
    ],
}


def test_summary_keeps_polling_and_event_driven_separate():
    from avaya_capability_register import build_register

    result = summarize(build_register(PROFILE, SNAPSHOT), "2026-12-02T16:00:10+00:00", 125)
    assert result["polling_configured"] == 1
    assert result["polling_failed"] == 1
    assert result["event_driven_configured"] == 1
    assert result["event_driven_unsampled"] == 1
    assert result["source_age_seconds"] == 10
    assert result["refresh_status"] == "ok"


def test_dashboard_keeps_brz_identity_time_context_and_missing_state():
    from avaya_capability_register import build_register

    register = build_register(PROFILE, SNAPSHOT)
    summary = summarize(register, "2026-12-02T16:00:10+00:00", 125)
    dashboard = render_dashboard(PROFILE, register, summary, [])
    assert dashboard["uid"] == "nawari-avaya-capability-live"
    table = dashboard["panels"][1]["options"]["content"]
    assert "Hdq-AVBRZ" in table
    assert "COLLECTION FAILED" in table
    assert "CONFIGURED UNSAMPLED" in table
    assert "var-device=Hdq-AVBRZ" in table
    assert "${__url_time_range}" in table
    assert "UNVERIFIED" in table


def test_refresh_failure_preserves_last_good_and_displays_failure(tmp_path):
    state = tmp_path / "private"
    dashboard = tmp_path / "grafana" / "dashboard.json"

    def first_collect(_api, _profile, _now):
        return SNAPSHOT

    assert refresh_once(
        None,
        PROFILE,
        state,
        dashboard,
        now_utc="2026-12-02T16:00:10+00:00",
        collector=first_collect,
    )
    good_register = (state / "register.json").read_bytes()

    def failed_collect(_api, _profile, _now):
        raise RuntimeError("password=never-export-this")

    assert not refresh_once(
        None,
        PROFILE,
        state,
        dashboard,
        now_utc="2026-12-02T16:05:10+00:00",
        collector=failed_collect,
    )
    assert (state / "register.json").read_bytes() == good_register
    summary = json.loads((state / "summary.json").read_text())
    assert summary["refresh_status"] == "error"
    assert summary["last_successful_refresh_utc"] == "2026-12-02T16:00:10+00:00"
    assert summary["source_age_seconds"] == 310
    assert "never-export-this" not in (state / "summary.json").read_text()
    assert "Refresh failed" in dashboard.read_text()
    assert "never-export-this" not in dashboard.read_text()
    assert stat.S_IMODE((state / "summary.json").stat().st_mode) == 0o600
    assert stat.S_IMODE(dashboard.stat().st_mode) == 0o644
    assert stat.S_IMODE(dashboard.parent.stat().st_mode) == 0o755


def test_first_refresh_failure_does_not_claim_devices_are_unconfigured(tmp_path):
    def failed_collect(_api, _profile, _now):
        raise ConnectionError("Zabbix unavailable")

    dashboard = tmp_path / "dashboard.json"
    assert not refresh_once(
        None,
        PROFILE,
        tmp_path / "state",
        dashboard,
        now_utc="2026-12-02T16:00:10+00:00",
        collector=failed_collect,
    )
    table = json.loads(dashboard.read_text())["panels"][1]["options"]["content"]
    assert "REFRESH FAILED" in table
    assert "NOT CONFIGURED" not in table


def test_stale_source_snapshot_is_rejected(tmp_path):
    def stale_collect(_api, _profile, _now):
        return SNAPSHOT

    assert not refresh_once(
        None,
        PROFILE,
        tmp_path / "state",
        tmp_path / "dashboard.json",
        now_utc="2026-12-02T17:00:10+00:00",
        collector=stale_collect,
    )
    summary = json.loads((tmp_path / "state" / "summary.json").read_text())
    assert summary["refresh_status"] == "error"
