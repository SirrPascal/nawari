"""Service profiles and execution policy for the existing synthetic control plane."""

import ipaddress
import json
import os
from urllib.parse import urljoin
from uuid import uuid4

from .assurance import number, p95
from .contracts import identifier
from .fqdn_probe import origin

PROPOSED = {
    "Microsoft 365": (
        ("outlook", "Outlook", ("https://outlook.office.com",)),
        ("exchange-online", "Exchange Online", ("https://outlook.office365.com",)),
        ("excel-web", "Excel for the web", ()), ("word-web", "Word for the web", ()),
        ("powerpoint-web", "PowerPoint for the web", ()), ("sharepoint", "SharePoint Online", ()),
        ("onedrive", "OneDrive for Business", ()), ("m365-portal", "Microsoft 365 portal", ("https://www.microsoft365.com",)),
    ),
    "Communications": (
        ("teams", "Microsoft Teams collaboration", ("https://teams.microsoft.com",)), ("teams-media", "Teams meeting and media connectivity", ()),
        ("teams-phone", "Teams Phone", ()), ("avaya", "Avaya communications", ()),
        ("sip-trunks", "Corporate SIP trunks", ()), ("contact-center", "Contact center", ()),
    ),
    "Identity": (
        ("entra-id", "Microsoft Entra ID", ("https://login.microsoftonline.com",)),
        ("m365-authentication", "Microsoft 365 authentication", ()),
        ("active-directory", "Active Directory authentication", ()), ("corporate-dns", "Corporate DNS", ()),
    ),
    "Infrastructure Dependencies": (
        ("vpn", "VPN connectivity", ()), ("internet-egress", "Corporate internet egress", ()),
        ("network-access", "Network access authentication and Portnox", ()),
    ),
    "Airline Business Systems": (("amadeus", "Amadeus", ()), ("oases", "OASES", ()),
        ("flight-operations", "Flight operations", ()), ("departure-control", "Departure control", ()),
        ("crew-management", "Crew management", ()), ("cargo-management", "Cargo management", ()),
        ("aircraft-maintenance", "Aircraft maintenance", ()), ("reservations", "Passenger reservations", ()),
        ("contact-center-apps", "Contact-center applications", ())),
}
KINDS = {"path": ("path", "UDP"), "icmp": ("network", "ICMP"), "dns": ("dns", "DNS"), "tcp": ("network", "TCP"), "tls": ("network", "HTTPS"),
         "http": ("http", "HTTP"), "browser": ("browser", "HTTP"), "udp": ("network", "UDP")}


def local_identity():
    return identifier(os.environ.get("NAWARI_SYNTHETIC_PROBE_ID", "isolated-development"))


def text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("invalid_text")
    return value.strip()


def bounded_list(value, count):
    if not isinstance(value, list) or len(value) > count:
        raise ValueError("invalid_list")
    return value


def _audit(store, session, tenant, object_type, object_id, action):
    session.execute("INSERT INTO synthetic_configuration_audit VALUES (?,?,?,?,?,?)",
                    (uuid4().hex, tenant, object_type, object_id, action, store.clock()))


def put_profile(store, tenant, payload):
    service_id = identifier(payload["service_id"])
    definition = {
        "name": text(payload["name"], 100), "category": text(payload["category"], 64),
        "owner": identifier(payload["owner"]), "criticality": identifier(payload["criticality"]),
        "environment": identifier(payload["environment"]),
        "dependencies": [identifier(v) for v in bounded_list(payload.get("dependencies", []), 32)],
    }
    with store.db.transaction() as session:
        if session.one("SELECT test_id FROM synthetic_assurance_checks WHERE tenant=? AND service_id=? LIMIT 1",
                       (tenant, service_id)):
            previous = session.one("SELECT definition FROM synthetic_service_profiles WHERE tenant=? AND service_id=?",
                                   (tenant, service_id))
            if json.loads(previous["definition"])["environment"] != definition["environment"]:
                raise ValueError("register_new_service_for_environment_changes")
        session.execute("INSERT INTO synthetic_service_profiles VALUES (?,?,?) "
                        "ON CONFLICT (tenant,service_id) DO UPDATE SET definition=excluded.definition",
                        (tenant, service_id, json.dumps(definition)))
        # Services is the identity authority; this profile holds assurance policy only.
        now = store.clock()
        session.execute('INSERT INTO services '
            '(tenant,service_id,name,category,tier,description,target_url,status,health_score,created_at,updated_at) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(tenant,service_id) DO NOTHING',
            (tenant,service_id,definition['name'],'internal','tier_3','Imported service identity; monitoring policy pending.','','maintenance',0,now,now))
        _audit(store, session, tenant, "service", service_id, "configured")
    return {"service_id": service_id, **definition}


