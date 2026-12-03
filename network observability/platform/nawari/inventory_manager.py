"""Nawari Enterprise Network Device Source of Truth & Inventory Manager.

Builds, classifies, validates, and serializes the human-reviewable
network_devices.yaml inventory against network_devices.schema.json.
Merges:
1. SolarWinds All Nodes managed by NPM records (explicitly supplied enterprise assets).
2. Live Zabbix host monitoring records.
3. Verified PostgreSQL canonical device identities.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

logger = logging.getLogger("nawari.inventory.manager")


@dataclass
class DeviceRecord:
    inventory_record_id: str
    solarwinds_name: str
    preferred_name: str
    category: str
    subcategory: str
    classification_status: str  # verified, inferred_from_name, requires_verification
    verification_status: str    # verified, pending, unverified
    canonical_id: Optional[str] = None
    solarwinds_node_id: Optional[str] = None
    zabbix_host_id: Optional[str] = None
    zabbix_visible_name: Optional[str] = None
    zabbix_technical_host: Optional[str] = None
    management_ip: Optional[str] = None
    polling_ip: Optional[str] = None
    polling_ip_match_status: Optional[str] = None
    polling_ip_candidates: List[str] = field(default_factory=list)
    other_observed_ips: List[str] = field(default_factory=list)
    all_observed_ips: List[str] = field(default_factory=list)
    source_address_distinct_count: Optional[int] = None
    additional_ips: List[str] = field(default_factory=list)
    dns_name: Optional[str] = None
    snmp_sys_name: Optional[str] = None
    vendor: Optional[str] = None
    model: Optional[str] = None
    serial_number: Optional[str] = None
    device_role: Optional[str] = None
    entity_type: Optional[str] = None  # physical_device, virtual_machine, cluster_vip, external_endpoint, logical_service
    site: Optional[str] = None
    building: Optional[str] = None
    floor: Optional[str] = None
    room: Optional[str] = None
    country: Optional[str] = None
    region: Optional[str] = None
    operational_status: str = "active"
    source_system: str = "SolarWinds NPM"
    reconciliation_decision: Optional[str] = None  # verified_and_applied, approved_candidate, excluded_by_operator, provisional_interface_candidate, pending_operator_signoff
    reconciliation_status: Optional[str] = None
    reconciliation_notes: Optional[str] = None
    notes: Optional[str] = None
    last_verified_at: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return {k: v for k, v in d.items()}


class InventoryClassifier:
    """Deterministic classifier for enterprise network infrastructure."""

    @staticmethod
    def infer_site_and_location(name: str, ip: Optional[str] = None) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], Optional[str]]:
        """Infers candidate site, building, floor, country, region from name hints."""
        site = None
        building = None
        floor = None
        country = "Kenya"
        region = "East Africa"
        upper = name.upper()

        if "HARARE" in upper:
            site = "Harare"
            country = "Zimbabwe"
            region = "Southern Africa"
        elif "KINSASHA" in upper or "KINSHASA" in upper:
            site = "Kinshasa"
            country = "DRC"
            region = "Central Africa"
        elif "MBA" in upper or "MBSA" in upper:
            site = "Mombasa"
        elif "KSM" in upper or "KIS" in upper:
            site = "Kisumu"
        elif "PDC" in upper or "PRIDE" in upper:
            site = "Pride Centre"
        elif "DR" in upper or "ICOLO" in upper:
            site = "Disaster Recovery (ICOLO)"
        elif "CARGO" in upper:
            site = "JKIA Cargo"
        elif "JKIA" in upper or "OCC" in upper:
            site = "JKIA"
        elif "HQ" in upper or "HDQ" in upper:
            site = "Headquarters (HQ)"

        # Infer building
        if "BLKA" in upper or "BLOCK-A" in upper:
            building = "Block A"
        elif "BLKB" in upper or "BLOCK-B" in upper:
            building = "Block B"
        elif "CARGO" in upper:
            building = "Cargo Terminal"
        elif "OCC" in upper:
            building = "Operations Control Centre (OCC)"

        # Infer floor
        floor_match = re.search(r"(\d+)FLR|F(\d+)|FLOOR-(\d+)", upper)
        if floor_match:
            f_num = floor_match.group(1) or floor_match.group(2) or floor_match.group(3)
            floor = f"Floor {f_num}"

        return site, building, floor, country, region

    @staticmethod
    def classify(name: str, raw_vendor: Optional[str] = None, machine_type: Optional[str] = None) -> Tuple[str, str, Optional[str], Optional[str], Optional[str]]:
        """Classify a device name into (category, subcategory, vendor, model, entity_type)."""
        upper = name.upper()
        vendor = raw_vendor
        model = machine_type
        entity_type = "physical_device"

        # 1. Cloud & External Services
        if any(k in upper for k in ["PUBLICDNS", "UMBRELLA", "AMADEUS", "ALTEA", "GOOGLE_"]):
            if "DNS" in upper:
                return "cloud_and_external_services", "public_dns", "Third-Party", "Public DNS Resolver", "external_endpoint"
            elif "VPN" in upper:
                return "cloud_and_external_services", "vpn_endpoints", "Amadeus", "IPsec Tunnel Endpoint", "external_endpoint"
            else:
                return "cloud_and_external_services", "external_applications", "Amadeus", "SaaS Airline System", "logical_service"

        # 2. Firewalls & Security (Evaluated before wireless to prevent _APT matching in branch firewall)
        if any(k in upper for k in ["-FGT-", "_FGT", "-FGT", "FIREWALL", "FORTINET"]):
            v = "Fortinet"
            m = model or "FortiGate Enterprise Firewall"
            if "AZURE" in upper:
                return "firewalls_and_security", "cloud_firewalls", v, m, "virtual_machine"
            elif "DC" in upper or "HQ" in upper:
                return "firewalls_and_security", "perimeter_firewalls", v, m, "physical_device"
            elif "BRANCH" in upper or "MBA" in upper or "KICC" in upper:
                return "firewalls_and_security", "branch_firewalls", v, m, "physical_device"
            else:
                return "firewalls_and_security", "branch_firewalls", v, m, "physical_device"

        # 3. Wireless Infrastructure
        if any(k in upper for k in ["WLC", "CONTROLLER", "SMARTZONE", "RUCKUS"]) or upper.startswith("AP_") or bool(re.search(r"[-_ ]AP\d+", upper)):
            if "WLC" in upper or "CONTROLLER" in upper or "SMARTZONE" in upper:
                v = "Ruckus / CommScope" if "RUCKUS" in upper or "SMARTZONE" in upper else "Cisco"
                return "wireless_infrastructure", "wireless_controllers", v, model or "Wireless LAN Controller", "physical_device"
            else:
                v = vendor or "Cisco / Ruckus"
                return "wireless_infrastructure", "access_points", v, model or "Enterprise Access Point", "physical_device"

        # 4. Voice & Communications
        if any(k in upper for k in ["AVAYA", "SBCE", "PABX", "COMMUNICATION MNAGER", "COMMUNICATION MANAGER", "SESSION MANAGER", "G450", "-ASM", "_ASM", "ASM0", "-CM", "_CM", "CM0", "AURA"]) or (model and "AVAYA" in model.upper()):
            v = "Avaya"
            if "SBCE" in upper or "ASBCE" in upper:
                return "voice_and_communications", "avaya_sbce", v, model or "Avaya SBCE 8.1", "physical_device"
            elif "SESSION MANAGER" in upper or "ASM" in upper or (model and "SESSION MANAGER" in model.upper()):
                return "voice_and_communications", "session_manager", v, model or "Avaya Aura Session Manager", "physical_device"
            elif "COMMUNICATION" in upper or "CM" in upper or (model and "COMMUNICATION MANAGER" in model.upper()):
                return "voice_and_communications", "communication_manager", v, model or "Avaya Aura Communication Manager", "physical_device"
            elif "G450" in upper or "GATEWAY" in upper or (model and "G450" in model.upper()):
                return "voice_and_communications", "media_gateways", v, model or "Avaya G450 Media Gateway", "physical_device"
            elif "PABX" in upper or "PBX" in upper:
                return "voice_and_communications", "branch_pbxs", v, model or "Branch Telephony PBX", "physical_device"
            else:
                return "voice_and_communications", "avaya_sbce", v, model, "physical_device"

        # 5. Servers & Infrastructure Services
        if any(k in upper for k in ["-VM", "SERVER", "SOLARWINDS", "ISE", "NPS", "ENABLING DNS"]):
            if "ISE" in upper:
                return "servers_and_infrastructure", "identity_and_access", "Cisco", "Cisco ISE Server", "virtual_machine"
            elif "NPS" in upper:
                return "servers_and_infrastructure", "identity_and_access", "Microsoft", "Windows Server NPS / RADIUS", "virtual_machine"
            elif "DNS" in upper:
                return "servers_and_infrastructure", "dns_servers", "Microsoft", "Windows Server DNS", "virtual_machine"
            elif "SOLARWINDS" in upper:
                return "servers_and_infrastructure", "monitoring_servers", "SolarWinds", "Orion NPM Server", "virtual_machine"
            elif "-VM" in upper or "AD-" in upper:
                return "servers_and_infrastructure", "windows_servers", "Microsoft", "Active Directory Domain Controller", "virtual_machine"
            else:
                return "servers_and_infrastructure", "windows_servers", vendor or "Microsoft", model or "Infrastructure Server", "virtual_machine"

        # 6. Routers & WAN
        if any(k in upper for k in ["ROUTER", "RTR", "ASR", "ISR", "FIBER", "MPLS", "WAN", "IGW"]) or (model and any(m in model.upper() for m in ["ASR", "ISR"])):
            v = vendor or "Cisco"
            if "ASR" in upper or "IGW" in upper or (model and "ASR" in model.upper()):
                return "routers_and_wan", "internet_edge_routers", v, model or "Cisco ASR 1002-X / 1001-X", "physical_device"
            elif "FIBER" in upper:
                return "routers_and_wan", "dark_fiber_routers", v, model or "Dark Fiber Core Router", "physical_device"
            elif "MPLS" in upper:
                return "routers_and_wan", "mpls_routers", v, model or "MPLS WAN Edge Router", "physical_device"
            elif "BRANCH" in upper or "MBSA" in upper or "EDGE" in upper or (model and "ISR" in model.upper()):
                return "routers_and_wan", "branch_routers", v, model or "Cisco ISR Branch Router", "physical_device"
            else:
                return "routers_and_wan", "core_routers", v, model or "Cisco Enterprise Router", "physical_device"

        # 7. Network Switches
        if any(k in upper for k in ["_SW", "-SW", "SWITCH", "N7K", "CATALYST", "DIST_SW", "CORE_SW", "ACC-SW", "FLOOR-SW", "STACK"]) or (model and "CATALYST" in model.upper()):
            v = vendor or "Cisco"
            if "N7K" in upper:
                return "network_switches", "datacenter_switches", v, model or "Cisco Nexus 7000", "physical_device"
            elif "CORE" in upper:
                return "network_switches", "core_switches", v, model or "Cisco Catalyst 9500 Core Switch", "physical_device"
            elif "DIST" in upper:
                return "network_switches", "distribution_switches", v, model or "Cisco Catalyst 9500 / 3850", "physical_device"
            elif "STACK" in upper or (model and "STACK" in model.upper()):
                return "network_switches", "switch_stacks", v, model or "Cisco Catalyst Stack", "physical_device"
            elif any(k in upper for k in ["ACC", "FLOOR", "ENTRANCE", "CARGO", "MAINTAINANCE", "BRANCH-SW"]):
                return "network_switches", "access_switches", v, model or "Cisco Catalyst 9200 / 2960X", "physical_device"
            else:
                return "network_switches", "unknown_switches", v, model or "Cisco Managed Switch", "physical_device"

        # 8. Unclassified
        return "unknown_or_unclassified", "unclassified", vendor, model, None


class InventoryManager:
    """Builds and manages the centralized network_devices.yaml inventory."""

    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.output_yaml = output_dir / "network_devices.yaml"
        self.schema_file = output_dir / "network_devices.schema.json"

    @staticmethod
    def derive_record_id(solarwinds_name: str, ip: Optional[str] = None) -> str:
        """Deterministic ID based on name and IP."""
        seed = f"{solarwinds_name.strip()}::{ip or 'none'}"
        h = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
        return f"inv-rec-{h}"

    def build_inventory(
        self,
        explicit_devices: Optional[List[Dict[str, Any]]] = None,
        sw_nodes_export: Optional[List[Dict[str, Any]]] = None,
        zbx_hosts: Optional[List[Dict[str, Any]]] = None,
        verified_canonical_records: Optional[List[Dict[str, Any]]] = None,
        solarwinds_records: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Aggregate and classify all sources into structured inventory."""
        classifier = InventoryClassifier()

        # Group buckets
        groups: Dict[str, Any] = {
            "network_switches": {},
            "routers_and_wan": {},
            "firewalls_and_security": {},
            "wireless_infrastructure": {},
            "voice_and_communications": {},
            "servers_and_infrastructure": {},
            "cloud_and_external_services": {},
            "unknown_or_unclassified": [],
        }

        # Index Zabbix hosts by IP and technical host
        zbx_by_ip: Dict[str, Dict[str, Any]] = {}
        if zbx_hosts:
            for zh in zbx_hosts:
                for iface in zh.get("interfaces", []):
                    ip = iface.get("ip")
                    if ip and ip not in ("127.0.0.1", "::1", "mock-snmp"):
                        zbx_by_ip[ip] = zh

        # Index canonical records by IP
        canon_by_ip: Dict[str, Dict[str, Any]] = {}
        if verified_canonical_records:
            for c in verified_canonical_records:
                ip = c.get("primary_ip") or c.get("primary_ip_address")
                if ip:
                    canon_by_ip[ip] = c

        all_records: List[DeviceRecord] = []
        ip_regex = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")

        if solarwinds_records:
            # Process complete SolarWinds All Nodes list (594 entries)
            for r in solarwinds_records:
                rec_id = r.get("record_id") or self.derive_record_id(r["solarwinds_caption"])
                caption = r["solarwinds_caption"]
                vendor_group = r.get("solarwinds_vendor_group", "Unknown")
                status = r.get("solarwinds_status", "Up")
                raw_cat = r.get("category")
                raw_sub = r.get("subcategory")

                # Canonical category mapping
                if raw_cat == "wan_and_connectivity":
                    cat = "routers_and_wan"
                    subcat = raw_sub or "wan_endpoints_and_links"
                elif raw_cat == "network_services":
                    cat = "servers_and_infrastructure"
                    subcat = raw_sub or "dns_security_appliances"
                elif raw_cat == "unclassified":
                    cat = "unknown_or_unclassified"
                    subcat = raw_sub or "unclassified"
                else:
                    cat = raw_cat or "unknown_or_unclassified"
                    subcat = raw_sub or "unclassified"

                # Status mapping
                if status == "Up":
                    op_status = "active"
                elif status == "Down":
                    op_status = "down"
                elif status == "Unmanaged":
                    op_status = "unmanaged"
                else:
                    op_status = "active"

                # Embedded IP extraction
                found_ips = ip_regex.findall(caption)
                embedded_ip = found_ips[0] if found_ips else None

                # SolarWinds Device-to-IP mapping fields
                polling_ip = r.get("polling_ip")
                polling_ip_match_status = r.get("polling_ip_match_status")
                polling_ip_candidates = r.get("polling_ip_candidates") or []
                other_observed_ips = r.get("other_observed_ips") or []
                all_observed_ips = r.get("all_observed_ips") or []
                source_address_distinct_count = r.get("source_address_distinct_count")

                # Match against Zabbix hosts (in read-only reconciliation mode)
                zbx = None
                if polling_ip and polling_ip in zbx_by_ip:
                    zbx = zbx_by_ip[polling_ip]
                elif embedded_ip and embedded_ip in zbx_by_ip:
                    zbx = zbx_by_ip[embedded_ip]
                elif other_observed_ips:
                    for oip in other_observed_ips:
                        if oip in zbx_by_ip:
                            zbx = zbx_by_ip[oip]
                            break

                canon = canon_by_ip.get(polling_ip) or (canon_by_ip.get(embedded_ip) if embedded_ip else None)

                # Check verified override: KQCARGO_ENTRANCE_C_SW1
                if caption == "KQCARGO_ENTRANCE_C_SW1":
                    mg_ip = "10.14.1.6"
                    node_id = "455"
                    zbx_id = "10826"
                    zbx_vis = "KQCARGO_ENTRANCE_C_SW1"
                    zbx_tech = "cisco-switch-10.14.1.6"
                    ver_status = "verified"
                    class_status = "verified"
                    model = "Catalyst 2960-X"
                    vendor = "Cisco"
                    subcat = "access_switches"
                    entity_type = "physical_device"
                else:
                    mg_ip = embedded_ip
                    node_id = None
                    zbx_id = zbx.get("hostid") if zbx else None
                    zbx_vis = zbx.get("name") if zbx else None
                    zbx_tech = zbx.get("host") if zbx else None
                    ver_status = "verified" if canon else "unverified"
                    class_status = "inferred_from_name" if cat != "unknown_or_unclassified" else "requires_verification"

                    # Model & Vendor inference from caption / vendor group
                    upper = caption.upper()
                    if "N7K" in upper:
                        model = "Cisco Nexus 7000"
                        vendor = "Cisco"
                    elif "ASR1002" in upper:
                        model = "Cisco ASR 1002-X"
                        vendor = "Cisco"
                    elif "RUCKUS" in upper or "SMARTZONE" in upper:
                        vendor = "Ruckus / CommScope"
                        model = "SmartZone Wireless Controller" if ("SMARTZONE" in upper or "WLC" in upper) else None
                    elif "AVAYA" in upper or "SBCE" in upper:
                        vendor = "Avaya"
                        model = "Avaya SBCE 8.1" if "SBCE" in upper else ("Avaya Aura Communication Manager" if "COMMUNICATION" in upper else None)
                    elif "FGT" in upper or "FORTIGATE" in upper:
                        vendor = "Fortinet"
                        model = "FortiGate Enterprise Firewall"
                    else:
                        vendor = vendor_group if vendor_group != "Unknown" else None
                        model = None

                    # Infer entity type
                    if cat == "cloud_and_external_services":
                        entity_type = "external_endpoint"
                    elif "VM" in upper or "SERVER" in upper:
                        entity_type = "virtual_machine"
                    elif "CONTROLLER" in upper or "WLC" in upper or "SW" in upper or "ROUTER" in upper or "FW" in upper or "FGT" in upper:
                        entity_type = "physical_device"
                    elif cat == "wireless_infrastructure" and "AP" in upper:
                        entity_type = "physical_device"
                    else:
                        entity_type = "physical_device"

                site, bldg, floor, country, region = classifier.infer_site_and_location(caption, mg_ip or polling_ip)

                rec = DeviceRecord(
                    inventory_record_id=rec_id,
                    solarwinds_name=caption,
                    preferred_name=caption,
                    category=cat,
                    subcategory=subcat,
                    classification_status=class_status,
                    verification_status=ver_status,
                    canonical_id=canon.get("canonical_id") if canon else None,
                    solarwinds_node_id=node_id,
                    zabbix_host_id=zbx_id,
                    zabbix_visible_name=zbx_vis,
                    zabbix_technical_host=zbx_tech,
                    management_ip=mg_ip,
                    polling_ip=polling_ip,
                    polling_ip_match_status=polling_ip_match_status,
                    polling_ip_candidates=polling_ip_candidates,
                    other_observed_ips=other_observed_ips,
                    all_observed_ips=all_observed_ips,
                    source_address_distinct_count=source_address_distinct_count,
                    additional_ips=other_observed_ips,
                    dns_name=None,
                    snmp_sys_name=None,
                    vendor=vendor,
                    model=model,
                    serial_number=None,
                    device_role=None,
                    entity_type=entity_type,
                    site=site,
                    building=bldg,
                    floor=floor,
                    room=None,
                    country=country,
                    region=region,
                    operational_status=op_status,
                    source_system="SolarWinds NPM",
                    notes=r.get("observed_node_status_source"),
                    last_verified_at=None,
                )
                all_records.append(rec)
        else:
            seen_names_and_ips = set()

            # 1. Ingest explicit devices provided in chat
            for ed in (explicit_devices or []):
                name = ed["name"]
                ip = ed.get("ip")
                key = (name, ip)
                if key in seen_names_and_ips:
                    continue
                seen_names_and_ips.add(key)

                cat, subcat, vendor, model, entity_type = classifier.classify(name)
                site, bldg, floor, country, region = classifier.infer_site_and_location(name, ip)

                rec_id = self.derive_record_id(name, ip)

                # Match against Zabbix and canonical
                zbx = zbx_by_ip.get(ip) if ip else None
                canon = canon_by_ip.get(ip) if ip else None

                rec = DeviceRecord(
                    inventory_record_id=rec_id,
                    solarwinds_name=name,
                    preferred_name=name,
                    category=cat,
                    subcategory=subcat,
                    vendor=vendor,
                    model=model,
                    entity_type=entity_type,
                    site=site,
                    building=bldg,
                    floor=floor,
                    country=country,
                    region=region,
                    management_ip=ip,
                    classification_status="inferred_from_name" if cat != "unknown_or_unclassified" else "requires_verification",
                    verification_status="verified" if canon else ("pending" if zbx else "unverified"),
                    canonical_id=canon.get("canonical_id") if canon else None,
                    solarwinds_node_id=ed.get("node_id"),
                    zabbix_host_id=zbx.get("hostid") if zbx else None,
                    zabbix_visible_name=zbx.get("name") if zbx else None,
                    zabbix_technical_host=zbx.get("host") if zbx else None,
                    notes=ed.get("notes"),
                )
                all_records.append(rec)

            # 2. Ingest SolarWinds Nodes Export (89 nodes)
            for sw in (sw_nodes_export or []):
                caption = sw.get("Caption", "")
                ip = sw.get("IPAddress")
                key = (caption, ip)
                if key in seen_names_and_ips:
                    continue
                seen_names_and_ips.add(key)

                cat, subcat, vendor, model, entity_type = classifier.classify(
                    caption, raw_vendor=sw.get("Vendor"), machine_type=sw.get("MachineType")
                )
                site, bldg, floor, country, region = classifier.infer_site_and_location(caption, ip)
                if sw.get("Site") and sw.get("Site") != "Unknown":
                    site = sw.get("Site")

                rec_id = self.derive_record_id(caption, ip)

                zbx = zbx_by_ip.get(ip) if ip else None
                canon = canon_by_ip.get(ip) if ip else None

                rec = DeviceRecord(
                    inventory_record_id=rec_id,
                    solarwinds_name=caption,
                    preferred_name=caption,
                    category=cat,
                    subcategory=subcat,
                    vendor=vendor or sw.get("Vendor"),
                    model=model or sw.get("MachineType"),
                    serial_number=sw.get("SerialNumber"),
                    entity_type=entity_type,
                    site=site,
                    building=bldg,
                    floor=floor,
                    country=country,
                    region=region,
                    management_ip=ip,
                    snmp_sys_name=sw.get("SysName"),
                    dns_name=sw.get("NodeName"),
                    classification_status="verified" if sw.get("MachineType") else "inferred_from_name",
                    verification_status="verified" if (canon or (zbx and zbx.get("name") == caption)) else "pending",
                    canonical_id=canon.get("canonical_id") if canon else None,
                    solarwinds_node_id=str(sw.get("NodeID")) if sw.get("NodeID") else None,
                    zabbix_host_id=zbx.get("hostid") if zbx else None,
                    zabbix_visible_name=zbx.get("name") if zbx else None,
                    zabbix_technical_host=zbx.get("host") if zbx else None,
                )
                all_records.append(rec)

        # Populate groups dictionary
        for r in all_records:
            cat = r.category
            subcat = r.subcategory
            rd = r.to_dict()

            if cat == "unknown_or_unclassified":
                groups["unknown_or_unclassified"].append(rd)
            else:
                groups[cat].setdefault(subcat, []).append(rd)

        return {
            "inventory_version": "1.0",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "sources": [
                {
                    "name": "SolarWinds NPM",
                    "type": "observed_inventory",
                    "authority": "observed_inventory",
                    "record_count": len(all_records),
                    "last_synced_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                },
                {
                    "name": "Zabbix Server 7.4",
                    "type": "live_monitoring",
                    "authority": "operational_telemetry",
                    "record_count": len(zbx_hosts),
                    "last_synced_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                },
                {
                    "name": "Nawari Canonical Registry",
                    "type": "reconciled_source_of_truth",
                    "authority": "authoritative_cmdb",
                    "record_count": len(canon_by_ip),
                    "last_synced_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                },
            ],
            "groups": groups,
        }

    def save_yaml(self, inventory_data: Dict[str, Any]) -> Path:
        """Write formatted YAML inventory."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        with open(self.output_yaml, "w", encoding="utf-8") as f:
            yaml.dump(inventory_data, f, sort_keys=False, indent=2, width=120)
        logger.info("Saved network device inventory to %s", self.output_yaml)
        return self.output_yaml

    @staticmethod
    def validate_inventory_structure(data: Dict[str, Any], schema: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """Validate inventory structure against schema requirements without external dependencies."""
        errors = []
        inv_version = data.get("inventory_version") or data.get("metadata", {}).get("version")
        if inv_version != "1.0":
            errors.append("Invalid or missing inventory_version (expected '1.0')")

        gen_at = data.get("generated_at") or data.get("metadata", {}).get("created_on")
        if not gen_at:
            errors.append("Missing generated_at timestamp")

        sources = data.get("sources")
        if not sources and "metadata" not in data:
            errors.append("Missing or empty sources list")

        groups = data.get("groups")
        if not isinstance(groups, dict):
            errors.append("Missing groups object")
            return False, errors

        required_core_groups = [
            "network_switches",
            "routers_and_wan",
            "firewalls_and_security",
            "wireless_infrastructure",
            "voice_and_communications",
            "servers_and_infrastructure",
            "cloud_and_external_services",
        ]
        for rg in required_core_groups:
            if rg not in groups:
                errors.append(f"Missing required group: '{rg}'")

        if "unknown_or_unclassified" not in groups and "unclassified" not in groups:
            errors.append("Missing unclassified group ('unknown_or_unclassified' or 'unclassified')")

        # Validate each device record
        required_device_fields = [
            ("inventory_record_id", "record_id"),
            ("solarwinds_name", "original_name"),
            ("preferred_name", "original_name"),
            ("category", "device_group"),
            ("subcategory", "device_subgroup"),
            ("classification_status", "identity_status"),
            ("verification_status", "identity_status"),
        ]

        def check_record(rec: Any, path: str):
            if not isinstance(rec, dict):
                errors.append(f"Record at {path} is not a dictionary")
                return
            for req_tuple in required_device_fields:
                f1, f2 = req_tuple
                if (f1 not in rec or rec[f1] is None) and (f2 not in rec or rec[f2] is None):
                    errors.append(f"Record at {path} ({rec.get('solarwinds_name') or rec.get('original_name', 'unknown')}) missing required field '{f1}'/'{f2}'")

        for g_name, g_val in groups.items():
            if isinstance(g_val, dict) and "subgroups" in g_val:
                for subcat, sinfo in g_val["subgroups"].items():
                    recs = sinfo.get("records", [])
                    if isinstance(recs, list):
                        for idx, item in enumerate(recs):
                            check_record(item, f"{g_name}.{subcat}[{idx}]")
                    else:
                        errors.append(f"Subgroup '{g_name}.{subcat}.records' must be an array of records")
            elif isinstance(g_val, dict):
                for subcat, items in g_val.items():
                    if isinstance(items, list):
                        for idx, item in enumerate(items):
                            check_record(item, f"{g_name}.{subcat}[{idx}]")
                    else:
                        errors.append(f"Subcategory '{g_name}.{subcat}' must be an array of records")
            elif isinstance(g_val, list):
                for idx, item in enumerate(g_val):
                    check_record(item, f"{g_name}[{idx}]")
            else:
                errors.append(f"Group '{g_name}' must be an object or array of records")

        return len(errors) == 0, errors
