import sys
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[1] / "platform"
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))

from nawari.ha_assurance import classify_ha_group, verified_physical_member_ids  # noqa: E402

VERIFIED_MEMBER_IDS = frozenset({"a", "b", "cm-01", "cm-02", "sbce-01", "sbce-02"})


def assess(evidence, **kwargs):
    verified = kwargs.pop("verified_member_ids", VERIFIED_MEMBER_IDS)
    return classify_ha_group(evidence, verified_member_ids=verified, **kwargs)


def test_inventory_verifier_requires_unique_physical_serials_and_host_binding():
    class Inventory:
        devices = {
            "a": {
                "canonical_id": "a",
                "source_system": "zabbix",
                "source_id": "101",
                "serial_number": "SER-A",
                "device_type": "sbc",
                "environment": "production",
            },
            "b": {
                "canonical_id": "b",
                "source_system": "zabbix",
                "source_id": "102",
                "serial_number": "SER-B",
                "device_type": "sbc",
                "environment": "production",
            },
            "vip": {
                "canonical_id": "vip",
                "source_system": "zabbix",
                "source_id": "103",
                "serial_number": "SER-VIP",
                "device_type": "Virtual service",
                "environment": "production",
            },
        }

        def get_device(self, canonical_id):
            return self.devices.get(canonical_id)

    inventory = Inventory()
    assert verified_physical_member_ids(
        inventory, {"a": "101", "b": "102", "vip": "103"}
    ) == frozenset({"a", "b"})
    assert verified_physical_member_ids(inventory, {"a": "wrong"}) == frozenset()
    inventory.devices["b"]["serial_number"] = "SER-A"
    assert verified_physical_member_ids(inventory, {"a": "101", "b": "102"}) == frozenset()


def test_cluster_requires_fresh_role_sync_and_service_evidence():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "sbce-01",
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "sbce-02",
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
    result = assess(evidence, now=1060, max_age_seconds=120)
    assert result["status"] == "healthy"
    assert result["evidence_sources"] == [
        "zabbix:host:1",
        "zabbix:host:2",
        "zabbix:item:3",
    ]

    evidence["members"][1]["role"] = None
    assert assess(evidence, now=1060)["status"] == "unknown"


def test_cluster_distinguishes_loss_of_redundancy_from_service_failure():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "sbce-01",
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "sbce-02",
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
    assert assess(evidence, now=1060)["status"] == "degraded"
    evidence["service_available"] = False
    result = assess(evidence, now=1060)
    assert result["status"] == "critical"
    assert result["reason"] == "service_unavailable"
    assert result["service_status"] == "unavailable"


def test_stale_or_absent_evidence_never_becomes_healthy():
    assert assess({"group_id": "sbce-core", "members": []}, now=1060)["status"] == "uninstrumented"
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "a",
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "b",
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
    assert assess(evidence, now=1201)["status"] == "unknown"
    evidence["members"][1]["role"] = "active"
    result = assess(evidence, now=1060)
    assert result["status"] == "critical"
    assert result["reason"] == "conflicting_active_roles"
    assert result["redundancy_status"] == "split_brain"


def test_virtual_ip_is_not_a_member_and_failover_requires_prior_role_evidence():
    evidence = {
        "group_id": "cm-duplex",
        "virtual_ip": "10.2.156.30",
        "members": [
            {
                "id": "cm-01",
                "reachable": True,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:item:10",
            },
            {
                "id": "cm-02",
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
    assert assess(evidence, now=1060)["status"] == "healthy"
    evidence["previous_active"] = {
        "id": "cm-01",
        "source": "zabbix:item:12",
        "observed_at": 950,
    }
    result = assess(evidence, now=1060)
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
    assert assess(evidence, now=1060)["status"] == "unknown"
    evidence["members"] = "not an array"
    assert assess(evidence, now=1060)["status"] == "unknown"


def test_invalid_or_old_failover_history_does_not_poison_current_health():
    evidence = {
        "group_id": "cm-duplex",
        "members": [
            {
                "id": "cm-01",
                "reachable": True,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "cm-02",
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
    result = assess(evidence, now=1060)
    assert result["status"] == "healthy"
    assert result["failover_event"] is None
    evidence["previous_active"]["id"] = "cm-01"
    evidence["previous_active"]["observed_at"] = 100
    result = assess(evidence, now=1060)
    assert result["status"] == "healthy"
    assert result["failover_event"] is None


def test_failover_event_survives_current_redundancy_loss():
    evidence = {
        "group_id": "cm-duplex",
        "members": [
            {
                "id": "cm-01",
                "reachable": False,
                "role": "standby",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "cm-02",
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:2",
            },
        ],
        "synchronized": False,
        "service_available": True,
        "observed_at": 1000,
        "source": "zabbix:item:3",
        "previous_active": {"id": "cm-01", "source": "zabbix:item:4", "observed_at": 950},
    }
    result = assess(evidence, now=1060)
    assert result["status"] == "degraded"
    assert result["service_status"] == "available"
    assert result["redundancy_status"] == "lost"
    assert result["failover_event"]["to_member_id"] == "cm-02"


def test_multi_member_topology_is_not_classified_by_pair_policy():
    evidence = {"group_id": "switch-stack", "members": [{"id": "a"}, {"id": "b"}, {"id": "c"}]}
    result = assess(evidence, now=1060)
    assert result["status"] == "unknown"
    assert result["reason"] == "invalid_member_evidence"


def test_same_physical_member_cannot_fill_both_ha_roles():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "sbce-01",
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:host:1",
            },
            {
                "id": "sbce-01",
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
    assert assess(evidence, now=1060)["status"] == "unknown"


def test_distinct_labels_without_verified_physical_identity_are_unknown():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "a",
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:item:1",
            },
            {
                "id": "b",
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
    assert assess(evidence, now=1060, verified_member_ids={"a"})["status"] == "unknown"


def test_mismatched_poll_times_do_not_prove_a_single_cluster_state():
    evidence = {
        "group_id": "sbce-core",
        "members": [
            {
                "id": "a",
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:item:1",
            },
            {
                "id": "b",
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
    assert assess(evidence, now=1060)["status"] == "unknown"
    evidence["members"][0]["observed_at"] = 1050
    evidence["previous_active"] = {
        "id": "b",
        "source": "zabbix:item:4",
        "observed_at": 1060,
    }
    result = assess(evidence, now=1060)
    assert result["status"] == "healthy"
    assert result["failover_event"] is None


def test_slower_sync_metric_uses_its_documented_poll_interval():
    evidence = {
        "group_id": "cm-duplex",
        "members": [
            {
                "id": "a",
                "reachable": True,
                "role": "active",
                "observed_at": 1000,
                "source": "zabbix:item:1",
            },
            {
                "id": "b",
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
    # The interval in device-supplied data cannot extend freshness by itself.
    assert assess(evidence, now=1060)["status"] == "unknown"
    assert (
        assess(evidence, now=1060, freshness_policy={"zabbix:item:3": 300})["status"] == "healthy"
    )
