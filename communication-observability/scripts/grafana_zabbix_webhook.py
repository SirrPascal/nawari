#!/usr/bin/env python3
"""TLS webhook ingress and Zabbix history worker for approved Grafana streams."""

import hmac
import json
import os
import socket
from threading import BoundedSemaphore
import ssl
import stat
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread, Timer
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from grafana_zabbix_sync import IncidentSync, Route, ZabbixHistoryPusher


MAX_BODY = 64 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_private_value(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode) or mode & 0o077:
            raise ValueError("Unsafe private configuration file")
        with os.fdopen(fd, encoding="utf-8", closefd=False) as stream:
            value = stream.read(8193).strip()
    finally:
        os.close(fd)
    if not value or len(value) > 8192:
        raise ValueError("Invalid private configuration value")
    return value


class ZabbixAPI:
    def __init__(self, url, token):
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.query
            or not parsed.path.endswith("/api_jsonrpc.php")
        ):
            raise ValueError("Zabbix API requires a trusted HTTPS URL")
        self.url = url
        self.token = token
        self.opener = build_opener(NoRedirect())

    def call(self, method, params):
        body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode()
        request = Request(
            self.url,
            body,
            {
                "Content-Type": "application/json-rpc",
                "Authorization": "Bearer " + self.token,
            },
        )
        with self.opener.open(request, timeout=10) as response:
            result = json.load(response)
        if "error" in result:
            raise RuntimeError("Zabbix API rejected history submission")
        return result["result"]


def build_handler(sync, token):
    expected_authorization = ("Bearer " + token).encode("ascii")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format, *args):
            pass

        def reply(self, status, payload):
            encoded = json.dumps(payload, separators=(",", ":")).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_POST(self):
            if self.path != "/grafana/alerts":
                self.reply(404, {"outcome": "not_found"})
                return
            try:
                supplied = self.headers.get("Authorization", "").encode("ascii")
            except UnicodeEncodeError:
                supplied = b""
            if not hmac.compare_digest(supplied, expected_authorization):
                self.reply(401, {"outcome": "unauthorized"})
                return
            if self.headers.get_content_type() != "application/json":
                self.reply(415, {"outcome": "unsupported_media_type"})
                return
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if len(lengths) != 1 or self.headers.get("Transfer-Encoding"):
                    raise ValueError
                length = int(lengths[0])
                if length < 1 or length > MAX_BODY:
                    raise ValueError
                body = self.rfile.read(length)
                if len(body) != length:
                    raise ValueError
                payload = json.loads(body)
            except (ValueError, UnicodeDecodeError, TimeoutError):
                self.reply(400, {"outcome": "invalid_payload"})
                return
            try:
                result = sync.ingest(payload)
            except ValueError:
                self.reply(422, {"outcome": "unapproved_alert"})
                return
            except Exception:
                self.reply(503, {"outcome": "state_unavailable"})
                return
            self.reply(202, result)

    return Handler


class BoundedTLSServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, handler, context, max_connections=16, request_deadline=15):
        self.context = context
        self.slots = BoundedSemaphore(max_connections)
        self.request_deadline = request_deadline
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        secure = None
        connection = [request]

        def expire_connection():
            try:
                connection[0].shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        deadline = Timer(self.request_deadline, expire_connection)
        deadline.daemon = True
        deadline.start()
        try:
            request.settimeout(5)
            secure = self.context.wrap_socket(
                request, server_side=True, do_handshake_on_connect=False
            )
            connection[0] = secure
            secure.settimeout(5)
            secure.do_handshake()
            self.finish_request(secure, client_address)
            self.shutdown_request(secure)
        except (OSError, ssl.SSLError, TimeoutError):
            self.shutdown_request(secure or request)
        finally:
            deadline.cancel()
            self.slots.release()


def main():
    os.umask(0o077)
    config = json.loads(Path(os.environ["NAWARI_GRAFANA_SYNC_CONFIG_FILE"]).read_text())
    sync = IncidentSync(
        os.environ["NAWARI_GRAFANA_SYNC_STATE_FILE"],
        config["environment"],
        [Route(**item) for item in config["routes"]],
    )
    token = read_private_value(os.environ["NAWARI_GRAFANA_WEBHOOK_TOKEN_FILE"])
    if len(token) < 32 or not token.isascii():
        raise ValueError("Webhook token must be at least 32 ASCII characters")
    api = ZabbixAPI(
        os.environ["NAWARI_ZABBIX_API_URL"],
        read_private_value(os.environ["NAWARI_ZABBIX_API_TOKEN_FILE"]),
    )
    pusher = ZabbixHistoryPusher(api)

    def worker():
        while True:
            try:
                sync.drain(pusher)
            except Exception as exc:
                print("sync_worker_error=" + type(exc).__name__, flush=True)
            time.sleep(2)

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(
        os.environ["NAWARI_GRAFANA_SYNC_TLS_CERT"], os.environ["NAWARI_GRAFANA_SYNC_TLS_KEY"]
    )
    server = BoundedTLSServer(("0.0.0.0", 8443), build_handler(sync, token), context)
    Thread(target=worker, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
