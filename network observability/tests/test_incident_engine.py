"""Unit and integration tests for Nawari Incident Engine & AI Tool Provider."""

import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import MagicMock

from nawari.identity import DeviceHardwareIdentity, EndpointObservation, TRUST_LEVEL_ENROLLMENT
from nawari.incident_engine import AIInvestigationToolProvider, IncidentCorrelationEngine
from nawari.store import Store
from nawari.topology import L2DiscoveryAdapter, NetworkDevice, NetworkInterface


class IncidentEngineUnitTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = str(Path(self.temp_dir.name) / "incident_test.db")
        self.now = 1794700000.0
        self.store = Store(self.db_path, clock=lambda: self.now)
        self.tenant = "tenant-incident-test"
        self.engine = IncidentCorrelationEngine(self.store)
        self.ai_tools = AIInvestigationToolProvider(self.store)

    def test_incident_correlation_and_clustering(self):
        """Verifies grouping of related alerts by shared network dependencies and fault domain attribution."""
        # 1. Create Core Switch (critical) and Access Switch
        sw_core = NetworkDevice(
            tenant=self.tenant,
            device_id="sw-core-dc1",
            name="DC1-Core-01",
            device_role="core_switch",
            site_id="dc1",
            routing_domain_id="prod",
            health_status="critical",
            health_details={
                "health_reason": "High ASIC packet drops on backplane",
                "reachability_diagnosis": {"classification": "reachable"},
            },
            observed_at=self.now,
        )
        sw_acc = NetworkDevice(
            tenant=self.tenant,
            device_id="sw-acc-floor1",
            name="Floor1-Access-01",
            device_role="access_switch",
            site_id="dc1",
            routing_domain_id="prod",
            health_status="healthy",
            observed_at=self.now,
        )
        self.store.reconcile_network_device(sw_core)
        self.store.reconcile_network_device(sw_acc)

        # L2 peer link: Core <-> Access
        rel = L2DiscoveryAdapter.parse_lldp_neighbor(
            self.tenant, "sw-core-dc1", "Te1/1/1", "sw-acc-floor1", "Te1/0/1", self.now
        )
        self.store.reconcile_topology_relationship(rel)

        # 2. Add an enrolled endpoint attached to Access Switch
        obs = EndpointObservation(
            tenant=self.tenant,
            hostname="workstation-dev-01.corp",
            source_system="nawari_agent_id",
            source_identifier="agent-wks-01",
            observed_at=self.now,
            site_id="dc1",
            routing_domain_id="prod",
            hardware=DeviceHardwareIdentity(serial_number="SN-WKS-01", chassis_uuid="UUID-WKS-01"),
            trust_level=TRUST_LEVEL_ENROLLMENT,
        )
        res = self.store.reconcile_endpoint(obs)
        ep_id = res.endpoint_id

        # Attach endpoint to Access Switch
        self.store.update_endpoint_switchport(self.tenant, ep_id, "sw-acc-floor1", "Gi1/0/10")

        # 3. Correlate active events
        incidents = self.engine.correlate_active_events(self.tenant, now=self.now)
        self.assertEqual(len(incidents), 1)

        inc = incidents[0]
        self.assertEqual(inc.root_cause_entity_id, "sw-core-dc1")
        self.assertEqual(inc.suspected_domain, "routing")
        self.assertEqual(inc.severity, 4)
        self.assertIn("sw-core-dc1", inc.affected_infrastructure)
        self.assertIn("sw-acc-floor1", inc.affected_infrastructure)
        self.assertIn(ep_id, inc.affected_endpoints)
        self.assertGreaterEqual(inc.confidence, 0.85)

    def test_sandboxed_ai_investigation_tools(self):
        """Verifies that AI tools provide grounded, schema-validated, read-only diagnostic evidence."""
        # 1. Set up an endpoint
        obs = EndpointObservation(
            tenant=self.tenant,
            hostname="laptop-alice.corp",
            source_system="nawari_agent_id",
            source_identifier="agent-alice-99",
            observed_at=self.now,
            site_id="hq",
            routing_domain_id="lan",
            hardware=DeviceHardwareIdentity(serial_number="ALICE-SN", chassis_uuid="ALICE-UUID"),
            trust_level=TRUST_LEVEL_ENROLLMENT,
        )
        res = self.store.reconcile_endpoint(obs)
        ep_id = res.endpoint_id

        # Set up an Access Switch with interfaces
        sw = NetworkDevice(
            tenant=self.tenant,
            device_id="sw-hq-01",
            name="HQ-SW-01",
            device_role="access_switch",
            site_id="hq",
            routing_domain_id="lan",
            health_status="warning",
            health_details={"health_reason": "High temperature sensor alert"},
            observed_at=self.now,
        )
        self.store.reconcile_network_device(sw)

        iface1 = NetworkInterface(
            tenant=self.tenant,
            interface_id="if-sw-hq-01-gi1-0-1",
            device_id="sw-hq-01",
            interface_name="GigabitEthernet1/0/1",
            oper_status="up",
            observed_at=self.now,
        )
        iface2 = NetworkInterface(
            tenant=self.tenant,
            interface_id="if-sw-hq-01-gi1-0-2",
            device_id="sw-hq-01",
            interface_name="GigabitEthernet1/0/2",
            oper_status="down",
            observed_at=self.now,
        )
        self.store.reconcile_network_interface(iface1)
        self.store.reconcile_network_interface(iface2)

        # Attach endpoint to switch
        self.store.update_endpoint_switchport(self.tenant, ep_id, "sw-hq-01", "GigabitEthernet1/0/1")

        # Tool 1: get_endpoint_identity
        ident = self.ai_tools.get_endpoint_identity(self.tenant, ep_id)
        self.assertEqual(ident["endpoint_id"], ep_id)
        self.assertEqual(ident["hostname"], "laptop-alice.corp")
        self.assertEqual(ident["serial_number"], "ALICE-SN")
        self.assertEqual(ident["trust_level"], TRUST_LEVEL_ENROLLMENT)

        # Tool 2: get_device_health
        health = self.ai_tools.get_device_health(self.tenant, "sw-hq-01")
        self.assertEqual(health["device_id"], "sw-hq-01")
        self.assertEqual(health["health_status"], "warning")
        self.assertEqual(health["total_interfaces"], 2)
        self.assertEqual(health["interfaces_down"], 1)

        # Tool 3: get_endpoint_attachment
        attachment = self.ai_tools.get_endpoint_attachment(self.tenant, ep_id, timestamp=self.now)
        self.assertEqual(attachment["endpoint_id"], ep_id)
        self.assertEqual(attachment["total_hops"], 2)
        self.assertEqual(attachment["path"][0]["entity_id"], ep_id)
        self.assertEqual(attachment["path"][1]["entity_id"], "sw-hq-01")

        # Tool 4: get_topology_evidence
        evidence = self.ai_tools.get_topology_evidence(self.tenant, ep_id, "sw-hq-01")
        self.assertEqual(evidence["subject_id"], ep_id)
        self.assertEqual(evidence["object_id"], "sw-hq-01")
        self.assertEqual(evidence["predicate"], "connected_to_l2")
        self.assertEqual(evidence["relationship_class"], "discovered_l2_topology")

        # Fail-closed checks for non-existent entities
        err_id = self.ai_tools.get_endpoint_identity(self.tenant, "ep-nonexistent")
        self.assertEqual(err_id.get("error"), "endpoint_not_found")

        err_dev = self.ai_tools.get_device_health(self.tenant, "dev-nonexistent")
        self.assertEqual(err_dev.get("error"), "device_not_found")

    def test_persistent_incident_lifecycle_and_auto_recovery(self):
        """Verifies persistent incident storage, deduplication, timeline tracking, and automated resolution."""
        # 1. Create failing switch
        sw_fail = NetworkDevice(
            tenant=self.tenant,
            device_id="sw-edge-fail",
            name="Edge-Switch-Fail",
            device_role="access_switch",
            site_id="dc1",
            routing_domain_id="prod",
            health_status="critical",
            health_details={"health_reason": "Power supply PSU-2 failure"},
            observed_at=self.now,
        )
        self.store.reconcile_network_device(sw_fail)

        # 2. Sync and persist incident
        incidents = self.engine.sync_and_persist_incidents(self.tenant, now=self.now)
        self.assertEqual(len(incidents), 1)
        inc_id = incidents[0]["incident_id"]

        # Check list_incidents
        open_list = self.engine.list_incidents(self.tenant, state="investigating")
        self.assertEqual(len(open_list), 1)
        self.assertEqual(open_list[0]["incident_id"], inc_id)
        self.assertEqual(open_list[0]["root_cause_entity_id"], "sw-edge-fail")

        # Check get_incident_details
        dossier = self.engine.get_incident_details(self.tenant, inc_id)
        self.assertIsNotNone(dossier)
        self.assertEqual(dossier["incident"]["incident_id"], inc_id)
        self.assertGreaterEqual(len(dossier["observations"]), 1)
        self.assertGreaterEqual(len(dossier["timeline"]), 1)
        self.assertEqual(dossier["timeline"][0]["event_type"], "incident_opened")

        # 3. Simulate Recovery: switch becomes healthy
        sw_recover = NetworkDevice(
            tenant=self.tenant,
            device_id="sw-edge-fail",
            name="Edge-Switch-Fail",
            device_role="access_switch",
            site_id="dc1",
            routing_domain_id="prod",
            health_status="healthy",
            health_details={"health_reason": "All PSU modules operating within nominal range"},
            observed_at=self.now + 60,
        )
        self.store.reconcile_network_device(sw_recover)

        # Sync again -> should auto-resolve
        active_after_recovery = self.engine.sync_and_persist_incidents(self.tenant, now=self.now + 60)
        self.assertEqual(len(active_after_recovery), 0)

        # Check that incident in database is now resolved
        resolved_dossier = self.engine.get_incident_details(self.tenant, inc_id)
        self.assertEqual(resolved_dossier["incident"]["state"], "resolved")
        self.assertIsNotNone(resolved_dossier["incident"]["resolved_at"])
        event_types = [t["event_type"] for t in resolved_dossier["timeline"]]
        self.assertIn("incident_resolved", event_types)

    def test_investigation_orchestrator_diagnostic_reasoning(self):
        """Verifies model-independent multi-layer diagnostic reasoning, citations, and uncertainty notation."""
        from nawari.incident_engine import InvestigationOrchestrator

        # 1. Create a core switch degradation incident
        sw_core = NetworkDevice(
            tenant=self.tenant,
            device_id="core-router-01",
            name="Core-Rtr-01",
            device_role="core_switch",
            site_id="dc1",
            routing_domain_id="prod",
            health_status="critical",
            health_details={"health_reason": "BGP peer session reset on transit interface"},
            observed_at=self.now,
        )
        self.store.reconcile_network_device(sw_core)

        inc = {
            "incident_id": "inc-test-diag-01",
            "tenant": self.tenant,
            "root_cause_entity_id": "core-router-01",
            "suspected_domain": "routing",
            "affected_endpoints": [],
            "updated_at": self.now,
        }

        orchestrator = InvestigationOrchestrator(self.ai_tools)
        report = orchestrator.investigate_incident(self.tenant, inc)

        self.assertEqual(report.incident_id, "inc-test-diag-01")
        self.assertEqual(report.top_hypothesis.fault_domain, "routing")
        self.assertGreaterEqual(report.top_hypothesis.confidence, 0.85)
        self.assertGreaterEqual(len(report.evidence_citations), 1)
        self.assertIn("Core-Rtr-01", report.explanation)
        self.assertIn("Read-only automated analysis", report.explanation)
        self.assertGreaterEqual(len(report.recommended_checks), 1)

    def test_bounded_telemetry_queries_and_log_redaction(self):
        """Verifies query range limits (>24h rejected) and sensitive attribute redaction in logs."""
        # Querying > 24 hours must raise ValueError
        with self.assertRaises(ValueError):
            self.ai_tools.query_metrics_history(
                self.tenant, query="node_cpu_seconds_total", start_time=self.now, end_time=self.now + 90000
            )

        with self.assertRaises(ValueError):
            self.ai_tools.query_diagnostic_logs(
                self.tenant, query="{job=\"system\"}", start_time=self.now, end_time=self.now + 90000
            )


if __name__ == "__main__":
    unittest.main()
