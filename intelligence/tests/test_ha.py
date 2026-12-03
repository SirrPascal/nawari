from intelligence.ha import classify_ha_group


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
    assert classify_ha_group(evidence, now=1060)["status"] == "healthy"
    evidence["previous_active_id"] = "cm-01"
    assert classify_ha_group(evidence, now=1060)["status"] == "failover"