def put_location(store, tenant, payload, *, fixture):
    location = identifier(payload["location_id"])
    scope = payload["scope"]
    if scope not in {"loopback", "public"} or (fixture and scope != "loopback"):
        raise ValueError("invalid_probe_scope")
    definition = {"site": identifier(payload["site"]), "environment": identifier(payload["environment"]),
                  "scope": scope}
    with store.db.transaction() as session:
        session.execute("INSERT INTO synthetic_probe_locations VALUES (?,?,?,NULL) "
                        "ON CONFLICT (tenant,location_id) DO NOTHING", (tenant, location, json.dumps(definition)))
        existing = session.one("SELECT definition FROM synthetic_probe_locations WHERE tenant=? AND location_id=?",
                               (tenant, location))
        if json.loads(existing["definition"]) != definition:
            raise ValueError("register_new_location_for_identity_changes")
        _audit(store, session, tenant, "location", location, "registered")
    return {"location_id": location, **definition}


def put_check(store, tenant, payload, *, fixture):
    service = identifier(payload["service_id"])
    test_id = identifier(payload["test_id"])
    location = identifier(payload["location_id"])
    kind = payload["kind"]
    if kind not in KINDS:
        raise ValueError("invalid_check_kind")
    if not test_id.startswith("svc-check-"):
        raise ValueError("check_id_must_start_with_svc-check-")
    target = payload["target"]
    scheme, host, port = origin(target)
    name = text(payload.get("name", test_id), 100)
    if kind == "dns":
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError("dns_check_requires_hostname")
    if kind == "tls" and scheme != "https":
        raise ValueError("tls_requires_https")
    timeout = number(payload.get("timeout_seconds", 5), 2, 30)
    interval = int(number(payload.get("interval_seconds", 300), 30, 86400))
    enabled = payload.get("enabled", False)
    approved = payload.get("approved", False)
    if type(enabled) is not bool or type(approved) is not bool or (enabled and not approved):
        raise ValueError("check_requires_explicit_approval")
    statuses = bounded_list(payload.get("expected_status", [200]), 20)
    if not statuses or any(type(v) is not int or not 100 <= v <= 599 for v in statuses):
        raise ValueError("invalid_expected_status")
    selector = payload.get("selector")
    if kind == "browser":
        # An explicit operation marker is required even for a navigation-only journey.
        selector = text(selector, 256)
    steps = []
    for item in bounded_list(payload.get("steps", []), 5):
        if kind != "browser" or not isinstance(item, dict):
            raise ValueError("invalid_browser_step")
        path = text(item["path"], 1024)
        if not path.startswith("/") or origin(urljoin(target, path)) != (scheme, host, port):
            raise ValueError("browser_step_origin_denied")
        steps.append({"path": path, "selector": text(item["selector"], 256)})
    maintenance_until = number(payload.get("maintenance_until", 0), 0, 4102444800)
    raw_slo = payload.get("slo")
    slo = None if raw_slo is None else {
        "success_pct": number(raw_slo["success_pct"], 0, 100),
        "minimum_samples": int(number(raw_slo["minimum_samples"], 1, 1000)),
        "window_seconds": int(number(raw_slo["window_seconds"], 60, 7 * 86400)),
    }
    check = {"kind": kind, "target": target, "host": host, "timeout_seconds": timeout,
             "expected_status": statuses, "selector": selector if kind == "browser" else None,
             "contains": text(payload["contains"], 256) if payload.get("contains") else "",
             "steps": steps,
             "follow_redirects": payload.get("follow_redirects") is True, "slo": slo,
             "alert_policy": "shadow" if payload.get("alert_policy") == "shadow" else "disabled",
             "maintenance_until": maintenance_until, "approved": approved}
    with store.db.transaction() as session:
        profile = session.one("SELECT definition FROM synthetic_service_profiles WHERE tenant=? AND service_id=?",
                              (tenant, service))
        point = session.one("SELECT definition FROM synthetic_probe_locations WHERE tenant=? AND location_id=?",
                            (tenant, location))
        if not profile or not point:
            raise ValueError("service_or_location_not_configured")
        profile, point = json.loads(profile["definition"]), json.loads(point["definition"])
        if profile["environment"] != point["environment"]:
            raise ValueError("probe_environment_mismatch")
        check["scope"] = point["scope"]
        if (fixture and check["scope"] != "loopback") or (
            check["scope"] != "loopback" and kind in {"browser", "udp"}
        ):
            raise ValueError("unsupported_probe_scope")
        if check["scope"] == "loopback":
            if host not in {"127.0.0.1", "::1", "localhost"}:
                raise ValueError("loopback_destination_required")
            if kind == "browser" and host == "localhost":
                raise ValueError("browser_requires_literal_loopback")
        if not session.one("SELECT test_id FROM test_definitions WHERE tenant=? AND test_id=?",
                           (tenant, test_id)):
            test_type, protocol = KINDS[kind]
            if kind in {"http", "browser"} and scheme == "https":
                protocol = "HTTPS"
            now = store.clock()
            session.execute("INSERT INTO test_definitions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                            "ON CONFLICT (tenant,test_id) DO NOTHING",
                            (tenant, test_id, name, test_type, target, protocol, port, interval, timeout,
                             enabled, 100, "{}", now, now))
            session.execute("INSERT INTO synthetic_assurance_checks VALUES (?,?,?,?,?) "
                            "ON CONFLICT (tenant,test_id) DO NOTHING",
                            (tenant, test_id, service, location, json.dumps(check)))
        lock = " FOR UPDATE" if session.postgres else ""
        previous = session.one("SELECT * FROM synthetic_assurance_checks WHERE tenant=? AND test_id=?" + lock,
                               (tenant, test_id))
        if not previous:
            raise ValueError("check_id_conflicts_with_existing_test")
        semantic = ("kind", "target", "expected_status", "contains", "selector", "follow_redirects", "steps")
        old = json.loads(previous["definition"])
        if previous["location_id"] != location or previous["service_id"] != service or any(old.get(k, []) != check[k] for k in semantic):
            raise ValueError("register_new_check_for_measurement_changes")
        session.execute("UPDATE synthetic_assurance_checks SET definition=? WHERE tenant=? AND test_id=?",
                        (json.dumps(check), tenant, test_id))
        session.execute("UPDATE test_definitions SET name=?,enabled=?,interval_seconds=?,timeout_seconds=?,updated_at=? "
                        "WHERE tenant=? AND test_id=?", (name, enabled, interval, timeout, store.clock(), tenant, test_id))
        _audit(store, session, tenant, "check", test_id, "enabled" if enabled else "disabled")
    return {"test_id": test_id, "service_id": service, "location_id": location, "enabled": enabled, **check}


