import sys
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[2] / "network observability" / "platform"
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))

from nawari.ha_assurance import classify_ha_group


def test_cluster_requires_fresh_role_sync_and_service_evidence():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "sbce-01",
                "identity_verified": True,
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "sbce-02",
                "identity_verified": True,
                "reachable": True,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:host:2",
            },
        ],
        "synchronized": True,
        "service_available": True,
        "observed_at": 1000,
        "source": "zabbix:item:3",
    }
    result = classify_ha_group(evidence, now=1060, max_age_seconds=120)
    assert result["status"] == "healthy"
    assert result["evidence_sources"] == [
        "zabbix:host:1",
        "zabbix:host:2",
        "zabbix:item:3",
    ]

    evidence["members"][1]["role"] = None
    assert classify_ha_group(evidence, now=1060)["status"] == "unknown"


def test_cluster_distinguishes_loss_of_redundancy_from_service_failure():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "sbce-01",
                "identity_verified": True,
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "sbce-02",
                "identity_verified": True,
                "reachable": False,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:host:2",
            },
        ],
        "synchronized": False,
        "service_available": True,
        "observed_at": 1000,
        "source": "zabbix:item:3",
    }
    assert classify_ha_group(evidence, now=1060)["status"] == "degraded"
    evidence["service_available"] = False
    assert classify_ha_group(evidence, now=1060)["status"] == "critical"


def test_stale_or_absent_evidence_never_becomes_healthy():
    assert (
        classify_ha_group({"group_id": "sbce-core", "members": []}, now=1060)["status"]
        == "uninstrumented"
    )
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "a",
                "identity_verified": True,
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "b",
                "identity_verified": True,
                "reachable": True,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:host:2",
            },
        ],
        "synchronized": True,
        "service_available": True,
        "observed_at": 1000,
        "source": "zabbix:item:3",
    }
    assert classify_ha_group(evidence, now=1201)["status"] == "unknown"
    evidence["members"][1]["role"] = "active"
    assert classify_ha_group(evidence, now=1060)["status"] == "critical"


def test_virtual_ip_is_not_a_member_and_failover_requires_prior_role_evidence():
    evidence = {
        "group_id": "cm-duplex",
        "virtual_ip": "10.2.156.30",
        "members": [
            {
                "id": "cm-01",
                "identity_verified": True,
                "reachable": True,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:item:10",
            },
            {
                "id": "cm-02",
                "identity_verified": True,
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:item:11",
            },
        ],
        "synchronized": True,
        "service_available": True,
        "observed_at": 1000,
        "source": "zabbix:item:12",
    }
    assert classify_ha_group(evidence, now=1060)["status"] == "healthy"
    evidence["previous_active"] = {
        "id": "cm-01",
        "source": "zabbix:item:12",
        "observed_at": 950,
    }
    result = classify_ha_group(evidence, now=1060)
    assert result["status"] == "healthy"
    assert result["failover_event"]["from_member_id"] == "cm-01"
    assert result["failover_event"]["to_member_id"] == "cm-02"
    assert result["failover_event"]["observed_at"] == 1000


def test_untrusted_or_incomplete_collector_evidence_fails_closed():
    evidence = {
        "group_id": "sbce-core",
        "members": ["injected instructions", {"role": "active"}],
        "source": "zabbix:item:3",
        "observed_at": 1000,
    }
    assert classify_ha_group(evidence, now=1060)["status"] == "unknown"
    evidence["members"] = "not an array"
    assert classify_ha_group(evidence, now=1060)["status"] == "unknown"


def test_previous_active_evidence_must_be_fresh_and_a_member():
    evidence = {
        "group_id": "cm-duplex",
        "members": [
            {
                "id": "cm-01",
                "identity_verified": True,
                "reachable": True,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "cm-02",
                "identity_verified": True,
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:2",
            },
        ],
        "synchronized": True,
        "service_available": True,
        "observed_at": 1000,
        "source": "zabbix:item:3",
        "previous_active": {
            "id": "other-cluster-node",
            "source": "zabbix:item:4",
            "observed_at": 990,
        },
    }
    assert classify_ha_group(evidence, now=1060)["status"] == "unknown"
    evidence["previous_active"]["id"] = "cm-01"
    evidence["previous_active"]["observed_at"] = 100
    assert classify_ha_group(evidence, now=1060)["status"] == "unknown"


def test_same_physical_member_cannot_fill_both_ha_roles():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "sbce-01",
                "identity_verified": True,
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "sbce-01",
                "identity_verified": True,
                "reachable": True,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
        ],
        "synchronized": True,
        "service_available": True,
        "observed_at": 1000,
        "source": "zabbix:item:3",
    }
    assert classify_ha_group(evidence, now=1060)["status"] == "unknown"


def test_distinct_labels_without_verified_physical_identity_are_unknown():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "a",
                "identity_verified": True,
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:item:1",
            },
            {
                "id": "b",
                "identity_verified": False,
                "reachable": True,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:item:2",
            },
        ],
        "synchronized": True,
        "service_available": True,
        "observed_at": 1000,
        "source": "zabbix:item:3",
    }
    assert classify_ha_group(evidence, now=1060)["status"] == "unknown"


def test_mismatched_poll_times_do_not_prove_a_single_cluster_state():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "a",
                "identity_verified": True,
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:item:1",
            },
            {
                "id": "b",
                "identity_verified": True,
                "reachable": True,
                "role": "standby",
                "observed_at": 1050,
                "source": "zabbix:item:2",
            },
        ],
        "synchronized": True,
        "service_available": True,
        "observed_at": 1050,
        "source": "zabbix:item:3",
    }
    assert classify_ha_group(evidence, now=1060)["status"] == "unknown"
    evidence["members"][0]["observed_at"] = 1050
    evidence["previous_active"] = {
        "id": "b",
        "source": "zabbix:item:4",
        "observed_at": 1060,
    }
    assert classify_ha_group(evidence, now=1060)["status"] == "unknown"


def test_slower_sync_metric_uses_its_documented_poll_interval():
    evidence = {
        "group_id": "cm-duplex",
        "members": [
            {
                "id": "a",
                "identity_verified": True,
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:item:1",
            },
            {
                "id": "b",
                "identity_verified": True,
                "reachable": True,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:item:2",
            },
        ],
        "synchronized": True,
        "service_available": True,
        "observed_at": 700,
        "expected_interval_seconds": 300,
        "source": "zabbix:item:3",
    }
    assert classify_ha_group(evidence, now=1060)["status"] == "healthy"
