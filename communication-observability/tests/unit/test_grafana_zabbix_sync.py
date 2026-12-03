"""Grafana instance lifecycle mirrored to fixed Zabbix trapper streams."""

import sys
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from grafana_zabbix_sync import IncidentSync, Route, ZabbixHistoryPusher


START = "2026-12-02T10:00:00Z"
END = "2026-12-02T10:05:00Z"
NEXT = "2026-12-02T10:10:00Z"


def alert(fingerprint, status, start=START, end=None, owner="network"):
    return {
        "fingerprint": fingerprint,
        "status": status,
        "startsAt": start,
        "endsAt": end or "0001-01-01T00:00:00Z",
        "labels": {"nawari_rule_uid": "loki-pilot", "nawari_owner": owner},
    }


def sync(path):
    return IncidentSync(
        path,
        "lab",
        [
            Route("lab", "loki-pilot", "fp-network", "network", "801", "901"),
            Route("lab", "loki-pilot", "fp-comms", "communications", "802", "902"),
        ],
    )


def test_grouped_instances_have_independent_problem_and_recovery(tmp_path):
    adapter = sync(tmp_path / "sync.db")
    adapter.ingest(
        {
            "alerts": [
                alert("fp-network", "firing"),
                alert("fp-comms", "firing", owner="communications"),
            ]
        }
    )
    sent = []
    assert adapter.drain(lambda item, value, *_: sent.append((item, value))) == 2
    assert sent == [("801", 1), ("802", 1)]
    adapter.ingest(
        {
            "status": "firing",
            "alerts": [
                alert("fp-network", "resolved", end=END),
                alert("fp-comms", "firing", owner="communications"),
            ],
        }
    )
    assert adapter.drain(lambda item, value, *_: sent.append((item, value))) == 1
    assert sent[-1] == ("801", 0)


def test_repeated_and_old_messages_do_not_duplicate_or_close_new_occurrence(tmp_path):
    adapter = sync(tmp_path / "sync.db")
    sent = []

    def push(item, value, *_):
        sent.append((item, value))

    adapter.ingest({"alerts": [alert("fp-network", "firing")]})
    adapter.drain(push)
    adapter.ingest({"alerts": [alert("fp-network", "firing")]})
    adapter.ingest({"alerts": [alert("fp-network", "resolved", end=END)]})
    adapter.drain(push)
    adapter.ingest({"alerts": [alert("fp-network", "firing", start=NEXT)]})
    adapter.drain(push)
    adapter.ingest({"alerts": [alert("fp-network", "resolved", end=END)]})
    adapter.drain(push)
    assert sent == [("801", 1), ("801", 0), ("801", 1)]


def test_failed_push_remains_pending_across_restart_and_preserves_order(tmp_path):
    path = tmp_path / "sync.db"
    adapter = sync(path)
    adapter.ingest({"alerts": [alert("fp-network", "firing")]})
    with pytest.raises(ConnectionError):
        adapter.drain(lambda *_: (_ for _ in ()).throw(ConnectionError()))
    adapter.ingest({"alerts": [alert("fp-network", "resolved", end=END)]})
    sent = []
    assert sync(path).drain(lambda item, value, *_: sent.append((item, value))) == 2
    assert sent == [("801", 1), ("801", 0)]


def test_unapproved_labels_cannot_create_streams_or_routes(tmp_path):
    adapter = sync(tmp_path / "sync.db")
    with pytest.raises(ValueError, match="not approved"):
        adapter.ingest({"alerts": [alert("other", "firing")]})
    with pytest.raises(ValueError, match="owner"):
        adapter.ingest({"alerts": [alert("fp-network", "firing", owner="communications")]})
    assert adapter.drain(lambda *_: pytest.fail("Unexpected push")) == 0


def test_history_push_rejects_per_item_failure_even_on_success_response():
    class API:
        def call(self, method, params):
            assert method == "history.push"
            assert params == [{"itemid": "801", "value": 1, "clock": 1796205600, "ns": 17}]
            return {
                "response": "success",
                "data": [{"itemid": "801", "error": "Item is disabled."}],
            }

    with pytest.raises(RuntimeError, match="not accepted"):
        ZabbixHistoryPusher(API())("801", 1, 1796205600, 17)


def test_persistent_mapping_cannot_change_or_cross_environments(tmp_path):
    path = tmp_path / "sync.db"
    sync(path)
    with pytest.raises(ValueError, match="mapping changed"):
        IncidentSync(
            path, "lab", [Route("lab", "loki-pilot", "fp-network", "network", "999", "901")]
        )
    with pytest.raises(ValueError, match="environment mismatch"):
        IncidentSync(
            path,
            "production",
            [Route("production", "loki-pilot", "fp-network", "network", "801", "901")],
        )


