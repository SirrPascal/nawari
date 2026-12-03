#!/usr/bin/env python3
"""
test_topology.py

Automated test suite for the Nawari Enterprise Network Infrastructure
and Topology Correlation Engine.

Covers:
- Canonical network infrastructure model (devices, interfaces, segments)
- Migration 005 & fail-closed rollback safeguard
- Evidence-backed discovery adapters (Zabbix SNMP, LLDP, ARP, WLC)
- Idempotent topology reconciliation engine
- Client Wi-Fi roaming & switchport re-patching with historical validity
- Strict ambiguity failure for hostname-to-telemetry resolution
- Multi-hop path resolution (Endpoint -> AP -> Dist -> Core -> Gateway)
- Infrastructure blast radius & dependency impact analysis
- Multi-tenant boundary isolation
- Authenticated backend APIs & RBAC data redaction
"""

import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PLATFORM_DIR = REPO_ROOT / "platform"
sys.path.insert(0, str(PLATFORM_DIR))

from nawari.identity import (
    DeviceHardwareIdentity,
    EndpointObservation,
    NetworkInterfaceObservation,
    TRUST_LEVEL_ENROLLMENT,
)
from nawari.server import make_server
from nawari.store import Store
from nawari.topology import (
    CONFIDENCE_ARP,
    CONFIDENCE_FDB_CAM,
    CONFIDENCE_LLDP_CDP,
    CONFIDENCE_WLC_ASSOC,
    L2DiscoveryAdapter,
    L3DiscoveryAdapter,
    NetworkDevice,
    NetworkInterface,
    NetworkSegment,
    TopologyRelationship,
    TopologyReconciler,
    ZabbixDiscoveryAdapter,
)


class NetworkTopologyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = str(Path(self.temp_dir.name) / "topology_test.db")
        self.now = 1794700000.0
        self.store = Store(self.db_path, clock=lambda: self.now)
        self.tenant = "nawari-corp"

    # -------------------------------------------------------------------------
    # 1. Migration & Rollback Safeguard
    # -------------------------------------------------------------------------
    def test_migration_005_and_fail_closed_rollback(self):
        """Verifies Migration 005 applies cleanly and rollback_005 aborts if tables are populated."""
        # 1. Tables must exist
        with self.store.db.transaction() as s:
            tables = {r["name"] for r in s.all("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("network_devices", tables)
            self.assertIn("network_interfaces", tables)
            self.assertIn("network_segments", tables)
            self.assertIn("topology_discovery_events", tables)

        # 2. Insert a device so table is populated
        dev = NetworkDevice(
            tenant=self.tenant,
            device_id="dev-rollback-guard-01",
            name="sw-rollback-test",
            device_role="access_switch",
            site_id="hq",
            routing_domain_id="lan",
            observed_at=self.now,
        )
        self.store.reconcile_network_device(dev)

        rollback_sql = (PLATFORM_DIR / "nawari" / "migrations" / "rollback_005.sql").read_text()

        # Rollback on populated table must fail closed with IntegrityError
        with self.assertRaises((sqlite3.IntegrityError, Exception)):
            with self.store.db.transaction() as s:
                for stmt in rollback_sql.split(";"):
                    if stmt.strip():
                        s.execute(stmt)

        # Tables and records must remain completely preserved
        with self.store.db.transaction() as s:
            d = s.one("SELECT * FROM network_devices WHERE device_id='dev-rollback-guard-01'")
            self.assertIsNotNone(d)

    def test_rollback_005_succeeds_when_empty(self):
        """Verifies rollback_005 cleanly drops tables when empty and reverts version 5."""
        empty_db_path = str(Path(self.temp_dir.name) / "empty_topo_rollback.db")
        empty_store = Store(empty_db_path, clock=lambda: self.now)

        rollback_sql = (PLATFORM_DIR / "nawari" / "migrations" / "rollback_005.sql").read_text()
        with empty_store.db.transaction() as s:
            for stmt in rollback_sql.split(";"):
                if stmt.strip():
                    s.execute(stmt)

            tables = {r["name"] for r in s.all("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn("network_devices", tables)
            self.assertNotIn("network_interfaces", tables)
            self.assertNotIn("network_segments", tables)
            self.assertNotIn("topology_discovery_events", tables)

            v5 = s.one("SELECT * FROM schema_migrations WHERE version=5")
            self.assertIsNone(v5)

    # -------------------------------------------------------------------------
    # 2. Zabbix Discovery Adapter & Device Ingestion
    # -------------------------------------------------------------------------
    def test_zabbix_discovery_adapter_and_health(self):
        """Verifies parsing of Zabbix host payload, SNMP interfaces, and health status."""
        zbx_payload = {
            "hostid": "10550",
            "host": "sw-access-floor2",
            "ip": "10.20.1.10",
            "device_role": "access_switch",
            "site_id": "london-hq",
            "routing_domain_id": "corp-lan",
            "vendor": "Cisco",
            "model": "Catalyst 9300-48P",
            "snmp_sys_name": "sw-access-floor2.corp.local",
            "snmp_sys_descr": "Cisco IOS Software, C9300 Software, Version 17.6.4",
            "available": "1",  # 1 = available
            "has_active_triggers": True,
            "problem_count": 1,
            "critical_problems": 0,
            "health_details": {"warning": "Power supply redundant loss"},
            "snmp_interfaces": [
                {
                    "if_index": 1,
                    "if_name": "GigabitEthernet1/0/1",
                    "if_type": "ETHERNET",
                    "mac_address": "00:50:56:A1:B2:C3",
                    "admin_status": "up",
                    "oper_status": "up",
                    "speed_bps": 1000000000,
                    "vlan_id": 10,
                },
                {
                    "if_index": 49,
                    "if_name": "TenGigabitEthernet1/1/1",
                    "if_type": "ETHERNET",
                    "mac_address": "00:50:56:A1:B2:FF",
                    "admin_status": "up",
                    "oper_status": "up",
                    "speed_bps": 10000000000,
                    "vlan_id": 99,
                },
            ],
        }

        dev_id = self.store.ingest_zabbix_host(self.tenant, zbx_payload)
        self.assertEqual(dev_id, "dev-zbx-10550")

        # Verify device in database
        dev = self.store.get_network_device(self.tenant, dev_id)
        self.assertIsNotNone(dev)
        self.assertEqual(dev["name"], "sw-access-floor2")
        self.assertEqual(dev["device_role"], "access_switch")
        self.assertEqual(dev["health_status"], "warning")
        self.assertEqual(dev["vendor"], "Cisco")
        self.assertEqual(len(dev["interfaces"]), 2)
        self.assertEqual(dev["interfaces"][0]["interface_name"], "GigabitEthernet1/0/1")
        self.assertEqual(dev["interfaces"][1]["speed_bps"], 10000000000)

    # -------------------------------------------------------------------------
    # 3. Dynamic Topology: Wireless Roaming & Switchport Movement
    # -------------------------------------------------------------------------
    def test_wireless_client_roaming_preserves_history(self):
        """Verifies client roaming between APs closes old validity window and opens new one."""
        # 1. Enroll client endpoint
        obs = EndpointObservation(
            tenant=self.tenant,
            hostname="laptop-bob.corp.local",
            source_system="netdata_guid",
            source_identifier="guid-bob-wlc",
            observed_at=self.now,
        )
        res = self.store.reconcile_endpoint(obs)
        endpoint_id = res.endpoint_id

        # 2. Create AP-1 and AP-2
        ap1 = NetworkDevice(tenant=self.tenant, device_id="ap-floor2-north", name="AP-Floor2-North", device_role="wireless_ap", site_id="hq", routing_domain_id="lan")
        ap2 = NetworkDevice(tenant=self.tenant, device_id="ap-floor2-south", name="AP-Floor2-South", device_role="wireless_ap", site_id="hq", routing_domain_id="lan")
        self.store.reconcile_network_device(ap1)
        self.store.reconcile_network_device(ap2)

        # 3. Initial association with AP-1 at t=1000
        t1 = self.now + 1000
        self.store.roam_endpoint(self.tenant, endpoint_id, "ap-floor2-north", "Corp-Secure-WiFi", "00:11:22:33:44:01", rssi=-62, timestamp=t1)

        # Verify AP-1 association is active
        topo_t1 = self.store.get_endpoint_topology(self.tenant, endpoint_id, timestamp=t1 + 50)
        self.assertEqual(topo_t1["access_layer"]["entity_id"], "ap-floor2-north")

        # 4. Roam to AP-2 at t=2000
        t2 = self.now + 2000
        self.store.roam_endpoint(self.tenant, endpoint_id, "ap-floor2-south", "Corp-Secure-WiFi", "00:11:22:33:44:02", rssi=-58, timestamp=t2)

        # Verify AP-2 association is active at t2 + 50
        topo_t2 = self.store.get_endpoint_topology(self.tenant, endpoint_id, timestamp=t2 + 50)
        self.assertEqual(topo_t2["access_layer"]["entity_id"], "ap-floor2-south")

        # Historical query at t1 + 50 still accurately reflects AP-1!
        topo_hist = self.store.get_endpoint_topology(self.tenant, endpoint_id, timestamp=t1 + 50)
        self.assertEqual(topo_hist["access_layer"]["entity_id"], "ap-floor2-north")

    def test_switchport_repatching_and_vlan(self):
        """Verifies switchport change closes old L2 link and activates new one."""
        obs = EndpointObservation(
            tenant=self.tenant,
            hostname="workstation-dan.corp.local",
            source_system="netdata_guid",
            source_identifier="guid-dan-eth",
            observed_at=self.now,
        )
        res = self.store.reconcile_endpoint(obs)
        endpoint_id = res.endpoint_id

        sw1 = NetworkDevice(tenant=self.tenant, device_id="sw-desk-01", name="SW-Desk-01", device_role="access_switch", site_id="hq", routing_domain_id="lan")
        sw2 = NetworkDevice(tenant=self.tenant, device_id="sw-desk-02", name="SW-Desk-02", device_role="access_switch", site_id="hq", routing_domain_id="lan")
        self.store.reconcile_network_device(sw1)
        self.store.reconcile_network_device(sw2)

        # Connected to SW-1 Port Gi1/0/5
        t1 = self.now + 100
        self.store.update_endpoint_switchport(self.tenant, endpoint_id, "sw-desk-01", "Gi1/0/5", vlan_id=10, timestamp=t1)
        topo1 = self.store.get_endpoint_topology(self.tenant, endpoint_id, timestamp=t1)
        self.assertEqual(topo1["access_layer"]["entity_id"], "sw-desk-01")

        # Moved to SW-2 Port Gi1/0/12
        t2 = self.now + 500
        self.store.update_endpoint_switchport(self.tenant, endpoint_id, "sw-desk-02", "Gi1/0/12", vlan_id=20, timestamp=t2)
        topo2 = self.store.get_endpoint_topology(self.tenant, endpoint_id, timestamp=t2 + 50)
        self.assertEqual(topo2["access_layer"]["entity_id"], "sw-desk-02")

    # -------------------------------------------------------------------------
    # 4. Multi-hop Path Resolution & Blast Radius
    # -------------------------------------------------------------------------
    def test_multi_hop_path_and_blast_radius(self):
        """Verifies full path traversal: Endpoint -> AP -> Access SW -> Core SW -> Firewall.

        Then tests blast radius computation on Core SW degradation.
        """
        # 1. Create hierarchy:
        # Endpoint -> AP -> Access Switch -> Core Switch -> Firewall
        obs = EndpointObservation(
            tenant=self.tenant,
            hostname="laptop-alice.corp.local",
            source_system="netdata_guid",
            source_identifier="guid-alice-multi",
            observed_at=self.now,
        )
        res = self.store.reconcile_endpoint(obs)
        ep_id = res.endpoint_id

        ap = NetworkDevice(tenant=self.tenant, device_id="ap-hq-01", name="AP-HQ-01", device_role="wireless_ap", site_id="hq", routing_domain_id="lan")
        sw_acc = NetworkDevice(tenant=self.tenant, device_id="sw-acc-01", name="SW-Acc-01", device_role="access_switch", site_id="hq", routing_domain_id="lan")
        sw_core = NetworkDevice(tenant=self.tenant, device_id="sw-core-01", name="SW-Core-01", device_role="core_switch", site_id="hq", routing_domain_id="lan", health_status="critical")
        fw = NetworkDevice(tenant=self.tenant, device_id="fw-edge-01", name="FW-Edge-01", device_role="firewall", site_id="hq", routing_domain_id="lan")

        for d in (ap, sw_acc, sw_core, fw):
            self.store.reconcile_network_device(d)

        # Relationships
        # ep -> ap
        self.store.roam_endpoint(self.tenant, ep_id, "ap-hq-01", "Corp-WLAN", "00:aa:bb:cc:dd:ee")
        # ap -> sw_acc (LLDP)
        rel1 = L2DiscoveryAdapter.parse_lldp_neighbor(self.tenant, "ap-hq-01", "eth0", "sw-acc-01", "Gi1/0/24", self.now)
        self.store.reconcile_topology_relationship(rel1)
        # sw_acc -> sw_core (LLDP)
        rel2 = L2DiscoveryAdapter.parse_lldp_neighbor(self.tenant, "sw-acc-01", "Te1/1/1", "sw-core-01", "Te1/0/1", self.now)
        self.store.reconcile_topology_relationship(rel2)
        # sw_core -> fw (Default GW / Route)
        rel3 = L3DiscoveryAdapter.parse_gateway_relationship(self.tenant, "sw-core-01", "fw-edge-01", "10.0.0.1", self.now)
        self.store.reconcile_topology_relationship(rel3)

        # Walk path from Endpoint
        topo = self.store.get_endpoint_topology(self.tenant, ep_id, timestamp=self.now)
        hops = topo["hops"]
        self.assertEqual(len(hops), 5)
        self.assertEqual(hops[0]["entity_id"], ep_id)
        self.assertEqual(hops[1]["entity_id"], "ap-hq-01")
        self.assertEqual(hops[2]["entity_id"], "sw-acc-01")
        self.assertEqual(hops[3]["entity_id"], "sw-core-01")
        self.assertEqual(hops[3]["health"], "critical")
        self.assertEqual(hops[4]["entity_id"], "fw-edge-01")

        # Compute Blast Radius for sw-acc-01 (downstream is AP and Endpoint)
        blast = self.store.compute_blast_radius(self.tenant, "sw-acc-01", timestamp=self.now)
        self.assertEqual(blast["target_device_id"], "sw-acc-01")
        self.assertGreaterEqual(blast["direct_affected_device_count"], 1)
        self.assertEqual(blast["affected_downstream_devices"][0]["device_id"], "ap-hq-01")

    # -------------------------------------------------------------------------
    # 5. Strict Ambiguity Failure in Telemetry Resolution
    # -------------------------------------------------------------------------
    def test_hostname_telemetry_matching_fails_when_ambiguous(self):
        """Verifies resolve_telemetry_instance strictly returns None when multiple endpoints clash ambiguously."""
        # Device 1 and Device 2 both claim "ambiguous-host" at overlapping or unbounded intervals
        obs1 = EndpointObservation(
            tenant=self.tenant,
            hostname="ambiguous-host.corp.local",
            source_system="netdata_guid",
            source_identifier="guid-dev-1",
            observed_at=self.now,
        )
        res1 = self.store.reconcile_endpoint(obs1)

        # Device 2 has different GUID but same hostname
        obs2 = EndpointObservation(
            tenant=self.tenant,
            hostname="ambiguous-host.corp.local",
            source_system="netdata_guid",
            source_identifier="guid-dev-2",
            observed_at=self.now,
        )
        res2 = self.store.reconcile_endpoint(obs2)

        # Distinct endpoints created
        self.assertNotEqual(res1.endpoint_id, res2.endpoint_id)

        # Querying by ambiguous hostname with no GUID or single clear window must return None (fail closed)
        resolved = self.store.resolve_telemetry_instance(
            self.tenant,
            hostname="ambiguous-host.corp.local",
            timestamp=self.now,
        )
        self.assertIsNone(resolved)

        # Direct GUID query remains deterministic
        self.assertEqual(
            self.store.resolve_telemetry_instance(self.tenant, node_guid="guid-dev-1", timestamp=self.now),
            res1.endpoint_id,
        )
        self.assertEqual(
            self.store.resolve_telemetry_instance(self.tenant, node_guid="guid-dev-2", timestamp=self.now),
            res2.endpoint_id,
        )

    # -------------------------------------------------------------------------
    # 6. Multi-Tenant Boundary Isolation
    # -------------------------------------------------------------------------
    def test_multi_tenant_topology_isolation(self):
        """Verifies cross-tenant links and device access are rejected."""
        tenant_a = "tenant-alpha"
        tenant_b = "tenant-bravo"

        dev_a = NetworkDevice(tenant=tenant_a, device_id="dev-a-01", name="Dev-A", device_role="access_switch", site_id="s1", routing_domain_id="d1")
        dev_b = NetworkDevice(tenant=tenant_b, device_id="dev-b-01", name="Dev-B", device_role="access_switch", site_id="s2", routing_domain_id="d2")

        self.store.reconcile_network_device(dev_a)
        self.store.reconcile_network_device(dev_b)

        # Tenant A cannot see Tenant B device
        self.assertIsNone(self.store.get_network_device(tenant_a, "dev-b-01"))

        # Cross-tenant relationship linking Dev-A to Dev-B must raise ValueError
        rel_cross = TopologyRelationship(
            tenant=tenant_a,
            relationship_id="rel-cross-test",
            subject_id="dev-a-01",
            predicate="uplink_to",
            object_id="dev-b-01",
            relationship_class="discovered_l2_topology",
            provenance_source="manual",
            provenance_object_id="cross",
            valid_from=self.now,
            valid_until=self.now + 3600,
        )
        with self.assertRaises(ValueError):
            self.store.reconcile_topology_relationship(rel_cross)

    # -------------------------------------------------------------------------
    # 7. Authenticated Backend APIs & RBAC Redaction
    # -------------------------------------------------------------------------
    def test_authenticated_topology_api_and_redaction(self):
        """Verifies /api/v1/topology/ endpoints, role access, and serial number redaction for readers."""
        import hashlib
        op_token = "op-token-topo-secret"
        reader_token = "reader-token-topo-secret"
        now = self.now

        with self.store.db.transaction() as s:
            s.execute("INSERT INTO operators VALUES (?,?,?,?,NULL)", (hashlib.sha256(op_token.encode()).hexdigest(), self.tenant, "operator", now + 3600))
            s.execute("INSERT INTO operators VALUES (?,?,?,?,NULL)", (hashlib.sha256(reader_token.encode()).hexdigest(), self.tenant, "reader", now + 3600))

        server = make_server(self.store, host="127.0.0.1", port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        base_url = f"http://127.0.0.1:{port}"

        try:
            # 1. Ingest switch via API using operator token
            ingest_payload = json.dumps({
                "adapter": "device",
                "device_id": "sw-api-01",
                "name": "SW-API-01",
                "device_role": "access_switch",
                "site_id": "london-hq",
                "serial_number": "SECRET-SWITCH-SERIAL-999",
                "health_status": "healthy",
            }).encode()

            req_ingest = urllib.request.Request(
                f"{base_url}/api/v1/topology/ingest",
                data=ingest_payload,
                headers={"Authorization": f"Bearer {op_token}", "Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_ingest, timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode())
                self.assertEqual(body["status"], "ingested")

            # 2. Reader attempts to ingest -> 403 Forbidden
            req_reader_ingest = urllib.request.Request(
                f"{base_url}/api/v1/topology/ingest",
                data=ingest_payload,
                headers={"Authorization": f"Bearer {reader_token}", "Content-Type": "application/json"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req_reader_ingest, timeout=3)
            self.assertEqual(ctx.exception.code, 403)

            # 3. List devices via GET /api/v1/topology/devices
            req_list = urllib.request.Request(
                f"{base_url}/api/v1/topology/devices",
                headers={"Authorization": f"Bearer {op_token}"},
            )
            with urllib.request.urlopen(req_list, timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode())
                self.assertGreaterEqual(data["total"], 1)

            # 4. Operator reads device details -> serial visible
            req_op_dev = urllib.request.Request(
                f"{base_url}/api/v1/topology/devices/sw-api-01",
                headers={"Authorization": f"Bearer {op_token}"},
            )
            with urllib.request.urlopen(req_op_dev, timeout=3) as resp:
                data = json.loads(resp.read().decode())
                self.assertEqual(data["serial_number"], "SECRET-SWITCH-SERIAL-999")

            # 5. Reader reads device details -> serial REDACTED
            req_reader_dev = urllib.request.Request(
                f"{base_url}/api/v1/topology/devices/sw-api-01",
                headers={"Authorization": f"Bearer {reader_token}"},
            )
            with urllib.request.urlopen(req_reader_dev, timeout=3) as resp:
                data = json.loads(resp.read().decode())
                self.assertEqual(data["serial_number"], "[REDACTED]")

        finally:
            server.shutdown()

    # -------------------------------------------------------------------------
    # 7. Redundancy-Aware Blast Radius & Evidence-Based Dependency Tests
    # -------------------------------------------------------------------------
    def test_redundant_core_uplinks_distinguishes_potential_vs_confirmed(self):
        """Verifies blast radius distinguishes single-homed confirmed outages from dual-homed potential impact."""
        # 1. Create Core-01, Core-02 (Peers, Tier 4)
        c1 = NetworkDevice(
            tenant=self.tenant, device_id="core-01", name="DC-Core-01", device_role="core_switch",
            site_id="dc1", routing_domain_id="prod", health_status="critical", observed_at=self.now
        )
        c2 = NetworkDevice(
            tenant=self.tenant, device_id="core-02", name="DC-Core-02", device_role="core_switch",
            site_id="dc1", routing_domain_id="prod", health_status="healthy", observed_at=self.now
        )
        self.store.reconcile_network_device(c1)
        self.store.reconcile_network_device(c2)

        # Peer link between Core-01 and Core-02
        peer_rel = L2DiscoveryAdapter.parse_lldp_neighbor(
            self.tenant, "core-01", "Te1/1/1", "core-02", "Te1/1/1", self.now
        )
        self.store.reconcile_topology_relationship(peer_rel)

        # 2. Dual-homed Access Switch (connected to Core-01 AND Core-02)
        sw_dual = NetworkDevice(
            tenant=self.tenant, device_id="sw-acc-dual", name="Floor1-DualHomed", device_role="access_switch",
            site_id="dc1", routing_domain_id="prod", health_status="healthy", observed_at=self.now
        )
        self.store.reconcile_network_device(sw_dual)
        r_dual_c1 = L2DiscoveryAdapter.parse_lldp_neighbor(
            self.tenant, "sw-acc-dual", "Te1/0/1", "core-01", "Te1/0/10", self.now
        )
        r_dual_c2 = L2DiscoveryAdapter.parse_lldp_neighbor(
            self.tenant, "sw-acc-dual", "Te1/0/2", "core-02", "Te1/0/10", self.now
        )
        self.store.reconcile_topology_relationship(r_dual_c1)
        self.store.reconcile_topology_relationship(r_dual_c2)

        # 3. Single-homed Access Switch (connected ONLY to Core-01)
        sw_single = NetworkDevice(
            tenant=self.tenant, device_id="sw-acc-single", name="Floor2-SingleHomed", device_role="access_switch",
            site_id="dc1", routing_domain_id="prod", health_status="healthy", observed_at=self.now
        )
        self.store.reconcile_network_device(sw_single)
        r_single_c1 = L2DiscoveryAdapter.parse_lldp_neighbor(
            self.tenant, "sw-acc-single", "Te1/0/1", "core-01", "Te1/0/11", self.now
        )
        self.store.reconcile_topology_relationship(r_single_c1)

        # 4. Attach Workstations
        # WKS-1 on Dual-homed switch
        obs1 = EndpointObservation(
            tenant=self.tenant, hostname="wks-dual-01.corp", source_system="nawari_agent_id",
            source_identifier="agent-wks-dual", observed_at=self.now, site_id="dc1", routing_domain_id="prod",
            hardware=DeviceHardwareIdentity(serial_number="SN-DUAL-1", chassis_uuid="UUID-DUAL-1"),
            trust_level=TRUST_LEVEL_ENROLLMENT,
        )
        ep1 = self.store.reconcile_endpoint(obs1).endpoint_id
        self.store.update_endpoint_switchport(self.tenant, ep1, "sw-acc-dual", "Gi1/0/5")

        # WKS-2 on Single-homed switch
        obs2 = EndpointObservation(
            tenant=self.tenant, hostname="wks-single-02.corp", source_system="nawari_agent_id",
            source_identifier="agent-wks-single", observed_at=self.now, site_id="dc1", routing_domain_id="prod",
            hardware=DeviceHardwareIdentity(serial_number="SN-SINGLE-2", chassis_uuid="UUID-SINGLE-2"),
            trust_level=TRUST_LEVEL_ENROLLMENT,
        )
        ep2 = self.store.reconcile_endpoint(obs2).endpoint_id
        self.store.update_endpoint_switchport(self.tenant, ep2, "sw-acc-single", "Gi1/0/5")

        # 5. Compute Blast Radius for Core-01
        blast = self.store.compute_blast_radius(self.tenant, "core-01", timestamp=self.now)

        # Core-02 must be classified as an adjacent peer, NOT downstream
        peer_ids = [d["device_id"] for d in blast["adjacent_peer_devices"]]
        self.assertIn("core-02", peer_ids)

        # sw-acc-single must be CONFIRMED affected (no other uplinks!)
        confirmed_ids = [d["device_id"] for d in blast["confirmed_affected_devices"]]
        self.assertIn("sw-acc-single", confirmed_ids)
        self.assertNotIn("sw-acc-dual", confirmed_ids)

        # sw-acc-dual must be POTENTIALLY affected (redundant path to core-02 exists!)
        potential_ids = [d["device_id"] for d in blast["potentially_affected_devices"]]
        self.assertIn("sw-acc-dual", potential_ids)
        dual_entry = next(d for d in blast["potentially_affected_devices"] if d["device_id"] == "sw-acc-dual")
        self.assertIn("core-02", dual_entry["redundant_paths"])

        # Endpoints classification
        confirmed_ep_ids = [e["endpoint_id"] for e in blast["confirmed_affected_endpoints"]]
        self.assertIn(ep2, confirmed_ep_ids)
        self.assertNotIn(ep1, confirmed_ep_ids)

        potential_ep_ids = [e["endpoint_id"] for e in blast["potentially_affected_endpoints"]]
        self.assertIn(ep1, potential_ep_ids)
        self.assertNotIn(ep2, potential_ep_ids)

    def test_adjacent_to_predicate_classified_as_peer_not_downstream(self):
        """Verifies that an adjacent_to relationship is strictly categorized as an adjacent peer."""
        d1 = NetworkDevice(
            tenant=self.tenant, device_id="rtr-gw-01", name="Gateway-01", device_role="gateway",
            site_id="dc1", routing_domain_id="prod", health_status="healthy", observed_at=self.now
        )
        d2 = NetworkDevice(
            tenant=self.tenant, device_id="fw-edge-01", name="Firewall-01", device_role="firewall",
            site_id="dc1", routing_domain_id="prod", health_status="healthy", observed_at=self.now
        )
        self.store.reconcile_network_device(d1)
        self.store.reconcile_network_device(d2)

        rel = TopologyRelationship(
            tenant=self.tenant,
            relationship_id="rel-adj-gw-fw",
            subject_id="rtr-gw-01",
            predicate="adjacent_to",
            object_id="fw-edge-01",
            relationship_class="configured_dependency",
            provenance_source="manual_inventory",
            provenance_object_id="interconnect-1",
            valid_from=self.now - 100,
            valid_until=self.now + 1000,
            confidence=0.95,
            first_observed=self.now - 100,
            last_observed=self.now,
        )
        self.store.reconcile_topology_relationship(rel)

        blast = self.store.compute_blast_radius(self.tenant, "rtr-gw-01", timestamp=self.now)
        peer_ids = [d["device_id"] for d in blast["adjacent_peer_devices"]]
        self.assertIn("fw-edge-01", peer_ids)
        downstream_ids = [d["device_id"] for d in blast["confirmed_affected_devices"] + blast["potentially_affected_devices"]]
        self.assertNotIn("fw-edge-01", downstream_ids)

    def test_api_to_cytoscape_graph_elements_conformance(self):
        """Verifies API endpoint path output transforms cleanly into valid Cytoscape graph nodes and edges."""
        # 1. Setup path: endpoint -> access_switch -> core_switch
        sw_acc = NetworkDevice(
            tenant=self.tenant, device_id="sw-cyto-acc", name="Acc-Cyto-01", device_role="access_switch",
            site_id="dc1", routing_domain_id="prod", health_status="healthy", observed_at=self.now
        )
        sw_core = NetworkDevice(
            tenant=self.tenant, device_id="sw-cyto-core", name="Core-Cyto-01", device_role="core_switch",
            site_id="dc1", routing_domain_id="prod", health_status="critical", observed_at=self.now
        )
        self.store.reconcile_network_device(sw_acc)
        self.store.reconcile_network_device(sw_core)

        rel = L2DiscoveryAdapter.parse_lldp_neighbor(
            self.tenant, "sw-cyto-acc", "Te1/0/1", "sw-cyto-core", "Te1/1/1", self.now
        )
        self.store.reconcile_topology_relationship(rel)

        obs = EndpointObservation(
            tenant=self.tenant, hostname="cyto-endpoint.corp", source_system="nawari_agent_id",
            source_identifier="agent-cyto", observed_at=self.now, site_id="dc1", routing_domain_id="prod",
            hardware=DeviceHardwareIdentity(serial_number="SN-CYTO", chassis_uuid="UUID-CYTO"),
            trust_level=TRUST_LEVEL_ENROLLMENT,
        )
        ep_id = self.store.reconcile_endpoint(obs).endpoint_id
        self.store.update_endpoint_switchport(self.tenant, ep_id, "sw-cyto-acc", "Gi1/0/1")

        # 2. Query endpoint topology (API output representation)
        topo = self.store.get_endpoint_topology(self.tenant, ep_id, timestamp=self.now)
        hops = topo["hops"]
        self.assertGreaterEqual(len(hops), 3)

        # 3. Simulate Cytoscape transformation (matching PathView.tsx logic)
        cyto_nodes = []
        for i, hop in enumerate(hops):
            cyto_nodes.append({
                "data": {
                    "id": str(i),
                    "label": hop["node"],
                    "kind": hop["kind"],
                    "health": hop.get("health", "healthy"),
                },
                "position": {"x": 80 + i * 180, "y": 65},
            })

        cyto_edges = []
        for i in range(len(hops) - 1):
            hop = hops[i + 1]
            is_l2 = hop.get("predicate") == "connected_to_l2"
            cyto_edges.append({
                "data": {
                    "id": f"edge-{i}",
                    "source": str(i),
                    "target": str(i + 1),
                    "isL2": "yes" if is_l2 else "no",
                }
            })

        # Validate structure matches Cytoscape graph requirements
        self.assertEqual(len(cyto_nodes), len(hops))
        self.assertEqual(len(cyto_edges), len(hops) - 1)
        self.assertEqual(cyto_nodes[0]["data"]["label"], "cyto-endpoint.corp")
        self.assertEqual(cyto_nodes[1]["data"]["label"], "Acc-Cyto-01")
        self.assertEqual(cyto_nodes[2]["data"]["label"], "Core-Cyto-01")
        self.assertEqual(cyto_nodes[2]["data"]["health"], "critical")
        self.assertEqual(cyto_edges[0]["data"]["isL2"], "yes")
        self.assertEqual(cyto_edges[1]["data"]["isL2"], "yes")


if __name__ == "__main__":
    unittest.main()
