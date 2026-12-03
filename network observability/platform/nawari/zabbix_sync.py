"""Zabbix Infrastructure Inventory & Health Synchronization Worker for Nawari.

Features:
- Idempotent synchronization of Zabbix infrastructure hosts into Nawari's canonical topology
- Rigorous, evidence-backed device health determination separating:
    * Host monitoring status (enabled/disabled)
    * Interface SNMP/agent availability and error reporting
    * Telemetry freshness and staleness tracking
    * Active problem severity (0..5), suppression, and acknowledgment
    * Informational problems explicitly distinguished from healthy state
- Rich interface discovery: extracts physical SNMP ports (oper/admin status, speed) & management interfaces
- SNMP system identity extraction (sysName, sysDescr, sysObjectID)
- Evidence-backed topology relationship extraction (strictly no fabricated edges)
- Non-destructive sync: failed polls or missing items NEVER delete hosts or wipe health
- Concurrency control preventing overlapping sync runs
- Optional background scheduler with clean startup/shutdown
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from . import contracts, topology
from .zabbix_connector import ZabbixConnector

logger = logging.getLogger("nawari.zabbix.sync")

SEVERITY_NAMES = {
    0: "Not classified",
    1: "Information",
    2: "Warning",
    3: "Average",
    4: "High",
    5: "Disaster",
}

# Strict threshold for telemetry staleness: 15 minutes (900 seconds)
TELEMETRY_STALENESS_SECONDS = 900.0


@dataclasses.dataclass
class SyncReport:
    tenant: str
    started_at: float
    finished_at: float
    duration_seconds: float
    hosts_discovered: int
    devices_reconciled: int
    interfaces_reconciled: int
    problems_mapped: int
    relationships_discovered: int
    status: str  # "success", "partial_failure", "error", "skipped_overlapping"
    errors: List[str] = dataclasses.field(default_factory=list)


def determine_device_health(
    raw_host: Dict[str, Any],
    host_problems: List[Dict[str, Any]],
    host_items: List[Dict[str, Any]],
    now: float,
) -> Tuple[str, Dict[str, Any]]:
    """Derives an explicit, documented device health status from available evidence.

    Returns (health_status, health_details_dict).
    Valid health_status: 'healthy', 'warning', 'critical', 'unreachable', 'unknown'.
    """
    monitoring_enabled = (str(raw_host.get("status", "0")) == "0")
    maintenance = (str(raw_host.get("maintenance_status", "0")) != "0")

    # 1. Interface Availability & Error Analysis
    interfaces = raw_host.get("interfaces", [])
    main_iface = next((i for i in interfaces if str(i.get("main")) == "1"), interfaces[0] if interfaces else {})
    iface_avail = str(main_iface.get("available", "0"))
    iface_err = main_iface.get("error", "").strip()

    # Host-level availability fallbacks
    host_avail = str(raw_host.get("available", "0"))
    host_snmp_avail = str(raw_host.get("snmp_available", "0"))
    has_unavailable_iface = (iface_avail == "2" or host_avail == "2" or host_snmp_avail == "2")

    # 2. Telemetry Freshness Analysis
    clocks = []
    for it in host_items:
        clk = it.get("lastclock")
        if clk is not None:
            try:
                iclk = int(clk)
                if iclk > 0:
                    clocks.append(iclk)
            except (ValueError, TypeError):
                pass

    max_clock = max(clocks) if clocks else 0
    never_collected = (max_clock == 0)
    staleness_seconds = (now - max_clock) if max_clock > 0 else None
    is_stale = (staleness_seconds is not None and staleness_seconds > TELEMETRY_STALENESS_SECONDS) or never_collected

    # 3. Active Problem Analysis
    unack_problems = [p for p in host_problems if str(p.get("acknowledged", "0")) == "0"]
    suppressed_problems = [p for p in host_problems if str(p.get("suppressed", "0")) != "0"]
    active_problems_list = []
    max_severity = -1

    has_unreachable_problem = False
    for p in host_problems:
        p_name = p.get("name", "Unknown problem")
        try:
            sev = int(p.get("severity", 0))
        except (ValueError, TypeError):
            sev = 0
        if sev > max_severity:
            max_severity = sev

        # Check for explicit reachability outages
        lname = p_name.lower()
        if (
            "unavailable by icmp" in lname
            or "appliance unreachable" in lname
            or "host unavailable" in lname
            or "agent is not responding" in lname
            or "cannot establish tcp connection" in lname
        ):
            has_unreachable_problem = True

        active_problems_list.append({
            "eventid": p.get("eventid"),
            "name": p_name,
            "severity": sev,
            "severity_name": SEVERITY_NAMES.get(sev, "Unknown"),
            "clock": p.get("clock"),
            "acknowledged": str(p.get("acknowledged", "0")) != "0",
            "suppressed": str(p.get("suppressed", "0")) != "0",
        })

    # 4. Reachability Diagnosis & Monitoring Path Separation
    target_ip = str(main_iface.get("ip") or "").strip()
    is_enterprise_subnet = (
        target_ip.startswith("10.")
        or target_ip.startswith("192.168.")
        or target_ip.startswith("172.")
        or target_ip in ("127.0.0.1", "localhost")
    )
    is_timeout_or_refused = (
        "timeout" in iface_err.lower()
        or "connection refused" in iface_err.lower()
        or "cannot establish tcp connection" in iface_err.lower()
        or "agent is not responding" in iface_err.lower()
    )

    if has_unavailable_iface or has_unreachable_problem:
        if is_enterprise_subnet and is_timeout_or_refused:
            reachability_diag = {
                "classification": "collector_path_unreachable",
                "collector_network_limitation": True,
                "target_ip": target_ip,
                "diagnosis": "Monitoring-path reachability failure: local collector cannot route to enterprise private subnet from isolated Docker bridge without active VPN/WAN tunnel.",
            }
        else:
            reachability_diag = {
                "classification": "confirmed_device_down",
                "collector_network_limitation": False,
                "target_ip": target_ip,
                "diagnosis": "Confirmed device reachability failure reported by network telemetry.",
            }
    else:
        reachability_diag = {
            "classification": "reachable" if monitoring_enabled and not never_collected else "unverified",
            "collector_network_limitation": False,
            "target_ip": target_ip,
            "diagnosis": "Device interfaces are responding to monitoring.",
        }

    # 5. Strict Decision Tree
    health_status: str
    substatus: str
    reason: str

    if not monitoring_enabled:
        health_status = "unknown"
        substatus = "monitoring_disabled"
        reason = "Host monitoring is disabled in Zabbix."
    elif has_unavailable_iface or has_unreachable_problem:
        health_status = "unreachable"
        substatus = reachability_diag["classification"]
        reason = iface_err or (active_problems_list[0]["name"] if active_problems_list else "Zabbix reported interface unreachable.")
    elif max_severity >= 4:
        health_status = "critical"
        substatus = f"active_problem_sev_{max_severity}"
        crit_prob = next((p["name"] for p in active_problems_list if p["severity"] >= 4), "Critical alert active")
        reason = f"Active critical problem (severity {max_severity}): {crit_prob}"
    elif maintenance:
        health_status = "warning"
        substatus = "maintenance"
        reason = "Host is in scheduled maintenance window."
    elif max_severity in (2, 3):
        health_status = "warning"
        substatus = f"active_problem_sev_{max_severity}"
        warn_prob = next((p["name"] for p in active_problems_list if p["severity"] in (2, 3)), "Warning alert active")
        reason = f"Active problem (severity {max_severity}): {warn_prob}"
    elif max_severity in (0, 1):
        # NOTE: Informational / unclassified problems are NEVER mapped to healthy
        health_status = "warning"
        substatus = "informational_problem"
        info_prob = active_problems_list[0]["name"] if active_problems_list else "Informational problem active"
        reason = f"Active informational alert requiring review: {info_prob}"
    elif never_collected:
        health_status = "unknown"
        substatus = "no_telemetry_collected"
        reason = "No telemetry has ever been collected by Zabbix for this host."
    elif is_stale:
        health_status = "warning"
        substatus = "stale_telemetry"
        reason = f"Telemetry is stale; last observed {staleness_seconds:.0f}s ago (> {TELEMETRY_STALENESS_SECONDS:.0f}s threshold)."
    elif iface_avail == "0" and not host_items:
        health_status = "unknown"
        substatus = "unverified_reachability"
        reason = "Interface reachability is unverified by Zabbix."
    else:
        # Healthy: monitoring enabled, verified reachability, fresh telemetry, zero active alerts
        health_status = "healthy"
        substatus = "healthy"
        reason = f"Interface available, telemetry current ({len(host_items)} items), zero active alerts."

    health_details = {
        "monitoring_enabled": monitoring_enabled,
        "maintenance": maintenance,
        "substatus": substatus,
        "health_reason": reason,
        "reachability_diagnosis": reachability_diag,
        "interface_availability": {
            "available": iface_avail,
            "error": iface_err,
            "type": main_iface.get("type"),
            "ip": main_iface.get("ip"),
            "dns": main_iface.get("dns"),
        },
        "telemetry_freshness": {
            "last_collection_clock": max_clock,
            "staleness_seconds": round(staleness_seconds, 1) if staleness_seconds is not None else None,
            "is_stale": is_stale,
            "never_collected": never_collected,
            "total_items": len(host_items),
        },
        "problems_summary": {
            "total": len(host_problems),
            "unacknowledged": len(unack_problems),
            "suppressed": len(suppressed_problems),
            "max_severity": max_severity if max_severity >= 0 else None,
            "max_severity_name": SEVERITY_NAMES.get(max_severity, "None") if max_severity >= 0 else "None",
        },
        "active_problems": active_problems_list,
    }

    return health_status, health_details


class ZabbixSyncWorker:
    """Synchronizes Zabbix network infrastructure devices, interfaces, and health into Nawari."""

    def __init__(
        self,
        store: Any,
        connector: ZabbixConnector,
        tenant: str = "default",
        sync_interval_seconds: float = 60.0,
    ):
        self.store = store
        self.connector = connector
        self.tenant = tenant
        self.sync_interval_seconds = sync_interval_seconds

        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._last_report: Optional[SyncReport] = None
        self._total_syncs = 0
        self._total_errors = 0

    def get_status(self) -> Dict[str, Any]:
        """Returns the current operational status of the Zabbix synchronization worker."""
        is_running = self._thread is not None and self._thread.is_alive()
        report = self._last_report
        return {
            "worker_running": is_running,
            "sync_interval_seconds": self.sync_interval_seconds,
            "zabbix_url": self.connector.url,
            "total_syncs_completed": self._total_syncs,
            "total_errors": self._total_errors,
            "last_sync": {
                "started_at": report.started_at,
                "finished_at": report.finished_at,
                "duration_seconds": round(report.duration_seconds, 3),
                "status": report.status,
                "hosts_discovered": report.hosts_discovered,
                "devices_reconciled": report.devices_reconciled,
                "interfaces_reconciled": report.interfaces_reconciled,
                "problems_mapped": report.problems_mapped,
                "relationships_discovered": report.relationships_discovered,
                "errors": report.errors,
            } if report else None,
        }

    def sync_once(
        self,
        group_names: Optional[List[str]] = None,
        host_names: Optional[List[str]] = None,
        limit: int = 100,
    ) -> SyncReport:
        """Executes a single bounded, non-overlapping synchronization run."""
        if not self._lock.acquire(blocking=False):
            logger.warning("Sync already in progress; skipping overlapping run.")
            return SyncReport(
                tenant=self.tenant,
                started_at=time.time(),
                finished_at=time.time(),
                duration_seconds=0.0,
                hosts_discovered=0,
                devices_reconciled=0,
                interfaces_reconciled=0,
                problems_mapped=0,
                relationships_discovered=0,
                status="skipped_overlapping",
            )

        start_time = self.store.clock() if hasattr(self.store, "clock") else time.time()
        report = SyncReport(
            tenant=self.tenant,
            started_at=start_time,
            finished_at=start_time,
            duration_seconds=0.0,
            hosts_discovered=0,
            devices_reconciled=0,
            interfaces_reconciled=0,
            problems_mapped=0,
            relationships_discovered=0,
            status="success",
        )

        try:
            # 1. Fetch monitored hosts
            hosts = self.connector.get_hosts(group_names=group_names, host_names=host_names, limit=limit)
            report.hosts_discovered = len(hosts)

            if not hosts:
                logger.info("No Zabbix hosts found matching criteria.")
                report.finished_at = self.store.clock() if hasattr(self.store, "clock") else time.time()
                report.duration_seconds = report.finished_at - start_time
                self._last_report = report
                self._total_syncs += 1
                return report

            host_ids = [str(h["hostid"]) for h in hosts]

            # 2. Fetch correlated active problems
            problems_by_host: Dict[str, List[Dict[str, Any]]] = {hid: [] for hid in host_ids}
            try:
                problems_by_host = self.connector.get_problems_with_hosts(host_ids=host_ids, limit=500)
                total_mapped = sum(len(p) for p in problems_by_host.values())
                report.problems_mapped = total_mapped
            except Exception as pe:
                logger.warning(f"Could not retrieve Zabbix active problems: {pe}")
                report.errors.append(f"problem_query_failed: {pe}")

            # 3. Fetch items for telemetry freshness & SNMP discovery
            items_by_host: Dict[str, List[Dict[str, Any]]] = {hid: [] for hid in host_ids}
            try:
                items = self.connector.get_items(host_ids=host_ids, limit=2000)
                for it in items:
                    hid = str(it.get("hostid", ""))
                    if hid in items_by_host:
                        items_by_host[hid].append(it)
            except Exception as ie:
                logger.warning(f"Could not retrieve Zabbix items: {ie}")
                report.errors.append(f"item_query_failed: {ie}")

            # 4. Pass 1: Reconcile all hosts and interfaces
            now = self.store.clock() if hasattr(self.store, "clock") else time.time()
            normalized_hosts = []
            for h in hosts:
                hid = str(h["hostid"])
                try:
                    dev, ifaces = self._normalize_host(
                        h,
                        problems_by_host.get(hid, []),
                        items_by_host.get(hid, []),
                        now,
                    )
                    self.store.reconcile_network_device(dev)
                    report.devices_reconciled += 1

                    for iface in ifaces:
                        self.store.reconcile_network_interface(iface)
                        report.interfaces_reconciled += 1

                    normalized_hosts.append((dev, h, items_by_host.get(hid, [])))
                except Exception as he:
                    logger.error(f"Failed to reconcile Zabbix host {h.get('host')}: {he}")
                    report.errors.append(f"host_{hid}_error: {he}")

            # Pass 2: Reconcile topology relationships now that all devices in the batch exist
            for dev, h, h_items in normalized_hosts:
                rels = self._extract_topology_relationships(dev, h, h_items, now)
                for rel in rels:
                    try:
                        self.store.reconcile_topology_relationship(rel)
                        report.relationships_discovered += 1
                    except Exception as re:
                        logger.debug(f"Topology relationship skipped: {re}")

            if report.errors:
                report.status = "partial_failure"

        except Exception as e:
            logger.error(f"Fatal error during Zabbix synchronization: {e}")
            report.status = "error"
            report.errors.append(str(e))
            self._total_errors += 1
        finally:
            end_time = self.store.clock() if hasattr(self.store, "clock") else time.time()
            report.finished_at = end_time
            report.duration_seconds = end_time - start_time
            self._last_report = report
            self._total_syncs += 1
            self._lock.release()

        return report

    def _normalize_host(
        self,
        raw_host: Dict[str, Any],
        host_problems: List[Dict[str, Any]],
        host_items: Optional[List[Dict[str, Any]]] = None,
        now: Optional[float] = None,
    ) -> Tuple[topology.NetworkDevice, List[topology.NetworkInterface]]:
        """Normalizes Zabbix JSON host record into canonical NetworkDevice and NetworkInterfaces."""
        if now is None:
            now = self.store.clock() if hasattr(self.store, "clock") else time.time()
        if host_items is None:
            host_items = []

        hostid = str(raw_host["hostid"])
        device_id = f"dev-zbx-{hostid}"
        host_name = raw_host.get("host", f"host-{hostid}")
        display_name = raw_host.get("name", host_name)

        # 1. Determine role, site, and domain from tags
        tags = {t["tag"].lower(): t["value"] for t in raw_host.get("tags", []) if "tag" in t and "value" in t}
        role = tags.get("role")
        site_id = tags.get("site", "default")
        routing_domain_id = tags.get("routing_domain", "default")

        if not role or role not in topology.DEVICE_ROLES:
            lname = host_name.lower()
            if "ap" in lname or "wap" in lname or "wireless" in lname:
                role = "wireless_ap"
            elif "core-gw" in lname or "gateway" in lname or "gw" in lname:
                role = "gateway"
            elif "core" in lname:
                role = "core_switch"
            elif "dist" in lname:
                role = "distribution_switch"
            elif "sw" in lname or "switch" in lname:
                role = "access_switch"
            elif "fw" in lname or "firewall" in lname:
                role = "firewall"
            elif "probe" in lname:
                role = "synthetic_probe"
            elif "sbce" in lname or "session" in lname or "server" in lname or "pabx" in lname:
                role = "server"
            else:
                role = "other"

        # 2. Derive rigorous, documented device health status
        health_status, health_details = determine_device_health(raw_host, host_problems, host_items, now)

        # 3. Extract SNMP system metadata from items
        snmp_sys_name = raw_host.get("host")
        snmp_sys_descr = None
        snmp_sys_object_id = None
        uptime_val = None

        snmp_ifaces: Dict[str, Dict[str, Any]] = {}
        for it in host_items:
            k = it.get("key_", "")
            v = it.get("lastvalue")
            name = it.get("name", "")

            if k == "system.name" and v:
                snmp_sys_name = str(v).strip('"')
            elif (k.startswith("system.descr[") or k == "system.descr") and v:
                snmp_sys_descr = str(v).strip('"')
            elif (k.startswith("system.objectid[") or k == "system.objectid") and v:
                snmp_sys_object_id = str(v).strip('"')
            elif (k.startswith("system.uptime[") or k == "system.uptime") and v:
                try:
                    uptime_val = float(v)
                except (ValueError, TypeError):
                    pass

            # Detect SNMP interface discovery items: net.if.status[ifOperStatus.<idx>], net.if.speed[ifHighSpeed.<idx>], etc.
            if "net.if.status" in k or "net.if.adminstatus" in k or "net.if.speed" in k:
                match = re.search(r"\.(\d+)\]", k)
                if match:
                    if_idx_str = match.group(1)
                    if if_idx_str not in snmp_ifaces:
                        snmp_ifaces[if_idx_str] = {"if_index": int(if_idx_str)}
                    if "net.if.status" in k:
                        if_name_match = re.search(r"Interface\s+([^:]+):", name)
                        if if_name_match:
                            snmp_ifaces[if_idx_str]["name"] = if_name_match.group(1).strip()
                        try:
                            snmp_ifaces[if_idx_str]["oper_status"] = "up" if int(v) == 1 else "down"
                        except (ValueError, TypeError):
                            snmp_ifaces[if_idx_str]["oper_status"] = "unknown"
                    elif "net.if.adminstatus" in k:
                        try:
                            snmp_ifaces[if_idx_str]["admin_status"] = "up" if int(v) == 1 else "down"
                        except (ValueError, TypeError):
                            snmp_ifaces[if_idx_str]["admin_status"] = "unknown"
                    elif "net.if.speed" in k:
                        if "ifHighSpeed" in k:
                            try:
                                hval = int(v)
                                if hval > 0:
                                    snmp_ifaces[if_idx_str]["speed_bps"] = hval * 1_000_000
                                    snmp_ifaces[if_idx_str]["speed_source"] = "ifHighSpeed"
                            except (ValueError, TypeError):
                                pass
                        elif "ifSpeed" in k:
                            if snmp_ifaces[if_idx_str].get("speed_source") != "ifHighSpeed":
                                try:
                                    snmp_ifaces[if_idx_str]["speed_bps"] = int(v) if v is not None else None
                                    snmp_ifaces[if_idx_str]["speed_source"] = "ifSpeed"
                                except (ValueError, TypeError):
                                    pass

        if uptime_val is not None:
            health_details["snmp_uptime_seconds"] = uptime_val

        # 4. Construct Interfaces
        interfaces: List[topology.NetworkInterface] = []
        management_ip = None

        # A. Physical / Virtual SNMP ports
        for if_key, if_data in sorted(snmp_ifaces.items(), key=lambda x: x[1].get("if_index") or 0):
            if_name = if_data.get("name", f"port-{if_key}")
            clean_if_name = re.sub(r"[^A-Za-z0-9_.-]", "_", if_name.lower())
            iface_id = f"if-{device_id}-{clean_if_name}"
            interfaces.append(topology.NetworkInterface(
                tenant=self.tenant,
                interface_id=iface_id,
                device_id=device_id,
                interface_name=if_name,
                interface_type="ETHERNET",
                if_index=if_data.get("if_index"),
                admin_status=if_data.get("admin_status", "up"),
                oper_status=if_data.get("oper_status", "up"),
                speed_bps=if_data.get("speed_bps"),
                observed_at=now,
            ))

        # B. Management interfaces from Zabbix host record
        raw_interfaces = raw_host.get("interfaces", [])
        for idx, iface in enumerate(raw_interfaces):
            ip = iface.get("ip")
            if not management_ip and ip and ip != "127.0.0.1" and ip != "":
                management_ip = ip

            iface_id = f"if-{device_id}-mgmt-{iface.get('interfaceid', idx + 1)}"
            iface_name = iface.get("dns") or iface.get("ip") or f"mgmt{idx}"
            iface_oper = "down" if health_status == "unreachable" else "up"

            interfaces.append(topology.NetworkInterface(
                tenant=self.tenant,
                interface_id=iface_id,
                device_id=device_id,
                interface_name=iface_name,
                interface_type="ETHERNET",
                if_index=1000 + idx + 1,
                ip_address=ip if ip else None,
                admin_status="up",
                oper_status=iface_oper,
                observed_at=now,
            ))

        # 5. Inventory
        inv = raw_host.get("inventory")
        if isinstance(inv, list) and not inv:
            inv = {}
        elif not isinstance(inv, dict):
            inv = {}

        dev = topology.NetworkDevice(
            tenant=self.tenant,
            device_id=device_id,
            name=display_name,
            device_role=role,
            site_id=site_id,
            routing_domain_id=routing_domain_id,
            management_ip=management_ip,
            vendor=inv.get("vendor"),
            model=inv.get("model"),
            serial_number=inv.get("serialno_a"),
            mac_address=inv.get("macaddress_a"),
            snmp_sys_name=snmp_sys_name,
            snmp_sys_descr=snmp_sys_descr,
            snmp_sys_object_id=snmp_sys_object_id,
            zabbix_hostid=hostid,
            health_status=health_status,
            health_details=health_details,
            observed_at=now,
        )

        return dev, interfaces

    def _extract_topology_relationships(
        self,
        dev: topology.NetworkDevice,
        raw_host: Dict[str, Any],
        host_items: Optional[List[Dict[str, Any]]] = None,
        now: Optional[float] = None,
    ) -> List[topology.TopologyRelationship]:
        """Extracts topology links supported by Zabbix tags or LLDP items.

        Strict Evidence Rule: Only genuine evidence creates edges. Disconnected nodes
        remain disconnected rather than fabricating topology without evidence.
        """
        if now is None:
            now = self.store.clock() if hasattr(self.store, "clock") else time.time()
        if host_items is None:
            host_items = []

        rels: List[topology.TopologyRelationship] = []

        # 1. IEEE 802.1AB LLDP items discovery
        tags = {t["tag"].lower(): t["value"] for t in raw_host.get("tags", []) if "tag" in t and "value" in t}
        is_synthetic = (tags.get("environment") in ("lab-simulation", "mock", "synthetic") or tags.get("synthetic") == "true")
        lldp_rels = topology.ZabbixDiscoveryAdapter.parse_lldp_items(
            self.tenant, dev.device_id, host_items, now, is_synthetic=is_synthetic
        )
        rels.extend(lldp_rels)

        # 2. Configured dependency tags (uplink_to, upstream)

        uplink_target = tags.get("uplink_to") or tags.get("upstream")
        if uplink_target:
            rel_id = f"rel-zbx-up-{dev.device_id}-{uplink_target}"
            rels.append(topology.TopologyRelationship(
                tenant=self.tenant,
                relationship_id=rel_id,
                subject_id=dev.device_id,
                predicate="uplink_to",
                object_id=uplink_target,
                relationship_class="configured_dependency",
                provenance_source="zabbix_snmp",
                provenance_object_id=f"zbx-tag:{dev.zabbix_hostid}",
                valid_from=now,
                valid_until=now + 86400 * 7,
                confidence=0.85,
                first_observed=now,
                last_observed=now,
            ))

        return rels

    def start(self) -> None:
        """Starts background periodic synchronization worker thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="ZabbixSyncWorker")
        self._thread.start()
        logger.info(f"ZabbixSyncWorker started with interval {self.sync_interval_seconds}s.")

    def stop(self, timeout: float = 5.0) -> None:
        """Signals background synchronization worker to stop and waits for exit."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None
        logger.info("ZabbixSyncWorker stopped.")

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.sync_once()
            except Exception as e:
                logger.error(f"Error in ZabbixSyncWorker loop: {e}")
            self._stop_event.wait(self.sync_interval_seconds)
