"""Source metadata, access isolation and preserved measurement semantics."""
import io
import json
import importlib.util
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,urlopen
import pytest
from nawari import microsoft_endpoints,synthetic_service
from nawari.server import make_server
from nawari.store import Store

@pytest.fixture
def lab(tmp_path):
    return Store(str(tmp_path/'workspace.db'))

def test_microsoft_feed_provenance_and_removals(lab):
    class Source:
        version = "2026111700"

        def open(self, request, timeout):
            url = request.full_url
            assert url.startswith("https://endpoints.office.com/")
            if "/version/" in url:
                payload = {"latest": self.version}
            elif "/changes/" in url:
                payload = [{"remove": {"urls": ["*.example.com"]}, "add": {"effectiveDate": "20261201"}}]
            else:
                payload = [{"id": 1, "serviceArea": "Exchange", "required": True, "category": "Optimize",
                            "urls": ["*.example.com"] if self.version.endswith("0") else ["outlook.office.com"]}]
            return io.BytesIO(json.dumps(payload).encode())

    client = "7abd3149-c55a-4a69-9421-8c508c6f0ad3"
    source = Source()
    microsoft_endpoints.refresh(lab, client, source)
    source.version = "2026111701"
    microsoft_endpoints.refresh(lab, client, source)
    with lab.db.transaction() as session:
        document = json.loads(session.one("SELECT document FROM microsoft_endpoint_catalog")["document"])
    assert document["changes"][0]["remove"]["urls"] == ["*.example.com"]
    assert document["endpoints"][0]["required"]
    assert synthetic_service.workspace(lab, "fixture")["checks"] == []

def test_config_routes_require_admin_and_scope_writes_to_tenant(lab):
    reader = "fixture-reader-synthetic-audit-token"
    admin = "fixture-admin-synthetic-audit-token"
    lab.operator(reader, "http-audit")
    lab.operator(admin, "http-audit", role="admin")
    with make_server(lab, port=0) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        endpoint = f"http://127.0.0.1:{server.server_port}/api/v1/synthetic-service/services"
        body = json.dumps({"tenant": "unrelated", "service_id": "submitted-booking", "name": "Booking",
                           "category": "Airline Business Systems", "owner": "lab", "criticality": "fixture",
                           "environment": "synthetic_lab"}).encode()
        try:
            with pytest.raises(HTTPError) as denied:
                urlopen(Request(endpoint, data=body, headers={"Authorization": f"Bearer {reader}"}), timeout=3)
            assert denied.value.code == 403
            with urlopen(Request(endpoint, data=body, headers={"Authorization": f"Bearer {admin}"}), timeout=3) as response:
                assert response.status == 200
            with lab.db.transaction() as session:
                assert session.one("SELECT tenant FROM synthetic_service_profiles WHERE service_id='submitted-booking'")["tenant"] == "http-audit"
        finally:
            server.shutdown()
            worker.join()

def test_icmp_evidence_and_cumulative_phase_units():
    spec = importlib.util.spec_from_file_location('external_icmp', Path(__file__).parents[1]/'monitoring/zabbix/external/icmp_probe.py')
    external = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(external)
    parse_echo = external.parse_echo
    from nawari.synthetic_measurement import result_fields
    from scripts.compare_service_icmp import curl_phases

    parsed = parse_echo("icmp_seq=0 time=15 ms\nicmp_seq=2 time=25 ms\n4 packets transmitted, 2 received", "192.0.2.1")
    assert parsed["icmp_rtt_ms"] == 20
    assert parsed["icmp_loss_pct"] == 50
    assert parsed["icmp_packets_received"] == 2
    assert result_fields(parsed)["latency_label"] == "ICMP echo RTT"
    blocked = parse_echo("4 packets transmitted, 0 packets received", "192.0.2.1")
    assert blocked["icmp_rtt_ms"] is None and blocked["icmp_loss_pct"] == 100
    assert "icmp_loss_pct" not in parse_echo("ping: permission denied", "192.0.2.1")
    assert result_fields({"kind": "http", "http_total_ms": 310, "rtt_ms": 310})["rtt_ms"] is None
    assert result_fields({"kind": "http", "dns_lookup_ms": 18})["latency_ms"] is None
    assert result_fields({"kind": "browser", "tcp_connect_ms": 47})["latency_ms"] is None
    assert result_fields({"protocol": "TCP", "avg_rtt_ms": 47})["latency_label"] == "TCP connect time"
    assert result_fields({"kind": "dns", "dns_lookup_ms": 18})["packet_loss_pct"] is None
    assert curl_phases(.018, .065, .156, .309, .310) == pytest.approx(
        {"dns_ms": 18, "tcp_ms": 47, "tls_ms": 91, "https_ttfb_ms": 153, "https_total_ms": 310})
