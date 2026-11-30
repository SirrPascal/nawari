"""Cisco Syslog Source Identity & Device Reconciliation Engine for Nawari.

Resolves forwarded Cisco IOS/IOS-XE syslog messages received via SolarWinds
to their true originating physical/virtual switches, interfaces, Zabbix hosts,
and Nawari canonical inventory entities.

Enforces strict provenance rules:
- SolarWinds is preserved as forwarder_ip/forwarder_system, never attributed as the originating switch.
- Decodes Cisco firmware AuditSessionID hex headers (Big-Endian & Little-Endian) to recover switch management IPs.
- Extracts explicit network entity references (e.g. OSPF neighbor IPs).
- Canonicalizes Cisco interface names (Gi0/4 <-> GigabitEthernet0/4).
- Matches against Nawari Canonical Inventory and Zabbix host/interface registries.
- If source identity cannot be deterministically proven, marks as 'unresolved' ('unresolved_cisco_switch')
  with explicit diagnostic reasoning, preventing false attribution to arbitrary devices.
"""

from __future__ import annotations

import dataclasses
import enum
import hashlib
import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .cisco_discovery import CiscoInterfaceNormalizer

logger = logging.getLogger("nawari.cisco.source_resolver")

SOLARWINDS_FORWARDER_IP = os.getenv("NAWARI_SOLARWINDS_FORWARDER_IP", "192.0.2.75")
SOLARWINDS_FORWARDER_SYSTEM = "solarwinds"


class AttributionStatus(str, enum.Enum):
    """Explicit attribution states for network syslog provenance.

    VERIFIED: Originating device identity is independently corroborated by authoritative
              SNMP polling (sysName/sysObjectID), hardware serial, or validated CMDB record.
    CANDIDATE: Device identity is inferred from firmware payload heuristics (e.g. Cisco
               AuditSessionID hex prefix or routing neighbor IP) without independent SNMP/CMDB confirmation.
    AMBIGUOUS: Payload contains conflicting or contradictory device IP signatures.
    UNRESOLVED: Interface name or event body without device IP or AuditSessionID signature;
                preserved without speculative or arbitrary device attribution.
    """
    VERIFIED = "verified"
    CANDIDATE = "candidate"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"

    # Backward compatibility aliases
    ATTRIBUTED_VERIFIED = "verified"
    ATTRIBUTED_DEVICE_IP = "candidate"


@dataclasses.dataclass(frozen=True)
class CiscoSyslogRecord:
    raw_message: str
    forwarder_ip: str
    forwarder_system: str
    cisco_facility: Optional[str] = None
    cisco_severity: Optional[str] = None
    cisco_mnemonic: Optional[str] = None
    cisco_interface_short: Optional[str] = None
    cisco_interface_long: Optional[str] = None
    client_mac: Optional[str] = None
    audit_session_id: Optional[str] = None
    decoded_switch_ip: Optional[str] = None
    explicit_ip: Optional[str] = None
    sequence_number: Optional[str] = None
    device_timestamp: Optional[str] = None
    received_timestamp: float = 0.0


@dataclasses.dataclass(frozen=True)
class SourceResolutionResult:
    attribution_status: str  # "attributed_verified", "attributed_device_ip", "unresolved"
    originating_device: str  # canonical_id, temporary device identifier, or "unresolved_cisco_switch"
    device_name: str
    management_ip: Optional[str]
    zabbix_hostid: Optional[str]
    solarwinds_nodeid: Optional[str]
    resolved_interface: Optional[str]
    evidence_trail: str
    forwarder_ip: str = SOLARWINDS_FORWARDER_IP
    forwarder_system: str = SOLARWINDS_FORWARDER_SYSTEM
    record: Optional[CiscoSyslogRecord] = None


