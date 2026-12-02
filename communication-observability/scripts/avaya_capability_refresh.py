#!/usr/bin/env python3
"""Refresh sanitized Avaya coverage and a file-provisioned Grafana view."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.parse import quote
from zoneinfo import ZoneInfo

from avaya_capability_register import build_register
from export_avaya_item_state import collect


MAX_HISTORY = 2880  # Ten days at the five-minute timer interval.
DASHBOARD_UID = "nawari-avaya-capability-live"


def _age_seconds(observed: str | None, refreshed: str) -> int | None:
    if not observed:
        return None
    return max(
        0,
        int((datetime.fromisoformat(refreshed) - datetime.fromisoformat(observed)).total_seconds()),
    )


def summarize(register: dict, refreshed_at_utc: str, refresh_duration_ms: int) -> dict:
    items = [item for device in register["devices"] for item in device["items"]]
    polling = [item for item in items if item["collection_mode"] == "polling"]
    event_driven = [item for item in items if item["collection_mode"] == "event_driven"]

    def count(group, status):
        return sum(item["status"] == status for item in group)

    return {
        "observed_at_utc": register["observed_at_utc"],
        "refreshed_at_utc": refreshed_at_utc,
        "last_successful_refresh_utc": refreshed_at_utc,
        "refresh_status": "ok",
        "refresh_error_kind": None,
        "entity_count": len(register["devices"]),
        "polling_configured": len(polling),
        "polling_fresh": count(polling, "COLLECTING"),
        "polling_failed": count(polling, "COLLECTION FAILED"),
        "polling_stale": count(polling, "STALE"),
        "polling_unsampled": count(polling, "CONFIGURED UNSAMPLED"),
        "event_driven_configured": len(event_driven),
        "event_driven_unsampled": count(event_driven, "CONFIGURED UNSAMPLED"),
        "refresh_duration_ms": refresh_duration_ms,
        "source_age_seconds": _age_seconds(register["observed_at_utc"], refreshed_at_utc),
    }


def _atomic_json(path: Path, data: dict | list, *, mode: int = 0o600) -> None:
    directory_mode = 0o755 if mode == 0o644 else 0o700
    path.parent.mkdir(parents=True, exist_ok=True, mode=directory_mode)
    os.chmod(path.parent, directory_mode)
    descriptor, temporary = tempfile.mkstemp(prefix=".avaya-", dir=path.parent)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "w") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _read_json(path: Path, fallback):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return fallback


def _eat(value: str | None) -> str:
    if not value:
        return "—"
    return (
        datetime.fromisoformat(value)
        .astimezone(ZoneInfo("Africa/Nairobi"))
        .strftime("%Y-%m-%d %H:%M EAT")
    )


def _monitoring_state(row: dict) -> str:
    counts = row["collection"]
    if counts.get("COLLECTION FAILED", 0):
        return "COLLECTION FAILED"
    if counts.get("STALE", 0):
        return "STALE"
    if row["polling_configured"] == 0:
        return "NOT CONFIGURED"
    if row["polling_fresh"] == row["polling_configured"]:
        return "COLLECTING"
    return "CONFIGURED UNSAMPLED"


def _detail_link(profile_device: dict) -> str:
    host = profile_device.get("zabbix_host") or ""
    if host.startswith("__unconfigured_"):
        host = profile_device["display_name"].split(" (", 1)[0]
    return "/d/nawari-communication-device-details/view?${__url_time_range}&var-device=" + quote(
        host, safe=""
    )


def render_dashboard(profile: dict, register: dict, summary: dict, history: list[dict]) -> dict:
    by_ip = {row["ip"]: row for row in register["devices"]}
    if summary["refresh_status"] == "ok":
        status = "Last refresh succeeded"
    else:
        status = "Refresh failed — last successful collection retained"
    age = summary["source_age_seconds"]
    age_text = "unavailable" if age is None else f"{age} seconds"
    headline = (
        f"# Avaya monitoring capability\n\n**{status}.** "
        f"Last successful refresh: {_eat(summary['last_successful_refresh_utc'])}. "
        f"Source observation: {_eat(summary['observed_at_utc'])}; age: {age_text}. "
        "This is monitoring coverage, not appliance or service health. "
        "A missing value is never converted to zero. Event-driven "
        "CONFIGURED UNSAMPLED means no event was recorded, not failed polling."
    )
    lines = [
        "| Device | Type | Monitoring state | Polling configured | Fresh | Failed | "
        "Stale | Unsampled | Event-driven configured / unsampled | SNMP interface | Last observation "
        "(EAT) | Coverage | Vendor | Alert | Detail |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | "
        "--- | --- | ---: | --- | --- | --- |",
    ]
    for device in profile["devices"]:
        row = by_ip.get(device["ip"])
        if row is None:
            missing_state = (
                "REFRESH FAILED" if summary["refresh_status"] != "ok" else "NOT CONFIGURED"
            )
            lines.append(
                f"| {device['display_name']} | {device['device_type']} | "
                f"{missing_state} | — | — | — | — | — | — | — | — | — | "
                f"UNVERIFIED | UNVERIFIED | [Open]({_detail_link(device)}) |"
            )
            continue
        polling = [item for item in row["items"] if item["collection_mode"] == "polling"]
        event_driven = [item for item in row["items"] if item["collection_mode"] == "event_driven"]

        def count(group, state):
            return sum(item["status"] == state for item in group)

        coverage = (
            f"{row['collection_coverage'] * 100:.0f}%"
            if row["collection_coverage"] is not None
            else "—"
        )
        lines.append(
            f"| {row['display_name']} | {row['device_type']} | "
            f"{_monitoring_state(row)} | {len(polling)} | {row['polling_fresh']} | "
            f"{count(polling, 'COLLECTION FAILED')} | {count(polling, 'STALE')} | "
            f"{count(polling, 'CONFIGURED UNSAMPLED')} | "
            f"{len(event_driven)} / "
            f"{count(event_driven, 'CONFIGURED UNSAMPLED')} | "
            f"{row['snmp_interface']} | {_eat(row['last_success_utc'])} | "
            f"{coverage} | {row['support_status']} | {row['alert_readiness']} | "
            f"[Open]({_detail_link(device)}) |"
        )
    lines.append(
        "\nCONFIGURED UNSAMPLED event-driven items indicate no recorded event; "
        "they are excluded from polling coverage."
    )
    comparison = "Not enough retained refreshes for comparison."
    if len(history) >= 2:
        first, last = history[0], history[-1]
        comparison = (
            f"From {_eat(first['refreshed_at_utc'])} to "
            f"{_eat(last['refreshed_at_utc'])}: fresh polling "
            f"{first['polling_fresh']} → {last['polling_fresh']}; failed polling "
            f"{first['polling_failed']} → {last['polling_failed']}. "
            "These are coverage counts, not device health scores."
        )

    def text_panel(panel_id: int, title: str, y: int, height: int, content: str) -> dict:
        return {
            "id": panel_id,
            "title": title,
            "type": "text",
            "gridPos": {"x": 0, "y": y, "w": 24, "h": height},
            "options": {"mode": "markdown", "content": content},
        }

    return {
        "uid": DASHBOARD_UID,
        "title": "Avaya Monitoring Capability",
        "tags": ["nawari", "communications", "coverage"],
        "schemaVersion": 39,
        "version": 1,
        "timezone": "Africa/Nairobi",
        "refresh": "5m",
        "panels": [
            text_panel(1, "Refresh health", 0, 4, headline),
            text_panel(2, "Device collection coverage", 4, 22, "\n".join(lines)),
            text_panel(3, "Recent coverage comparison", 26, 3, comparison),
        ],
    }


def refresh_once(
    api,
    profile: dict,
    state_dir: Path,
    dashboard_path: Path,
    *,
    now_utc: str | None = None,
    collector=collect,
) -> bool:
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(state_dir, 0o700)
    with (state_dir / ".refresh.lock").open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        started = time.monotonic()
        now = now_utc or datetime.now(timezone.utc).isoformat()
        history = _read_json(state_dir / "history.json", [])
        previous = _read_json(state_dir / "summary.json", {})
        try:
            snapshot = collector(api, profile, now)
            source_age = (
                datetime.fromisoformat(now) - datetime.fromisoformat(snapshot["observed_at_utc"])
            ).total_seconds()
            if not -60 <= source_age <= 900:
                raise ValueError("Capability source observation is stale or in future")
            register = build_register(profile, snapshot)
            duration = round((time.monotonic() - started) * 1000)
            summary = summarize(register, now, duration)
            _atomic_json(state_dir / "snapshot.json", snapshot)
            _atomic_json(state_dir / "register.json", register)
            success = True
        except Exception as error:
            register = _read_json(
                state_dir / "register.json",
                {
                    "observed_at_utc": None,
                    "devices": [],
                },
            )
            summary = {
                **summarize(register, now, round((time.monotonic() - started) * 1000)),
                "last_successful_refresh_utc": previous.get("last_successful_refresh_utc"),
                "refresh_status": "error",
                "refresh_error_kind": type(error).__name__,
            }
            success = False
        history = (history + [summary])[-MAX_HISTORY:]
        _atomic_json(state_dir / "summary.json", summary)
        _atomic_json(state_dir / "history.json", history)
        _atomic_json(
            dashboard_path,
            render_dashboard(profile, register, summary, history),
            mode=0o644,
        )
        return success


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", type=Path)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--dashboard", type=Path, required=True)
    parser.add_argument("--api", required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    args = parser.parse_args()
    from grafana_zabbix_webhook import ZabbixAPI, read_private_value

    api = ZabbixAPI(args.api, read_private_value(args.token_file))
    profile = json.loads(args.profile.read_text())
    if not refresh_once(api, profile, args.state_dir, args.dashboard):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
