"""The JSON master receives only a fresh successful sanitized refresh."""

import importlib.util
import json
from pathlib import Path
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/send_capability_json.py"
spec = importlib.util.spec_from_file_location("send_capability_json", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def summary(**overrides):
    result = {
        "observed_at_utc": "2026-12-02T16:00:00+00:00",
        "refreshed_at_utc": "2026-12-02T16:01:00+00:00",
        "last_successful_refresh_utc": "2026-12-02T16:01:00+00:00",
        "entity_count": 14,
        "polling_configured": 100,
        "polling_fresh": 80,
        "polling_failed": 10,
        "polling_stale": 5,
        "polling_unsampled": 5,
        "event_driven_configured": 20,
        "event_driven_unsampled": 18,
        "refresh_duration_ms": 123,
        "refresh_status": "ok",
        "source_age_seconds": 60,
    }
    result.update(overrides)
    return result


def test_send_one_json_master_and_check_exact_receiver_acceptance():
    class Sender:
        def send(self, metrics):
            assert len(metrics) == 1
            assert metrics[0]["host"] == "nawari-capability"
            assert metrics[0]["key"] == "nawari.capability.snapshot"
            assert '"entity_count":14' in metrics[0]["value"]
            return type(
                "Response",
                (),
                {
                    "response": "success",
                    "processed": 1,
                    "failed": 0,
                    "total": 1,
                    "counts_reported": True,
                },
            )()

    assert (
        module.send(
            Sender(), lambda **kwargs: kwargs, "nawari-capability", summary(), now=1796227320
        )
        == 1
    )


@pytest.mark.parametrize(
    "change",
    [
        {"refresh_status": "error"},
        {"source_age_seconds": None},
        {"source_age_seconds": 901},
        {"polling_fresh": -1},
    ],
)
def test_bad_or_stale_summary_is_not_sent(change):
    class Sender:
        def send(self, metrics):
            raise AssertionError("must not send")

    with pytest.raises(ValueError):
        module.send(
            Sender(),
            lambda **kwargs: kwargs,
            "nawari-capability",
            summary(**change),
            now=1796227320,
        )


def test_sender_success_without_processed_count_is_rejected():
    class Sender:
        def send(self, metrics):
            return type(
                "Response",
                (),
                {
                    "response": "success",
                    "processed": 0,
                    "failed": 0,
                    "total": 0,
                    "counts_reported": False,
                },
            )()

    with pytest.raises(RuntimeError, match="not accepted"):
        module.send(
            Sender(), lambda **kwargs: kwargs, "nawari-capability", summary(), now=1796227320
        )


def test_refresh_summary_contract_matches_json_master_payload():
    scripts = str(Path(__file__).resolve().parents[2] / "scripts")
    sys.path.insert(0, scripts)
    from avaya_capability_refresh import summarize

    register = {
        "observed_at_utc": "2026-12-02T16:00:00+00:00",
        "devices": [
            {
                "items": [
                    {
                        "collection_mode": "polling",
                        "status": "COLLECTION FAILED",
                    }
                ],
            }
        ],
    }
    generated = summarize(register, "2026-12-02T16:00:10+00:00", 125)
    parsed = json.loads(module.payload(generated, now=1796227220))
    assert parsed["polling_failed"] == 1
    assert parsed["refresh_duration_ms"] == 125
    assert "devices" not in parsed