def workspace(store, tenant, selected_check=None, selected_service=None):
    now = store.clock()
    profiles = {key: {"service_id": key, "name": name, "category": group,
                      "proposed_targets": targets, "state": "Not configured"}
                for group, entries in PROPOSED.items() for key, name, targets in entries}
    checks, locations, history, timelines, incidents = [], [], [], {}, []
    executions, deferrals = [], []
    with store.db.transaction() as session:
        for row in session.all("SELECT service_id,name,category,description FROM services WHERE tenant=?", (tenant,)):
            profiles[row["service_id"]] = {**profiles.get(row["service_id"], {}), **row, "state": "Not configured"}
        for row in session.all("SELECT service_id,definition FROM synthetic_service_profiles WHERE tenant=?", (tenant,)):
            key = row["service_id"]
            profiles[key] = {**json.loads(row["definition"]), **profiles.get(key, {}), "service_id": key,
                             "state": "Not configured"}
        for row in session.all("SELECT * FROM synthetic_probe_locations WHERE tenant=? ORDER BY location_id", (tenant,)):
            seen = row["heartbeat_at"]
            locations.append({"location_id": row["location_id"], **json.loads(row["definition"]),
                              "heartbeat_at": seen, "state": "Unavailable" if seen is None else
                              ("Stale" if now - seen > 300 else "Reporting")})
        for row in session.all(
            "SELECT c.*,d.name,d.enabled,d.interval_seconds FROM synthetic_assurance_checks c "
            "JOIN test_definitions d ON c.tenant=d.tenant AND c.test_id=d.test_id WHERE c.tenant=? ORDER BY c.test_id",
            (tenant,),
        ):
            config = json.loads(row.pop("definition"))
            binding = session.one('SELECT owner_system,source_item_id FROM external_check_bindings WHERE tenant=? AND test_id=?',(tenant,row['test_id']))
            check = {**row, **config, 'execution_owner':binding['owner_system'] if binding else None,
                     'source_item_id':binding['source_item_id'] if binding else None}
            args = (tenant, row["test_id"])
            samples = "SELECT r.*,t.started_at,t.completed_at,x.trigger_type,x.retry_count FROM test_results r "                       "JOIN test_runs t ON t.run_id=r.run_id LEFT JOIN synthetic_execution_context x ON x.run_id=t.run_id "                       "WHERE r.tenant=? AND r.test_id=? AND r.agent_id=? AND r.observed_at<=? "                       "ORDER BY r.observed_at DESC,r.result_id DESC LIMIT ?"
            sample_args = (*args, row["location_id"], now)
            include_history = selected_check == row["test_id"] or selected_service == row["service_id"]
            results = [_result(item) for item in session.all(samples, (*sample_args, 60 if include_history else 1))]
            latest = results[0] if results else None
            check["latest"] = latest
            check["state"] = check_state(check, now)
            check["availability"] = session.one(
                "SELECT COUNT(*) AS eligible, COALESCE(SUM(CASE WHEN status IN ('healthy','degraded') THEN 1 ELSE 0 END),0) AS successful "
                "FROM test_results WHERE tenant=? AND test_id=? AND agent_id=? AND observed_at<=? AND observed_at>=? AND status<>'error'",
                (*sample_args, now - 86400),
            )
            if include_history:
                timelines[row["test_id"]] = results
            if selected_check == row["test_id"]:
                history = results
            if config["slo"]:
                check["attainment"] = _attainment(session, args, config["slo"], now)
            checks.append(check)
            profile = profiles[row["service_id"]]
            if row["enabled"]:
                profile["state"] = "Ready for testing"
            elif profile["state"] != "Ready for testing":
                profile["state"] = "Disabled"
        if selected_check:
            deferrals = session.all(
                "SELECT deferred_at,reason FROM synthetic_schedule_deferrals WHERE tenant=? AND test_id=? "
                "ORDER BY deferred_at DESC LIMIT 10", (tenant, selected_check),
            )
            executions = session.all(
                "SELECT t.run_id,t.state,t.started_at,t.completed_at,x.trigger_type FROM test_runs t "
                "JOIN synthetic_execution_context x ON x.run_id=t.run_id WHERE t.tenant=? AND t.test_id=? "
                "AND t.state IN ('cancelled','expired','running') ORDER BY t.scheduled_at DESC LIMIT 25", (tenant, selected_check),
            )
        service_incidents = session.all(
            "SELECT DISTINCT i.incident_id,i.title,i.state,i.severity,o.entity_id AS service_id "
            "FROM persistent_incidents i JOIN incident_observations o ON o.tenant=i.tenant AND o.incident_id=i.incident_id "
            "WHERE i.tenant=? AND o.entity_id IN (SELECT service_id FROM synthetic_service_profiles WHERE tenant=?) "
            "AND i.state IN ('investigating','mitigated') ORDER BY i.severity,i.incident_id LIMIT 50", (tenant, tenant),
        )
        incidents = service_incidents
        catalog = session.one("SELECT version,observed_at FROM microsoft_endpoint_catalog WHERE cloud=?", ("worldwide",))
    return {"services": list(profiles.values()), "checks": checks, "locations": locations, "history": history,
            "timelines": timelines, "executions": executions, "deferrals": deferrals, "incidents": incidents, "microsoft_catalog": catalog, "evaluated_at": now}


