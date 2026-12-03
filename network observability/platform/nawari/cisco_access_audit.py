"""Cisco Access Switch Network Intelligence and Endpoint L2 Attachment Engine.

Inspired by Nautomation Prime Access Switch Audit:
- Switchport status, VLANs, duplex, speed, and operational state
- Dynamic MAC address table (CAM) ingestion and canonicalization
- Power over Ethernet (PoE) draw, admin/oper status, and class
- Spanning Tree Protocol (STP) role and state per port
- Port error counters (CRC errors, input drops)
- Deterministic, confidence-scored Layer 2 endpoint attachment disambiguation
  (never inserting physical switches into measured Layer 3 traceroutes!)
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .cisco_discovery import CiscoInterfaceNormalizer

logger = logging.getLogger("nawari.cisco.access")


def normalize_mac_address(mac: str) -> str:
    """Normalizes any MAC format (001b.6384.45e6, 00-1B-63-84-45-E6, 00:1B:63:84:45:E6, 001b638445e6)

    into canonical lowercase colon-separated format (00:1b:63:84:45:e6).
    """
    if not mac:
        return ""
    clean = re.sub(r"[^0-9a-fA-F]", "", mac).lower()
    if len(clean) != 12:
        return mac.lower().strip()
    return ":".join(clean[i : i + 2] for i in range(0, 12, 2))


@dataclasses.dataclass(frozen=True)
class SwitchportDetail:
    tenant: str
    device_id: str
    port_name: str
    description: Optional[str]
    admin_status: str
    oper_status: str
    vlan_id: Optional[int]
    voice_vlan_id: Optional[int]
    port_mode: str  # 'access', 'trunk', 'routed', 'dynamic'
    speed_mbps: Optional[float]
    duplex: Optional[str]
    poe_enabled: bool
    poe_watts: float
    stp_role: str  # 'Designated', 'Root', 'Alternate', 'Backup', 'Disabled'
    stp_state: str  # 'Forwarding', 'Blocking', 'Learning', 'Listening', 'Disabled'
    input_errors: int
    crc_errors: int
    observed_at: float


@dataclasses.dataclass(frozen=True)
class MacTableEntry:
    tenant: str
    device_id: str
    port_name: str
    vlan_id: int
    mac_address: str  # canonical lowercase colon-delimited
    entry_type: str  # 'dynamic', 'static'
    last_seen_at: float


@dataclasses.dataclass(frozen=True)
class EndpointL2Attachment:
    tenant: str
    endpoint_id: str
    switch_device_id: str
    switch_port_name: str
    vlan_id: Optional[int]
    mac_address: str
    attachment_type: str  # 'access_port', 'wireless_ap', 'transit_trunk', 'unknown'
    confidence: float
    provenance: str
    first_seen_at: float
    last_seen_at: float
    details_json: Dict[str, Any]


class CiscoAccessSwitchAuditor:
    """Parses read-only Cisco IOS/IOS-XE access switch CLI outputs into structured port intelligence."""

    @staticmethod
    def parse_interfaces_status(raw_text: str) -> Dict[str, Dict[str, Any]]:
        """Parses `show interfaces status` output."""
        ports: Dict[str, Dict[str, Any]] = {}
        if not raw_text:
            return ports

        lines = raw_text.strip().splitlines()
        header_seen = False

        for line in lines:
            line_str = line.strip()
            if not line_str or line_str.startswith("--"):
                continue

            # Header detection
            if re.match(r"^Port\s+Name\s+Status\s+Vlan", line_str, re.IGNORECASE):
                header_seen = True
                continue

            if not header_seen and not re.match(r"^(?:[A-Za-z]{2,}\d|Po\d)", line_str):
                continue

            # Match typical Cisco show interfaces status columns:
            # Port (token 1), Name (can be empty or spaces), Status, Vlan, Duplex, Speed, Type
            # Example 1: Gi1/0/1   HR-Workstation-01  connected    10         a-full  a-1000 10/100/1000BaseTX
            # Example 2: Gi1/0/3                      notconnect   1            auto    auto 10/100/1000BaseTX
            # Example 3: Gi1/0/48  Uplink-Core-Sw01   connected    trunk      a-full  a-1000 10/100/1000BaseTX
            tokens = line_str.split()
            if len(tokens) < 4:
                continue

            raw_port = tokens[0]
            port_name = CiscoInterfaceNormalizer.normalize(raw_port)
            if not port_name:
                continue

            # Find status keyword
            status_idx = -1
            known_statuses = ["connected", "notconnect", "disabled", "err-disabled", "inactive", "monitoring", "faulty"]
            for idx, tok in enumerate(tokens[1:], start=1):
                if tok.lower() in known_statuses:
                    status_idx = idx
                    break

            if status_idx == -1:
                # If status keyword not in known list, use position from end
                # Typically: [Port, ...name..., Status, Vlan, Duplex, Speed, ...type...]
                if len(tokens) >= 5:
                    status_idx = len(tokens) - 5
                else:
                    continue

            name = " ".join(tokens[1:status_idx]).strip() if status_idx > 1 else ""
            oper_status = tokens[status_idx].lower()

            vlan_tok = tokens[status_idx + 1] if len(tokens) > status_idx + 1 else "1"
            duplex_tok = tokens[status_idx + 2] if len(tokens) > status_idx + 2 else "auto"
            speed_tok = tokens[status_idx + 3] if len(tokens) > status_idx + 3 else "auto"

            # Parse VLAN and Port Mode
            vlan_id: Optional[int] = None
            port_mode = "access"
            if vlan_tok.lower() == "trunk":
                port_mode = "trunk"
            elif vlan_tok.lower() == "routed":
                port_mode = "routed"
            else:
                try:
                    vlan_id = int(vlan_tok)
                except ValueError:
                    port_mode = "dynamic"

            # Parse Duplex
            duplex = "full" if "full" in duplex_tok.lower() else ("half" if "half" in duplex_tok.lower() else "auto")

            # Parse Speed
            speed_mbps: Optional[float] = None
            sp_clean = speed_tok.lower().replace("a-", "").replace("g", "000").replace("m", "")
            if "10000" in sp_clean or "10g" in speed_tok.lower():
                speed_mbps = 10000.0
            elif "1000" in sp_clean or "1g" in speed_tok.lower():
                speed_mbps = 1000.0
            elif "100" in sp_clean:
                speed_mbps = 100.0
            elif "10" in sp_clean:
                speed_mbps = 10.0

            admin_status = "down" if oper_status in ("disabled", "err-disabled") else "up"

            ports[port_name] = {
                "port_name": port_name,
                "description": name or None,
                "admin_status": admin_status,
                "oper_status": oper_status,
                "vlan_id": vlan_id,
                "voice_vlan_id": None,
                "port_mode": port_mode,
                "speed_mbps": speed_mbps,
                "duplex": duplex,
            }

        return ports

    @staticmethod
    def parse_mac_address_table(raw_text: str) -> List[Dict[str, Any]]:
        """Parses `show mac address-table dynamic` output."""
        entries: List[Dict[str, Any]] = []
        if not raw_text:
            return entries

        lines = raw_text.strip().splitlines()
        for line in lines:
            line_str = line.strip()
            if not line_str or line_str.startswith(("-", "Vlan", "Total", "Mac")):
                continue

            # Standard format: Vlan   Mac Address      Type        Ports
            # Example: 10    001b.6384.45e6    DYNAMIC     Gi1/0/1
            # Or with dot1q: *   10  001b.6384.45e6  dynamic  Gi1/0/1
            parts = line_str.replace("*", " ").split()
            if len(parts) < 4:
                continue

            vlan_str = parts[0]
            mac_str = parts[1]
            entry_type = parts[2].lower()
            port_str = parts[3]

            try:
                vlan_id = int(vlan_str)
            except ValueError:
                # Might be All or header
                continue

            canonical_mac = normalize_mac_address(mac_str)
            if not canonical_mac or len(canonical_mac) != 17:
                continue

            port_name = CiscoInterfaceNormalizer.normalize(port_str)
            if not port_name:
                continue

            entries.append({
                "vlan_id": vlan_id,
                "mac_address": canonical_mac,
                "entry_type": "dynamic" if "dyn" in entry_type else "static",
                "port_name": port_name,
            })

        return entries

    @staticmethod
    def parse_power_inline(raw_text: str) -> Dict[str, Dict[str, Any]]:
        """Parses `show power inline` output."""
        poe_ports: Dict[str, Dict[str, Any]] = {}
        if not raw_text:
            return poe_ports

        lines = raw_text.strip().splitlines()
        for line in lines:
            line_str = line.strip()
            if not line_str or line_str.startswith(("-", "Interface", "Available", "Module")):
                continue

            # Format: Interface Admin  Oper       Power   Device              Class Max
            # Example: Gi1/0/1   auto   on         15.4    IP Phone 7965       3     30.0
            tokens = line_str.split()
            if len(tokens) < 4:
                continue

            raw_port = tokens[0]
            port_name = CiscoInterfaceNormalizer.normalize(raw_port)
            if not port_name or not re.match(r"^[A-Za-z]{2,}\d", raw_port):
                continue

            admin_state = tokens[1].lower() if len(tokens) > 1 else "auto"
            oper_state = tokens[2].lower() if len(tokens) > 2 else "off"

            watts = 0.0
            try:
                watts = float(tokens[3])
            except (ValueError, IndexError):
                pass

            poe_ports[port_name] = {
                "poe_enabled": oper_state == "on",
                "poe_watts": watts,
                "poe_oper": oper_state,
                "poe_admin": admin_state,
            }

        return poe_ports

    @staticmethod
    def parse_spanning_tree(raw_text: str) -> Dict[str, Dict[str, Any]]:
        """Parses `show spanning-tree` output."""
        stp_ports: Dict[str, Dict[str, Any]] = {}
        if not raw_text:
            return stp_ports

        lines = raw_text.strip().splitlines()
        for line in lines:
            line_str = line.strip()
            if not line_str or line_str.startswith(("-", "Interface", "VLAN", "Spanning")):
                continue

            # Format: Interface           Role Sts Cost      Prio.Nbr Type
            # Example: Gi1/0/1             Desg FWD 4         128.1    P2p Edge
            tokens = line_str.split()
            if len(tokens) < 3:
                continue

            raw_port = tokens[0]
            port_name = CiscoInterfaceNormalizer.normalize(raw_port)
            if not port_name:
                continue

            role_code = tokens[1].lower()
            sts_code = tokens[2].upper()

            role_map = {
                "desg": "Designated",
                "root": "Root",
                "altn": "Alternate",
                "back": "Backup",
                "mstr": "Master",
                "disa": "Disabled",
            }
            sts_map = {
                "fwd": "Forwarding",
                "blk": "Blocking",
                "lrn": "Learning",
                "lis": "Listening",
                "dsb": "Disabled",
            }

            stp_ports[port_name] = {
                "stp_role": role_map.get(role_code, tokens[1].capitalize()),
                "stp_state": sts_map.get(sts_code.lower(), tokens[2].capitalize()),
            }

        return stp_ports

    @staticmethod
    def parse_interface_counters(raw_text: str) -> Dict[str, Dict[str, Any]]:
        """Parses `show interfaces counters errors` output."""
        counters: Dict[str, Dict[str, Any]] = {}
        if not raw_text:
            return counters

        lines = raw_text.strip().splitlines()
        for line in lines:
            line_str = line.strip()
            if not line_str or line_str.startswith(("-", "Port", "Align")):
                continue

            # Format: Port         Align-Err  FCS-Err   Xmit-Err   Rcv-Err  UnderSize  OutDiscards
            # Example: Gi1/0/1              0        0          0         0          0            0
            tokens = line_str.split()
            if len(tokens) < 4:
                continue

            raw_port = tokens[0]
            port_name = CiscoInterfaceNormalizer.normalize(raw_port)
            if not port_name:
                continue

            fcs_err = 0
            rcv_err = 0
            try:
                fcs_err = int(tokens[2])
                rcv_err = int(tokens[4]) if len(tokens) > 4 else 0
            except (ValueError, IndexError):
                pass

            if port_name in counters:
                counters[port_name]["crc_errors"] += fcs_err
                counters[port_name]["input_errors"] += rcv_err
            else:
                counters[port_name] = {
                    "crc_errors": fcs_err,
                    "input_errors": rcv_err,
                }

        return counters

    def audit_switch(
        self,
        tenant: str,
        device_id: str,
        command_outputs: Dict[str, str],
        observed_at: Optional[float] = None,
    ) -> Tuple[List[SwitchportDetail], List[MacTableEntry]]:
        """Aggregates all read-only access switch outputs into unified switchports and CAM table."""
        now = observed_at or time.time()

        status_map = self.parse_interfaces_status(
            command_outputs.get("show interfaces status")
            or command_outputs.get("interfaces_status", "")
        )
        poe_map = self.parse_power_inline(
            command_outputs.get("show power inline")
            or command_outputs.get("power_inline", "")
        )
        stp_map = self.parse_spanning_tree(
            command_outputs.get("show spanning-tree")
            or command_outputs.get("spanning_tree", "")
        )
        err_map = self.parse_interface_counters(
            command_outputs.get("show interfaces counters errors")
            or command_outputs.get("counters_errors", "")
        )
        mac_rows = self.parse_mac_address_table(
            command_outputs.get("show mac address-table dynamic")
            or command_outputs.get("show mac address-table")
            or command_outputs.get("mac_table", "")
        )

        all_ports = set(status_map.keys()) | set(poe_map.keys()) | set(stp_map.keys()) | set(err_map.keys())

        switchports: List[SwitchportDetail] = []
        for port_name in sorted(all_ports):
            st = status_map.get(port_name, {})
            poe = poe_map.get(port_name, {})
            stp = stp_map.get(port_name, {})
            err = err_map.get(port_name, {})

            detail = SwitchportDetail(
                tenant=tenant,
                device_id=device_id,
                port_name=port_name,
                description=st.get("description"),
                admin_status=st.get("admin_status", "up"),
                oper_status=st.get("oper_status", "connected"),
                vlan_id=st.get("vlan_id"),
                voice_vlan_id=st.get("voice_vlan_id"),
                port_mode=st.get("port_mode", "access"),
                speed_mbps=st.get("speed_mbps", 1000.0),
                duplex=st.get("duplex", "full"),
                poe_enabled=poe.get("poe_enabled", False),
                poe_watts=poe.get("poe_watts", 0.0),
                stp_role=stp.get("stp_role", "Designated"),
                stp_state=stp.get("stp_state", "Forwarding"),
                input_errors=err.get("input_errors", 0),
                crc_errors=err.get("crc_errors", 0),
                observed_at=now,
            )
            switchports.append(detail)

        mac_entries: List[MacTableEntry] = []
        for mr in mac_rows:
            entry = MacTableEntry(
                tenant=tenant,
                device_id=device_id,
                port_name=mr["port_name"],
                vlan_id=mr["vlan_id"],
                mac_address=mr["mac_address"],
                entry_type=mr.get("entry_type", "dynamic"),
                last_seen_at=now,
            )
            mac_entries.append(entry)

        return switchports, mac_entries


class EndpointAttachmentReconciler:
    """Disambiguates and resolves genuine Layer 2 physical attachment for an endpoint.

    Crucial Architectural Invariant:
    Traceroute hops measure actual Layer 3 IP forwarding (TTL decrements).
    Physical access switches do NOT alter IP TTL or respond with ICMP Time Exceeded.
    Therefore, physical switches must NEVER be inserted into the Layer 3 path view!
    Instead, this reconciler computes a verified Layer 2 Access Attachment record
    that lives cleanly alongside the endpoint's measured network context.
    """

    @staticmethod
    def disambiguate_attachment(
        tenant: str,
        endpoint_id: str,
        endpoint_mac: str,
        candidate_entries: List[Dict[str, Any]],  # MacTable entries + joined switchport details
        now: Optional[float] = None,
    ) -> Optional[EndpointL2Attachment]:
        """Evaluates candidate switchport observations for an endpoint MAC and selects

        the highest-confidence direct access attachment.
        """
        if not candidate_entries or not endpoint_mac:
            return None

        canonical_ep_mac = normalize_mac_address(endpoint_mac)
        timestamp = now or time.time()

        scored_candidates: List[Tuple[float, str, Dict[str, Any]]] = []

        for candidate in candidate_entries:
            port_mode = candidate.get("port_mode", "access")
            port_mac_count = candidate.get("port_mac_count", 1)
            port_desc = (candidate.get("description") or "").lower()
            poe_watts = candidate.get("poe_watts", 0.0)

            confidence = 0.50
            attachment_type = "access_port"

            if port_mode == "trunk" or port_mac_count > 3:
                # Inter-switch trunk or virtualization uplink: low confidence
                confidence = 0.35
                attachment_type = "transit_trunk"
            elif any(w in port_desc for w in ["ap", "access point", "air-", "wifi", "wlan"]):
                # Wireless Access Point uplink
                confidence = 0.88
                attachment_type = "wireless_ap"
            elif port_mode == "access" and port_mac_count == 1:
                # Confident direct physical access port!
                confidence = 0.98
                attachment_type = "access_port"
            elif port_mode == "access" and port_mac_count == 2:
                # Common enterprise pattern: PC connected behind Cisco IP Phone
                confidence = 0.92
                attachment_type = "access_port"
            else:
                confidence = 0.70
                attachment_type = "access_port"

            scored_candidates.append((confidence, attachment_type, candidate))

        # Sort by confidence descending, then by last_seen_at descending
        scored_candidates.sort(key=lambda x: (x[0], x[2].get("last_seen_at", 0)), reverse=True)
        best_confidence, best_type, best_cand = scored_candidates[0]

        details = {
            "speed_mbps": best_cand.get("speed_mbps"),
            "duplex": best_cand.get("duplex"),
            "poe_enabled": best_cand.get("poe_enabled", False),
            "poe_watts": best_cand.get("poe_watts", 0.0),
            "stp_role": best_cand.get("stp_role"),
            "stp_state": best_cand.get("stp_state"),
            "crc_errors": best_cand.get("crc_errors", 0),
            "input_errors": best_cand.get("input_errors", 0),
            "port_description": best_cand.get("description"),
            "switch_name": best_cand.get("switch_name", best_cand.get("device_id")),
            "total_macs_on_port": best_cand.get("port_mac_count", 1),
            "uncertain_attachment": best_type == "transit_trunk",
        }

        return EndpointL2Attachment(
            tenant=tenant,
            endpoint_id=endpoint_id,
            switch_device_id=best_cand["device_id"],
            switch_port_name=best_cand["port_name"],
            vlan_id=best_cand.get("vlan_id"),
            mac_address=canonical_ep_mac,
            attachment_type=best_type,
            confidence=best_confidence,
            provenance="access_switch_audit",
            first_seen_at=best_cand.get("last_seen_at", timestamp),
            last_seen_at=best_cand.get("last_seen_at", timestamp),
            details_json=details,
        )
