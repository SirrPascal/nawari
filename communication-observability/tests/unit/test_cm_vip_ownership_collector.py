"""A verified VIP certificate match can publish ownership, never HA health."""

import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[3] / "scripts/push_vip_ownership_telemetry.py"
SPEC = importlib.util.spec_from_file_location("cm_vip_ownership_collector", SCRIPT)
collector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collector)


def config():
    return {
        "identity_verified": True,
        "ownership_method_approved": True,
        "ca_file": "/approved/cm-ca.pem",
        "nodes": [
            {
                "name": "Hdq-AVCM1",
                "address": "10.2.156.26",
                "server_name": "cm1.example.test",
                "sha256": "a" * 64,
            },
            {
                "name": "Hdq-AVCM2",
                "address": "10.2.156.27",
                "server_name": "cm2.example.test",
                "sha256": "b" * 64,
            },
        ],
        "vip": {"address": "10.2.156.30", "server_name": "vip.example.test"},
        "zabbix_host": "Hdq-AVCM-VIP",
    }


def test_unique_verified_match_publishes_only_supplementary_ownership():
    cfg = config()
    result = collector.assess_ownership(
        cfg,
        lambda endpoint, ca_file: {
            "10.2.156.26": "a" * 64,
            "10.2.156.27": "b" * 64,
            "10.2.156.30": "b" * 64,
        }[endpoint["address"]],
    )

    assert result == {"avaya.cm.vip.active_cm": "Hdq-AVCM2"}


@pytest.mark.parametrize("change", ["shared", "unapproved", "unmatched"])
def test_ambiguous_or_unapproved_identity_emits_no_claim(change):
    cfg = config()
    fingerprints = {"10.2.156.26": "a" * 64, "10.2.156.27": "b" * 64, "10.2.156.30": "a" * 64}
    if change == "shared":
        cfg["nodes"][1]["sha256"] = "a" * 64
        fingerprints["10.2.156.27"] = "a" * 64
    elif change == "unapproved":
        cfg["ownership_method_approved"] = False
    else:
        fingerprints["10.2.156.30"] = "c" * 64

    with pytest.raises(collector.UnqualifiedOwnership):
        collector.assess_ownership(cfg, lambda endpoint, ca_file: fingerprints[endpoint["address"]])


def test_missing_approved_config_never_probes_or_publishes(monkeypatch):
    monkeypatch.delenv("NAWARI_CM_HA_CONFIG_FILE", raising=False)
    monkeypatch.setattr(collector, "assess_ownership", lambda config: pytest.fail("probed"))
    monkeypatch.setattr(collector, "publish", lambda config, values: pytest.fail("published"))

    assert collector.main([]) == 2


def test_zabbix_sender_requires_full_acceptance(monkeypatch):
    class Result:
        returncode = 0
        stdout = "processed: 0; failed: 1; total: 1"

    monkeypatch.setattr(collector.subprocess, "run", lambda *args, **kwargs: Result())
    with pytest.raises(RuntimeError, match="did not confirm"):
        collector.publish(config(), {"avaya.cm.vip.active_cm": "Hdq-AVCM2"})


def test_publisher_sends_one_ownership_item(monkeypatch):
    sent = []

    class Result:
        returncode = 0
        stdout = "processed: 1; failed: 0; total: 1"

    def sender(*args, **kwargs):
        sent.append(kwargs["input"])
        return Result()

    monkeypatch.setattr(collector.subprocess, "run", sender)
    collector.publish(config(), {"avaya.cm.vip.active_cm": "Hdq-AVCM2"})

    assert sent == ["Hdq-AVCM-VIP avaya.cm.vip.active_cm Hdq-AVCM2\n"]
