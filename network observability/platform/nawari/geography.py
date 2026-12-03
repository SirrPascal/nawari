"""Geographic inventory and site evidence without inferred coordinates."""

import json
import math
import os
import re

from .assurance import number
from .contracts import identifier

ENVIRONMENTS = {"production", "staging", "lab", "synthetic_lab", "fixture"}
HOST_ID = re.compile(r"[1-9][0-9]{0,18}")
TILE_PATH = re.compile(r"/(?!/)[A-Za-z0-9/_-]+/\{z\}/\{x\}/\{y\}\.(png|webp|jpg)")


def tile_config():
    template = os.getenv("NAWARI_MAP_TILE_PATH", "")
    attribution = os.getenv("NAWARI_MAP_ATTRIBUTION", "").strip()
    if not TILE_PATH.fullmatch(template) or not attribution or len(attribution) > 160:
        return None
    # MapLibre inserts attribution as HTML. Only allow plain text from configuration.
    if any(char in attribution for char in "<>&"):
        return None
    return {"template": template, "attribution": attribution}


def approve(store, tenant, payload, *, fixture=False):
    site = identifier(payload["site_id"])
    environment = payload["environment"]
    if environment not in ENVIRONMENTS or (environment == "fixture") != fixture:
        raise ValueError("invalid_geography_environment")
    types = {"office", "data_center", "regional_probe", "operations", "other"}
    site_type, precision = payload["site_type"], payload["precision"]
    if site_type not in types or precision not in {"facility", "city", "region"}:
        raise ValueError("invalid_location_classification")
    latitude = number(payload["latitude"], -90, 90)
    longitude = number(payload["longitude"], -180, 180)
    source = payload["provenance"]
    if not isinstance(source, str) or not 3 <= len(source.strip()) <= 240:
        raise ValueError("invalid_location_provenance")
    mappings = payload.get("zabbix_hosts")
    if mappings is not None:
        if not isinstance(mappings, dict) or len(mappings) > 16:
            raise ValueError("invalid_zabbix_mappings")
        for instance, hosts in mappings.items():
            identifier(instance)
            if (not isinstance(hosts, list) or len(hosts) > 200
                    or any(not isinstance(host, str) or not HOST_ID.fullmatch(host) for host in hosts)):
                raise ValueError("invalid_zabbix_host_id")
    with store.db.transaction() as session:
        lock = " FOR UPDATE" if session.postgres else ""
        registered = session.one("SELECT site_id FROM sites WHERE tenant=? AND site_id=?" + lock, (tenant, site))
        if not registered:
            raise ValueError("canonical_site_required")
        prior = session.one("SELECT environment FROM site_geography WHERE tenant=? AND site_id=?", (tenant, site))
        if prior and prior["environment"] != environment:
            raise ValueError("location_environment_is_fixed")
        session.execute(
            "INSERT INTO site_geography VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT (tenant,site_id) DO UPDATE SET "
            "site_type=excluded.site_type,latitude=excluded.latitude,longitude=excluded.longitude,"
            "precision=excluded.precision,provenance=excluded.provenance,approved_at=excluded.approved_at",
            (tenant, site, environment, site_type, latitude, longitude, precision, source.strip(), store.clock()),
        )
        if mappings is not None:
            session.execute("DELETE FROM site_zabbix_hosts WHERE tenant=? AND site_id=?", (tenant, site))
            for instance, hosts in mappings.items():
                for host in sorted(set(hosts)):
                    if not session.execute(
                        "INSERT INTO site_zabbix_hosts VALUES (?,?,?,?) "
                        "ON CONFLICT (tenant,instance_id,host_id) DO NOTHING", (tenant, instance, host, site),
                    ).rowcount:
                        raise ValueError("zabbix_host_already_mapped")
    return {"site_id": site, "coordinates": [longitude, latitude], "precision": precision}


