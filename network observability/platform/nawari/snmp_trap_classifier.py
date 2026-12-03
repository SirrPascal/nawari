"""SNMP Trap Parser and Avaya SBCE / Voice Alarm Classifier for Nawari.

Parses Zabbix snmptrapd spooled trap format:
    <timestamp> ZBXTRAP <sender_ip>
    UDP: [<sender_ip>]:<sender_port>->[<receiver_ip>]:<receiver_port>
    <varbinds>

Decodes:
- Standard SNMPv2-MIB / RFC traps (coldStart, warmStart, linkDown, linkUp, authFailure)
- Avaya enterprise subtree (1.3.6.1.4.1.6889)
    * 1.3.6.1.4.1.6889.2.69 (Avaya SBCE alarms)
    * 1.3.6.1.4.1.6889.2.73 (Avaya CM alarms)
    * 1.3.6.1.4.1.6889.2.6 (Avaya G450 gateway alarms)
- Resolves sender IP to canonical Nawari inventory identity and Zabbix HostID
- Strictly preserves raw payloads and numeric OIDs for unmapped enterprise leaves
"""

from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional, Tuple

# Canonical Avaya Voice Infrastructure IP to HostID and Canonical Identity mapping
KNOWN_AVAYA_VOICE_DEVICES: Dict[str, Dict[str, str]] = {
    "10.2.156.132": {
        "canonical_name": "SIPAVSBCE2",
        "host_id": "10864",
        "role": "sbce",
        "site": "pride",
        "environment": "production",
    },
    "10.2.156.131": {
        "canonical_name": "Hdq-AVSBC",
        "host_id": "11037",
        "role": "sbce",
        "site": "pride",
        "environment": "production",
    },
    "10.2.156.45": {
        "canonical_name": "AVAYA SBCE DR CANDIDATE",
        "host_id": "",
        "role": "sbce",
        "site": "icolo",
        "environment": "disaster-recovery",
    },
    "10.2.156.21": {
        "canonical_name": "Avaya-Aura-System-Manager",
        "host_id": "11239",
        "role": "system_manager",
        "site": "pride",
        "environment": "production",
    },
    "10.2.156.22": {
        "canonical_name": "HQ-ASM01",
        "host_id": "10865",
        "role": "session_manager",
        "site": "pride",
        "environment": "production",
    },
    "10.2.156.24": {
        "canonical_name": "DR-AVSM2",
        "host_id": "11240",
        "role": "session_manager",
        "site": "icolo",
        "environment": "disaster-recovery",
    },
    "10.2.156.33": {
        "canonical_name": "Hdq-AVAADS",
        "host_id": "11241",
        "role": "device_services",
        "site": "pride",
        "environment": "production",
    },
    "10.2.156.48": {
        "canonical_name": "Hdq-AVAWG",
        "host_id": "11242",
        "role": "web_gateway",
        "site": "pride",
        "environment": "production",
    },
    "10.2.156.51": {
        "canonical_name": "Hdq-AVBRZ",
        "host_id": "11243",
        "role": "breeze",
        "site": "pride",
        "environment": "production",
    },
    "10.2.156.30": {
        "canonical_name": "Communication Manager",
        "host_id": "10866",
        "role": "communication_manager",
        "site": "pride",
        "environment": "production",
    },
    "10.2.156.60": {
        "canonical_name": "HQ-G450-GW01",
        "host_id": "10867",
        "role": "media_gateway",
        "site": "pride",
        "environment": "production",
    },
}

# Standard SNMP Traps (RFC 3418 / RFC 1907)
STANDARD_SNMP_TRAPS: Dict[str, Dict[str, str]] = {
    "1.3.6.1.6.3.1.1.5.1": {
        "name": "coldStart",
        "category": "SYSTEM",
        "severity": "WARNING",
    },
    "1.3.6.1.6.3.1.1.5.2": {
        "name": "warmStart",
        "category": "SYSTEM",
        "severity": "INFORMATIONAL",
    },
    "1.3.6.1.6.3.1.1.5.3": {
        "name": "linkDown",
        "category": "LINK",
        "severity": "HIGH",
    },
    "1.3.6.1.6.3.1.1.5.4": {
        "name": "linkUp",
        "category": "LINK",
        "severity": "INFORMATIONAL",
    },
    "1.3.6.1.6.3.1.1.5.5": {
        "name": "authenticationFailure",
        "category": "SECURITY",
        "severity": "WARNING",
    },
}

