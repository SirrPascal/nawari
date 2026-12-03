"""Evidence-Based Physical and Logical Topology Engine for Nawari.

Distinguishes physical links (LLDP/CDP/Bridge FDB) from logical links (SIP trunks, VPNs),
enforces evidence requirements, calculates link confidence scores, and determines
downstream blast radius and impact when upstream core devices fail.
"""

from __future__ import annotations
import time
from typing import Dict, Any, List, Optional, Set


class EvidenceTopologyEngine:
    """Manages evidence-based topology links and downstream impact calculation."""

    def __init__(self, store):
        self.store = store

    def add_link(
        self,
        source_canonical_id: str,
        source_port: str,
        target_canonical_id: str,
        target_port: str,
        link_type: str = "physical",
        discovery_protocol: str = "lldp",
        confidence_score: float = 1.0,
        status: str = "active",
        environment: str = "production",
        source_system: str = "lldp_discovery",
        observed_at: Optional[float] = None,
    ) -> str:
        """Add or update an evidence-backed topology link."""
        now = time.time()
        obs_at = observed_at or now
        link_id = f"link-{source_canonical_id}:{source_port}-{target_canonical_id}:{target_port}"

        # Confidence penalty if link lacks port-level precision or comes from inference
        if discovery_protocol == "manual" or discovery_protocol == "config":
            confidence_score = min(confidence_score, 0.75)
        elif not source_port or not target_port:
            confidence_score = min(confidence_score, 0.5)

        with self.store.db.transaction() as session:
            endpoints = session.all(
                "SELECT environment FROM canonical_devices WHERE canonical_id IN (?,?)",
                (source_canonical_id, target_canonical_id),
            )
            if len(endpoints) != 2 or any(endpoint["environment"] != environment for endpoint in endpoints):
                raise ValueError("topology_environment_mismatch")
            session.execute(
                """
                INSERT INTO canonical_topology_links (
                    link_id, source_canonical_id, source_port, target_canonical_id, target_port,
                    link_type, discovery_protocol, confidence_score, status, environment,
                    observed_at, source_system
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (link_id) DO UPDATE SET
                    source_canonical_id=excluded.source_canonical_id,
                    source_port=excluded.source_port,
                    target_canonical_id=excluded.target_canonical_id,
                    target_port=excluded.target_port,
                    link_type=excluded.link_type,
                    discovery_protocol=excluded.discovery_protocol,
                    confidence_score=excluded.confidence_score,
                    status=excluded.status,
                    environment=excluded.environment,
                    observed_at=excluded.observed_at,
                    source_system=excluded.source_system
                WHERE canonical_topology_links.observed_at <= excluded.observed_at
                """,
                (
                    link_id,
                    source_canonical_id,
                    source_port,
                    target_canonical_id,
                    target_port,
                    link_type,
                    discovery_protocol,
                    confidence_score,
                    status,
                    environment,
                    obs_at,
                    source_system,
                ),
            )
        return link_id

    def list_links(self, environment: Optional[str] = None, link_type: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            query = "SELECT * FROM canonical_topology_links WHERE 1=1"
            params = []
            if environment:
                query += " AND environment = ?"
                params.append(environment)
            if link_type:
                query += " AND link_type = ?"
                params.append(link_type)
            query += " ORDER BY confidence_score DESC, link_id ASC"

            rows = session.all(query, tuple(params))
            return [dict(r) for r in rows]

    def get_topology_graph(self, environment: str = "production") -> Dict[str, Any]:
        """Return full topology graph with nodes, edges, physical vs logical categorization, and link confidence."""
        with self.store.db.transaction() as session:
            dev_rows = session.all("SELECT * FROM canonical_devices WHERE environment = ?", (environment,))
            link_rows = session.all("SELECT * FROM canonical_topology_links WHERE environment = ?", (environment,))

            nodes = [dict(r) for r in dev_rows]
            edges = [dict(r) for r in link_rows]

            return {
                "environment": environment,
                "node_count": len(nodes),
                "edge_count": len(edges),
                "nodes": nodes,
                "edges": edges,
                "physical_edge_count": len([e for e in edges if e.get("link_type") == "physical"]),
                "logical_edge_count": len([e for e in edges if e.get("link_type") != "physical"]),
            }

    def calculate_downstream_impact(self, failed_canonical_id: str, environment: str = "production") -> Dict[str, Any]:
        """Traverse the topology graph downward to calculate downstream blast radius and impacted nodes."""
        links = self.list_links(environment=environment)

        # Build adjacency graph
        adj: Dict[str, List[str]] = {}
        for l in links:
            s = l["source_canonical_id"]
            t = l["target_canonical_id"]
            adj.setdefault(s, []).append(t)
            adj.setdefault(t, []).append(s)

        visited: Set[str] = set()
        queue = [failed_canonical_id]
        visited.add(failed_canonical_id)

        impacted_nodes: List[str] = []
        while queue:
            curr = queue.pop(0)
            for neighbor in adj.get(curr, []):
                if neighbor not in visited:
                    visited.add(neighbor)
                    impacted_nodes.append(neighbor)
                    queue.append(neighbor)

        # Fetch device details for impacted nodes
        impacted_devices = []
        with self.store.db.transaction() as session:
            for nid in impacted_nodes:
                d = session.first("SELECT canonical_id, name, device_type, management_ip FROM canonical_devices WHERE canonical_id = ?", (nid,))
                if d:
                    impacted_devices.append(dict(d))

        return {
            "root_failed_device_id": failed_canonical_id,
            "total_downstream_impacted": len(impacted_devices),
            "impacted_devices": impacted_devices,
            "blast_radius_tier": "critical" if len(impacted_devices) > 10 else ("moderate" if len(impacted_devices) > 2 else "low"),
        }
