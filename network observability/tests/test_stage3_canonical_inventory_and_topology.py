"""Unit and Integration Tests for Stage 3: Canonical Inventory, Environment Segregation, and Topology."""

import tempfile
from pathlib import Path
import pytest

import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "platform"))
from nawari.store import Store
from nawari.canonical_inventory import CanonicalInventoryManager
from nawari.source_ownership import SourceOwnershipMatrix
from nawari.evidence_topology import EvidenceTopologyEngine


@pytest.fixture
def store():
    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        s = Store(tmp.name)
        yield s


def test_canonical_id_derivation():
    # Identical MACs should yield identical canonical IDs
    id1 = CanonicalInventoryManager.generate_canonical_id(mac_address="00:1A:2B:3C:4D:5E")
    id2 = CanonicalInventoryManager.generate_canonical_id(mac_address="00-1a-2b-3c-4d-5e")
    assert id1 == id2
    assert id1.startswith("dev-")

    # Serial number takes precedence over MAC
    id_sn = CanonicalInventoryManager.generate_canonical_id(serial_number="FOC24190ABC", mac_address="00:1A:2B:3C:4D:5E")
    id_sn2 = CanonicalInventoryManager.generate_canonical_id(serial_number="FOC24190ABC")
    assert id_sn == id_sn2


def test_canonical_reconciliation_and_environment_segregation(store):
    inv = CanonicalInventoryManager(store)

    # 1. Register a real production switch
    prod_dev = inv.reconcile_device(
        name="cisco-core-01",
        source_system="zabbix",
        source_id="10105",
        management_ip="10.2.1.1",
        mac_address="00:11:22:33:44:55",
        vendor="Cisco Systems",
        model="Catalyst 9500",
        environment="production",
        authoritative_source="zabbix",
    )
    assert prod_dev["environment"] == "production"

    # 2. Register a synthetic lab switch
    lab_dev = inv.reconcile_device(
        name="cisco-lab-mock-01",
        source_system="synthetic_runner",
        source_id="mock-01",
        management_ip="127.0.0.1",
        environment="synthetic",
        authoritative_source="synthetic_runner",
    )
    assert lab_dev["environment"] == "synthetic"

    # 3. List production devices: Synthetic device MUST be excluded
    prod_devices = inv.list_devices(environment="production")
    prod_names = [d["name"] for d in prod_devices]
    assert "cisco-core-01" in prod_names
    assert "cisco-lab-mock-01" not in prod_names

    # 4. Default listing without synthetic: excludes synthetic
    default_devices = inv.list_devices(include_synthetic=False)
    default_names = [d["name"] for d in default_devices]
    assert "cisco-lab-mock-01" not in default_names


def test_source_ownership_precedence(store):
    matrix = SourceOwnershipMatrix(store)

    # For device operational status, Zabbix has precedence over Netdata
    candidates = [
        {"source_system": "netdata", "value": "down", "observed_at": 1000},
        {"source_system": "zabbix", "value": "up", "observed_at": 995},
    ]
    resolved = matrix.resolve_authoritative_value("device_operational_status", candidates)
    assert resolved["authoritative_source"] == "zabbix"
    assert resolved["resolved_value"] == "up"
    assert resolved["confidence"] == 1.0


def test_evidence_topology_and_downstream_impact(store):
    inv = CanonicalInventoryManager(store)
    topo = EvidenceTopologyEngine(store)

    # Register devices: Core -> Dist -> Access1, Access2
    core = inv.reconcile_device(name="core-sw-01", source_system="zabbix", source_id="1", environment="production")
    dist = inv.reconcile_device(name="dist-sw-01", source_system="zabbix", source_id="2", environment="production")
    acc1 = inv.reconcile_device(name="acc-sw-01", source_system="zabbix", source_id="3", environment="production")
    acc2 = inv.reconcile_device(name="acc-sw-02", source_system="zabbix", source_id="4", environment="production")

    core_id = core["canonical_id"]
    dist_id = dist["canonical_id"]
    acc1_id = acc1["canonical_id"]
    acc2_id = acc2["canonical_id"]

    # Register physical links with LLDP evidence
    topo.add_link(core_id, "TenGigE1/1/1", dist_id, "TenGigE1/1/1", link_type="physical", discovery_protocol="lldp")
    topo.add_link(dist_id, "GigE1/0/1", acc1_id, "GigE1/0/1", link_type="physical", discovery_protocol="lldp")
    topo.add_link(dist_id, "GigE1/0/2", acc2_id, "GigE1/0/1", link_type="physical", discovery_protocol="lldp")

    # Add a logical voice trunk link
    topo.add_link(core_id, "SIP-5060", acc1_id, "SIP-5060", link_type="voice_trunk", discovery_protocol="config")

    # Verify graph separation
    graph = topo.get_topology_graph(environment="production")
    assert graph["node_count"] == 4
    assert graph["edge_count"] == 4
    assert graph["physical_edge_count"] == 3
    assert graph["logical_edge_count"] == 1

    # Calculate downstream impact of Core failure
    impact = topo.calculate_downstream_impact(core_id, environment="production")
    impacted_ids = [d["canonical_id"] for d in impact["impacted_devices"]]
    assert dist_id in impacted_ids
    assert acc1_id in impacted_ids
    assert acc2_id in impacted_ids
    assert impact["total_downstream_impacted"] == 3
