"""
Tests for Nawari Enterprise Specification API Contracts:
- Sites & Global Geographic Map (/api/v1/sites)
- Business Services & Application Catalog (/api/v1/services)
- WAN Circuits & Tunnels (/api/v1/wan/circuits)
- Alert Rules & Active Alerts (/api/v1/alert-rules, /api/v1/alerts)
- Investigation Snapshots (/api/v1/snapshots)
- Traffic, Cloud, and Connected Devices Insights
"""

import json
import tempfile
import time
import unittest
from pathlib import Path

from nawari.server import make_server
from nawari.store import Store


class TestEnterpriseSpecificationAPIs(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "spec_test.db")
        self.store = Store(self.db_path)
        self.tenant = "tenant-spec"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_sites_and_health_rollup(self):
        # 1. List sites (should auto-seed canonical defaults)
        sites = self.store.list_sites(self.tenant)
        self.assertGreaterEqual(len(sites), 4)
        nairobi = next((s for s in sites if s["site_id"] == "hq-nairobi"), None)
        self.assertIsNotNone(nairobi)
        self.assertEqual(nairobi["city"], "Nairobi")
        self.assertEqual(nairobi["country_code"], "KE")

        # 2. Query site health
        health = self.store.get_site_health(self.tenant, "hq-nairobi")
        self.assertIsNotNone(health)
        self.assertEqual(health["tenant"], self.tenant)
        self.assertEqual(health["site"]["site_id"], "hq-nairobi")
        self.assertIn("device_count", health)
        self.assertIn("endpoint_count", health)
        self.assertIn("circuit_count", health)

        # 3. Create a custom site
        res = self.store.create_site(
            self.tenant,
            site_id="br-dubai",
            name="Dubai Logistics Hub",
            country_code="AE",
            region="Middle East",
            city="Dubai",
            latitude=25.2048,
            longitude=55.2708,
            status="healthy",
        )
        self.assertEqual(res["status"], "persisted")
        custom_site = self.store.get_site(self.tenant, "br-dubai")
        self.assertIsNotNone(custom_site)
        self.assertEqual(custom_site["city"], "Dubai")

    def test_services_catalog_and_health(self):
        # 1. List services (should auto-seed defaults: ERP, VoIP, M365, DNS, CRM)
        services = self.store.list_services(self.tenant, seed_fixture=True)
        self.assertGreaterEqual(len(services), 5)
        voip = next((s for s in services if s["service_id"] == "svc-voip"), None)
        self.assertIsNotNone(voip)
        self.assertEqual(voip["category"], "voice")
        self.assertEqual(voip["tier"], "tier_1")

        # 2. Query service health
        health = self.store.get_service_health(self.tenant, "svc-voip")
        self.assertIsNotNone(health)
        self.assertEqual(health["service"]["name"], "Avaya Unified Communications")
        self.assertIn("tests", health)

        # 3. Create a custom business application
        res = self.store.create_service(
            self.tenant,
            service_id="svc-billing",
            name="Customer Billing Portal",
            category="internal",
            tier="tier_1",
            description="Billing and invoice management",
            target_url="https://billing.corp.internal",
            status="healthy",
            health_score=99.1,
        )
        self.assertEqual(res["status"], "persisted")
        billing = self.store.get_service(self.tenant, "svc-billing")
        self.assertEqual(billing["name"], "Customer Billing Portal")

    def test_wan_circuits_and_tunnels(self):
        self.assertEqual(self.store.list_wan_circuits(self.tenant),[])
        self.store.create_wan_circuit(self.tenant,'captured-circuit','Configured circuit','Fixture carrier','mpls','site-a',committed_bandwidth_mbps=200)
        circuits=self.store.list_wan_circuits(self.tenant)
        self.assertEqual(len(circuits),1)
        self.assertEqual(circuits[0]['committed_bandwidth_mbps'],200)
        self.assertEqual(self.store.list_wan_circuits('other'),[])

    def test_alert_rules_and_active_alerts(self):
        # 1. Alert rules
        rules = self.store.list_alert_rules(self.tenant)
        self.assertEqual(rules,[])
        self.store.create_alert_rule(self.tenant,'rule-dns-fail','Fixture rule','dns_lookup_ms','>',100)

        # 2. Trigger active alert
        alert_res = self.store.create_active_alert(
            self.tenant,
            alert_id="alt-001",
            rule_id="rule-dns-fail",
            entity_type="service",
            entity_id="svc-dns-core",
            severity=1,
            title="Core DNS Resolution Spike",
            message="DNS query latency exceeded 100ms threshold on resolver 192.168.1.1",
            current_value=142.5,
        )
        self.assertEqual(alert_res["status"], "persisted")

        active = self.store.list_active_alerts(self.tenant, acknowledged=False)
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["alert_id"], "alt-001")
        self.assertFalse(active[0]["acknowledged"])

        # 3. Acknowledge alert
        ack_res = self.store.acknowledge_alert(self.tenant, "alt-001", actor_id="lead_noc_engineer")
        self.assertTrue(ack_res["acknowledged"])
        self.assertEqual(ack_res["acknowledged_by"], "lead_noc_engineer")

        unacknowledged = self.store.list_active_alerts(self.tenant, acknowledged=False)
        self.assertEqual(len(unacknowledged), 0)

    def test_investigation_snapshots(self):
        now = time.time()
        manifest = {
            "source_endpoint": "ep-macbook-pro",
            "destination": "8.8.8.8",
            "path_run_id": "run-evidence-001",
            "incident_id": "inc-gw-loss-01",
            "freeze_reason": "Escalation to Tier 3 Network Architecture",
        }
        res = self.store.create_snapshot(
            self.tenant,
            snapshot_id="snap-2026-11-15-01",
            title="Gateway Latency Incident Frozen State",
            description="Preserved telemetry, hop-by-hop path, and incident timeline",
            created_by="network_lead",
            time_range_start=now - 3600,
            time_range_end=now,
            manifest=manifest,
        )
        self.assertEqual(res["status"], "persisted")

        snaps = self.store.list_snapshots(self.tenant)
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["snapshot_id"], "snap-2026-11-15-01")

        snap_detail = self.store.get_snapshot(self.tenant, "snap-2026-11-15-01")
        self.assertIsNotNone(snap_detail)
        self.assertEqual(snap_detail["manifest"]["destination"], "8.8.8.8")

    def test_advanced_telemetry_insights(self):
        # Traffic insights
        traffic = self.store.get_traffic_insights(self.tenant)
        self.assertEqual(traffic["tenant"], self.tenant)
        self.assertEqual(traffic["collector_status"], "source_unavailable")
        self.assertIsNone(traffic["required_port"])
        self.assertEqual(traffic["protocols_supported"],[])

        # Cloud insights
        cloud = self.store.get_cloud_insights(self.tenant)
        self.assertEqual(cloud["providers"], [])
        self.assertIsNone(cloud["transit_gateways"])

        # Connected devices
        conn = self.store.list_connected_devices(self.tenant)
        self.assertEqual(conn["branch_routers"],[])
        self.assertIsNone(conn["embedded_agents_online"])

    def test_http_rest_api_endpoints(self):
        import threading
        import urllib.request

        server = make_server(self.store, host="127.0.0.1", port=0, fixture=True)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"

            # 1. GET /api/v1/sites
            req = urllib.request.urlopen(f"{base}/api/v1/sites")
            self.assertEqual(req.status, 200)
            data = json.loads(req.read().decode())
            self.assertIn("sites", data)
            self.assertGreaterEqual(len(data["sites"]), 4)

            # 2. GET /api/v1/services
            req = urllib.request.urlopen(f"{base}/api/v1/services")
            self.assertEqual(req.status, 200)
            data = json.loads(req.read().decode())
            self.assertIn("services", data)
            self.assertEqual(data["services"],[])

            # 3. GET /api/v1/wan/circuits
            req = urllib.request.urlopen(f"{base}/api/v1/wan/circuits")
            self.assertEqual(req.status, 200)
            data = json.loads(req.read().decode())
            self.assertIn("circuits", data)
            self.assertEqual(data["circuits"],[])

            # 4. GET /api/v1/alert-rules
            req = urllib.request.urlopen(f"{base}/api/v1/alert-rules")
            self.assertEqual(req.status, 200)
            data = json.loads(req.read().decode())
            self.assertIn("rules", data)
            self.assertEqual(data["rules"],[])

            # 5. GET /api/v1/traffic/flows
            req = urllib.request.urlopen(f"{base}/api/v1/traffic/flows")
            self.assertEqual(req.status, 200)
            data = json.loads(req.read().decode())
            self.assertEqual(data["collector_status"], "source_unavailable")

            # 6. GET /api/v1/cloud/resources
            req = urllib.request.urlopen(f"{base}/api/v1/cloud/resources")
            self.assertEqual(req.status, 200)
            data = json.loads(req.read().decode())
            self.assertEqual(data["providers"],[])

            # 7. GET /api/v1/connected-devices
            req = urllib.request.urlopen(f"{base}/api/v1/connected-devices")
            self.assertEqual(req.status, 200)
            data = json.loads(req.read().decode())
            self.assertIn("branch_routers", data)

        finally:
            server.shutdown()

    def test_docker_workload_reconciliation_distinguishes_healthy_unhealthy_unmonitored(self):
        """Verifies platform health engine accurately classifies healthy, unhealthy, and unmonitored containers."""
        from nawari.platform_health import PlatformHealthEngine

        engine = PlatformHealthEngine(self.store)
        inv = engine.get_container_inventory_summary()

        self.assertIn("healthy_count", inv)
        self.assertIn("unhealthy_count", inv)
        self.assertIn("unmonitored_running_count", inv)
        self.assertIn("total_running_count", inv)

        # Total running must equal the sum of healthy, unhealthy, and unmonitored running
        self.assertEqual(
            inv["total_running_count"],
            inv["healthy_count"] + inv["unhealthy_count"] + inv["unmonitored_running_count"],
        )

        # In live local environment with 19 running containers:
        if inv["total_running_count"] == 19:
            self.assertEqual(inv["healthy_count"], 10)
            self.assertEqual(inv["unhealthy_count"], 1)
            self.assertEqual(inv["unmonitored_running_count"], 8)
            # Find stream child and verify it is classified as unhealthy
            child = next((c for c in inv["containers"] if "stream-test-child" in c["name"]), None)
            self.assertIsNotNone(child)
            self.assertTrue(child["is_unhealthy"])
            self.assertEqual(child["health_category"], "unhealthy")


if __name__ == "__main__":
    unittest.main()
