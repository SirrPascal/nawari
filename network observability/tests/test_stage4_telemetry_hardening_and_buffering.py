"""Unit and Integration Tests for Stage 4: Telemetry Hardening, Buffering, and Normalization."""

import tempfile
import time
from pathlib import Path
import pytest

import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "platform"))
from nawari.store import Store
from nawari.telemetry_normalizer import TelemetryNormalizer
from nawari.hardened_agent_buffer import HardenedAgentBuffer
from nawari.telemetry_lifecycle import TelemetryLifecycleManager
from nawari.performance_stress import PerformanceStressHarness


@pytest.fixture
def store():
    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        s = Store(tmp.name)
        yield s


def test_telemetry_normalization_and_delayed_detection(store):
    norm = TelemetryNormalizer(store)
    now = time.time()

    # Ingest standard event (on time)
    ev1 = norm.normalize_and_ingest(
        source_system="zabbix",
        source_id="10105",
        entity_id="switch-core-01",
        domain="network",
        severity="warning",
        event_type="interface_carrier_drop",
        message="Port GigabitEthernet1/0/2 carrier down",
        event_timestamp=now - 2.0,
    )
    assert ev1["is_delayed"] is False
    assert ev1["lag_ms"] >= 0.0

    # Ingest delayed event (> 300s lag)
    ev2 = norm.normalize_and_ingest(
        source_system="netdata",
        source_id="macbook-air-01",
        entity_id="macbook-air-01",
        domain="endpoint_host",
        severity="critical",
        event_type="wifi_signal_dropped",
        message="BSSID roamed with high packet loss",
        event_timestamp=now - 600.0,
    )
    assert ev2["is_delayed"] is True
    assert ev2["lag_ms"] >= 600000.0


def test_hardened_agent_buffer_queue_shedding_and_replay(store):
    # Buffer with capacity of 3 records
    buf = HardenedAgentBuffer(store, agent_id="edge-probe-01", max_records=3, max_rate_per_sec=100.0)

    # 1. Enqueue 3 records
    res1 = buf.enqueue({"msg": "metric 1"}, severity="info")
    res2 = buf.enqueue({"msg": "metric 2"}, severity="info")
    res3 = buf.enqueue({"msg": "metric 3"}, severity="info")
    assert res1["status"] == "buffered"
    assert res2["status"] == "buffered"
    assert res3["status"] == "buffered"

    # 2. Enqueue 4th record with info: should be dropped due to load shedding
    res4 = buf.enqueue({"msg": "metric 4"}, severity="info")
    assert res4["status"] == "dropped_load_shedding"

    # 3. Enqueue 5th record with critical: should evict an old info record to make room
    res5 = buf.enqueue({"msg": "CRITICAL OUTAGE"}, severity="critical")
    assert res5["status"] == "buffered"

    # 4. Strictly ordered replay
    replayed = buf.replay_batch(batch_size=10)
    assert len(replayed) == 3
    # Sequence numbers must be strictly increasing
    seqs = [r["sequence_num"] for r in replayed]
    assert seqs == sorted(seqs)

    status = buf.get_status()
    assert status["buffered_count"] == 0
    assert status["replayed_count"] == 3
    assert status["dropped_count"] >= 1


def test_telemetry_lifecycle_pruning(store):
    lifecycle = TelemetryLifecycleManager(store)
    norm = TelemetryNormalizer(store)

    # Insert an old event (20 days old)
    old_time = time.time() - (20 * 86400.0)
    norm.normalize_and_ingest(
        source_system="zabbix",
        source_id="old-01",
        entity_id="switch-01",
        domain="network",
        severity="info",
        event_type="test",
        message="old log",
        event_timestamp=old_time,
    )

    # Insert fresh event
    norm.normalize_and_ingest(
        source_system="zabbix",
        source_id="fresh-01",
        entity_id="switch-01",
        domain="network",
        severity="info",
        event_type="test",
        message="fresh log",
    )

    # Execute pruning
    prune_res = lifecycle.prune_expired_telemetry()
    assert prune_res["status"] == "success"
    assert prune_res["pruned"]["canonical_telemetry_events"]["deleted_rows"] == 1

    remaining = norm.list_events()
    assert len(remaining) == 1
    assert remaining[0]["source_id"] == "fresh-01"


def test_performance_stress_burst_harness(store):
    norm = TelemetryNormalizer(store)
    buf = HardenedAgentBuffer(store, agent_id="stress-agent", max_records=10000)
    harness = PerformanceStressHarness(norm, buf)

    # Execute a 500-event synthetic burst
    res = harness.run_burst_test(event_count=500, domain="network")
    assert res["total_events"] == 500
    assert res["success_count"] == 500
    assert res["dropped_count"] == 0
    assert res["throughput_events_per_sec"] > 50
    assert res["latency_p50_ms"] < 20.0
    expected_status = "stable" if res["throughput_events_per_sec"] >= 100 else "degraded"
    assert res["stability_status"] == expected_status
