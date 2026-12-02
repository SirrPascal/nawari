"""Offline historical candidate replay for the isolated native CEP rule."""

import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/replay_cep001_history.py"
spec = importlib.util.spec_from_file_location("replay_cep001_history", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def incident(eventid, host, triggerid, started, recovered):
    return {
        "eventid": str(eventid),
        "host": host,
        "triggerid": str(triggerid),
        "trigger_name": "ICMP Ping: Unavailable by ICMP ping",
        "started_utc": f"2026-11-18T00:{started:02d}:00Z",
        "recovered_utc": f"2026-11-18T00:{recovered:02d}:00Z",
    }


def test_three_resolved_events_within_window_produce_one_candidate():
    rows = [
        incident(1, "switch-a", 10, 0, 1),
        incident(2, "switch-a", 10, 4, 5),
        incident(3, "switch-a", 10, 8, 9),
    ]
    result = module.replay(rows)
    assert result["raw_events"] == 3
    assert result["candidate_windows"] == 1
    assert result["streams"][0]["host"] == "switch-a"


def test_independent_hosts_and_trigger_streams_cannot_merge():
    rows = [
        incident(1, "switch-a", 10, 0, 1),
        incident(2, "switch-b", 10, 4, 5),
        incident(3, "switch-a", 11, 8, 9),
    ]
    assert module.replay(rows)["candidate_windows"] == 0


def test_sustained_open_problem_is_not_three_flaps():
    rows = [
        incident(1, "switch-a", 10, 0, 40),
        incident(2, "switch-a", 10, 4, 5),
        incident(3, "switch-a", 10, 8, 9),
    ]
    assert module.replay(rows)["candidate_windows"] == 0