def test_state_file_is_private_and_symlink_is_refused(tmp_path):
    path = tmp_path / "sync.db"
    sync(path)
    assert os.stat(path).st_mode & 0o777 == 0o600
    link = tmp_path / "link.db"
    link.symlink_to(path)
    with pytest.raises(ValueError, match="Unsafe incident state file"):
        sync(link)


def test_new_firing_waits_for_explicit_old_recovery(tmp_path):
    adapter = sync(tmp_path / "sync.db")
    sent = []

    def push(item, value, *_):
        sent.append((item, value))

    adapter.ingest({"alerts": [alert("fp-network", "firing")]})
    adapter.drain(push)
    adapter.ingest({"alerts": [alert("fp-network", "firing", start=NEXT)]})
    adapter.drain(push)
    assert sent == [("801", 1)]
    adapter.ingest({"alerts": [alert("fp-network", "resolved", end=END)]})
    adapter.drain(push)
    assert sent == [("801", 1), ("801", 0), ("801", 1)]


def test_resolved_before_firing_is_a_persistent_tombstone(tmp_path):
    path = tmp_path / "sync.db"
    adapter = sync(path)
    adapter.ingest({"alerts": [alert("fp-network", "resolved", end=END)]})
    adapter.ingest({"alerts": [alert("fp-network", "firing")]})
    assert sync(path).drain(lambda *_: pytest.fail("Late firing reopened incident")) == 0


def test_retired_route_cannot_reuse_persisted_item(tmp_path):
    path = tmp_path / "sync.db"
    sync(path)
    with pytest.raises(ValueError, match="item already assigned"):
        IncidentSync(
            path, "lab", [Route("lab", "loki-pilot", "new-fingerprint", "network", "801", "999")]
        )


def test_one_failed_stream_does_not_block_other_stream(tmp_path):
    adapter = sync(tmp_path / "sync.db")
    adapter.ingest(
        {
            "alerts": [
                alert("fp-network", "firing"),
                alert("fp-comms", "firing", owner="communications"),
            ]
        }
    )
    sent = []

    def push(item, value, *_):
        if item == "801":
            raise ConnectionError("Network item unavailable")
        sent.append((item, value))

    with pytest.raises(ConnectionError):
        adapter.drain(push)
    assert sent == [("802", 1)]


def test_removed_route_with_pending_state_refuses_startup(tmp_path):
    path = tmp_path / "sync.db"
    adapter = sync(path)
    adapter.ingest({"alerts": [alert("fp-network", "firing")]})
    with pytest.raises(ValueError, match="retirement"):
        IncidentSync(
            path, "lab", [Route("lab", "loki-pilot", "fp-comms", "communications", "802", "902")]
        )


def test_multiple_pending_occurrences_keep_independent_evidence(tmp_path):
    adapter = sync(tmp_path / "sync.db")
    sent = []

    def push(item, value, *_):
        sent.append((item, value))

    later = "2026-12-02T10:20:00Z"
    adapter.ingest({"alerts": [alert("fp-network", "firing")]})
    adapter.drain(push)
    adapter.ingest({"alerts": [alert("fp-network", "firing", start=NEXT)]})
    adapter.ingest({"alerts": [alert("fp-network", "firing", start=later)]})
    adapter.ingest(
        {"alerts": [alert("fp-network", "resolved", start=later, end="2026-12-02T10:25:00Z")]}
    )
    adapter.ingest({"alerts": [alert("fp-network", "resolved", end=END)]})
    adapter.drain(push)
    assert sent == [("801", 1), ("801", 0), ("801", 1)]


def test_noncanonical_zabbix_ids_cannot_alias_another_route(tmp_path):
    with pytest.raises(ValueError, match="canonical"):
        IncidentSync(
            tmp_path / "sync.db",
            "lab",
            [Route("lab", "loki-pilot", "fp-network", "network", "0801", "901")],
        )


def test_mixed_group_keeps_approved_recovery(tmp_path):
    adapter = sync(tmp_path / "sync.db")
    adapter.ingest({"alerts": [alert("fp-network", "firing")]})
    adapter.drain(lambda *_: None)
    malformed = alert("unapproved", "firing")
    malformed["fingerprint"] = ["unhashable"]
    result = adapter.ingest({"alerts": [malformed, alert("fp-network", "resolved", end=END)]})
    assert result == {"accepted": 1, "rejected": 1}
    sent = []
    adapter.drain(lambda item, value, *_: sent.append((item, value)))
    assert sent == [("801", 0)]


def test_concurrent_first_startup_keeps_one_route_registry(tmp_path):
    path = tmp_path / "sync.db"
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: sync(path), range(8)))
