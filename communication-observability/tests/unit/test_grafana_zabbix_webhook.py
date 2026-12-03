"""Authenticated ingress for the allowlisted Grafana incident adapter."""

import http.client
import json
import socket
import ssl
import subprocess
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from grafana_zabbix_webhook import BoundedTLSServer, build_handler


def test_webhook_requires_bearer_token_and_only_persists_authorized_body():
    received = []

    class Sink:
        def ingest(self, payload):
            received.append(payload)
            return {"accepted": 1, "rejected": 0}

    server = ThreadingHTTPServer(("127.0.0.1", 0), build_handler(Sink(), "fixture-token"))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        body = json.dumps({"alerts": [{"status": "firing"}]})
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
        connection.request("POST", "/grafana/alerts", body, {"Content-Type": "application/json"})
        assert connection.getresponse().status == 401
        assert received == []
        connection.close()

        connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/grafana/alerts",
            body,
            {"Content-Type": "application/json", "Authorization": "Bearer fixture-token"},
        )
        response = connection.getresponse()
        assert response.status == 202
        assert json.loads(response.read()) == {"accepted": 1, "rejected": 0}
        assert received == [json.loads(body)]
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_stalled_tls_peer_does_not_block_valid_webhook(tmp_path):
    certificate = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(certificate),
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
        ],
        capture_output=True,
        check=True,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)

    class Sink:
        def ingest(self, _payload):
            return {"accepted": 1, "rejected": 0}

    server = BoundedTLSServer(
        ("127.0.0.1", 0), build_handler(Sink(), "fixture-token"), context, max_connections=2
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    stalled = socket.create_connection(("127.0.0.1", server.server_port))
    try:
        connection = http.client.HTTPSConnection(
            "127.0.0.1", server.server_port, context=ssl._create_unverified_context(), timeout=3
        )
        connection.request(
            "POST",
            "/grafana/alerts",
            json.dumps({"alerts": []}),
            {"Content-Type": "application/json", "Authorization": "Bearer fixture-token"},
        )
        assert connection.getresponse().status == 202
        connection.close()
    finally:
        stalled.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_absolute_deadline_releases_stalled_worker_slot(tmp_path):
    certificate = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(certificate),
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
        ],
        capture_output=True,
        check=True,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)

    class Sink:
        def ingest(self, _payload):
            return {"accepted": 1, "rejected": 0}

    server = BoundedTLSServer(
        ("127.0.0.1", 0),
        build_handler(Sink(), "fixture-token"),
        context,
        max_connections=1,
        request_deadline=0.2,
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    stalled = socket.create_connection(("127.0.0.1", server.server_port))
    try:
        import time

        time.sleep(0.4)
        connection = http.client.HTTPSConnection(
            "127.0.0.1", server.server_port, context=ssl._create_unverified_context(), timeout=3
        )
        connection.request(
            "POST",
            "/grafana/alerts",
            json.dumps({"alerts": []}),
            {"Content-Type": "application/json", "Authorization": "Bearer fixture-token"},
        )
        assert connection.getresponse().status == 202
        connection.close()
    finally:
        stalled.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
