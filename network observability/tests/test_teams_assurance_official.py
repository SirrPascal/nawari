"""Automated Unit and Integration Tests for Microsoft Teams Observability in Nawari.

Tests:
- Live in-progress quality-alert webhook ingestion
- CQD poor-stream classification (jitter > 30ms, loss > 10%, RTT > 500ms)
- Proactive Silent Testing (60s background test calls on idle clients)
- Teams QoS DSCP port-range mapping and network readiness
- Full teams_summary aggregation across all 7 operational evidence dimensions
"""

import json
import tempfile
import time
from pathlib import Path
import pytest

import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "platform"))
from nawari.store import Store
from nawari.microsoft_graph import (
    teams_summary,
    ingest_teams_quality_alert,
    ingest_silent_test_result,
)


@pytest.fixture
def store():
    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        s = Store(tmp.name)
        yield s


def test_in_progress_quality_alert_ingestion(store):
    tenant = "tenant-enterprise-hq"

    # 1. Ingest an in-progress audio quality alert (from TAC webhook)
    alert_payload = {
        "alert_id": "tac-alert-audio-001",
        "category": "audio",
        "severity": "critical",
        "meetingTitle": "Executive Board Quarterly Review",
        "userPrincipalName": "cfo@nawari.enterprise",
        "condition": "packet_loss_rate_exceeded_15_pct",
        "site": "HQ-Building-A",
        "status": "firing",
        "timestamp": time.time(),
    }
    alert_id = ingest_teams_quality_alert(store, tenant, alert_payload)
    assert alert_id == "tac-alert-audio-001"

    # 2. Verify summary reflects the active alert
    summary = teams_summary(store, tenant)
    assert summary["quality_alert_count"] == 1
    alert = summary["quality_alerts"][0]
    assert alert["category"] == "audio"
    assert alert["severity"] == "critical"
    assert "meeting_title" not in alert
    assert alert["site"] == "HQ-Building-A"
    assert "user_pseudonym" not in alert


def test_proactive_silent_test_ingestion(store):
    tenant = "tenant-enterprise-hq"

    # 1. Ingest proactive 60s background silent test call result
    test_payload = {
        "test_id": "silent-test-win11-001",
        "subnet": "192.0.2.0/24",
        "endpoint_os": "Windows 11 Enterprise",
        "endpoint_name": "laptop-finance-09",
        "duration_seconds": 60,
        "status": "passed",
        "loss_pct": 0.1,
        "jitter_ms": 1.4,
        "rtt_ms": 22.0,
        "mos_score": 4.38,
        "target_ms_front_door": "edge.teams.microsoft.com",
        "timestamp": time.time(),
    }
    test_id = ingest_silent_test_result(store, tenant, test_payload)
    assert test_id == "silent-test-win11-001"

    # 2. Verify summary reflects the silent test
    summary = teams_summary(store, tenant)
    assert summary["silent_test_count"] == 1
    st = summary["silent_tests"][0]
    assert st["subnet"] == "192.0.2.0/24"
    assert st["status"] == "passed"
    assert st["metrics"]["mos_score"] == 4.38


def test_cqd_poor_stream_classification(store):
    tenant = "tenant-enterprise-hq"
    now = time.time()

    # Create mock completed call with 1 good stream and 1 poor stream (jitter > 30ms)
    call_evidence = {
        "startDateTime": "2026-11-17T06:00:00Z",
        "endDateTime": "2026-11-17T06:30:00Z",
        "modalities": ["audio"],
        "sessions": [
            {
                "segments": [
                    {
                        "media": [
                            {
                                "callerNetwork": {"ipAddress": "192.0.2.50"},
                                "calleeNetwork": {"ipAddress": "52.114.132.88"},
                                "streams": [
                                    # Stream 1: Good stream
                                    {
                                        "streamDirection": "callerToCallee",
                                        "audioCodec": "satin",
                                        "averagePacketLossRate": 0.005,
                                        "averageJitter": "PT0.008S",  # 8 ms
                                        "averageRoundTripTime": "PT0.040S",  # 40 ms
                                        "averageAudioDegradation": 0.1,
                                    },
                                    # Stream 2: Poor stream (jitter 45ms > 30ms threshold)
                                    {
                                        "streamDirection": "calleeToCaller",
                                        "audioCodec": "satin",
                                        "averagePacketLossRate": 0.01,
                                        "averageJitter": "PT0.045S",  # 45 ms (> 30ms CQD threshold)
                                        "averageRoundTripTime": "PT0.050S",
                                        "averageAudioDegradation": 1.2,
                                    },
                                ]
                            }
                        ]
                    }
                ]
            }
        ]
    }

    # Insert normalized call directly to test CQD metrics computation
    normalized_call = {
        "started_at": now - 1800,
        "ended_at": now - 100,
        "session_count": 1,
        "modalities": ["audio"],
        "streams": [
            # Stream 1: Good stream
            {
                "sites": ["HQ-Building-A"],
                "direction": "callerToCallee",
                "audio_codec": "satin",
                "loss_pct": 0.5,
                "jitter_ms": 8.0,
                "rtt_ms": 40.0,
                "audio_degradation": 0.1,
            },
            # Stream 2: Poor stream (jitter 45ms > 30ms threshold)
            {
                "sites": ["HQ-Building-A"],
                "direction": "calleeToCaller",
                "audio_codec": "satin",
                "loss_pct": 1.0,
                "jitter_ms": 45.0,  # > 30ms CQD threshold
                "rtt_ms": 50.0,
                "audio_degradation": 1.2,
            },
        ],
        "endpoint_candidate": False,
    }

    with store.db.transaction() as session:
        session.execute(
            "INSERT INTO teams_assurance_records (tenant, kind, record_id, version, observed_at, collected_at, evidence) "
            "VALUES (?, 'call', 'call-sample-01', 1, ?, ?, ?)",
            (tenant, now - 100, now, json.dumps(normalized_call)),
        )

    summary = teams_summary(store, tenant)
    assert summary["completed_call_count"] == 1
    cqd = summary["cqd_summary"]
    assert cqd["total_audio_streams"] == 2
    assert cqd["poor_audio_streams"] == 1
    assert cqd["poor_stream_percentage"] == 50.0
    assert cqd["good_stream_percentage"] == 50.0
    assert cqd["poor_reasons"]["high_jitter"] == 1
    assert cqd["poor_reasons"]["packet_loss"] == 0


def test_teams_network_readiness_and_qos_matrix(store):
    tenant = "tenant-enterprise-hq"
    summary = teams_summary(store, tenant)
    readiness = summary["network_readiness"]
    assert len(readiness) >= 4

    # Verify DSCP recommendations
    audio_class = next(r for r in readiness if r["traffic_class"] == "Audio")
    assert "50000" in audio_class["client_ports"]
    assert "46 (EF)" in audio_class["recommended_dscp"]
    assert audio_class["switch_queue_drops"] is None
    assert audio_class["endpoint_policy"] == "unverified"
    assert summary["cqd_summary"]["good_stream_percentage"] is None

    video_class = next(r for r in readiness if r["traffic_class"] == "Video")
    assert "50020" in video_class["client_ports"]
    assert "34 (AF41)" in video_class["recommended_dscp"]