# Known SNMP Engine IDs to Canonical Device IPs
KNOWN_ENGINE_IDS: Dict[str, str] = {
    "80001f88802848ab388877dc6300000000": "10.2.156.132",
    "0x80001f88802848ab388877dc6300000000": "10.2.156.132",
}

# Avaya Enterprise Root OIDs
AVAYA_ENTERPRISE_PREFIX = "1.3.6.1.4.1.6889"


@dataclasses.dataclass
class AvayaTrapEvent:
    raw_payload: str
    reception_timestamp: str
    sender_ip: str
    trap_oid: str
    enterprise_oid: str
    varbinds: Dict[str, str]
    event_name: str
    event_category: str
    severity: str
    canonical_device_id: Optional[str] = None
    zabbix_host_id: Optional[str] = None
    device_role: Optional[str] = None
    site: Optional[str] = None
    engine_id: Optional[str] = None
    security_name: Optional[str] = None
    match_status: str = "UNMATCHED"  # MATCHED, UNMATCHED_DEVICE, UNMATCHED_OID
    attributed_device_ip: str = ""
    transport_source_ip: str = ""
    lifecycle_state: str = "RAISED"  # RAISED, CLEARED, INFORMATIONAL
    alarm_key: str = ""
    affected_entity: Optional[str] = None


