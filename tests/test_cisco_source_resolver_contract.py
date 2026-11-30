from pathlib import Path
import sys


PLATFORM = Path(__file__).resolve().parents[1] / "network observability/platform"
sys.path.insert(0, str(PLATFORM))

from nawari.cisco_source_resolver import AttributionStatus, CiscoSourceResolver


def test_referenced_peer_ip_is_not_promoted_to_log_origin():
    resolver = CiscoSourceResolver()
    record = resolver.parse_syslog(
        "%OSPF-4-ERRRCV: invalid packet from neighbor 10.5.1.6 on Interface Gi0/4"
    )
    result = resolver.resolve_source(
        record,
        canonical_devices=[{
            "canonical_id": "peer-router",
            "name": "Peer Router",
            "management_ip": "10.5.1.6",
            "authoritative_source": "snmp",
            "trust_score": 1.0,
        }],
    )
    assert record.explicit_ip == "10.5.1.6"
    assert result.attribution_status == AttributionStatus.UNRESOLVED.value
    assert result.management_ip is None
    assert "referenced peer" in result.evidence_trail


def test_resolver_normalizes_interface_without_discovery_runtime():
    record = CiscoSourceResolver().parse_syslog(
        "%LINK-3-UPDOWN: Interface GigabitEthernet1/0/25, changed state to up"
    )
    assert record.cisco_interface_short == "Gi1/0/25"
    assert record.cisco_interface_long == "GigabitEthernet1/0/25"