def link(store, tenant, payload, *, fixture=False):
    ident, a, b = (identifier(payload[key]) for key in ("link_id", "site_a_id", "site_b_id"))
    kind = payload["kind"]
    source = payload["provenance"]
    if a == b or kind not in {"physical", "logical", "observed"} or not isinstance(source, str) or not source.strip() or len(source) > 240:
        raise ValueError("invalid_geographic_link")
    seen = payload.get("observation_at")
    if seen is not None:
        number(seen, 1, store.clock())
    if kind == "observed" and seen is None:
        raise ValueError("observed_link_requires_timestamp")
    with store.db.transaction() as session:
        ends = session.all("SELECT environment FROM site_geography WHERE tenant=? AND site_id IN (?,?)", (tenant, a, b))
        if (len(ends) != 2 or ends[0]["environment"] != ends[1]["environment"]
                or (ends[0]["environment"] == "fixture") != fixture):
            raise ValueError("link_requires_approved_same_environment_sites")
        session.execute("INSERT INTO site_geographic_links VALUES (?,?,?,?,?,?,?) "
                        "ON CONFLICT (tenant,link_id) DO UPDATE SET site_a_id=excluded.site_a_id,site_b_id=excluded.site_b_id,"
                        "kind=excluded.kind,provenance=excluded.provenance,observation_at=excluded.observation_at",
                        (tenant, ident, a, b, kind, source, seen))
    return {"link_id": ident}


def read_map(store, tenant, fixture=False, window=86400):
    if not 60 <= window <= 7 * 86400:
        raise ValueError("invalid_map_window")
    now = store.clock()
    allowed = {"fixture"} if fixture else (set(os.getenv("NAWARI_MAP_ENVIRONMENTS", "production").split()) & (ENVIRONMENTS - {"fixture"}))
    with store.db.transaction() as session:
        inventory = session.all(
            "SELECT s.site_id,s.name,s.country_code,s.region,s.city,g.environment,g.site_type,g.latitude,g.longitude,"
            "g.precision,g.provenance,g.approved_at FROM sites s LEFT JOIN site_geography g ON "
            "s.tenant=g.tenant AND s.site_id=g.site_id WHERE s.tenant=? ORDER BY s.name,s.site_id LIMIT 5000", (tenant,)
        )
        sites = {}
        for row in inventory:
            if row["environment"] is not None and row["environment"] not in allowed:
                continue
            coords = None
            if row["longitude"] is not None and row["latitude"] is not None:
                if abs(row["longitude"]) <= 180 and abs(row["latitude"]) <= 90 and math.isfinite(row["latitude"]):
                    coords = [row["longitude"], row["latitude"]]
            sites[row["site_id"]] = {**row, "coordinates": coords, "devices": [], "checks": [], "incidents": [],
                                    "endpoint_count": 0}
        devices = {}
        for row in session.all("SELECT site_id,device_id,name,device_role,zabbix_hostid,health_status,health_details "
                               "FROM network_devices WHERE tenant=? ORDER BY name LIMIT 50000", (tenant,)):
            if row["site_id"] in sites:
                row["source"], row["observed_at"], row["status"] = device_evidence(row, now, window)
                for key in ("zabbix_hostid", "health_status", "health_details"):
                    row.pop(key)
                sites[row["site_id"]]["devices"].append(row)
                devices[row["device_id"]] = row["site_id"]
        endpoints = {}
        for row in session.all("SELECT site_id,endpoint_id FROM endpoint_registry WHERE tenant=? LIMIT 50000", (tenant,)):
            if row["site_id"] in sites:
                sites[row["site_id"]]["endpoint_count"] += 1
                endpoints[row["endpoint_id"]] = row["site_id"]
        checks = session.all(
            "SELECT c.test_id,c.service_id,c.location_id,p.definition AS profile,l.definition AS location,d.interval_seconds,"
            "c.definition AS check_def,r.status,r.observed_at,r.raw_metrics_json FROM synthetic_assurance_checks c "
            "JOIN synthetic_service_profiles p ON c.tenant=p.tenant AND c.service_id=p.service_id "
            "JOIN synthetic_probe_locations l ON c.tenant=l.tenant AND c.location_id=l.location_id "
            "JOIN test_definitions d ON c.tenant=d.tenant AND c.test_id=d.test_id "
            "LEFT JOIN test_results r ON r.result_id=(SELECT q.result_id FROM test_results q "
            "WHERE q.tenant=c.tenant AND q.test_id=c.test_id AND q.agent_id=c.location_id AND q.observed_at<=? "
            "ORDER BY q.observed_at DESC,q.result_id DESC LIMIT 1) WHERE c.tenant=? AND d.enabled=TRUE", (now, tenant)
        )
        for row in checks:
            point = json.loads(row["location"])
            site = sites.get(point["site"])
            if not site or point["environment"] not in allowed or site["environment"] not in {None, point["environment"]}:
                continue
            profile = json.loads(row["profile"])
            measurements = json.loads(row["raw_metrics_json"] or "{}")
            observed = (row["observed_at"] if measurements.get("measurement_source") in
                        {"nawari_fqdn", "playwright", "zabbix_external"} else None)
            if observed is None:
                measurements = {}
            if observed is None:
                status = "unknown"
            elif now - observed > min(window, 2 * row["interval_seconds"]):
                status = "stale"
            else:
                status = {"healthy": "healthy", "failing": "unavailable", "degraded": "degraded"}.get(row["status"], "unknown")
            metric_names = ("dns_lookup_ms", "tcp_connect_ms", "tls_handshake_ms", "http_total_ms",
                            "functional_duration_ms", "udp_rtt_ms", "packet_loss_pct", "icmp_rtt_ms", "icmp_loss_pct")
            metrics = {key: measurements[key] for key in metric_names
                       if type(measurements.get(key)) in (int, float) and math.isfinite(measurements[key])}
            site["checks"].append({"test_id": row["test_id"], "service_id": row["service_id"], "name": profile["name"],
                                   "category": profile["category"], "location_id": row["location_id"],
                                   "kind": json.loads(row["check_def"])["kind"], "observed_at": observed,
                                   "status": status, "metrics": metrics, "resolved_ip": measurements.get("resolved_ip")})
        for row in session.all(
            "SELECT incident_id,title,severity,state,updated_at,affected_infrastructure_json,affected_endpoints_json "
            "FROM persistent_incidents WHERE tenant=? AND state IN ('investigating','mitigated') AND updated_at>=? "
            "AND updated_at<=? ORDER BY updated_at DESC LIMIT 500", (tenant, now - window, now)
        ):
            related = {devices.get(key) for key in json.loads(row.pop("affected_infrastructure_json"))}
            related |= {endpoints.get(key) for key in json.loads(row.pop("affected_endpoints_json"))}
            for site_id in related - {None}:
                sites[site_id]["incidents"].append(dict(row))
        links = [row for row in session.all("SELECT * FROM site_geographic_links WHERE tenant=?", (tenant,))
                 if all(sites.get(row[key], {}).get("coordinates") is not None for key in ("site_a_id", "site_b_id"))
                 and (row["kind"] != "observed" or now - window <= row["observation_at"] <= now)]
    for site in sites.values():
        site["status"], site["last_observed_at"], site["service_counts"] = site_health(site["checks"], site["incidents"])
    return {"sites": list(sites.values()), "links": links, "tiles": tile_config(), "evaluated_at": now,
            "can_configure": False, "mode": "fixture" if fixture else "authenticated"}


