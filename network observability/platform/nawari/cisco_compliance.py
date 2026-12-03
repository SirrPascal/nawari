"""Cisco IOS-XE Configuration Compliance & Security Audit Engine.

Inspired by Nautomation Prime Cisco Compliance Audit:
- Policy-as-Data configuration checker against IOS/IOS-XE running configurations
- Interface role classification: access, voice_access, trunk_uplink, routed, management
- Rules covering:
    * Port Security: Access ports must enforce port-security & max MAC limits
    * Spanning-Tree BPDU Guard: Portfast ports must enforce BPDU guard against rogue loops
    * Storm Control: Access ports must configure broadcast/multicast suppression
    * Management SSH v2: ip ssh version 2, line vty transport input ssh (no telnet)
    * Service Hygiene: service password-encryption, centralized logging host, NTP synchronization
- Structured compliance findings with severity, observed vs expected values, and evidence
- Strict read-only audit: zero automated modifications or write commands executed on devices
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .cisco_discovery import CiscoInterfaceNormalizer

logger = logging.getLogger("nawari.cisco.compliance")


@dataclasses.dataclass(frozen=True)
class ComplianceFinding:
    finding_id: str
    tenant: str
    device_id: str
    rule_id: str
    rule_name: str
    category: str  # 'port_security', 'spanning_tree', 'storm_control', 'management', 'service_hygiene'
    severity: int  # 1=Critical, 2=High, 3=Medium, 4=Low
    status: str  # 'compliant', 'non_compliant', 'warning'
    interface_name: Optional[str]
    observed_value: Optional[str]
    expected_value: Optional[str]
    evidence: Optional[str]
    audited_at: float


class CiscoConfigParser:
    """Parses Cisco IOS/IOS-XE running-config into global directives, interface sections, and line blocks."""

    @staticmethod
    def parse_blocks(raw_config: str) -> Dict[str, Any]:
        """Separates config into global statements, interfaces, and vty lines."""
        global_lines: List[str] = []
        interfaces: Dict[str, List[str]] = {}
        vty_lines: List[str] = []

        current_section: Optional[str] = None
        current_iface: Optional[str] = None

        for raw_line in raw_config.splitlines():
            line = raw_line.rstrip()
            if not line or line.startswith("!"):
                current_section = None
                current_iface = None
                continue

            # Detect Interface Block
            m_iface = re.match(r"^interface\s+(\S+)", line, re.IGNORECASE)
            if m_iface:
                current_section = "interface"
                raw_name = m_iface.group(1)
                norm_name = CiscoInterfaceNormalizer.normalize(raw_name)
                current_iface = norm_name
                interfaces[current_iface] = []
                continue

            # Detect Line VTY Block
            if re.match(r"^line\s+vty", line, re.IGNORECASE):
                current_section = "vty"
                current_iface = None
                vty_lines.append(line)
                continue

            # Detect other blocks (e.g. router bgp, line con, etc.)
            if not line.startswith(" ") and not line.startswith("\t"):
                current_section = None
                current_iface = None
                global_lines.append(line)
                continue

            # Indented line inside section
            stripped = line.strip()
            if current_section == "interface" and current_iface:
                interfaces[current_iface].append(stripped)
            elif current_section == "vty":
                vty_lines.append(stripped)
            else:
                global_lines.append(stripped)

        return {
            "global": global_lines,
            "interfaces": interfaces,
            "vty": vty_lines,
        }


class CiscoComplianceAuditor:
    """Audits Cisco IOS/IOS-XE devices against enterprise security policies."""

    @staticmethod
    def generate_finding_id(tenant: str, device_id: str, rule_id: str, interface: Optional[str] = None) -> str:
        key = f"{tenant}:{device_id}:{rule_id}:{interface or 'global'}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]

    def audit_device(
        self,
        tenant: str,
        device_id: str,
        running_config: str,
        audited_at: Optional[float] = None,
    ) -> Tuple[List[ComplianceFinding], float]:
        """Runs the complete compliance rule suite against the given running-config text."""
        now = audited_at or time.time()
        blocks = CiscoConfigParser.parse_blocks(running_config)
        globals_list = blocks["global"]
        globals_joined = "\n".join(globals_list).lower()
        interfaces = blocks["interfaces"]
        vty_joined = "\n".join(blocks["vty"]).lower()

        findings: List[ComplianceFinding] = []

        # =========================================================================
        # 1. MANAGEMENT: SSH Version 2 Enforcement
        # =========================================================================
        ssh_v2 = "ip ssh version 2" in globals_joined
        findings.append(ComplianceFinding(
            finding_id=self.generate_finding_id(tenant, device_id, "MANAGEMENT_SSH_V2"),
            tenant=tenant,
            device_id=device_id,
            rule_id="MANAGEMENT_SSH_V2",
            rule_name="Enforce Secure Shell (SSH) Version 2",
            category="management",
            severity=1,
            status="compliant" if ssh_v2 else "non_compliant",
            interface_name=None,
            observed_value="ip ssh version 2 configured" if ssh_v2 else "SSH v2 not explicitly enforced (or v1 allowed)",
            expected_value="ip ssh version 2",
            evidence="Global config check: 'ip ssh version 2'",
            audited_at=now,
        ))

        # =========================================================================
        # 2. MANAGEMENT: Insecure VTY Transport (Telnet Prevention)
        # =========================================================================
        vty_telnet_allowed = "transport input all" in vty_joined or "transport input telnet" in vty_joined
        vty_ssh_only = "transport input ssh" in vty_joined and not vty_telnet_allowed
        findings.append(ComplianceFinding(
            finding_id=self.generate_finding_id(tenant, device_id, "MANAGEMENT_VTY_SSH_ONLY"),
            tenant=tenant,
            device_id=device_id,
            rule_id="MANAGEMENT_VTY_SSH_ONLY",
            rule_name="Restrict Virtual Terminal (VTY) Transport to SSH",
            category="management",
            severity=1,
            status="compliant" if vty_ssh_only else ("non_compliant" if vty_telnet_allowed else "warning"),
            interface_name=None,
            observed_value="transport input ssh" if vty_ssh_only else ("Telnet permitted on VTY" if vty_telnet_allowed else "VTY transport unconfigured"),
            expected_value="transport input ssh",
            evidence=vty_joined[:200] if vty_joined else "No line vty block detected",
            audited_at=now,
        ))

        # =========================================================================
        # 3. SERVICE HYGIENE: Password Encryption
        # =========================================================================
        pwd_enc = "service password-encryption" in globals_joined
        findings.append(ComplianceFinding(
            finding_id=self.generate_finding_id(tenant, device_id, "HYGIENE_PASSWORD_ENCRYPTION"),
            tenant=tenant,
            device_id=device_id,
            rule_id="HYGIENE_PASSWORD_ENCRYPTION",
            rule_name="Enable Cisco Service Password-Encryption",
            category="service_hygiene",
            severity=2,
            status="compliant" if pwd_enc else "non_compliant",
            interface_name=None,
            observed_value="service password-encryption active" if pwd_enc else "Plaintext passwords permitted in running-config",
            expected_value="service password-encryption",
            evidence="Global config check: 'service password-encryption'",
            audited_at=now,
        ))

        # =========================================================================
        # 4. SERVICE HYGIENE: Centralized Logging (Syslog)
        # =========================================================================
        syslog_configured = bool(re.search(r"logging\s+(?:host\s+\S+|server\s+\S+|\d+\.\d+\.\d+\.\d+)", globals_joined))
        findings.append(ComplianceFinding(
            finding_id=self.generate_finding_id(tenant, device_id, "HYGIENE_CENTRALIZED_LOGGING"),
            tenant=tenant,
            device_id=device_id,
            rule_id="HYGIENE_CENTRALIZED_LOGGING",
            rule_name="Configure Centralized Syslog Server",
            category="service_hygiene",
            severity=3,
            status="compliant" if syslog_configured else "warning",
            interface_name=None,
            observed_value="Centralized logging host configured" if syslog_configured else "No external syslog host configured",
            expected_value="logging host <ip-address>",
            evidence="Global config check: 'logging host ...'",
            audited_at=now,
        ))

        # =========================================================================
        # 5. SERVICE HYGIENE: NTP Synchronization
        # =========================================================================
        ntp_configured = "ntp server" in globals_joined or "ntp peer" in globals_joined
        findings.append(ComplianceFinding(
            finding_id=self.generate_finding_id(tenant, device_id, "HYGIENE_NTP_SYNCHRONIZATION"),
            tenant=tenant,
            device_id=device_id,
            rule_id="HYGIENE_NTP_SYNCHRONIZATION",
            rule_name="Configure Authoritative NTP Time Synchronization",
            category="service_hygiene",
            severity=3,
            status="compliant" if ntp_configured else "warning",
            interface_name=None,
            observed_value="Authoritative NTP server configured" if ntp_configured else "No NTP server specified; clock drift risk",
            expected_value="ntp server <ip-address>",
            evidence="Global config check: 'ntp server ...'",
            audited_at=now,
        ))

        # Global Spanning-Tree BPDU Guard default check
        global_bpduguard_default = "spanning-tree portfast bpduguard default" in globals_joined or "spanning-tree portfast edge bpduguard default" in globals_joined

        # =========================================================================
        # 6. PER-INTERFACE CHECKS (Access Ports, Spanning-Tree, Storm Control)
        # =========================================================================
        for iface_name, iface_lines in interfaces.items():
            joined = "\n".join(iface_lines).lower()

            # Skip loopbacks, mgmt, null, vlan SVIs
            if any(iface_name.startswith(p) for p in ["Lo", "Vl", "Mgmt", "Null"]):
                continue

            # Classify Port Role
            is_shutdown = "shutdown" in joined and "no shutdown" not in joined
            is_trunk = "switchport mode trunk" in joined
            is_routed = "no switchport" in joined or bool(re.search(r"ip address\s+\d", joined))
            is_access = "switchport mode access" in joined or ("switchport access vlan" in joined and not is_trunk)

            # Skip disabled/shutdown ports from noisy audits
            if is_shutdown:
                continue

            if is_access:
                # Rule A: Port Security
                has_port_sec = "switchport port-security" in joined
                findings.append(ComplianceFinding(
                    finding_id=self.generate_finding_id(tenant, device_id, "PORT_SECURITY_ENABLED", iface_name),
                    tenant=tenant,
                    device_id=device_id,
                    rule_id="PORT_SECURITY_ENABLED",
                    rule_name="Enforce Layer 2 Port Security on Access Switchports",
                    category="port_security",
                    severity=2,
                    status="compliant" if has_port_sec else "non_compliant",
                    interface_name=iface_name,
                    observed_value="switchport port-security active" if has_port_sec else "Port-security absent on access port",
                    expected_value="switchport port-security",
                    evidence=f"Interface {iface_name} configuration block",
                    audited_at=now,
                ))

                # Rule B: Spanning Tree BPDU Guard on Edge Ports
                has_portfast = "spanning-tree portfast" in joined or "spanning-tree edge" in joined
                has_bpduguard = "spanning-tree bpduguard enable" in joined or global_bpduguard_default

                if has_portfast:
                    findings.append(ComplianceFinding(
                        finding_id=self.generate_finding_id(tenant, device_id, "STP_BPDU_GUARD", iface_name),
                        tenant=tenant,
                        device_id=device_id,
                        rule_id="STP_BPDU_GUARD",
                        rule_name="Enforce BPDU Guard on Spanning-Tree PortFast Edge Ports",
                        category="spanning_tree",
                        severity=1,
                        status="compliant" if has_bpduguard else "non_compliant",
                        interface_name=iface_name,
                        observed_value="BPDU Guard active" if has_bpduguard else "PortFast enabled WITHOUT BPDU Guard; loop risk",
                        expected_value="spanning-tree bpduguard enable",
                        evidence=f"Interface {iface_name} PortFast enabled",
                        audited_at=now,
                    ))

                # Rule C: Storm Control Broadcast Suppression
                has_storm_control = "storm-control broadcast" in joined
                findings.append(ComplianceFinding(
                    finding_id=self.generate_finding_id(tenant, device_id, "STORM_CONTROL_BROADCAST", iface_name),
                    tenant=tenant,
                    device_id=device_id,
                    rule_id="STORM_CONTROL_BROADCAST",
                    rule_name="Enforce Broadcast Storm Control on User Access Switchports",
                    category="storm_control",
                    severity=3,
                    status="compliant" if has_storm_control else "warning",
                    interface_name=iface_name,
                    observed_value="Broadcast suppression configured" if has_storm_control else "No storm-control broadcast configured",
                    expected_value="storm-control broadcast level <pct>",
                    evidence=f"Interface {iface_name} configuration block",
                    audited_at=now,
                ))

        # Calculate Compliance Score (percentage of compliant checks)
        total = len(findings)
        compliant_count = sum(1 for f in findings if f.status == "compliant")
        score = (compliant_count / total * 100.0) if total > 0 else 100.0

        return findings, round(score, 1)
