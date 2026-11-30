"""Bounded HTTP API and same-origin frontend hosting."""

import dataclasses
import json
import os
import re
import hmac
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import contracts, geography, identity, synthetic_service, topology
from .assurance import Assurance
from .dem import read_experience
from .homer_client import HomerClient
from .microsoft_graph import enqueue_notifications, teams_summary, ingest_teams_quality_alert, ingest_silent_test_result
from .netdata_live_bridge import NetdataLiveBridge


def make_server(store, host="127.0.0.1", port=18090, fixture=False, web=None, netdata=None, netdata_live=None, dem=None, *, evidence_only=False):
    if fixture and host not in {"127.0.0.1", "::1"}:
        raise ValueError("fixture_mode_requires_loopback")
    web = Path(web or Path(__file__).parents[1] / "web/dist").resolve()
    lab_receiver = os.getenv("NAWARI_DEM_FIXTURE_RECEIVER", "") if fixture else ""
    if lab_receiver and (not dem or dem.environment != "fixture" or
                         not re.fullmatch(r"https://127\.0\.0\.1:[1-9][0-9]{0,4}", lab_receiver) or
                         not 1 <= urlsplit(lab_receiver).port <= 65535):
        raise ValueError("invalid_loopback_dem_fixture_receiver")
    live_bridge = netdata_live or NetdataLiveBridge(store=store)
    homer = HomerClient()

    class Handler(BaseHTTPRequestHandler):
        server_version = "Nawari/0.1"

        def log_message(self, *_):
            # Requests can include protected query identifiers. Keep them out of logs.
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def reply(self, status, value):
            payload = json.dumps(value, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)

        def token(self):
            header = self.headers.get("Authorization", "")
            return header[7:] if header.startswith("Bearer ") and len(header) <= 512 else ""

        def do_GET(self):
            if evidence_only:
                return self.reply(404, {"error": "unknown_resource"})
            parsed = urlsplit(self.path)
            try:
                query = parse_qs(parsed.query, max_num_fields=16)
            except ValueError:
                return self.reply(400, {"error": "invalid_query"})

            if any(len(values) != 1 for values in query.values()):
                return self.reply(400,{"error":"duplicate_query_field"})

            def get(key):
                values = query.get(key, [])
                if len(values) > 1:
                    raise ValueError("duplicate_query_field")
                return values[0] if values else None

            if parsed.path == '/readyz':
                try:
                    with store.db.transaction() as session:
                        if session.one('SELECT COUNT(*) AS n FROM schema_migrations WHERE version IN (21,28,31)')['n'] != 3:
                            return self.reply(503,{'status':'not_ready'})
                    return self.reply(200,{'status':'ready'})
                except Exception:
                    return self.reply(503,{'status':'not_ready'})
            if parsed.path == '/api/v1/auth/context':
                auth = {'tenant':'fixture','role':'admin'} if fixture else store.authenticate(self.token(),operator=True)
                if not auth:
                    return self.reply(401,{'error':'operator_authentication_required'})
                return self.reply(200,{'tenant':auth['tenant'],'role':auth['role']})
            if parsed.path == "/healthz":
                return self.reply(200, {"status": "ready", "version": "0.1.0", "release": os.environ.get("NAWARI_RELEASE_ID", "development"), "mode": "fixture" if fixture else "authenticated"})
            if parsed.path in {"/api/v1/geography", "/api/v1/dem", "/api/v1/synthetic-service",
                               "/api/v1/assurance/services", "/api/v1/assurance/teams"}:
                auth = {"tenant": "fixture", "role": "admin"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = auth["tenant"]
                try:
                    if parsed.path == "/api/v1/geography":
                        data = geography.read_map(store, tenant, fixture, int(get("window") or 86400))
                        data["can_configure"] = auth.get("role") == "admin"
                    elif parsed.path == "/api/v1/dem":
                        data = read_experience(store, tenant, fixture, dem)
                    elif parsed.path == "/api/v1/synthetic-service":
                        data = synthetic_service.workspace(store, tenant, get("check"), get("service"))
                        control = auth.get("role") in {"admin", "operator"}
                        data.update(can_configure=auth.get("role") == "admin", can_run=control,
                                    local_probe=synthetic_service.local_identity())
                    elif parsed.path == "/api/v1/assurance/services":
                        data = Assurance(store).services(tenant)
                    else:
                        data = teams_summary(store, tenant)
                except (ValueError, TypeError, OverflowError):
                    return self.reply(400, {"error": "invalid_query"})
                data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, data)
            if parsed.path == "/api/v1/investigation":
                auth = {"tenant": "fixture"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    start, end = get("start"), get("end")
                    data = store.investigation(auth["tenant"], get("device"), get("service"),
                                               float(start) if start else None, float(end) if end else None,
                                               int(get("limit") or 500), int(get("offset") or 0))
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, store.without_wireless_identifiers(data))
                except (ValueError, TypeError, OverflowError):
                    return self.reply(400, {"error": "invalid_query"})
            if parsed.path.startswith("/api/") and not fixture:
                audit_auth = store.authenticate(self.token(),operator=True) or store.authenticate(self.token())
                if not audit_auth:
                    return self.reply(401, {"error":"authentication_required"})
                if get("tenant") and get("tenant") != audit_auth["tenant"]:
                    return self.reply(403, {"error":"tenant_scope_mismatch"})
            if not fixture and parsed.path in {'/api/v1/inventory/canonical','/api/v1/topology/canonical-graph',
                '/api/v1/telemetry/events','/api/v1/telemetry/buffer/status','/api/v1/security/audit-logs','/api/v1/ai/investigations'}:
                if audit_auth.get('role') != 'admin':
                    return self.reply(403,{'error':'global_management_requires_admin'})
            parts = parsed.path.strip("/").split("/")
            if len(parts) in {5, 7} and parts[:3] == ["api", "v1", "devices"] and parts[4] == "metrics":
                auth = {"tenant": "fixture"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    query = parse_qs(parsed.query, max_num_fields=8)
                    if any(len(values) != 1 for values in query.values()):
                        raise ValueError("duplicate_query_field")
                    get = lambda key: query.get(key, [None])[0]
                    asset = parts[3]
                    if len(parts) == 5:
                        data = store.metrics(auth["tenant"], asset, get("q"), get("section"),
                                             int(get("limit") or 100), int(get("offset") or 0))
                        data["mode"] = "fixture" if fixture else "authenticated"
                        return self.reply(200, data)
                    if parts[6] != "history" or netdata is None:
                        return self.reply(503, {"error": "metric_history_source_unavailable"})
                    metric = store.metric(auth["tenant"], asset, parts[5])
                    if metric is None:
                        return self.reply(404, {"error": "metric_not_found"})
                    now = store.clock()
                    start, end = float(get("start") or now - 3600), float(get("end") or now)
                    return self.reply(200, netdata.query(metric, start, end, int(get("points") or 120)))
                except (ValueError, TypeError, OverflowError):
                    return self.reply(400, {"error": "invalid_metric_query"})
                except Exception:
                    return self.reply(503, {"error": "metric_source_unavailable"})
            if parsed.path.startswith('/api/v1/execution-requests/'):
                from .external_execution import execution_request
                auth = {"tenant":"fixture","role":"admin"} if fixture else store.authenticate(self.token(),operator=True)
                if not auth:
                    return self.reply(401, {"error":"operator_authentication_required"})
                row = execution_request(store,auth['tenant'],parsed.path.rsplit('/',1)[-1])
                return self.reply(200,row) if row else self.reply(404,{"error":"request_not_found"})
            if parsed.path == "/api/v1/netdata/live":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                data = live_bridge.get_live_telemetry()
                data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, data)
            if parsed.path == "/api/v1/netdata/mcp/audit":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                logs = live_bridge.gateway.get_audit_log(tenant=auth["tenant"])
                return self.reply(200, {"tenant": auth["tenant"], "audit_logs": logs, "mode": "fixture" if fixture else "authenticated"})
            if parsed.path == "/api/v1/endpoints":
                auth = {"tenant": "fixture"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    query = parse_qs(parsed.query, max_num_fields=8)
                    get = lambda key: query.get(key, [None])[0]
                    data = store.list_endpoints(auth["tenant"], get("site"), get("lifecycle"), get("q"),
                                                int(get("limit") or 100), int(get("offset") or 0))
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except (ValueError, TypeError):
                    return self.reply(400, {"error": "invalid_query"})
            if parsed.path == "/api/v1/endpoints/conflicts":
                auth = {"tenant": "fixture"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                conflicts = store.get_endpoint_conflicts(auth["tenant"])
                return self.reply(200, {"tenant": auth["tenant"], "conflicts": conflicts, "mode": "fixture" if fixture else "authenticated"})
            if len(parts) == 4 and parts[:3] == ["api", "v1", "endpoints"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                data = store.get_endpoint(auth["tenant"], parts[3])
                if not data:
                    return self.reply(404, {"error": "endpoint_not_found"})
                # RBAC data redaction: mask sensitive hardware serials for readers
                role = auth.get("role", "reader")
                if role == "reader":
                    data = store.without_wireless_identifiers(data)
                    if data.get("serial_number"):
                        data["serial_number"] = "[REDACTED]"
                    if data.get("chassis_uuid"):
                        data["chassis_uuid"] = "[REDACTED]"
                data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, data)
            if len(parts) == 5 and parts[:3] == ["api", "v1", "endpoints"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                sub = parts[4]
                ep_id = parts[3]
                tenant = auth["tenant"]
                wireless_access = auth.get("role") in {"operator", "admin"}

                if sub == "assurance":
                    service = get("service")
                    try:
                        data = store.endpoint_assurance(tenant, ep_id, include_wireless=wireless_access, service_id=service)
                    except ValueError:
                        return self.reply(400, {"error": "invalid_endpoint_or_service"})
                    if data is None:
                        return self.reply(404, {"error": "endpoint_not_found"})
                    if wireless_access and not fixture:
                        store.audit_endpoint_read(tenant, ep_id)
                    return self.reply(200, data)

                if sub == "metric-history":
                    try:
                        history = store.get_endpoint_metric_history(tenant, ep_id, get("item_id"), int(get("limit") or "100"))
                    except (ValueError, TypeError):
                        return self.reply(400, {"error": "invalid_or_unbound_numeric_item"})
                    if history is None:
                        return self.reply(404, {"error": "endpoint_source_not_bound"})
                    return self.reply(200, history)

                if sub == "experience":
                    exp = store.get_endpoint_experience(tenant, ep_id)
                    if not exp:
                        return self.reply(404, {"error": "endpoint_not_found"})
                    exp["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, exp if wireless_access else store.without_wireless_identifiers(exp))

                if sub == "evidence":
                    try:
                        evidence = store.get_endpoint_evidence(
                            tenant, ep_id, include_wireless=wireless_access, service_id=get("service")
                        )
                    except ValueError:
                        return self.reply(400, {"error": "invalid_endpoint_or_service"})
                    if not evidence:
                        return self.reply(404, {"error": "endpoint_not_found"})
                    if wireless_access and not fixture:
                        store.audit_endpoint_read(tenant, ep_id)
                    evidence["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, evidence)

                if sub == "network-context":
                    net_ctx = store.get_endpoint_network_context(tenant, ep_id)
                    if not net_ctx:
                        return self.reply(404, {"error": "endpoint_not_found"})
                    net_ctx["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, net_ctx if wireless_access else store.without_wireless_identifiers(net_ctx))

                if sub == "path-tests":
                    data = store.get_endpoint_path_tests(tenant, ep_id)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)

                if sub == "path-history":
                    limit = int(get("limit") or 20)
                    data = store.get_endpoint_path_history(tenant, ep_id, limit=limit)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)

                if sub == "path-comparison":
                    run_a = get("run_a")
                    run_b = get("run_b")
                    if not run_a or not run_b:
                        return self.reply(400, {"error": "run_a_and_run_b_required"})
                    try:
                        diff = store.compare_path_runs(tenant, run_a, run_b)
                        diff["mode"] = "fixture" if fixture else "authenticated"
                        return self.reply(200, diff)
                    except ValueError as e:
                        return self.reply(404, {"error": str(e)})

                if sub == "attachment":
                    att = store.get_endpoint_l2_attachment(tenant, ep_id)
                    if not att:
                        return self.reply(404, {"error": "attachment_not_found"})
                    att["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, att)

                if sub in {"telemetry", "netdata-live"}:
                    if not store.get_endpoint(tenant, ep_id):
                        return self.reply(404, {"error": "endpoint_not_found"})
                    zb_telemetry = store.get_zabbix_endpoint_telemetry(tenant, ep_id)
                    if zb_telemetry:
                        zb_telemetry["mode"] = "fixture" if fixture else "authenticated"
                        return self.reply(200, zb_telemetry if wireless_access else store.without_wireless_identifiers(zb_telemetry))
                    if not fixture and not store.is_local_macbook(tenant, ep_id):
                        zb_telemetry = store.get_zabbix_endpoint_telemetry(tenant, ep_id)
                        if zb_telemetry:
                            zb_telemetry["endpoint_id"] = ep_id
                            zb_telemetry["mode"] = "fixture" if fixture else "authenticated"
                            return self.reply(200, zb_telemetry if wireless_access else store.without_wireless_identifiers(zb_telemetry))
                        endpoint_record = store.get_endpoint(tenant, ep_id) or {}
                        mapped = any(mapping.get("source_system") in {"zabbix_hostid", "zabbix"} for mapping in endpoint_record.get("source_mappings", []))
                        return self.reply(200, {"endpoint_id": ep_id, "status": "unavailable",
                            "message": "The configured Zabbix source is unavailable or its binding is ambiguous" if mapped else "No verified telemetry source is bound to this endpoint",
                            "source_binding_state": "source_unavailable_or_ambiguous" if mapped else "unverified"})
                    network = store.get_endpoint_network_context(tenant, ep_id) or {}
                    interface = (network.get("network") or {}).get("active_interface") or ""
                    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", interface):
                        interface = ""
                    data = live_bridge.get_live_telemetry(interface)
                    if data.get("status") == "unavailable":
                        zb_telemetry = store.get_zabbix_endpoint_telemetry(tenant, ep_id)
                        if zb_telemetry:
                            zb_telemetry["endpoint_id"] = ep_id
                            zb_telemetry["mode"] = "fixture" if fixture else "authenticated"
                            return self.reply(200, zb_telemetry if wireless_access else store.without_wireless_identifiers(zb_telemetry))
                    data["endpoint_id"] = ep_id
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data if wireless_access else store.without_wireless_identifiers(data))
            if parsed.path == "/api/v1/topology/live-map":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                data = store.get_live_network_map(auth["tenant"])
                data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, data)
            if parsed.path == "/api/v1/telemetry/health":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                data = store.get_telemetry_health_status(auth["tenant"])
                data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, data)
            if parsed.path == '/api/v1/telemetry/scoped-logs':
                auth = {'tenant':'fixture','role':'admin'} if fixture else store.authenticate(self.token(),operator=True)
                if not auth:
                    return self.reply(401,{'error':'operator_authentication_required'})
                if auth.get('role') not in {'admin','operator'}:
                    return self.reply(403,{'error':'sensitive_log_evidence_requires_operator'})
                try:
                    service = get('service') or ''
                    if service: contracts.identifier(service)
                    limit = min(500,max(1,int(get('limit') or 50)))
                    selector = '{service='+json.dumps(service)+'}' if service else '{}'
                    result = store.query_telemetry_logs(selector,limit=limit,tenant=auth['tenant'])
                    if result.get('status') != 'success':
                        return self.reply(503,{'error':'log_source_unavailable','logs':[]})
                    logs = []
                    for stream in result.get('data',{}).get('result',[]):
                        labels = stream.get('stream',{})
                        if labels.get('tenant') != auth['tenant']: continue
                        for stamp,line in stream.get('values',[]):
                            try: record = json.loads(line)
                            except (ValueError,TypeError): record = {}
                            logs.append({'id':record.get('event_fingerprint',stamp),'ingested_at':int(stamp)/1e9,
                                'service':labels.get('service',record.get('appname')),'severity':record.get('severity',labels.get('severity')),
                                'timestamp':stamp,'message':record.get('message',line),
                                'labels':labels,'record':record,'source_timestamp':record.get('source_timestamp'),
                                'received_at':record.get('received_at'),'source':record.get('source',labels.get('source'))})
                    return self.reply(200,{'logs':logs[:limit],'tenant':auth['tenant'],'status':'success'})
                except (ValueError,TypeError):
                    return self.reply(400,{'error':'invalid_log_query'})
            if parsed.path == "/api/v1/telemetry/logs":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                if auth.get('role') not in {'admin','operator'}:
                    return self.reply(403,{'error':'sensitive_log_evidence_requires_operator'})
                log_query = get("query") or '{service="nawari-synthetic-runner"}'
                limit = int(get("limit") or 50)
                data = store.query_telemetry_logs(log_query, limit=limit, tenant=auth["tenant"])
                data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, data)
            if parsed.path == "/api/v1/telemetry/metrics":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                promql = get("query") or 'nawari_synthetic_probe_rtt_seconds'
                data = store.query_telemetry_metrics(promql,tenant=auth["tenant"])
                data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, data)
            if parsed.path == "/api/v1/topology/devices":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    data = store.list_network_devices(
                        auth["tenant"],
                        site_id=get("site"),
                        role=get("role"),
                        health_status=get("health"),
                        search=get("q"),
                        limit=int(get("limit") or 100),
                        offset=int(get("offset") or 0),
                    )
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except (ValueError, TypeError):
                    return self.reply(400, {"error": "invalid_query"})
            if parsed.path == "/api/v1/discovery/candidates":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    data = store.list_discovery_candidates(
                        status=get("status"),
                        search=get("q"),
                        limit=int(get("limit") or 100),
                        offset=int(get("offset") or 0),
                    )
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except (ValueError, TypeError):
                    return self.reply(400, {"error": "invalid_query"})
            if parsed.path == "/api/v1/discovery/summary":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                data = store.get_discovery_summary()
                data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, data)
            if len(parts) == 5 and parts[:4] == ["api", "v1", "topology", "devices"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                dev = store.get_network_device(auth["tenant"], parts[4])
                if not dev:
                    return self.reply(404, {"error": "device_not_found"})
                role = auth.get("role", "reader")
                if role == "reader":
                    if dev.get("serial_number"):
                        dev["serial_number"] = "[REDACTED]"
                    if dev.get("chassis_uuid"):
                        dev["chassis_uuid"] = "[REDACTED]"
                dev["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, dev)
            if len(parts) == 6 and parts[:4] == ["api", "v1", "topology", "devices"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                device_id = parts[4]
                sub = parts[5]
                if sub in ("switchports", "interfaces-detailed", "interfaces_detailed"):
                    data = store.list_device_switchports(auth["tenant"], device_id)
                    return self.reply(200, {"tenant": auth["tenant"], "device_id": device_id, "switchports": data, "mode": "fixture" if fixture else "authenticated"})
                if sub == "compliance":
                    report = store.get_device_compliance(auth["tenant"], device_id)
                    report["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, report)
            if len(parts) >= 5 and parts[:3] == ["api", "v1", "devices"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                device_id = parts[3]
                sub = "/".join(parts[4:])
                if sub in ("interfaces/detailed", "interfaces-detailed", "switchports"):
                    data = store.list_device_switchports(auth["tenant"], device_id)
                    return self.reply(200, {"tenant": auth["tenant"], "device_id": device_id, "switchports": data, "mode": "fixture" if fixture else "authenticated"})
                if sub == "compliance":
                    report = store.get_device_compliance(auth["tenant"], device_id)
                    report["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, report)
                if sub == "traffic":
                    port_name = get("port_name")
                    points = int(get("points") or 60)
                    history = store.get_device_traffic_history(auth["tenant"], device_id, port_name=port_name, points=points)
                    ports_dict = {}
                    agg_in = 0.0
                    agg_out = 0.0
                    tot_errors = 0
                    tot_discards = 0
                    for pt in history:
                        p_name = pt.get("port_name", "Gi1/0/1")
                        if p_name not in ports_dict:
                            ports_dict[p_name] = []
                        ports_dict[p_name].append(pt)
                    for pts in ports_dict.values():
                        if pts:
                            latest = pts[-1]
                            agg_in += latest.get("in_mbps", 0.0)
                            agg_out += latest.get("out_mbps", 0.0)
                            tot_errors += latest.get("in_errors", 0) + latest.get("out_errors", 0)
                            tot_discards += latest.get("in_discards", 0) + latest.get("out_discards", 0)
                    resp_data = {
                        "tenant": auth["tenant"],
                        "device_id": device_id,
                        "ports": ports_dict,
                        "summary": {
                            "total_ports": len(ports_dict),
                            "active_ports": len([p for p, pts in ports_dict.items() if pts and (pts[-1].get("in_mbps", 0) > 0 or pts[-1].get("out_mbps", 0) > 0)]),
                            "aggregate_in_mbps": round(agg_in, 2),
                            "aggregate_out_mbps": round(agg_out, 2),
                            "recent_errors": tot_errors,
                            "recent_discards": tot_discards,
                        },
                        "mode": "fixture" if fixture else "authenticated"
                    }
                    return self.reply(200, resp_data)
                if sub == "neighbors":
                    data = store.get_device_neighbors(auth["tenant"], device_id)
                    return self.reply(200, {"tenant": auth["tenant"], "device_id": device_id, "neighbors": data, "total": len(data), "mode": "fixture" if fixture else "authenticated"})
                if sub == "events":
                    data = store.get_device_events(auth["tenant"], device_id)
                    return self.reply(200, {"tenant": auth["tenant"], "device_id": device_id, "events": data, "total": len(data), "mode": "fixture" if fixture else "authenticated"})
                if sub == "poe":
                    data = store.get_device_poe(auth["tenant"], device_id)
                    if "error" in data and data["error"] == "device_not_found":
                        return self.reply(404, data)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                if sub == "environmental":
                    data = store.get_device_environmental(auth["tenant"], device_id)
                    if "error" in data and data["error"] == "device_not_found":
                        return self.reply(404, data)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
            if parsed.path == "/api/v1/compliance/findings":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                findings = store.list_compliance_findings(
                    auth["tenant"],
                    device_id=get("device_id"),
                    category=get("category"),
                    status=get("status"),
                    severity=int(get("severity")) if get("severity") else None,
                )
                return self.reply(200, {"tenant": auth["tenant"], "findings": findings, "total": len(findings), "mode": "fixture" if fixture else "authenticated"})
            if len(parts) == 5 and parts[:4] == ["api", "v1", "topology", "endpoints"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                ts = float(get("timestamp")) if get("timestamp") else None
                topo = store.get_endpoint_topology(auth["tenant"], parts[4], timestamp=ts)
                if "error" in topo:
                    return self.reply(404, {"error": topo["error"]})
                topo["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, topo)
            if parsed.path == "/api/v1/topology/blast-radius":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                device_id = get("device_id")
                if not device_id:
                    return self.reply(400, {"error": "device_id_required"})
                ts = float(get("timestamp")) if get("timestamp") else None
                blast = store.compute_blast_radius(auth["tenant"], device_id, timestamp=ts)
                if "error" in blast:
                    return self.reply(404, {"error": blast["error"]})
                blast["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, blast)
            if parsed.path == "/api/v1/zabbix/status":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                status = store.get_zabbix_status()
                status["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, status)
            if parsed.path == "/api/v1/overview":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    data = store.get_overview(tenant)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if parsed.path == "/api/v1/incidents":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    state = get("state")
                    limit = int(get("limit") or 50)
                    offset = int(get("offset") or 0)
                    incidents = store.list_persistent_incidents(tenant, state=state, limit=limit, offset=offset)
                    return self.reply(200, {"tenant": tenant, "incidents": incidents, "total": len(incidents), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if len(parts) == 4 and parts[:3] == ["api", "v1", "incidents"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    dossier = store.get_persistent_incident_details(tenant, parts[3])
                    if not dossier:
                        return self.reply(404, {"error": "incident_not_found"})
                    dossier["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, dossier)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if len(parts) == 5 and parts[:3] == ["api", "v1", "incidents"] and parts[4] == "evidence":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    evidence_data = store.get_incident_evidence(tenant, parts[3])
                    if not evidence_data:
                        return self.reply(404, {"error": "incident_not_found", "incident_id": parts[3]})
                    evidence_data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, evidence_data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if len(parts) == 4 and parts[:3] == ["api", "v1", "assets"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                asset = store.get_asset(auth["tenant"], parts[3])
                if not asset:
                    return self.reply(404, {"error": "asset_not_found", "asset_id": parts[3]})
                role = auth.get("role", "reader")
                if role == "reader":
                    if asset.get("source_ids", {}).get("serial_number"):
                        asset["source_ids"]["serial_number"] = "[REDACTED]"
                asset["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, asset)

            if len(parts) == 5 and parts[:3] == ["api", "v1", "assets"] and parts[4] == "health":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                health_data = store.get_asset_health(auth["tenant"], parts[3])
                if not health_data:
                    return self.reply(404, {"error": "asset_not_found", "asset_id": parts[3]})
                health_data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, health_data)

            if len(parts) == 5 and parts[:3] == ["api", "v1", "assets"] and parts[4] == "dependencies":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                dep_data = store.get_asset_dependencies(auth["tenant"], parts[3])
                if not dep_data:
                    return self.reply(404, {"error": "asset_not_found", "asset_id": parts[3]})
                dep_data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, dep_data)

            if parsed.path == "/api/v1/collectors/health":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                data = store.get_collectors_health(auth["tenant"])
                data["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, data)

            if parsed.path == "/api/v1/voice/assurance/scenarios":
                return self.reply(200, {
                    "scenarios": [
                        {"id": "healthy", "name": "Nominal Call Assurance (Ext 2398 Staff Travel)", "description": "Daytime call establishing bidirectional G.711A RTP, post-dial delay < 150ms, MOS 4.31 (Excellent)."},
                        {"id": "underlying_network_congestion", "name": "Underlying Network Link Congestion", "description": "Core switch hop 2 packet loss (4.8%) degrades voice media to MOS 1.68 while Avaya servers remain healthy."},
                        {"id": "sip_signaling_failure", "name": "SIP 407 Proxy Authentication Required", "description": "Avaya SBCE rejects INVITE due to credential or ACL mismatch; no audio session created."},
                        {"id": "call_routing_misconfiguration", "name": "Time-of-Day 19:00 EAT Rule Violation", "description": "After-hours call to Staff Travel diverted to unstaffed queue returning SIP 404 (Q.850 cause 1)."},
                        {"id": "endpoint_unavailability", "name": "Destination Station Unregistered (SM 480)", "description": "Avaya SM returns SIP 480 (Q.850 cause 18 'No user responding'); station offline, not core failure."},
                        {"id": "carrier_trunk_failure", "name": "Carrier Trunk Congestion (Safaricom SIP Down)", "description": "Primary Safaricom SIP trunk returns Q.850 cause 34 (No circuit/channel available)."},
                        {"id": "media_path_failure", "name": "One-Way Audio (Firewall RTP Drop)", "description": "SIP 200 OK established, but RTP is TRANSMIT_ONLY; missing inbound RTCP suppresses MOS score."},
                        {"id": "g450_dsp_exhaustion", "name": "Avaya G450 DSP Resource Exhaustion", "description": "G450 Media Gateway reports 100% DSP channel saturation, causing severe voice clipping and degradation."},
                    ],
                    "allowlisted_destinations": [
                        {"extension": "2398", "name": "Kenya Airways Staff Travel (Primary)", "category": "Internal Aura CM"},
                        {"extension": "2289", "name": "Kenya Airways Staff Travel (Diagnostic)", "category": "Internal Aura CM"},
                        {"extension": "3159", "name": "Kenya Airways Reservations Hunt Group", "category": "Flight Operations / Commercial"},
                        {"extension": "4286", "name": "Regional Diagnostic Station", "category": "Regional Outstations"},
                        {"extension": "1001", "name": "Pride Centre HQ NOC Test Line", "category": "Pride Centre HQ"},
                    ],
                    "safety_rules": [
                        "Emergency numbers (999, 112, 911) are strictly blocked by code and cryptographic gates.",
                        "Only allowlisted internal test extensions and verified diagnostic targets may be dialed.",
                        "Strict missing-media guard enforces that unverified media never yields synthetic or fabricated MOS scores.",
                    ],
                })
            if len(parts) == 6 and parts[:4] == ["api", "v1", "voice", "assurance"] and parts[4] == "investigation":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    run_id = parts[5]
                    with store.db.transaction() as s:
                        row = s.one(
                            "SELECT raw_metrics_json FROM test_results WHERE tenant=? AND run_id=?",
                            (tenant, run_id),
                        )
                        if not row or not row[0]:
                            return self.reply(404, {"error": "investigation_not_found"})
                        inv_data = json.loads(row[0])
                        inv_data["mode"] = "fixture" if fixture else "authenticated"
                        return self.reply(200, inv_data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if parsed.path == "/api/v1/assurance/homer/status":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                return self.reply(200, homer.get_service_status())

            if parsed.path == "/api/v1/assurance/homer/calls":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                calls = homer.list_captured_calls(limit=int(get("limit") or 50))
                return self.reply(200, {"calls": calls, "total": len(calls)})

            if parsed.path == "/api/v1/assurance/homer/ladder":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                call_id = get("call_id")
                if not call_id:
                    return self.reply(400, {"error": "call_id_parameter_required"})
                ladder = homer.get_sip_ladder(call_id)
                return self.reply(200, ladder)

            if parsed.path == "/api/v1/assurance/avtest/runs":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                runs = store.list_avtest_sip_correlations(tenant, limit=int(get("limit") or 50))
                return self.reply(200, {"runs": runs, "total": len(runs)})

            if len(parts) == 6 and parts[:4] == ["api", "v1", "assurance", "avtest"] and parts[4] == "runs":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                run = store.get_avtest_sip_correlation(tenant, parts[5])
                if not run:
                    return self.reply(404, {"error": "run_not_found"})
                return self.reply(200, run)

            if parsed.path == "/api/v1/assurance/avaya/trace/runs":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                limit = int(get("limit") or 50)
                traces = store.list_avaya_traces(tenant, limit=limit)
                return self.reply(200, {"traces": traces, "total": len(traces)})

            if parsed.path == "/api/v1/assurance/avaya/trace/detail":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                trace_id = get("trace_id")
                if not trace_id:
                    return self.reply(400, {"error": "trace_id_required"})
                run = store.get_avaya_trace(tenant, trace_id)
                if not run:
                    return self.reply(404, {"error": "trace_not_found"})
                return self.reply(200, run)

            if parsed.path == "/api/v1/assurance/avaya/rtcpmon/records":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                call_id = get("call_id")
                records = store.list_avaya_rtcpmon(tenant, call_id=call_id, limit=int(get("limit") or 50))
                return self.reply(200, {"records": records, "total": len(records)})

            if parsed.path == "/api/v1/tests":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = auth["tenant"]
                    test_type = get("type")
                    data = store.list_synthetic_tests(tenant, test_type=test_type)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if len(parts) == 4 and parts[:3] == ["api", "v1", "tests"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    test = store.synthetic_engine.get_test(tenant, parts[3])
                    if not test:
                        return self.reply(404, {"error": "test_not_found"})
                    test["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, test)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if len(parts) == 5 and parts[:3] == ["api", "v1", "tests"] and parts[4] == "runs":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    limit = int(get("limit") or 50)
                    data = store.list_synthetic_test_runs(tenant, parts[3], limit=limit)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if len(parts) == 4 and parts[:3] in (["api", "v1", "test-runs"], ["api", "v1", "path-test-runs"]):
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    data = store.get_synthetic_test_run(tenant, parts[3])
                    if not data:
                        return self.reply(404, {"error": "test_run_not_found"})
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if len(parts) == 5 and parts[:3] in (["api", "v1", "test-runs"], ["api", "v1", "path-test-runs"]) and parts[4] == "hops":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    hops_data = store.get_path_test_hops(tenant, parts[3])
                    hops_data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, hops_data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if len(parts) == 5 and parts[:3] == ["api", "v1", "tests"] and parts[4] == "results":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    points = int(get("points") or 60)
                    data = store.get_synthetic_test_results(tenant, parts[3], points=points)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if parsed.path == "/api/v1/search":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    q = get("q") or ""
                    data = store.search_all(tenant, q)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if len(parts) == 5 and parts[:3] == ["api", "v1", "agents"] and parts[4] == "assignments":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=False)
                if not auth:
                    return self.reply(401, {"error": "agent_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    agent_id = parts[3]
                    assignments = store.get_agent_assignments(tenant, agent_id)
                    return self.reply(200, {"tenant": tenant, "agent_id": agent_id, "assignments": assignments, "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            # -------------------------------------------------------------
            # Sites & Global Map Management
            # -------------------------------------------------------------
            if parsed.path == "/api/v1/sites":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    sites = store.list_sites(tenant, status=get("status"))
                    return self.reply(200, {"tenant": tenant, "sites": sites, "total": len(sites), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if len(parts) == 4 and parts[:3] == ["api", "v1", "sites"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    site = store.get_site(tenant, parts[3])
                    if not site:
                        return self.reply(404, {"error": "site_not_found"})
                    site["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, site)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if len(parts) == 5 and parts[:3] == ["api", "v1", "sites"] and parts[4] == "health":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    health = store.get_site_health(tenant, parts[3])
                    if not health:
                        return self.reply(404, {"error": "site_not_found"})
                    health["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, health)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            # -------------------------------------------------------------
            # Business Services & Applications
            # -------------------------------------------------------------
            if parsed.path == "/api/v1/services":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    services = store.list_services(tenant, category=get("category"))
                    return self.reply(200, {"tenant": tenant, "services": services, "total": len(services), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if len(parts) == 5 and parts[:3] == ["api", "v1", "services"] and parts[4] == "health":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    health = store.get_service_health(tenant, parts[3])
                    if not health:
                        return self.reply(404, {"error": "service_not_found"})
                    health["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, health)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            # -------------------------------------------------------------
            # WAN Circuits
            # -------------------------------------------------------------
            if parsed.path == "/api/v1/wan/circuits":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    circuits = store.list_wan_circuits(tenant, site_id=get("site"))
                    return self.reply(200, {"tenant": tenant, "circuits": circuits, "total": len(circuits), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            # -------------------------------------------------------------
            # Alerts & Rules Engine
            # -------------------------------------------------------------
            if parsed.path == "/api/v1/alert-rules":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    rules = store.list_alert_rules(tenant)
                    return self.reply(200, {"tenant": tenant, "rules": rules, "total": len(rules), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    ack_param = get("acknowledged")
                    ack = None if ack_param is None else (ack_param.lower() in ("true", "1"))
                    alerts = store.list_active_alerts(tenant, acknowledged=ack)
                    return self.reply(200, {"tenant": tenant, "alerts": alerts, "total": len(alerts), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/outbox":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    state = get("state")
                    limit = int(get("limit") or 50)
                    outbox = store.list_notification_outbox(tenant, state=state, limit=limit)
                    return self.reply(200, {"tenant": tenant, "outbox": outbox, "total": len(outbox), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/events":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    limit = int(get("limit") or 50)
                    offset = int(get("offset") or 0)
                    events = store.list_alert_source_events(tenant, limit=limit, offset=offset)
                    return self.reply(200, {"tenant": tenant, "events": events, "total": len(events), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/shadow-receipts":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    limit = int(get("limit") or 50)
                    receipts = store.list_shadow_receipts(limit=limit)
                    return self.reply(200, {"receipts": receipts, "total": len(receipts), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/ownership":
                try:
                    reg = store.get_alert_ownership_registry()
                    return self.reply(200, {"ownership_matrix": reg.list_ownership(), "inhibition_rules": reg.list_inhibition_rules(), "status": "success"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/escalation-policies":
                try:
                    eng = store.get_escalation_engine()
                    tenant = get("tenant") or "default"
                    return self.reply(200, {"policies": eng.list_policies(tenant=tenant), "status": "success"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/escalation-status":
                try:
                    inc_id = get("incident_id")
                    if not inc_id:
                        return self.reply(400, {"error": "incident_id required"})
                    eng = store.get_escalation_engine()
                    status = eng.get_escalation_status(inc_id)
                    return self.reply(200, {"escalation": status, "status": "success"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/watchdog":
                try:
                    wd = store.get_alert_watchdog()
                    return self.reply(200, wd.check_health())
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/email/config":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    email_svc = store.get_email_service()
                    cfg_info = email_svc.config.to_redacted_dict()
                    groups = email_svc.list_recipient_groups()
                    cfg_info["recipient_groups_configured"] = sum(1 for g in groups if g["primary_recipients"])
                    cfg_info["recipient_groups_total"] = len(groups)
                    return self.reply(200, cfg_info)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/email/routing":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    email_svc = store.get_email_service()
                    return self.reply(200, {"groups": email_svc.list_recipient_groups()})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/email/audit":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    limit = int(get("limit") or 50)
                    email_svc = store.get_email_service()
                    return self.reply(200, {
                        "tenant": tenant,
                        "email_audit": email_svc.list_audit_records(tenant, limit=limit),
                        "lifecycle_audit": email_svc.list_lifecycle_audit(tenant, incident_id=get("incident_id"), limit=limit),
                    })
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/inventory/canonical":
                try:
                    inv = store.get_canonical_inventory()
                    env = get("environment")
                    inc_syn = get("include_synthetic") == "true"
                    devices = inv.list_devices(environment=env, include_synthetic=inc_syn)
                    return self.reply(200, {"devices": devices, "total": len(devices), "environment": env or "all_non_synthetic", "status": "success"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/topology/canonical-graph":
                try:
                    top = store.get_evidence_topology()
                    env = get("environment") or "production"
                    graph = top.get_topology_graph(environment=env)
                    return self.reply(200, graph)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/telemetry/events":
                try:
                    norm = store.get_telemetry_normalizer()
                    limit = int(get("limit") or 50)
                    events = norm.list_events(entity_id=get("entity_id"), domain=get("domain"), limit=limit)
                    return self.reply(200, {"events": events, "total": len(events), "status": "success"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/telemetry/buffer/status":
                try:
                    agent_id = get("agent_id") or "default_agent"
                    buf = store.get_hardened_agent_buffer(agent_id=agent_id)
                    return self.reply(200, buf.get_status())
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/telemetry/retention":
                try:
                    ret = store.get_telemetry_lifecycle()
                    return self.reply(200, {"policies": ret.list_policies(), "status": "success"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/security/audit-logs":
                auth = {"tenant": "fixture", "role": "admin"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "auditor_or_admin_authentication_required"})
                try:
                    aud = store.get_security_audit_logger()
                    limit = int(get("limit") or 100)
                    logs = aud.list_logs(limit=limit, actor_id=get("actor_id"), action=get("action"))
                    return self.reply(200, {"logs": logs, "total": len(logs), "status": "success"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/health/deep":
                try:
                    chk = store.get_deep_health_checker()
                    return self.reply(200, chk.run_all_checks("fixture" if fixture else audit_auth["tenant"]))
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/ai/investigations":
                try:
                    ai = store.get_grounded_ai_investigator()
                    investigations = ai.list_contracts(incident_id=get("incident_id"))
                    return self.reply(200, {"contracts": investigations, "total": len(investigations), "status": "success"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            # -------------------------------------------------------------
            # Investigation Snapshots
            # -------------------------------------------------------------
            if parsed.path == "/api/v1/snapshots":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    snapshots = store.list_snapshots(tenant)
                    return self.reply(200, {"tenant": tenant, "snapshots": snapshots, "total": len(snapshots), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if len(parts) == 4 and parts[:3] == ["api", "v1", "snapshots"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    snap = store.get_snapshot(tenant, parts[3])
                    if not snap:
                        return self.reply(404, {"error": "snapshot_not_found"})
                    snap["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, snap)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            # -------------------------------------------------------------
            # Advanced Telemetry Insights (Traffic, Cloud, Connected Devices)
            # -------------------------------------------------------------
            if parsed.path == "/api/v1/traffic/flows":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    data = store.get_traffic_insights(tenant)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/cloud/resources":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    data = store.get_cloud_insights(tenant)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/connected-devices":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    data = store.list_connected_devices(tenant)
                    data["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, data)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/fault-localization/runs":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    limit = int(get("limit") or 50)
                    tenant = get("tenant") or auth["tenant"]
                    runs = store.list_fault_localization_runs(tenant, limit=limit,incident_id=get("incident_id"))
                    return self.reply(200, {"tenant": tenant, "runs": runs, "total": len(runs), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if len(parts) == 5 and parts[:4] == ["api", "v1", "fault-localization", "runs"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    run = store.get_fault_localization_run(tenant, parts[4])
                    if not run:
                        return self.reply(404, {"error": "run_not_found"})
                    run["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, run)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/platform/scorecard":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    scorecard = store.get_monitoring_scorecard(tenant)
                    scorecard["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, scorecard)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/platform/containers":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    containers = store.get_container_workloads()
                    return self.reply(200, {"containers": containers, "total": len(containers), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/platform/resilience":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = get("tenant") or auth["tenant"]
                    resilience = store.get_platform_resilience(tenant)
                    resilience["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, resilience)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/ai/traces":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    limit = int(get("limit") or 50)
                    tenant = get("tenant") or auth["tenant"]
                    traces = store.list_ai_investigation_traces(tenant, limit=limit)
                    return self.reply(200, {"tenant": tenant, "traces": traces, "total": len(traces), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/traces":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    limit = int(get("limit") or 50)
                    auth_tenant = auth["tenant"]
                    req_tenant = get("tenant")
                    if req_tenant and req_tenant != auth_tenant and not fixture:
                        return self.reply(403, {"error": f"tenant_forbidden: cross-tenant access denied to '{req_tenant}'"})
                    tenant = auth_tenant if not fixture else (req_tenant or "fixture")
                    otel = getattr(store, "otel_pipeline", None)
                    traces = otel.list_traces(tenant=tenant, limit=limit) if otel else []
                    return self.reply(200, {"tenant": tenant, "traces": traces, "total": len(traces), "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/traces/multispan-workflow":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    tenant = auth["tenant"] if not fixture else (get("tenant") or "fixture")
                    target = get("target") or "8.8.8.8"
                    test_type = get("type") or "network"
                    otel = getattr(store, "otel_pipeline", None)
                    if not otel:
                        return self.reply(503, {"error": "otel_pipeline_unavailable"})
                    workflow_trace = otel.create_multispan_investigation_trace(
                        tenant=tenant,
                        target=target,
                        test_type=test_type,
                        rtt_ms=12.5,
                        status="OK",
                    )
                    return self.reply(201, {"status": "created", "trace": workflow_trace, "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path.startswith("/api/v1/traces/"):
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                trace_id = parsed.path.split("/")[-1]
                otel = getattr(store, "otel_pipeline", None)
                auth_tenant = auth["tenant"] if not fixture else (get("tenant") or "fixture")
                try:
                    trace = otel.get_trace(trace_id, tenant=auth_tenant) if otel else None
                except PermissionError as pe:
                    return self.reply(403, {"error": str(pe)})
                if not trace:
                    return self.reply(404, {"error": "trace_not_found", "trace_id": trace_id})
                trace["mode"] = "fixture" if fixture else "authenticated"
                return self.reply(200, trace)

            if parsed.path.startswith("/api/v1/tempo/"):
                # Authenticated proxy to Grafana-Tempo enforcing tenant X-Scope-OrgID
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                subpath = parsed.path.replace("/api/v1/tempo/", "")
                otel = getattr(store, "otel_pipeline", None)
                tempo_url = f"{otel.tempo_base if otel else 'http://127.0.0.1:3200'}/{subpath}"
                if parsed.query:
                    tempo_url += f"?{parsed.query}"
                auth_tenant = auth["tenant"] if not fixture else (get("tenant") or "fixture")
                try:
                    proxy_req = urllib.request.Request(tempo_url, headers={"X-Scope-OrgID": auth_tenant})
                    with urllib.request.urlopen(proxy_req, timeout=3.0) as resp:
                        content = resp.read()
                        self.send_response(resp.status)
                        self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
                        self.send_header("Content-Length", str(len(content)))
                        self.end_headers()
                        self.wfile.write(content)
                        return
                except urllib.error.HTTPError as he:
                    return self.reply(he.code, {"error": f"tempo_error_{he.code}", "detail": he.read().decode("utf-8", errors="ignore")})
                except Exception as e:
                    return self.reply(502, {"error": "tempo_proxy_failed", "detail": str(e)})
            if parsed.path.startswith("/api/"):
                return self.reply(404, {"error": "unknown_resource"})
            relative = "index.html" if parsed.path == "/" else parsed.path.lstrip("/")
            candidate = (web / relative).resolve()
            if web not in candidate.parents or not candidate.is_file():
                return self.reply(404, {"error": "frontend_not_built_or_resource_missing"})
            types = {".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript",
                     ".css": "text/css", ".woff2": "font/woff2", ".geojson": "application/geo+json",
                     ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}
            content = candidate.read_bytes()
            extra = ""
            if candidate == web / "index.html" and lab_receiver:
                extra = f" {lab_receiver}"
                snippet = f'<script async src="{lab_receiver}/rum/{dem.job}.js" data-env="fixture"></script>'
                content = content.replace(b"</head>", snippet.encode() + b"</head>", 1)
            self.send_response(200)
            self.send_header("Content-Type", types.get(candidate.suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             f"default-src 'self'; script-src 'self'{extra}; style-src 'self' 'unsafe-inline'; "
                             f"connect-src 'self'{extra}; worker-src 'self'; img-src 'self' data:; "
                             "frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(content)

        def do_POST(self):
            if evidence_only and self.path != "/api/v1/evidence":
                return self.reply(404, {"error": "unknown_resource"})
            client_ip = self.headers.get("X-Forwarded-For", self.client_address[0] if hasattr(self, "client_address") else "127.0.0.1")
            parsed = urlsplit(self.path)
            try:
                query = parse_qs(parsed.query, max_num_fields=16)
            except ValueError:
                return self.reply(400, {"error": "invalid_query"})
            if any(len(values) != 1 for values in query.values()):
                return self.reply(400, {"error": "duplicate_query_field"})

            def get(key):
                return query.get(key, [None])[0]

            parts = parsed.path.strip("/").split("/")
            if parsed.path.startswith('/api/v1/execution-requests/'):
                return self.reply(405, {"error":"read_only_resource"})
            public_intakes = {'/api/v1/evidence','/api/v1/endpoints/enroll/challenge',
                '/api/v1/endpoints/enroll','/api/v1/endpoints/rotate-token','/api/v1/endpoints/bootstrap','/api/v1/alerts/shadow-sink'}
            if parsed.path.startswith('/api/') and parsed.path not in public_intakes and not fixture:
                write_auth = store.authenticate(self.token(),operator=True)
                if not write_auth:
                    return self.reply(401,{'error':'operator_authentication_required'})
                if write_auth.get('role') not in {'admin','operator'}:
                    return self.reply(403,{'error':'operator_write_permission_required'})
                if parsed.path in {'/api/v1/inventory/reconcile','/api/v1/telemetry/ingest','/api/v1/dr/backup',
                    '/api/v1/dr/restore-exercise','/api/v1/telemetry/lifecycle/prune','/api/v1/auth/login'} and write_auth.get('role') != 'admin':
                    return self.reply(403,{'error':'global_management_requires_admin'})
            if not fixture and parsed.path in {'/api/v1/inventory/reconcile','/api/v1/telemetry/ingest'}:
                return self.reply(410,{'error':'legacy_global_write_retired_use_tenant_scoped_source_adapters'})
            geography_writes = {"/api/v1/geography/approve": geography.approve, "/api/v1/geography/links": geography.link}
            synthetic_writes = {"/api/v1/synthetic-service/services": synthetic_service.put_profile,
                                "/api/v1/synthetic-service/locations": synthetic_service.put_location,
                                "/api/v1/synthetic-service/checks": synthetic_service.put_check}
            run = parsed.path == "/api/v1/synthetic-service/run"
            cancel = parsed.path == "/api/v1/synthetic-service/cancel"
            if parsed.path in synthetic_writes and parsed.path != "/api/v1/synthetic-service/services":
                return self.reply(409, {"error": "test_configuration_owned_by_zabbix"})
            if parsed.path in geography_writes or parsed.path in synthetic_writes or run or cancel:
                auth = {"tenant": "fixture", "role": "admin"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                roles = {"admin", "operator"} if run or cancel else {"admin"}
                if auth.get("role") not in roles:
                    return self.reply(403, {"error": "configuration_permission_denied"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 65536:
                        return self.reply(413, {"error": "payload_size_limit"})
                    value = json.loads(self.rfile.read(length))
                    if not isinstance(value, dict):
                        raise ValueError("object_required")
                    if run or cancel:
                        if set(value) != {"test_id"}:
                            raise ValueError("only_test_id_allowed")
                        if cancel:
                            return self.reply(409, {"error": "source_does_not_support_task_cancellation"})
                        return self.reply(200, store.execute_synthetic_test(
                            auth["tenant"], value["test_id"]))
                    target = geography_writes.get(parsed.path) or synthetic_writes[parsed.path]
                    options = {} if target is synthetic_service.put_profile else {"fixture": fixture}
                    return self.reply(200, target(store, auth["tenant"], value, **options))
                except (KeyError, ValueError, TypeError) as error:
                    return self.reply(400, {"error": str(error)[:120]})

            if self.path == "/api/v1/endpoints/enroll/challenge":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                except (ValueError, TypeError):
                    payload = {}
                if not isinstance(payload,dict):
                    return self.reply(400,{"error":"object_required"})
                tenant = payload.get("tenant", "default")
                challenge = store.create_enrollment_challenge(tenant)
                return self.reply(200, challenge)

            if self.path == "/api/v1/endpoints/bootstrap":
                auth = {"tenant": "fixture", "role": "admin"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth or auth.get("role") not in ("admin", "operator"):
                    return self.reply(401, {"error": "operator_admin_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    res = store.create_bootstrap_enrollment(
                        tenant=tenant,
                        allowed_serial=payload.get("allowed_serial"),
                        allowed_chassis_uuid=payload.get("allowed_chassis_uuid"),
                        ttl_seconds=float(payload.get("ttl_seconds") or 900.0),
                    )
                    return self.reply(201, res)
                except (ValueError, TypeError) as e:
                    return self.reply(400, {"error": str(e)})

            if self.path == "/api/v1/endpoints/revoke":
                auth = {"tenant": "fixture", "role": "admin"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth or auth.get("role") not in ("admin", "operator"):
                    return self.reply(401, {"error": "operator_admin_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    endpoint_id = payload.get("endpoint_id")
                    if not endpoint_id:
                        return self.reply(400, {"error": "endpoint_id_required"})
                    res = store.revoke_endpoint(tenant, endpoint_id, reason=payload.get("reason", "admin_revocation"))
                    return self.reply(200, res)
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})

            if self.path == "/api/v1/traces":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    otel = getattr(store, "otel_pipeline", None)
                    if not otel:
                        return self.reply(503, {"error": "otel_pipeline_unavailable"})
                    span = otel.create_span(
                        operation_name=payload.get("operation_name", "custom_operation"),
                        tenant=auth["tenant"],
                        trace_id=payload.get("trace_id"),
                        parent_span_id=payload.get("parent_span_id"),
                        duration_ms=float(payload.get("duration_ms", 10.0)),
                        attributes=payload.get("attributes"),
                        status=payload.get("status", "OK"),
                        error=payload.get("error"),
                    )
                    return self.reply(201, {"status": "recorded", "span": span})
                except Exception as e:
                    return self.reply(400, {"error": str(e)})

            if self.path == "/api/v1/netdata/mcp/query":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}

                    # Security Gateway: Reject any arbitrary proxy / destination URL parameter
                    for forbidden_url_key in ("url", "agent_url", "target_url", "host", "endpoint_url", "base_url"):
                        if forbidden_url_key in payload or forbidden_url_key in payload.get("arguments", {}):
                            return self.reply(400, {"error": f"arbitrary_url_forbidden: '{forbidden_url_key}' cannot be specified"})

                    claimed_tenant = payload.get("tenant")
                    if claimed_tenant and claimed_tenant != auth["tenant"] and not fixture:
                        return self.reply(403, {"error": "tenant_spoofing_forbidden: tenant in request body does not match authenticated context"})

                    tool_name = payload.get("tool_name")
                    arguments = payload.get("arguments", {})
                    if not tool_name:
                        return self.reply(400, {"error": "tool_name_required"})

                    # Endpoint Authorization and Tenant Scoping
                    endpoint_id = payload.get("endpoint_id") or arguments.get("endpoint_id")
                    if endpoint_id and not fixture:
                        ep = store.get_endpoint(auth["tenant"], endpoint_id)
                        if not ep:
                            return self.reply(404, {"error": "endpoint_not_found_or_unauthorized", "endpoint_id": endpoint_id})

                    # OTel distributed tracing context propagation
                    traceparent = self.headers.get("traceparent") or payload.get("traceparent")
                    t_id = None
                    p_id = None
                    if traceparent and traceparent.startswith("00-"):
                        parts = traceparent.split("-")
                        if len(parts) >= 3:
                            t_id = parts[1]
                            p_id = parts[2]

                    t_start = time.time()
                    otel = getattr(store, "otel_pipeline", None)
                    client_id = auth.get("token_hash") or auth.get("operator_id") or "operator"
                    try:
                        res = live_bridge.mcp_query(tool_name, arguments, tenant=auth["tenant"], client_id=client_id)
                        duration_ms = (time.time() - t_start) * 1000.0
                        span = None
                        if otel:
                            span = otel.create_span(
                                operation_name=f"netdata.mcp.{tool_name}",
                                tenant=auth["tenant"],
                                trace_id=t_id,
                                parent_span_id=p_id,
                                duration_ms=duration_ms,
                                attributes={"netdata.tool": tool_name, "service.name": "netdata-bridge"},
                                status="OK",
                            )
                        return self.reply(200, {
                            "status": "success",
                            "tool": tool_name,
                            "result": res,
                            "trace_id": span["trace_id"] if span else None,
                            "traceparent": span["traceparent"] if span else None,
                        })
                    except Exception as exc:
                        duration_ms = (time.time() - t_start) * 1000.0
                        if otel:
                            otel.create_span(
                                operation_name=f"netdata.mcp.{tool_name}",
                                tenant=auth["tenant"],
                                trace_id=t_id,
                                parent_span_id=p_id,
                                duration_ms=duration_ms,
                                attributes={"netdata.tool": tool_name, "service.name": "netdata-bridge"},
                                status="ERROR",
                                error=str(exc),
                            )
                        raise
                except PermissionError as pe:
                    return self.reply(403, {"error": str(pe)})
                except ValueError as ve:
                    return self.reply(400, {"error": str(ve)})
                except TimeoutError as te:
                    return self.reply(503, {"error": str(te)})
                except Exception as e:
                    return self.reply(500, {"error": f"mcp_query_failed: {str(e)}"})

            if self.path == "/api/v1/endpoints/enroll":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 65536:
                        return self.reply(413, {"error": "payload_size_limit"})
                    payload = json.loads(self.rfile.read(length))
                except (ValueError, TypeError, KeyError) as e:
                    return self.reply(400, {"error": f"invalid_enrollment_payload: {e}"})

                token = self.token() or payload.get("enrollment_token")
                bootstrap_token = payload.get("bootstrap_token") or self.headers.get("X-Bootstrap-Token")

                operator_role = "unauthenticated"
                tenant = payload.get("tenant", "default")

                if token and not fixture:
                    auth = store.authenticate(token, operator=True)
                    if auth:
                        operator_role = auth.get("role", "operator")
                        tenant = payload.get("tenant") or auth.get("tenant", tenant)
                elif fixture:
                    operator_role = "operator"

                if not bootstrap_token and operator_role not in ("admin", "operator"):
                    return self.reply(401, {"error": "bootstrap_token_or_operator_authorization_required"})

                try:
                    res = store.enroll_endpoint(
                        tenant, payload, operator_role=operator_role, client_ip=client_ip
                    )
                    return self.reply(201, res)
                except ValueError as e:
                    err_msg = str(e)
                    status_code = 403 if "bootstrap" in err_msg or "hardware" in err_msg or "challenge" in err_msg or "replay" in err_msg else 400
                    return self.reply(status_code, {"error": err_msg})

            if self.path == "/api/v1/endpoints/rotate-token":
                token = self.token()
                if not token and not fixture:
                    return self.reply(401, {"error": "bearer_token_required"})
                auth = {"tenant": "fixture", "role": "endpoint", "producer_id": "ep-fixture"} if fixture else store.authenticate(token, operator=False)
                if not auth:
                    return self.reply(401, {"error": "invalid_or_expired_token"})
                tenant = auth["tenant"]
                try:
                    res = store.rotate_endpoint_token(tenant, token)
                    return self.reply(200, res)
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})

            if self.path == "/api/v1/endpoints/reconcile":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                role = auth.get("role", "operator" if fixture else "reader")
                if role not in {"admin", "operator"}:
                    return self.reply(403, {"error": "reconciliation_permission_denied"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 65536:
                        return self.reply(413, {"error": "payload_size_limit"})
                    payload = json.loads(self.rfile.read(length))
                    hw = None
                    if "hardware" in payload and payload["hardware"]:
                        hw = identity.DeviceHardwareIdentity(
                            serial_number=payload["hardware"].get("serial_number"),
                            chassis_uuid=payload["hardware"].get("chassis_uuid"),
                            mac_address=payload["hardware"].get("mac_address"),
                        )
                    ifaces = []
                    for iface in payload.get("interfaces", []):
                        ifaces.append(identity.NetworkInterfaceObservation(
                            interface_name=iface["interface_name"],
                            interface_type=iface.get("interface_type", "ETHERNET"),
                            ip_address=iface["ip_address"],
                            mac_address=iface.get("mac_address"),
                            subnet_mask=iface.get("subnet_mask"),
                            gateway_ip=iface.get("gateway_ip"),
                            ssid=iface.get("ssid"),
                            bssid=iface.get("bssid"),
                        ))
                    # Server-side trust enforcement:
                    # Trust levels must be derived exclusively from authenticated server-side principals and roles.
                    # Never accept authoritative trust claims from client JSON payloads without verification.
                    if role == "admin":
                        requested_trust = payload.get("trust_level")
                        if requested_trust in {
                            identity.TRUST_LEVEL_ENROLLMENT,
                            identity.TRUST_LEVEL_INVENTORY,
                            identity.TRUST_LEVEL_COLLECTOR,
                            identity.TRUST_LEVEL_UNVERIFIED,
                        }:
                            trust_level = requested_trust
                        elif payload.get("authoritative"):
                            trust_level = identity.TRUST_LEVEL_INVENTORY
                        else:
                            trust_level = identity.TRUST_LEVEL_INVENTORY
                        authoritative = (trust_level in identity.TRUSTED_OWNERSHIP_LEVELS)
                    elif role == "operator":
                        # Operators represent collectors or telemetry pipelines and cannot assert ownership
                        requested_trust = payload.get("trust_level")
                        if requested_trust == identity.TRUST_LEVEL_UNVERIFIED:
                            trust_level = identity.TRUST_LEVEL_UNVERIFIED
                        else:
                            trust_level = identity.TRUST_LEVEL_COLLECTOR
                        authoritative = False
                    else:
                        trust_level = identity.TRUST_LEVEL_UNVERIFIED
                        authoritative = False

                    obs = identity.EndpointObservation(
                        tenant=auth["tenant"],
                        hostname=payload["hostname"],
                        source_system=payload["source_system"],
                        source_identifier=payload["source_identifier"],
                        device_kind=payload.get("device_kind", "laptop"),
                        os_family=payload.get("os_family", "unknown"),
                        os_version=payload.get("os_version", "unknown"),
                        site_id=payload.get("site_id", "default"),
                        routing_domain_id=payload.get("routing_domain_id", "default"),
                        trust_level=trust_level,
                        authoritative=authoritative,
                        hardware=hw,
                        interfaces=ifaces,
                        observed_at=float(payload.get("observed_at", 0.0) or store.clock()),
                    )
                    res = store.reconcile_endpoint(obs)
                    return self.reply(200, {
                        "endpoint_id": res.endpoint_id,
                        "status": res.status,
                        "conflict_id": res.conflict_id,
                        "details": res.details,
                    })
                except (ValueError, TypeError, KeyError) as e:
                    return self.reply(400, {"error": f"invalid_reconciliation_payload: {e}"})

            if self.path == "/api/v1/topology/ingest":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                role = auth.get("role", "operator" if fixture else "reader")
                if role not in {"admin", "operator"}:
                    return self.reply(403, {"error": "reconciliation_permission_denied"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 65536:
                        return self.reply(413, {"error": "payload_size_limit"})
                    payload = json.loads(self.rfile.read(length))
                    adapter = payload.get("adapter")
                    now = float(payload.get("observed_at", 0.0) or store.clock())

                    if adapter == "zabbix_snmp":
                        dev_id = store.ingest_zabbix_host(auth["tenant"], payload["host"])
                        return self.reply(200, {"status": "ingested", "device_id": dev_id, "adapter": adapter})
                    elif adapter == "lldp_neighbor":
                        rel = topology.L2DiscoveryAdapter.parse_lldp_neighbor(
                            auth["tenant"],
                            payload["local_device_id"],
                            payload["local_port"],
                            payload["remote_device_id"],
                            payload["remote_port"],
                            now,
                        )
                        rel_id = store.reconcile_topology_relationship(rel)
                        return self.reply(200, {"status": "ingested", "relationship_id": rel_id, "adapter": adapter})
                    elif adapter == "wireless_roam":
                        rel_id = store.roam_endpoint(
                            auth["tenant"],
                            payload["endpoint_id"],
                            payload["ap_id"],
                            payload["ssid"],
                            payload["bssid"],
                            payload.get("rssi"),
                        )
                        return self.reply(200, {"status": "ingested", "relationship_id": rel_id, "adapter": adapter})
                    elif adapter == "switchport_update":
                        rel_id = store.update_endpoint_switchport(
                            auth["tenant"],
                            payload["endpoint_id"],
                            payload["switch_id"],
                            payload["port_name"],
                            payload.get("vlan_id"),
                        )
                        return self.reply(200, {"status": "ingested", "relationship_id": rel_id, "adapter": adapter})
                    elif adapter == "device":
                        dev = topology.NetworkDevice(
                            tenant=auth["tenant"],
                            device_id=payload["device_id"],
                            name=payload["name"],
                            device_role=payload["device_role"],
                            site_id=payload.get("site_id", "default"),
                            routing_domain_id=payload.get("routing_domain_id", "default"),
                            management_ip=payload.get("management_ip"),
                            serial_number=payload.get("serial_number"),
                            model=payload.get("model"),
                            vendor=payload.get("vendor"),
                            health_status=payload.get("health_status", "unknown"),
                            observed_at=now,
                        )
                        dev_id = store.reconcile_network_device(dev)
                        return self.reply(200, {"status": "ingested", "device_id": dev_id, "adapter": adapter})
                    else:
                        return self.reply(400, {"error": f"unsupported_adapter: {adapter}"})
                except (ValueError, TypeError, KeyError) as e:
                    return self.reply(400, {"error": f"invalid_topology_payload: {e}"})

            if self.path == "/api/v1/zabbix/sync":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                role = auth.get("role", "operator" if fixture else "reader")
                if role not in {"admin", "operator"}:
                    return self.reply(403, {"error": "sync_permission_denied"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    report = store.trigger_zabbix_sync(
                        tenant=auth["tenant"],
                        group_names=payload.get("groups"),
                        host_names=payload.get("hosts"),
                    )
                    return self.reply(200, dataclasses.asdict(report))
                except Exception as e:
                    return self.reply(500, {"error": f"zabbix_sync_failed: {e}"})

            if parsed.path == "/api/v1/assurance/avtest/execute":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    extension = str(payload.get("extension") or payload.get("target_extension") or "1001")
                    res = homer.execute_isolated_test_call(extension=extension, tenant=tenant)
                    store.record_avtest_sip_correlation(tenant, res)
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(201, res)
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/assurance/avaya/trace/ingest":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    content = payload.get("content") or ""
                    filename = payload.get("filename") or "avaya_trace.txt"
                    sanitize_gdpr = payload.get("sanitize_gdpr", True)

                    # If empty content, check if loading sample fixture
                    if not content and payload.get("use_fixture"):
                        fixture_type = payload.get("fixture_type", "tracesbc")
                        fx_file = "avaya_tracesbc_sanitized.txt" if fixture_type == "tracesbc" else "avaya_tracesm_sanitized.txt"
                        fx_path = Path(__file__).resolve().parent / "fixtures" / fx_file
                        content = fx_path.read_text()
                        filename = fx_file

                    from .avaya_trace_adapter import AvayaTraceAdapter
                    calls = AvayaTraceAdapter.parse_trace_text(content, filename=filename, sanitize_gdpr=sanitize_gdpr)
                    ingested_ids = []
                    for c in calls:
                        tid = store.record_avaya_trace(tenant, c.to_dict())
                        ingested_ids.append(tid)
                    return self.reply(201, {"status": "success", "ingested_count": len(calls), "trace_ids": ingested_ids, "calls": [c.to_dict() for c in calls]})
                except Exception as e:
                    return self.reply(500, {"error": f"trace_ingest_failed: {e}"})

            if parsed.path == "/api/v1/assurance/avaya/rtcpmon/ingest":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    content = payload.get("content") or ""

                    if not content and payload.get("use_fixture"):
                        fx_path = Path(__file__).resolve().parent / "fixtures" / "avaya_rtcpmon_sanitized.txt"
                        content = fx_path.read_text()

                    from .avaya_rtcpmon_decoder import AvayaRTCPMONDecoder
                    rec = AvayaRTCPMONDecoder.decode_payload(content)
                    rec_id = store.record_avaya_rtcpmon(tenant, rec.to_dict())
                    return self.reply(201, {"status": "success", "record_id": rec_id, "record": rec.to_dict()})
                except Exception as e:
                    return self.reply(500, {"error": f"rtcpmon_ingest_failed: {e}"})

            if parsed.path == "/api/v1/assurance/homer/prune":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    days = int(payload.get("days_to_keep") or 7)
                    res = homer.prune_homer_partitions(days_to_keep=days)
                    return self.reply(200, res)
                except Exception as e:
                    return self.reply(500, {"error": f"homer_prune_failed: {e}"})

            if parsed.path == "/api/v1/voice/assurance/execute":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    destination = payload.get("destination", "2398")
                    scenario = payload.get("scenario", "healthy")
                    time_of_day_eat = payload.get("time_of_day_eat", "14:30")
                    res = store.execute_voice_assurance_investigation(
                        tenant=tenant,
                        destination=destination,
                        scenario=scenario,
                        time_of_day_eat=time_of_day_eat,
                    )
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, res)
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})
            if parsed.path == "/api/v1/assurance/homer/status":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                return self.reply(200, homer.get_service_status())

            if parsed.path == "/api/v1/assurance/homer/calls":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                calls = homer.list_captured_calls(limit=int(get("limit") or 50))
                return self.reply(200, {"calls": calls, "total": len(calls)})

            if parsed.path == "/api/v1/assurance/homer/ladder":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                call_id = get("call_id")
                if not call_id:
                    return self.reply(400, {"error": "call_id_parameter_required"})
                ladder = homer.get_sip_ladder(call_id)
                return self.reply(200, ladder)

            if parsed.path == "/api/v1/assurance/avtest/runs":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                runs = store.list_avtest_sip_correlations(tenant, limit=int(get("limit") or 50))
                return self.reply(200, {"runs": runs, "total": len(runs)})

            if len(parts) == 6 and parts[:4] == ["api", "v1", "assurance", "avtest"] and parts[4] == "runs":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                run = store.get_avtest_sip_correlation(tenant, parts[5])
                if not run:
                    return self.reply(404, {"error": "run_not_found"})
                return self.reply(200, run)

            if parsed.path == "/api/v1/assurance/avaya/trace/runs":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                limit = int(get("limit") or 50)
                traces = store.list_avaya_traces(tenant, limit=limit)
                return self.reply(200, {"traces": traces, "total": len(traces)})

            if parsed.path == "/api/v1/assurance/avaya/trace/detail":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                trace_id = get("trace_id")
                if not trace_id:
                    return self.reply(400, {"error": "trace_id_required"})
                run = store.get_avaya_trace(tenant, trace_id)
                if not run:
                    return self.reply(404, {"error": "trace_not_found"})
                return self.reply(200, run)

            if parsed.path == "/api/v1/assurance/avaya/rtcpmon/records":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                tenant = (get("tenant") if fixture else None) or auth["tenant"]
                call_id = get("call_id")
                records = store.list_avaya_rtcpmon(tenant, call_id=call_id, limit=int(get("limit") or 50))
                return self.reply(200, {"records": records, "total": len(records)})

            if parsed.path == "/api/v1/tests":
                return self.reply(409, {"error":"test_configuration_owned_by_zabbix"})

            if len(parts) == 5 and parts[:3] == ["api", "v1", "tests"] and parts[4] == "execute":
                auth = {"tenant":"fixture","role":"admin"} if fixture else store.authenticate(self.token(),operator=True)
                if not auth:
                    return self.reply(401,{"error":"operator_authentication_required"})
                if auth.get('role') not in {'admin','operator'}:
                    return self.reply(403,{"error":"execution_permission_denied"})
                try:
                    length = int(self.headers.get('Content-Length','0'))
                    if not 0 <= length <= 65536:
                        return self.reply(413,{'error':'payload_size_limit'})
                    payload = json.loads(self.rfile.read(length)) if length else {}
                    if payload:
                        return self.reply(409,{'error':'execution_parameters_owned_by_zabbix'})
                    return self.reply(200,store.execute_synthetic_test(auth['tenant'],parts[3]))
                except ValueError as error:
                    return self.reply(409,{'error':str(error)[:120]})
                except Exception:
                    return self.reply(502,{'error':'external_execution_source_unavailable'})

            if len(parts) == 7 and parts[:3] == ["api", "v1", "agents"] and parts[4] == "runs" and parts[6] == "results":
                return self.reply(410, {"error":"legacy_agent_execution_retired_use_external_source_history"})

            if len(parts) == 5 and parts[:3] == ["api", "v1", "endpoints"] and parts[4] == "path-tests":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth or auth.get("role") not in {"operator", "admin"}:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = auth["tenant"]
                    ep_id = parts[3]
                    target = payload.get("target")
                    run = store.execute_endpoint_path_test(tenant, ep_id, target=target)
                    run["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, run)
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})
                except Exception as e:
                    return self.reply(500, {"error": f"path_probe_failed: {e}"})

            if parsed.path == "/api/v1/endpoints/macbook/reconcile":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    res = store.reconcile_macbook_host(tenant)
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, res)
                except Exception as e:
                    return self.reply(500, {"error": f"macbook_reconciliation_failed: {e}"})

            if parsed.path == "/api/v1/sites":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    res = store.create_site(
                        tenant=tenant,
                        site_id=payload["site_id"],
                        name=payload["name"],
                        country_code=payload.get("country_code", "KE"),
                        region=payload.get("region", "East Africa"),
                        city=payload.get("city", "Nairobi"),
                        latitude=float(payload.get("latitude", -1.2921)),
                        longitude=float(payload.get("longitude", 36.8219)),
                        address=payload.get("address"),
                        status=payload.get("status", "healthy"),
                    )
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(201, res)
                except KeyError as e:
                    return self.reply(400, {"error": f"missing_field_{e}"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/services":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    res = store.create_service(
                        tenant=tenant,
                        service_id=payload["service_id"],
                        name=payload["name"],
                        category=payload.get("category", "internal"),
                        tier=payload.get("tier", "tier_1"),
                        description=payload.get("description", ""),
                        target_url=payload["target_url"],
                        status=payload.get("status", "healthy"),
                        health_score=float(payload.get("health_score", 100.0)),
                    )
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(201, res)
                except KeyError as e:
                    return self.reply(400, {"error": f"missing_field_{e}"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/ingest":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    shadow = payload.get("shadow_mode", True)
                    producer = auth.get("producer_id", "operator")
                    res = store.ingest_alert(tenant, payload, producer_id=producer, shadow_mode=shadow)
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, res)
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/shadow-sink":
                expected = os.environ.get('NAWARI_SHADOW_RECEIVER_TOKEN','')
                if not expected or not hmac.compare_digest(self.token(),expected):
                    return self.reply(401,{'error':'shadow_receiver_authentication_required'})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    headers_dict = {k: v for k, v in self.headers.items()}
                    receipt_id = store.record_shadow_receipt(payload, headers=headers_dict,authenticated=True)
                    return self.reply(200, {
                        "status": "shadow_received",
                        "receipt_id": receipt_id,
                        "receiver": payload.get("receiver", "shadow_sink"),
                        "alerts_received": len(payload.get("alerts", [])),
                        "dispatched": False,
                        "mode": "shadow",
                    })
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/outbox/dispatch":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    item_id = payload.get("notification_id")
                    res = store.dispatch_notification_outbox(tenant=tenant, item_id=item_id)
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, res)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/assurance/teams/quality-alerts":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    alert_id = ingest_teams_quality_alert(store, tenant, payload)
                    return self.reply(201, {"status": "alert_received", "alert_id": alert_id, "mode": "shadow"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/assurance/teams/silent-tests":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    test_id = ingest_silent_test_result(store, tenant, payload)
                    return self.reply(201, {"status": "silent_test_recorded", "test_id": test_id})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if len(parts) == 5 and parts[:3] == ["api", "v1", "alerts"] and parts[4] == "ack":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    actor_id = payload.get("actor_id", "operator")
                    res = store.acknowledge_alert(tenant, parts[3], actor_id)
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, res)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/snapshots":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    res = store.create_snapshot(
                        tenant=tenant,
                        snapshot_id=payload["snapshot_id"],
                        title=payload["title"],
                        description=payload.get("description", ""),
                        created_by=payload.get("created_by", "operator"),
                        time_range_start=float(payload.get("time_range_start", 0)),
                        time_range_end=float(payload.get("time_range_end", 0)),
                        manifest=payload.get("manifest", {}),
                    )
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(201, res)
                except KeyError as e:
                    return self.reply(400, {"error": f"missing_field_{e}"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if self.path == "/api/v1/ai/investigate":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    report = store.run_ai_investigation(
                        tenant=tenant,
                        incident_id=payload.get("incident_id"),
                        entity_id=payload.get("entity_id"),
                        entity_type=payload.get("entity_type", "device"),
                    )
                    report["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, report)
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/compliance/audit":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    device_id = payload.get("device_id")
                    config = payload.get("running_config")
                    if not device_id or not config:
                        return self.reply(400, {"error": "device_id_and_running_config_required"})
                    report = store.audit_device_compliance(tenant, device_id, config)
                    report["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, report)
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if len(parts) >= 6 and parts[:3] == ["api", "v1", "devices"] and parts[4:6] == ["interfaces", "counters"]:
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    device_id = parts[3]
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    samples = payload.get("samples", [])
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    res = store.ingest_interface_counters(tenant, device_id, samples)
                    return self.reply(200, {"tenant": tenant, "device_id": device_id, "ingested": res, "mode": "fixture" if fixture else "authenticated"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/fault-localization/analyze":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    res = store.run_fault_localization(
                        tenant=tenant,
                        incident_id=payload.get("incident_id"),
                        custom_paths=payload.get("paths") or payload.get("custom_paths"),
                    )
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, res)
                except ValueError as e:
                    return self.reply(409, {"error": str(e)[:120]})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/platform/resilience/verify":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    res = store.run_restoration_test(tenant)
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, res)
                except ValueError as e:
                    return self.reply(409, {"error": str(e)[:120]})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/diagnostics":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                if auth.get("role") not in ("operator", "admin"):
                    return self.reply(403, {"error": "diagnostic_operator_role_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = auth["tenant"]
                    res = store.execute_diagnostic(
                        tenant,
                        payload,
                        actor_id=auth.get("user") or auth.get("actor_id") or "operator",
                        actor_role=auth.get("role", "operator"),
                    )
                    res["mode"] = "fixture" if fixture else "authenticated"
                    return self.reply(200, res)
                except PermissionError as e:
                    return self.reply(403, {"error": str(e)})
                except ValueError as e:
                    err = str(e)
                    if "rate_limited" in err:
                        return self.reply(429, {"error": err})
                    return self.reply(400, {"error": err})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/incidents/acknowledge":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    inc_id = payload.get("incident_id")
                    by = payload.get("acknowledged_by", "operator")
                    notes = payload.get("notes", "")
                    tenant = payload.get("tenant", "default")
                    if not inc_id:
                        return self.reply(400, {"error": "incident_id required"})
                    res = store.acknowledge_incident_with_audit(tenant, inc_id, by, notes=notes)
                    return self.reply(200, res)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/incidents/resolve":
                auth = {"tenant": "fixture", "role": "operator"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    inc_id = payload.get("incident_id")
                    if not inc_id:
                        return self.reply(400, {"error": "incident_id required"})
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    actor = payload.get("resolved_by", "operator")
                    notes = payload.get("notes", "")
                    return self.reply(200, store.resolve_incident_with_audit(tenant, inc_id, actor, notes=notes))
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/email/routing":
                auth = {"tenant": "fixture", "role": "admin"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    group_id = payload.get("group_id")
                    if not group_id:
                        return self.reply(400, {"error": "group_id required"})
                    email_svc = store.get_email_service()
                    updated = email_svc.configure_recipient_group(
                        group_id,
                        primary_recipients=payload.get("primary_recipients", []),
                        secondary_recipients=payload.get("secondary_recipients", []),
                        escalation_contacts=payload.get("escalation_contacts", []),
                        cc_recipients=payload.get("cc_recipients", []),
                        verified=bool(payload.get("verified", True)),
                        require_non_empty=bool(payload.get("require_non_empty", True)),
                    )
                    return self.reply(200, {"group": updated})
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/email/test":
                auth = {"tenant": "fixture", "role": "admin"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    recipient = payload.get("recipient", "")
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    email_svc = store.get_email_service()
                    res = email_svc.send_test_email(
                        tenant=tenant,
                        recipient=recipient,
                        actor=payload.get("actor", "operator"),
                        force_preview_only=bool(payload.get("preview_only", False)),
                    )
                    return self.reply(200, res)
                except ValueError as e:
                    return self.reply(400, {"error": str(e)})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/email/dispatch":
                auth = {"tenant": "fixture", "role": "admin"} if fixture else store.authenticate(self.token(), operator=True)
                if not auth:
                    return self.reply(401, {"error": "operator_authentication_required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    tenant = (payload.get("tenant") if fixture else None) or auth["tenant"]
                    email_svc = store.get_email_service()
                    res = email_svc.retry_due_notifications(tenant=tenant)
                    return self.reply(200, res)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/alerts/watchdog/pulse":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    wd = store.get_alert_watchdog()
                    res = wd.record_pulse(source=payload.get("source", "alertmanager"), details=payload)
                    return self.reply(200, res)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/inventory/reconcile":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    inv = store.get_canonical_inventory()
                    res = inv.reconcile_device(
                        name=payload["name"],
                        source_system=payload.get("source_system", "api"),
                        source_id=payload.get("source_id", payload["name"]),
                        management_ip=payload.get("management_ip"),
                        mac_address=payload.get("mac_address"),
                        serial_number=payload.get("serial_number"),
                        vendor=payload.get("vendor"),
                        model=payload.get("model"),
                        device_type=payload.get("device_type", "switch"),
                        environment=payload.get("environment", "production"),
                        authoritative_source=payload.get("authoritative_source", "zabbix"),
                        trust_score=float(payload.get("trust_score", 1.0)),
                    )
                    return self.reply(200, res)
                except KeyError as e:
                    return self.reply(400, {"error": f"missing_field_{e}"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/telemetry/ingest":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    norm = store.get_telemetry_normalizer()
                    res = norm.normalize_and_ingest(
                        source_system=payload.get("source_system", "api"),
                        source_id=payload.get("source_id", "default"),
                        entity_id=payload["entity_id"],
                        domain=payload.get("domain", "network"),
                        severity=payload.get("severity", "info"),
                        event_type=payload.get("event_type", "generic_metric"),
                        message=payload.get("message", ""),
                        event_timestamp=payload.get("event_timestamp"),
                        attributes=payload.get("attributes"),
                    )
                    return self.reply(200, res)
                except KeyError as e:
                    return self.reply(400, {"error": f"missing_field_{e}"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/auth/login":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    username = payload.get("username")
                    password = payload.get("password")
                    if not username or not password:
                        return self.reply(400, {"error": "username_and_password_required"})
                    sec = store.get_security_manager()
                    auth_res = sec.authenticate_user(username, password)
                    if auth_res:
                        aud = store.get_security_audit_logger()
                        aud.log_event(
                            actor_id=auth_res["user_id"],
                            actor_role=auth_res["role"],
                            action="user_login",
                            resource_type="auth_session",
                            status="success",
                            client_ip=self.client_address[0] if hasattr(self, "client_address") else "127.0.0.1",
                        )
                        return self.reply(200, auth_res)
                    else:
                        aud = store.get_security_audit_logger()
                        aud.log_event(
                            actor_id=username,
                            actor_role="unknown",
                            action="user_login",
                            resource_type="auth_session",
                            status="denied",
                            client_ip=self.client_address[0] if hasattr(self, "client_address") else "127.0.0.1",
                        )
                        return self.reply(401, {"error": "invalid_credentials"})
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/ai/grounded-investigate":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    inc_id = payload.get("incident_id")
                    hyp = payload.get("hypothesis", "")
                    cited = payload.get("cited_evidence", [])
                    if not inc_id or not hyp:
                        return self.reply(400, {"error": "incident_id_and_hypothesis_required"})
                    ai = store.get_grounded_ai_investigator()
                    contract = ai.generate_grounded_investigation(
                        incident_id=inc_id,
                        hypothesis=hyp,
                        cited_evidence=cited,
                        model_name=payload.get("model_name", "nawari-grounded-deterministic-v1"),
                    )
                    return self.reply(200, contract)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/dr/backup":
                try:
                    dr = store.get_disaster_recovery_manager()
                    snap = dr.create_snapshot_backup()
                    return self.reply(200, snap)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/dr/restore-exercise":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if length > 0 else {}
                    dr = store.get_disaster_recovery_manager()
                    res = dr.verify_restoration_exercise(backup_file=payload.get("backup_file"))
                    return self.reply(200, res)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if parsed.path == "/api/v1/telemetry/lifecycle/prune":
                try:
                    ret = store.get_telemetry_lifecycle()
                    res = ret.prune_expired_telemetry()
                    return self.reply(200, res)
                except Exception as e:
                    return self.reply(500, {"error": str(e)})

            if self.path != "/api/v1/evidence":
                return self.reply(404, {"error": "unknown_resource"})
            token = self.token()
            if not store.authenticate(token):
                return self.reply(401, {"error": "enrollment_authentication_required"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if self.headers.get("Transfer-Encoding") or not 0 < length <= 262144:
                    return self.reply(413, {"error": "batch_size_limit"})
                batch = json.loads(self.rfile.read(length))
                if not isinstance(batch, list) or not 1 <= len(batch) <= 32:
                    return self.reply(400, {"error": "invalid_batch"})
                results = [store.ingest(token, record) for record in batch]
                return self.reply(200, {"results": results})
            except (ValueError, TypeError, UnicodeError):
                return self.reply(400, {"error": "invalid_json"})
            except Exception:
                # A failed or ambiguous commit must be retried using the original IDs.
                return self.reply(503, {"error": "durable_acceptance_unavailable"})

    return ThreadingHTTPServer((host, port), Handler)