def check_state(check, now):
    if not check["enabled"]:
        return "Disabled"
    latest = check["latest"]
    if not latest:
        return "Unknown"
    if now - latest["observed_at"] > 2 * check["interval_seconds"]:
        return "Stale"
    if check["kind"] == "icmp" and latest["metrics"].get("error") == "icmp_no_reply":
        return "Unreachable"
    return {"healthy": "Healthy", "failing": "Failed", "degraded": "Degraded"}.get(latest["status"], "Unknown")


def _result(row):
    metrics = json.loads(row["raw_metrics_json"])
    return {key: row[key] for key in ("run_id", "agent_id", "observed_at", "status", "started_at", "completed_at", "trigger_type", "retry_count")} | {"metrics": metrics}


def _attainment(session, args, slo, now):
    samples = session.all("SELECT status,raw_metrics_json FROM test_results WHERE tenant=? AND test_id=? "
                          "AND observed_at>=? AND observed_at<=?", (*args, now - slo["window_seconds"], now))
    measured = [row for row in samples if row["status"] != "error"]
    successful = sum(row["status"] in {"healthy", "degraded"} for row in measured)
    rate = 100 * successful / len(measured) if measured else None
    durations = [value for row in measured if row["status"] in {"healthy", "degraded"}
                 if (value := json.loads(row["raw_metrics_json"]).get("functional_duration_ms")) is not None]
    return {"successful": successful, "eligible": len(measured), "excluded": len(samples) - len(measured),
            "success_pct": rate, "functional_p95_ms": p95(durations),
            "state": "Insufficient data" if len(measured) < slo["minimum_samples"] else
            ("Met" if rate >= slo["success_pct"] else "Breached")}
