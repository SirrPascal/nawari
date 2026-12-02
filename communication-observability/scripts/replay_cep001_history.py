#!/usr/bin/env python3
"""Offline candidate replay for three resolved ICMP incidents in 30 minutes.

This predicts the pilot's input pattern from retained incident records. It is
not a substitute for execution by the native Zabbix CEP runtime.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path


TRIGGER_NAME = "ICMP Ping: Unavailable by ICMP ping"
WINDOW = timedelta(minutes=30)


def timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def replay(rows: list[dict]) -> dict:
    streams: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        if row["trigger_name"] != TRIGGER_NAME:
            continue
        streams[(row["host"], row["triggerid"])].append(row)

    results = []
    for (host, triggerid), incidents in sorted(streams.items()):
        timeline = []
        for row in incidents:
            eventid = row["eventid"]
            started = timestamp(row["started_utc"])
            timeline.append((started, 0, eventid))
            if row.get("recovered_utc"):
                recovered = timestamp(row["recovered_utc"])
                if recovered < started:
                    raise ValueError(f"Recovery precedes problem: {eventid}")
                timeline.append((recovered, 1, eventid))
        active: dict[str, dict] = {}
        matched = 0
        for clock, action, eventid in sorted(timeline):
            active = {
                key: event for key, event in active.items() if clock - event["started"] <= WINDOW
            }
            if action == 0:
                active[eventid] = {"started": clock, "resolved": False}
            elif eventid in active:
                active[eventid]["resolved"] = True
            if sum(event["resolved"] for event in active.values()) >= 3:
                matched += 1
                active.clear()
        results.append(
            {
                "host": host,
                "triggerid": triggerid,
                "raw_events": len(incidents),
                "candidate_windows": matched,
            }
        )
    return {
        "source": "retained Zabbix incident register; offline candidate replay",
        "trigger_name": TRIGGER_NAME,
        "window_seconds": int(WINDOW.total_seconds()),
        "raw_events": sum(item["raw_events"] for item in results),
        "candidate_windows": sum(item["candidate_windows"] for item in results),
        "streams": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.input.open(newline="") as stream:
        result = replay(list(csv.DictReader(stream)))
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