def device_evidence(row, now, window):
    if not row["zabbix_hostid"]:
        return None, None, "unknown"
    details = json.loads(row["health_details"])
    freshness = details.get("telemetry_freshness", {})
    stamp = freshness.get("last_collection_clock")
    if type(stamp) not in (int, float) or not 0 < stamp <= now or not details.get("monitoring_enabled"):
        return "Zabbix", None, "unknown"
    if now - stamp > window or freshness.get("is_stale"):
        return "Zabbix", stamp, "stale"
    if details.get("maintenance"):
        return "Zabbix", stamp, "unknown"
    return "Zabbix", stamp, {"healthy": "healthy", "warning": "degraded", "critical": "critical",
                             "unreachable": "unavailable"}.get(row["health_status"], "unknown")


def site_health(checks, incidents):
    checks = [check for check in checks if check.get("kind") != "icmp"]
    groups = {}
    for check in checks:
        groups.setdefault(check["service_id"], []).append(check["status"])
    counts = {state: 0 for state in ("healthy", "degraded", "critical", "unavailable", "unknown", "stale")}
    for states in groups.values():
        counts[_aggregate(states)] += 1
    latest = max((c["observed_at"] for c in checks if c["observed_at"] is not None), default=None)
    state = "critical" if any(i["severity"] <= 2 for i in incidents) else _aggregate([c["status"] for c in checks])
    return state, latest, counts


def _aggregate(states):
    fresh = set(states) & {"healthy", "degraded", "unavailable"}
    if not fresh:
        return "stale" if "stale" in states else "unknown"
    if fresh == {"unavailable"}:
        return "unavailable"
    if fresh & {"degraded", "unavailable"}:
        return "degraded"
    return "healthy"