def parse_zbx_trap(
    raw_text: str, custom_devices: Optional[Dict[str, Dict[str, str]]] = None
) -> AvayaTrapEvent:
    """Parse a single ZBXTRAP block formatted by zabbix_trap_handler.sh with full attribution."""
    devices = custom_devices or KNOWN_AVAYA_VOICE_DEVICES

    lines = [line.strip() for line in raw_text.strip().splitlines() if line.strip()]
    if not lines:
        raise ValueError("Empty trap payload")

    # Header parsing: <timestamp> ZBXTRAP <sender_ip>
    header_match = re.search(r"(\S+)\s+ZBXTRAP\s+(\S+)", lines[0])
    if not header_match:
        raise ValueError(f"Malformed ZBXTRAP header: {lines[0]}")

    reception_ts = header_match.group(1)
    sender_ip = header_match.group(2)

    varbinds: Dict[str, str] = {}
    trap_oid = "1.3.6.1.6.3.1.1.5.0"  # default generic
    enterprise_oid = ""
    engine_id: Optional[str] = None
    security_name: Optional[str] = None
    transport_source_ip = sender_ip
    affected_device_ip: Optional[str] = None
    affected_entity: Optional[str] = None

    for line in lines[1:]:
        if line.startswith("UDP:"):
            # Transport line: UDP: [10.2.156.132]:51234->[10.2.1.58]:162
            transport_match = re.search(r"UDP:\s*\[([^\]]+)\]", line)
            if transport_match:
                transport_source_ip = transport_match.group(1)
            continue

        if "=" in line:
            parts = line.split("=", 1)
            k = parts[0].strip()
            v = parts[1].strip().strip('"')
            varbinds[k] = v

            if (
                k in ("SNMPv2-MIB::snmpTrapOID.0", "1.3.6.1.6.3.1.1.4.1.0")
                or "snmpTrapOID" in k
            ):
                trap_oid = v
            elif (
                k in ("SNMPv2-MIB::snmpTrapEnterprise.0", "1.3.6.1.6.3.1.1.4.3.0")
                or "snmpTrapEnterprise" in k
            ):
                enterprise_oid = v
            elif "snmpEngineID" in k or "1.3.6.1.6.3.10.2.1.1.0" in k:
                engine_id = v
            elif "snmpCommunitySecurityName" in k:
                security_name = v
            elif "snmpTrapAddress" in k or "1.3.6.1.6.3.18.1.3.0" in k:
                affected_device_ip = v

            # Inspect varbind content for affected device clues
            v_lower = v.lower()
            if "10.2.156.132" in v or "sipavsbce2" in v_lower or "asbce" in v_lower:
                affected_device_ip = "10.2.156.132"
            elif "10.2.156.131" in v or "hdq-avsbc" in v_lower or "avaya-sbce-01" in v_lower:
                affected_device_ip = "10.2.156.131"

            # Check for interface or entity identifier
            if "ifindex" in k.lower() or "ifname" in k.lower() or "interface" in k.lower():
                affected_entity = v

    # Resolve Engine ID attribution if present
    if engine_id:
        norm_eng = engine_id.replace(" ", "").replace("0x", "").lower()
        for k_eng, ip_val in KNOWN_ENGINE_IDS.items():
            if k_eng.replace("0x", "").lower() in norm_eng:
                affected_device_ip = ip_val
                break

    # Final attributed IP hierarchy
    final_attributed_ip = affected_device_ip or sender_ip

    # If enterprise OID not explicit, derive from trap OID if enterprise specific
    if not enterprise_oid and trap_oid.startswith(AVAYA_ENTERPRISE_PREFIX):
        enterprise_oid = AVAYA_ENTERPRISE_PREFIX

    # Event classification
    event_name = "Unknown Trap"
    event_category = "UNKNOWN"
    severity = "INFORMATIONAL"

    # 1. Check Standard Traps
    if trap_oid in STANDARD_SNMP_TRAPS:
        meta = STANDARD_SNMP_TRAPS[trap_oid]
        event_name = meta["name"]
        event_category = meta["category"]
        severity = meta["severity"]
    # 2. Check Avaya Enterprise Traps
    elif trap_oid.startswith(AVAYA_ENTERPRISE_PREFIX):
        if "6889.2.69" in trap_oid:
            event_name = "Avaya SBCE Security Alarm"
            event_category = "SECURITY"
            severity = "HIGH"
        elif "6889.2.73" in trap_oid:
            event_name = "Avaya Communication Manager Alarm"
            event_category = "CALL_CONTROL"
            severity = "AVERAGE"
        elif "6889.2.6" in trap_oid:
            event_name = "Avaya G450 Hardware Alarm"
            event_category = "HARDWARE"
            severity = "WARNING"
        else:
            event_name = f"Avaya Enterprise Trap ({trap_oid})"
            event_category = "AVAYA_ENTERPRISE"
            severity = "WARNING"

    # Match against known devices
    device_info = devices.get(final_attributed_ip)
    match_status = "MATCHED" if device_info else "UNMATCHED_DEVICE"

    canonical_name = device_info.get("canonical_name") if device_info else "UNKNOWN"

    # Determine Alarm Lifecycle (RAISED vs CLEARED)
    lifecycle_state = "RAISED"
    if trap_oid == "1.3.6.1.6.3.1.1.5.4":  # linkUp
        lifecycle_state = "CLEARED"
    elif trap_oid in ("1.3.6.1.6.3.1.1.5.1", "1.3.6.1.6.3.1.1.5.2", "1.3.6.1.6.3.1.1.5.5"):
        lifecycle_state = "INFORMATIONAL"
    else:
        # Check varbind strings for explicit recovery / clearance keywords
        all_var_text = " ".join(varbinds.values()).lower()
        if any(w in all_var_text for w in ("cleared", "clear", "resolved", "restored", "normal")):
            lifecycle_state = "CLEARED"

    # Extract alarm summary or specific identity for deduplication key
    alarm_detail = affected_entity or ""
    if not alarm_detail:
        for k_v, val_v in varbinds.items():
            if "6889" in k_v and len(val_v) > 3:
                alarm_detail = val_v[:40].replace(" ", "_")
                break

    alarm_key = f"{canonical_name}:{trap_oid}:{alarm_detail}" if alarm_detail else f"{canonical_name}:{trap_oid}"

    return AvayaTrapEvent(
        raw_payload=raw_text,
        reception_timestamp=reception_ts,
        sender_ip=sender_ip,
        trap_oid=trap_oid,
        enterprise_oid=enterprise_oid,
        varbinds=varbinds,
        event_name=event_name,
        event_category=event_category,
        severity=severity,
        canonical_device_id=device_info.get("canonical_name") if device_info else None,
        zabbix_host_id=device_info.get("host_id") if device_info else None,
        device_role=device_info.get("role") if device_info else None,
        site=device_info.get("site") if device_info else None,
        engine_id=engine_id,
        security_name=security_name,
        match_status=match_status,
        attributed_device_ip=final_attributed_ip,
        transport_source_ip=transport_source_ip,
        lifecycle_state=lifecycle_state,
        alarm_key=alarm_key,
        affected_entity=affected_entity,
    )
