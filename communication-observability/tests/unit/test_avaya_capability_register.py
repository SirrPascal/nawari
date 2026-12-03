"""Collection status must not be confused with configuration or vendor support."""

import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/avaya_capability_register.py"
spec = importlib.util.spec_from_file_location("avaya_capability_register", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def item(**overrides):
    result = {
        "itemid": "1",
        "hostid": "11037",
        "name": "Appliance CPU utilization",
        "type": "20",
        "status": "0",
        "state": "0",
        "lastclock": "0",
        "delay": "1m",
    }
    result.update(overrides)
    return result


def test_snmp_timeout_is_collection_failure_not_absent_configuration():
    assessed = module.assess_item(item(), 1_800, "2")
    assert assessed["status"] == "COLLECTION FAILED"
    assert assessed["configured"] is True
    assert assessed["vendor_support"] == "UNVERIFIED"


def test_event_driven_unsampled_item_is_not_failed_polling():
    assessed = module.assess_item(item(type="17", name="Enterprise Alarms", delay="0"), 1_800, "2")
    assert assessed["status"] == "CONFIGURED UNSAMPLED"
    assert assessed["collection_mode"] == "event_driven"


def test_hourly_item_can_be_fresh_after_twenty_minutes():
    assessed = module.assess_item(item(lastclock="600", delay="1h"), 1_800, "1")
    assert assessed["status"] == "COLLECTING"
    assert assessed["last_success_utc"] == "1970-01-01T00:10:00+00:00"


def test_unsupported_zabbix_item_state_is_not_vendor_unsupported():
    assessed = module.assess_item(item(state="1"), 1_800, "1")
    assert assessed["status"] == "COLLECTION FAILED"
    assert assessed["vendor_support"] == "UNVERIFIED"


def test_sip_service_port_is_not_a_network_interface():
    capabilities = module.classify_capabilities(
        item(name="SIP TLS Service Availability (Port 5061)", type="3")
    )
    assert "sip" in capabilities
    assert "interfaces" not in capabilities


def test_register_preserves_virtual_service_identity_and_detects_drift():
    profile = {
        "devices": [
            {
                "source_id": "10866",
                "display_name": "CM-VIP",
                "ip": "10.2.156.30",
                "device_type": "Virtual service",
                "capabilities": ["availability"],
            },
            {
                "source_id": None,
                "display_name": "Hdq-AVBRZ",
                "ip": "10.2.156.51",
                "device_type": "Application server",
                "capabilities": [],
            },
        ]
    }
    snapshot = {
        "observed_at_utc": "2026-12-02T16:00:00+00:00",
        "hosts": [
            {"hostid": "10866", "host": "vip", "interfaces": []},
            {
                "hostid": "11243",
                "host": "brz",
                "interfaces": [
                    {"type": "2", "ip": "10.2.156.51", "available": "2", "error_kind": "timeout"}
                ],
            },
        ],
        "items": [item(hostid="11243", name="Host CPU Utilization")],
    }
    report = module.build_register(profile, snapshot)
    vip, brz = report["devices"]
    assert vip["entity_kind"] == "virtual_service"
    assert vip["zabbix_host"] == "vip"
    assert vip["snmp_applicability"] == "NOT APPLICABLE"
    assert vip["snmp_interface"] == "NOT CONFIGURED"
    assert brz["configured_capabilities"] == ["resources"]
    assert brz["configured_profile_drift"] is True
    assert brz["observed_host_id"] == "11243"
    assert brz["collection"]["COLLECTION FAILED"] == 1


def test_vip_reports_configured_snmp_as_a_monitoring_mismatch():
    profile = {
        "devices": [
            {
                "source_id": "10866",
                "display_name": "CM-VIP",
                "ip": "10.2.156.30",
                "device_type": "Virtual service",
                "capabilities": ["availability"],
            }
        ]
    }
    snapshot = {
        "observed_at_utc": "2026-12-02T16:00:00+00:00",
        "hosts": [
            {
                "hostid": "10866",
                "host": "vip",
                "interfaces": [
                    {
                        "type": "2",
                        "ip": "10.2.156.30",
                        "available": "2",
                        "error_kind": "authentication",
                    }
                ],
            }
        ],
        "items": [item(hostid="10866", type="20")],
    }
    vip = module.build_register(profile, snapshot)["devices"][0]
    assert vip["snmp_interface"] == "UNAVAILABLE"
    assert vip["snmp_applicability"] == "NOT APPLICABLE"
    assert vip["virtual_endpoint_snmp_mismatch"] is True
