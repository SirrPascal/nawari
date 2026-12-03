#!/usr/bin/env python3
"""Submit one fresh sanitized capability summary to a Zabbix 8 JSON trapper."""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import time


MASTER_KEY = "nawari.capability.snapshot"
COUNT_FIELDS = (
    "entity_count",
    "polling_configured",
    "polling_fresh",
    "polling_failed",
    "polling_stale",
    "polling_unsampled",
    "event_driven_configured",
    "event_driven_unsampled",
    "refresh_duration_ms",
    "source_age_seconds",
)
TEXT_FIELDS = (
    "observed_at_utc",
    "refreshed_at_utc",
    "refresh_status",
)


def parse_timestamp(value: str) -> int:
    if not isinstance(value, str):
        raise ValueError("Capability timestamp is missing")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Capability timestamp lacks UTC offset")
    return int(parsed.timestamp())


def payload(summary: dict, now: int) -> str:
    if summary.get("refresh_status") != "ok":
        raise ValueError("Capability refresh has not succeeded")
    for field in COUNT_FIELDS:
        value = summary.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"Invalid capability count: {field}")
    if summary["source_age_seconds"] > 900:
        raise ValueError("Capability source observation is stale")
    observed = parse_timestamp(summary.get("observed_at_utc"))
    refreshed = parse_timestamp(summary.get("refreshed_at_utc"))
    age = now - observed
    refresh_age = now - refreshed
    if not -60 <= age <= 900 or not -60 <= refresh_age <= 600:
        raise ValueError("Capability summary timestamps are stale or in future")
    if (
        sum(
            summary[field]
            for field in (
                "polling_fresh",
                "polling_failed",
                "polling_stale",
                "polling_unsampled",
            )
        )
        > summary["polling_configured"]
    ):
        raise ValueError("Capability polling counts exceed configured count")
    if summary["event_driven_unsampled"] > summary["event_driven_configured"]:
        raise ValueError("Capability event counts exceed configured count")
    clean = {field: summary[field] for field in (*TEXT_FIELDS, *COUNT_FIELDS)}
    return json.dumps(clean, sort_keys=True, separators=(",", ":"))


def send(sender, metric_factory, host: str, summary: dict, *, now: int | None = None) -> int:
    if not host or any(char.isspace() for char in host):
        raise ValueError("Exact Zabbix host name is required")
    value = payload(summary, int(time.time()) if now is None else now)
    response = sender.send([metric_factory(host=host, key=MASTER_KEY, value=value)])
    if (
        response.response != "success"
        or not response.counts_reported
        or response.processed != 1
        or response.failed != 0
        or response.total != 1
    ):
        raise RuntimeError("Zabbix JSON master submission was not accepted")
    return 1


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("summary", type=Path)
    parser.add_argument("--host", required=True)
    parser.add_argument(
        "--server", help="Zabbix trapper endpoint reachable through an approved internal path"
    )
    parser.add_argument("--port", type=int, default=10051)
    parser.add_argument(
        "--send", action="store_true", help="Transmit to Zabbix; default is a local validation"
    )
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text())
    value = payload(summary, int(time.time()))
    if not args.send:
        print(
            json.dumps(
                {
                    "status": "valid",
                    "key": MASTER_KEY,
                    "bytes": len(value.encode()),
                    "sha256": hashlib.sha256(value.encode()).hexdigest(),
                }
            )
        )
        return
    if not args.server:
        parser.error("--server is required with --send")

    from services.voice.zabbix_sender import ZabbixMetric, ZabbixSender

    sender = ZabbixSender(host=args.server, port=args.port, max_retries=0)
    send(sender, ZabbixMetric, args.host, summary)
    print(json.dumps({"status": "accepted", "key": MASTER_KEY, "processed": 1}))


if __name__ == "__main__":
    main()
