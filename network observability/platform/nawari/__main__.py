"""Local and container entry points. Secrets are read from private files."""

import argparse
import json
import os
from pathlib import Path
import ssl
import sys
import time
from threading import Event, Thread
import urllib.request

from .enterprise_synthetics import configure as configure_enterprise_synthetics
from .dem import NativeRUM
from .fixtures import seed
from .microsoft_endpoints import refresh as refresh_microsoft_endpoints
from .synthetic_runner import SyntheticScheduler
from .microsoft_graph import GraphClient, TeamsCollector
from .netdata import NetdataAdapter
from .server import make_server
from .store import Store


def publish_evidence_log(item, destination):
    if not destination:
        raise OSError("loki_unconfigured")
    if item["expires_at"] <= time.time():
        raise ValueError("expired")
    body = json.loads(item["body"])
    transport_ns = str(time.time_ns())
    event = json.dumps({
        "record_id": item["record_id"], "payload": body["payload"],
        "source_timestamp": body["observed_at"], "source_timestamp_quality": item["timestamp_quality"],
        "first_trusted_received_at": item["first_trusted_received_at"],
        "transport_timestamp_ns": transport_ns,
    }, separators=(",", ":"))
    payload = {"streams": [{"stream": {"source": "nawari", "tenant": item["tenant"]},
                            "values": [[transport_ns, event]]}]}
    request = urllib.request.Request(destination, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json", "X-Scope-OrgID": item["tenant"]})
    with urllib.request.urlopen(request, timeout=5) as response:
        if response.status != 204:
            raise OSError("loki_rejected")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["migrate", "fixture", "serve", "worker", "purge", "revoke", "provision", "operator", "operation", "discover-netdata",
                                           "assurance-register", "assurance-observe", "assurance-import-otlp", "assurance-evaluate",
                                           "teams-sync", "teams-subscribe", "synthetic-bootstrap", "synthetic-cycle", "microsoft-endpoints-refresh"])
    parser.add_argument("--database", default=os.environ.get("NAWARI_DATABASE", "runtime/nawari.db"))
    parser.add_argument("--directory", default="runtime")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18090)
    parser.add_argument("--endpoint-tls-port", type=int)
    parser.add_argument("--endpoint-tls-cert", type=Path)
    parser.add_argument("--endpoint-tls-key", type=Path)
    parser.add_argument("--fixture-mode", action="store_true")
    parser.add_argument("--tenant")
    parser.add_argument("--synthetic-tenant", help="Synchronize externally owned check history for this tenant")
    parser.add_argument("--role", choices=["reader", "operator", "admin"], default="reader")
    parser.add_argument("--enrollment")
    parser.add_argument("--asset")
    parser.add_argument("--site")
    parser.add_argument("--routing-domain")
    parser.add_argument("--token-file", type=Path)
    parser.add_argument("--definition", type=Path)
    parser.add_argument("--netdata-url", default=os.environ.get("NAWARI_NETDATA_URL"))
    parser.add_argument("--netdata-node-guid")
    parser.add_argument("--service")
    parser.add_argument("--source", choices=["opentelemetry", "rum"])
    parser.add_argument("--feed", choices=["call", "health", "direct_routing"])
    parser.add_argument("--lookback-hours", type=int, default=24)
    parser.add_argument("--teams-loss-pct", type=float)
    parser.add_argument("--teams-minimum-streams", type=int, default=5)
    parser.add_argument("--client-request-id")
    args = parser.parse_args()
    configured_database = bool(
        os.environ.get("NAWARI_DATABASE") or os.environ.get("NAWARI_DATABASE_FILE")
        or any(arg == "--database" or arg.startswith("--database=") for arg in sys.argv[1:])
    )
    if os.environ.get("NAWARI_DATABASE_FILE"):
        args.database = Path(os.environ["NAWARI_DATABASE_FILE"]).read_text().strip()
    if args.command in {"serve", "worker"} and not args.fixture_mode:
        if not configured_database or not str(args.database).startswith(("postgresql://", "postgres://")):
            parser.error("production serve/worker requires an explicit PostgreSQL database configuration")
    if (args.command.startswith("assurance-") or args.command.startswith("teams-")) and (
        not args.tenant or not configured_database
    ):
        parser.error("assurance commands require an explicit database and tenant")
    auto_migrate = args.command == "migrate" or os.environ.get("NAWARI_AUTO_MIGRATE", "1") == "1"
    store = Store(args.database, migrate=auto_migrate)
    if args.command == "migrate":
        print(json.dumps({"status": "migrated"}))
    elif args.command == "fixture":
        seed(store, args.directory)
        print("Created labeled fixture data and restricted local enrollment files.")
    elif args.command == "serve":
        adapter = NetdataAdapter(args.netdata_url) if args.netdata_url else None
        server = make_server(store, args.host, args.port, args.fixture_mode, netdata=adapter, dem=NativeRUM.configured())
        print(f"Nawari listening on {args.host}:{args.port}, fixture={args.fixture_mode}", flush=True)
        stop = Event()
        intake = intake_worker = None
        if args.endpoint_tls_port:
            if not args.endpoint_tls_cert or not args.endpoint_tls_key:
                parser.error("endpoint TLS intake requires a certificate and private key")
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.minimum_version = ssl.TLSVersion.TLSv1_2
            tls.load_cert_chain(args.endpoint_tls_cert, args.endpoint_tls_key)
            intake = make_server(store, "127.0.0.1", args.endpoint_tls_port, evidence_only=True)
            intake.socket = tls.wrap_socket(intake.socket, server_side=True, do_handshake_on_connect=False)
            intake_worker = Thread(target=intake.serve_forever, name="endpoint-tls-intake")
            intake_worker.start()
        worker = None
        if args.synthetic_tenant:
            from .contracts import identifier
            tenant = identifier(args.synthetic_tenant)
            if args.fixture_mode and tenant != "fixture":
                parser.error("fixture scheduler requires the fixture tenant")
            scheduler = SyntheticScheduler(store)
            worker = Thread(target=scheduler.serve, args=(tenant, stop), name="external-evidence-synchronizer")
            worker.start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            server.server_close()
            if intake:
                intake.shutdown()
                intake.server_close()
                intake_worker.join()
            if worker:
                worker.join()
    elif args.command == "purge":
        print(json.dumps(store.purge()))
    elif args.command == "revoke":
        store.revoke(args.tenant, args.enrollment)
    elif args.command == "provision":
        if not all([args.tenant, args.enrollment, args.asset, args.site, args.routing_domain, args.token_file]):
            parser.error("provision requires tenant, enrollment, asset, site, routing-domain and token-file")
        store.provision(args.tenant, args.enrollment, "nawari-plugin", args.enrollment,
                        args.asset, args.site, args.routing_domain, args.token_file.read_text().strip())
    elif args.command == "operator":
        if not args.tenant or not args.token_file:
            parser.error("operator requires tenant and token-file")
        store.operator(args.token_file.read_text().strip(), args.tenant, args.role)
    elif args.command == "operation":
        if not args.tenant or not args.definition:
            parser.error("operation requires tenant and definition")
        store.put_operation(args.tenant, json.loads(args.definition.read_text()))
    elif args.command == "discover-netdata":
        if not args.tenant or not args.asset or not args.netdata_url:
            parser.error("discover-netdata requires tenant, asset and netdata-url")
        result = store.refresh_metric_catalogue(
            args.tenant,
            args.asset,
            NetdataAdapter(args.netdata_url, node_guid=args.netdata_node_guid),
        )
        print(json.dumps(result))
    elif args.command.startswith("assurance-") or args.command.startswith("teams-"):
        if args.command == "assurance-register":
            if not args.service or not args.definition:
                parser.error("assurance-register requires an existing service and definition")
            store.assurance.register(args.tenant, args.service, json.loads(args.definition.read_text()))
            print(json.dumps({"status": "registered", "service_id": args.service}))
        elif args.command == "assurance-observe":
            if not args.service or not args.definition or not args.source:
                parser.error("assurance-observe requires service, source and observation file")
            store.assurance.observe(args.tenant, args.service, args.source, json.loads(args.definition.read_text()))
            print(json.dumps({"status": "recorded", "service_id": args.service}))
        elif args.command == "assurance-import-otlp":
            if not args.service or not args.definition:
                parser.error("assurance-import-otlp requires service and an OTLP JSON file")
            print(json.dumps({"records_processed": store.assurance.import_otlp(
                args.tenant, args.service, json.loads(args.definition.read_text()),
            )}))
        elif args.command == "assurance-evaluate":
            if args.service and args.teams_loss_pct is None:
                parser.error("Teams evaluation requires an explicit loss percentage")
            result = store.assurance.evaluate(args.tenant, args.service, loss_pct=args.teams_loss_pct,
                                              minimum_streams=args.teams_minimum_streams)
            print(json.dumps({"shadow_mode": True, "results": result}))
        else:
            def secret(env):
                return Path(os.environ[env]).read_text().strip()

            client = GraphClient(os.environ["NAWARI_GRAPH_DIRECTORY_ID"], os.environ["NAWARI_GRAPH_CLIENT_ID"],
                                 secret("NAWARI_GRAPH_CLIENT_SECRET_FILE"))
            config = json.loads(args.definition.read_text()) if args.definition else {}
            connector = TeamsCollector(store, args.tenant, client, secret("NAWARI_GRAPH_PSEUDONYM_KEY_FILE").encode(),
                                       site_prefixes=config.get("site_prefixes"), sbc_map=config.get("sbc_map"),
                                       retention_days=config.get("retention_days", 30))
            if args.command == "teams-subscribe":
                expiry = connector.subscription(os.environ["NAWARI_TEAMS_NOTIFICATION_URL"],
                                                 secret("NAWARI_TEAMS_CLIENT_STATE_FILE"))
                print(json.dumps({"status": "subscribed", "expires_at": expiry}))
            else:
                if not args.feed:
                    parser.error("teams-sync requires a feed")
                print(json.dumps({"feed": args.feed, "records_processed": connector.collect(args.feed, args.lookback_hours)}))
    elif args.command == "synthetic-bootstrap":
        if not args.tenant or not configured_database or args.fixture_mode:
            parser.error("synthetic-bootstrap requires an explicit development database and tenant")
        raise SystemExit("Configure synthetic checks in Zabbix. Import explicit source bindings.")
    elif args.command == "synthetic-cycle":
        if not args.tenant or not configured_database:
            parser.error("synthetic-cycle requires an explicit database and tenant")
        results = SyntheticScheduler(store).run_cycle(args.tenant)
        print(json.dumps(results))
    elif args.command == "microsoft-endpoints-refresh":
        if not configured_database or not args.client_request_id:
            parser.error("microsoft-endpoints-refresh requires an explicit database and client request ID")
        print(json.dumps(refresh_microsoft_endpoints(store, args.client_request_id)))
    elif args.command == "worker":
        def loki(item):
            publish_evidence_log(item, os.environ.get("NAWARI_LOKI_URL"))

        while True:
            if not store.process_one(loki):
                time.sleep(1)


if __name__ == "__main__":
    main()