class CiscoSourceResolver:
    """Enterprise Cisco syslog parser, source identifier, and inventory reconciler."""

    @staticmethod
    def decode_audit_session_ip(audit_session_id: str) -> Optional[str]:
        """Decodes the 32-bit switch IPv4 address encoded in the first 8 hex characters of a Cisco AuditSessionID.

        Handles both Big-Endian (network byte order, e.g. 0A.14.01.DC -> 10.20.1.220)
        and Little-Endian (host byte order, e.g. 06.21.02.0A -> 10.2.33.6).
        """
        if not audit_session_id or len(audit_session_id) < 8:
            return None

        hex_prefix = audit_session_id[:8]
        try:
            b = [int(hex_prefix[i : i + 2], 16) for i in (0, 2, 4, 6)]
        except ValueError:
            return None

        # Check for standard enterprise 10.x.x.x subnet prefix
        if b[0] == 10:
            # Big-endian: 10.b1.b2.b3
            return f"{b[0]}.{b[1]}.{b[2]}.{b[3]}"
        elif b[3] == 10:
            # Little-endian: 10.b2.b1.b0
            return f"{b[3]}.{b[2]}.{b[1]}.{b[0]}"

        # Check other RFC 1918 prefixes (172.16-31.x.x or 192.168.x.x)
        if b[0] == 172 and 16 <= b[1] <= 31:
            return f"{b[0]}.{b[1]}.{b[2]}.{b[3]}"
        elif b[3] == 172 and 16 <= b[2] <= 31:
            return f"{b[3]}.{b[2]}.{b[1]}.{b[0]}"

        if b[0] == 192 and b[1] == 168:
            return f"{b[0]}.{b[1]}.{b[2]}.{b[3]}"
        elif b[3] == 192 and b[2] == 168:
            return f"{b[3]}.{b[2]}.{b[1]}.{b[0]}"

        return None

    @staticmethod
    def normalize_mac_address(raw_mac: str) -> Optional[str]:
        """Normalizes Cisco 3-quad MAC address (e.g. 847a.5900.0a44) to standard IEEE (84:7a:59:00:0a:44)."""
        if not raw_mac:
            return None
        clean = re.sub(r"[^0-9a-fA-F]", "", raw_mac).lower()
        if len(clean) != 12:
            return raw_mac.lower()
        return ":".join(clean[i : i + 2] for i in range(0, 12, 2))

    def parse_syslog(
        self,
        raw_message: str,
        structured_metadata: Optional[Dict[str, str]] = None,
        received_timestamp: Optional[float] = None,
    ) -> CiscoSyslogRecord:
        """Parses a forwarded Cisco syslog message and extracts all identification attributes."""
        meta = structured_metadata or {}
        now = received_timestamp or time.time()

        forwarder_ip = meta.get("forwarder_ip") or SOLARWINDS_FORWARDER_IP
        if SOLARWINDS_FORWARDER_IP in raw_message:
            forwarder_ip = SOLARWINDS_FORWARDER_IP

        # Extract sequence number
        seq_num = meta.get("sequence_number")
        if not seq_num:
            m_seq = re.search(r"<[0-9]+>([0-9]+):", raw_message)
            if m_seq:
                seq_num = m_seq.group(1)

        # Extract timestamp
        dev_ts = None
        m_ts = re.search(r"(?:[A-Z][a-z]{2}\s+\d+\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:\s+[A-Z]{3,4})?):", raw_message)
        if m_ts:
            dev_ts = m_ts.group(0).rstrip(":")

        # Extract facility, severity, mnemonic
        fac = meta.get("cisco_facility")
        sev = meta.get("cisco_severity")
        mne = meta.get("cisco_mnemonic")
        if not (fac and sev and mne):
            m_cisco = re.search(r"%([A-Za-z0-9_-]+)-([0-7])-([A-Za-z0-9_-]+):", raw_message)
            if m_cisco:
                fac = fac or m_cisco.group(1)
                sev = sev or m_cisco.group(2)
                mne = mne or m_cisco.group(3)

        # Extract interface
        iface_short = None
        iface_long = None
        raw_iface = meta.get("cisco_interface")
        if not raw_iface:
            m_if = re.search(r"\b(?:Interface|interface|port|Port)\s+([A-Za-z0-9_\-\./]+)", raw_message)
            if m_if:
                raw_iface = m_if.group(1).rstrip(",:;")

        if raw_iface:
            iface_short = CiscoInterfaceNormalizer.normalize(raw_iface)
            iface_long = CiscoInterfaceNormalizer.to_long_form(raw_iface)

        # Extract client MAC
        client_mac = meta.get("cisco_client_mac")
        if not client_mac:
            m_mac = re.search(r"client\s+\(([0-9a-fA-F\.]+)\)", raw_message)
            if m_mac:
                client_mac = m_mac.group(1)
        if client_mac:
            client_mac = self.normalize_mac_address(client_mac)

        # Extract AuditSessionID and decode switch IP
        audit_session = meta.get("cisco_audit_session")
        if not audit_session:
            m_audit = re.search(r"AuditSessionID\s+([0-9a-fA-F]+)", raw_message)
            if m_audit:
                audit_session = m_audit.group(1)

        decoded_ip = None
        if audit_session:
            decoded_ip = self.decode_audit_session_ip(audit_session)

        # Extract explicit IP (e.g. from OSPF "from 10.5.1.6, Vlan1")
        explicit_ip = None
        m_exp = re.search(r"\b(?:from|neighbor|host)\s+([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})\b", raw_message, re.I)
        if m_exp:
            explicit_ip = m_exp.group(1)

        return CiscoSyslogRecord(
            raw_message=raw_message,
            forwarder_ip=forwarder_ip,
            forwarder_system=SOLARWINDS_FORWARDER_SYSTEM,
            cisco_facility=fac,
            cisco_severity=sev,
            cisco_mnemonic=mne,
            cisco_interface_short=iface_short,
            cisco_interface_long=iface_long,
            client_mac=client_mac,
            audit_session_id=audit_session,
            decoded_switch_ip=decoded_ip,
            explicit_ip=explicit_ip,
            sequence_number=seq_num,
            device_timestamp=dev_ts,
            received_timestamp=now,
        )

    def resolve_source(
        self,
        record: CiscoSyslogRecord,
        canonical_devices: Optional[List[Dict[str, Any]]] = None,
        zabbix_hosts: Optional[List[Dict[str, Any]]] = None,
        solarwinds_nodes: Optional[List[Dict[str, Any]]] = None,
    ) -> SourceResolutionResult:
        """Correlates extracted log attributes against authoritative inventories.

        Guarantees:
        - If IP matches authoritative inventory (SNMP/CMDB): returns 'verified' with canonical_id and zabbix_hostid.
        - If IP is inferred from firmware (AuditSessionID, OSPF) without SNMP: returns 'candidate'.
        - If conflicting IPs are present in payload: returns 'ambiguous'.
        - If no IP exists (only generic interface): returns 'unresolved' with 'unresolved_cisco_switch'.
        - NEVER attributes SolarWinds as the switch or assigns an arbitrary switch.
        """
        # 1. Ambiguity detection: conflicting candidate IP signatures in payload
        if (
            record.decoded_switch_ip
            and record.explicit_ip
            and record.decoded_switch_ip != record.explicit_ip
        ):
            evidence = (
                f"Conflicting device IP candidates: AuditSessionID indicates {record.decoded_switch_ip}, "
                f"but message routing context specifies {record.explicit_ip}; preserved without speculative attribution"
            )
            return SourceResolutionResult(
                attribution_status=AttributionStatus.AMBIGUOUS.value,
                originating_device=f"ambiguous-cisco-{record.decoded_switch_ip.replace('.', '-')}-{record.explicit_ip.replace('.', '-')}",
                device_name=f"Ambiguous Cisco Device ({record.decoded_switch_ip} vs {record.explicit_ip})",
                management_ip=None,
                zabbix_hostid=None,
                solarwinds_nodeid=None,
                resolved_interface=record.cisco_interface_long or record.cisco_interface_short,
                evidence_trail=evidence,
                forwarder_ip=record.forwarder_ip,
                forwarder_system=record.forwarder_system,
                record=record,
            )

        candidate_ip = record.decoded_switch_ip or record.explicit_ip
        devices = canonical_devices or []
        zhosts = zabbix_hosts or []
        swnodes = solarwinds_nodes or []

        # 2. Match against Canonical Inventory
        matched_canonical = None
        if candidate_ip:
            for d in devices:
                if d.get("management_ip") == candidate_ip:
                    matched_canonical = d
                    break

        # 3. Match against Zabbix Hosts
        matched_zabbix = None
        if candidate_ip:
            for zh in zhosts:
                for iface in zh.get("interfaces", []):
                    if iface.get("ip") == candidate_ip:
                        matched_zabbix = zh
                        break
                if matched_zabbix:
                    break

        # 4. Match against SolarWinds Nodes
        matched_sw = None
        if candidate_ip:
            for sn in swnodes:
                if sn.get("IPAddress") == candidate_ip:
                    matched_sw = sn
                    break

        # Candidate IP resolution: evaluate corroboration
        if candidate_ip:
            is_corroborated = False
            auth_source = "candidate_syslog_inference"
            if matched_canonical:
                auth_source = matched_canonical.get("authoritative_source") or "unknown"
                trust_score = float(matched_canonical.get("trust_score", 0.0) or 0.0)
                if auth_source in ("snmp", "cmdb", "netbox", "authoritative_inventory") or trust_score >= 0.8:
                    is_corroborated = True
            elif matched_zabbix:
                for iface in matched_zabbix.get("interfaces", []):
                    if iface.get("type") in ("2", 2):  # 2 = SNMP
                        is_corroborated = True
                        auth_source = "zabbix_snmp"
                        break
            elif matched_sw:
                if matched_sw.get("Status") not in (None, "", "Unknown"):
                    is_corroborated = True
                    auth_source = "solarwinds_swis"

            canonical_id = (
                (matched_canonical and matched_canonical.get("canonical_id"))
                or f"dev-cisco-{candidate_ip.replace('.', '-')}"
            )
            device_name = (
                (matched_canonical and matched_canonical.get("name"))
                or (matched_zabbix and matched_zabbix.get("name"))
                or (matched_sw and matched_sw.get("Caption"))
                or f"Candidate Switch ({candidate_ip})"
            )
            zh_id = (
                (matched_zabbix and str(matched_zabbix.get("hostid")))
                or (matched_canonical and matched_canonical.get("source_id") if matched_canonical and matched_canonical.get("source_system") == "zabbix" else None)
            )
            sw_id = matched_sw and str(matched_sw.get("NodeID"))

            if is_corroborated:
                evidence_parts = [f"Originating switch IP {candidate_ip} verified via {auth_source}"]
                if record.audit_session_id:
                    evidence_parts.append(f"AuditSessionID {record.audit_session_id}")
                elif record.explicit_ip:
                    evidence_parts.append(f"routing context {record.explicit_ip}")
                if zh_id:
                    evidence_parts.append(f"correlated to Zabbix HostID {zh_id}")
                if sw_id:
                    evidence_parts.append(f"correlated to SolarWinds NodeID {sw_id}")
                if record.cisco_interface_short:
                    evidence_parts.append(f"port {record.cisco_interface_short}")
                evidence_parts.append(f"forwarder {record.forwarder_system} ({record.forwarder_ip})")

                return SourceResolutionResult(
                    attribution_status=AttributionStatus.VERIFIED.value,
                    originating_device=canonical_id,
                    device_name=device_name,
                    management_ip=candidate_ip,
                    zabbix_hostid=zh_id,
                    solarwinds_nodeid=sw_id,
                    resolved_interface=record.cisco_interface_long or record.cisco_interface_short,
                    evidence_trail="; ".join(evidence_parts),
                    forwarder_ip=record.forwarder_ip,
                    forwarder_system=record.forwarder_system,
                    record=record,
                )
            else:
                # Candidate state
                evidence_parts = [f"Candidate switch IP {candidate_ip}"]
                if record.audit_session_id:
                    evidence_parts.append(f"inferred from Cisco AuditSessionID {record.audit_session_id}")
                elif record.explicit_ip:
                    evidence_parts.append(f"inferred from routing context ({record.explicit_ip})")
                evidence_parts.append("independent SNMP/CMDB corroboration pending")
                if zh_id:
                    evidence_parts.append(f"linked to Zabbix HostID {zh_id} (unverified SNMP)")
                if record.cisco_interface_short:
                    evidence_parts.append(f"port {record.cisco_interface_short}")
                evidence_parts.append(f"forwarder {record.forwarder_system} ({record.forwarder_ip})")

                return SourceResolutionResult(
                    attribution_status=AttributionStatus.CANDIDATE.value,
                    originating_device=canonical_id,
                    device_name=device_name,
                    management_ip=candidate_ip,
                    zabbix_hostid=zh_id,
                    solarwinds_nodeid=sw_id,
                    resolved_interface=record.cisco_interface_long or record.cisco_interface_short,
                    evidence_trail="; ".join(evidence_parts),
                    forwarder_ip=record.forwarder_ip,
                    forwarder_system=record.forwarder_system,
                    record=record,
                )

        # Unresolved (no switch IP signature in payload)
        reason = "Payload contains interface identifier without switch IP or firmware AuditSessionID signature"
        if not record.cisco_interface_short:
            reason = "No device IP or interface identifier found in syslog message body"

        return SourceResolutionResult(
            attribution_status=AttributionStatus.UNRESOLVED.value,
            originating_device="unresolved_cisco_switch",
            device_name="Unresolved Cisco Switch",
            management_ip=None,
            zabbix_hostid=None,
            solarwinds_nodeid=None,
            resolved_interface=record.cisco_interface_long or record.cisco_interface_short,
            evidence_trail=f"{reason}; forwarder {record.forwarder_system} ({record.forwarder_ip}); preserved without speculative attribution",
            forwarder_ip=record.forwarder_ip,
            forwarder_system=record.forwarder_system,
            record=record,
        )
