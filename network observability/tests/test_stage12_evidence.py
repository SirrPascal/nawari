import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from nawari.otel_engine import OpenTelemetryPipeline
from nawari.server import make_server
from nawari.store import Store


@contextmanager
def running(server):
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def test_loki_preserves_late_and_future_source_time_without_identifier_labels(monkeypatch):
    submitted = []

    class Capture(BaseHTTPRequestHandler):
        def do_POST(self):
            submitted.append(json.loads(
                self.rfile.read(int(self.headers["Content-Length"]))
            ))
            self.send_response(204)
            self.end_headers()

    with running(ThreadingHTTPServer(("127.0.0.1", 0), Capture)) as destination:
        pipeline = OpenTelemetryPipeline()
        monkeypatch.setattr(pipeline, "loki_base", destination)
        source_times = [10**18, 10**17, 10**19, None]
        with ThreadPoolExecutor(4) as pool:
            outcomes = list(pool.map(lambda stamp: pipeline.emit_structured_log(
                "fixture", "runner", "info", "probe result", {"test_id": f"test-{stamp}"}, stamp,
            ), source_times))
    assert all(outcomes)
    streams = [entry["streams"][0] for entry in submitted]
    assert all(entry["stream"] == {"tenant": "fixture", "service": "runner", "severity": "info"} for entry in streams)
    for entry in streams:
        transport, line = entry["values"][0]
        record = json.loads(line)
        stamp = record["test_id"].removeprefix("test-")
        assert record["source_timestamp_ns"] == (None if stamp == "None" else stamp)
        assert transport == record["transport_timestamp_ns"]
        assert record["transport_timestamp_basis"] == "producer_submission_time"


def test_chronology_quarantine_and_environment_isolation(tmp_path):
    now = 1_800_000_000
    store = Store(str(tmp_path / "alerts.db"), clock=lambda: now)
    alert = {"source": "zabbix", "source_event_id": "sample", "entity_id": "switch",
             "observed_at": "2027-01-15T11:00:00+03:00"}
    first = store.ingest_alert("fixture", alert | {"observed_at": now - 90})
    assert store.ingest_alert("fixture", alert | {"observed_at": now + 301})["timestamp_quality"] == "future_skew"
    assert store.ingest_alert("fixture", alert | {"observed_at": "bad"})["timestamp_quality"] == "invalid"
    assert store.ingest_alert("fixture", alert | {"status": "resolved", "observed_at": None})["timestamp_quality"] == "missing"
    assert store.ingest_alert("fixture", alert | {"status": "resolved", "observed_at": now - 100})["status"] == "resolved_unmatched"
    lab = store.ingest_alert("fixture", alert | {"environment": "synthetic_lab", "observed_at": now - 89})
    assert lab["incident_id"] != first["incident_id"]
    assert len(store.list_active_alerts("fixture")) == 2
    with store.db.transaction() as session:
        assert len(session.all("SELECT * FROM alert_time_quarantine")) == 3


def test_submission_and_authenticated_receipt_are_distinct_after_restart(tmp_path, monkeypatch):
    db = str(tmp_path / "alerts.db")
    store = Store(db)
    captured = []

    class Alertmanager(BaseHTTPRequestHandler):
        def do_POST(self):
            captured.extend(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

    store.ingest_alert("fixture", {"source": "zabbix", "source_event_id": "sample", "entity_id": "switch"})
    with running(ThreadingHTTPServer(("127.0.0.1", 0), Alertmanager)) as destination:
        with ThreadPoolExecutor(2) as pool:
            result = list(pool.map(lambda _: store.dispatch_notification_outbox(
                "fixture", alertmanager_url=destination,
            ), range(2)))
        assert sum(item["dispatched"] for item in result) == 1
        assert len(captured) == 1
    reopened = Store(db)
    assert reopened.list_notification_outbox("fixture")[0]["delivery_state"] == "alertmanager_accepted"
    captured[0]["status"] = "firing"
    payload = json.dumps({"receiver": "shadow_sink", "status": "firing", "alerts": captured}).encode()
    monkeypatch.setenv("NAWARI_SHADOW_RECEIVER_TOKEN", "fixture-only-token")
    with running(make_server(reopened, port=0, fixture=True)) as api:
        def post(headers):
            return urlopen(Request(api + "/api/v1/alerts/shadow-sink", data=payload, headers=headers), timeout=3)

        with pytest.raises(HTTPError, match="401"):
            post({"User-Agent": "Alertmanager"})
        for _ in range(2):
            with post({"Authorization": "Bearer fixture-only-token"}) as reply:
                assert reply.status == 200
    assert reopened.list_notification_outbox("fixture")[0]["delivery_state"] == "receipt_verified"
    with reopened.db.transaction() as session:
        assert len(session.all("SELECT * FROM verified_shadow_receipts")) == 1
        assert all("fixture-only-token" not in row["raw_headers_json"]
                   for row in session.all("SELECT * FROM shadow_delivery_receipts"))


def test_failed_submission_retries_after_lease_and_survives_reopen(tmp_path):
    now = [1_800_000_000]
    db = str(tmp_path / "alerts.db")
    store = Store(db, clock=lambda: now[0])
    store.ingest_alert("fixture", {"source": "fixture", "source_event_id": "retry-me"})
    responses = [503, 204]

    class Alertmanager(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(responses.pop(0))
            self.end_headers()

    with running(ThreadingHTTPServer(("127.0.0.1", 0), Alertmanager)) as destination:
        assert store.dispatch_notification_outbox("fixture", alertmanager_url=destination)["failed"] == 1
        assert store.list_notification_outbox("fixture")[0]["delivery_state"] == "awaiting_retry"
        reopened = Store(db, clock=lambda: now[0])
        assert reopened.dispatch_notification_outbox("fixture", alertmanager_url=destination)["status"] == "idle"
        now[0] += 31
        assert reopened.dispatch_notification_outbox("fixture", alertmanager_url=destination)["dispatched"] == 1
        assert reopened.list_notification_outbox("fixture")[0]["delivery_state"] == "alertmanager_accepted"
    assert not responses


def test_isolated_alertmanager_firing_and_recovery(tmp_path, monkeypatch):
    import os
    import secrets
    import subprocess
    import time

    if os.environ.get("NAWARI_TEST_ISOLATED_ALERTMANAGER") != "1":
        pytest.skip("run with NAWARI_TEST_ISOLATED_ALERTMANAGER=1 and the cached Alertmanager image")

    secret = secrets.token_urlsafe(32)
    monkeypatch.setenv("NAWARI_SHADOW_RECEIVER_TOKEN", secret)
    path = str(tmp_path / "receipts.db")
    store = Store(path)
    server = make_server(store, port=0, fixture=True)
    config = tmp_path / "alertmanager.json"
    config.write_text(json.dumps({
        "route": {"receiver": "shadow_sink", "group_by": ["alert_key"],
                  "group_wait": "100ms", "group_interval": "200ms", "repeat_interval": "1h"},
        "receivers": [{"name": "shadow_sink", "webhook_configs": [{
            "url": f"http://host.docker.internal:{server.server_port}/api/v1/alerts/shadow-sink",
            "send_resolved": True,
            "http_config": {"follow_redirects": False, "authorization": {"type": "Bearer", "credentials": secret}},
        }]}],
    }))
    config.chmod(0o600)
    name = f"nawari-stage12-am-{secrets.token_hex(6)}"
    with running(server):
        try:
            subprocess.run([
                "docker", "run", "--pull", "never", "--rm", "-d", "--name", name, "-p", "127.0.0.1::9093",
                "--tmpfs", "/alertmanager:rw,mode=1777,size=32m", "-v", f"{config}:/etc/alertmanager/stage12.json:ro",
                "prom/alertmanager:v0.35.0", "--config.file=/etc/alertmanager/stage12.json", "--storage.path=/alertmanager",
            ], check=True, stdout=subprocess.DEVNULL)
            url = "http://" + subprocess.check_output(["docker", "port", name, "9093/tcp"], text=True).strip()
            for _ in range(50):
                try:
                    with urlopen(url + "/-/ready", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.2)
            else:
                pytest.fail("Isolated Alertmanager did not become ready")

            alert = {"source": "fixture", "source_event_id": "am-test",
                     "entity_id": "fixture-switch", "environment": "fixture"}
            for status in ("firing", "resolved"):
                event = store.ingest_alert("fixture", alert | {"status": status, "observed_at": time.time()})
                assert event["outbox_id"]
                assert store.dispatch_notification_outbox("fixture", alertmanager_url=url)["dispatched"] == 1
                for _ in range(100):
                    if any(item["notification_id"] == event["outbox_id"] and item["delivery_state"] == "receipt_verified"
                           for item in store.list_notification_outbox("fixture")):
                        break
                    time.sleep(0.2)
                else:
                    pytest.fail(f"Authenticated {status} receipt did not arrive")

            receipts = Store(path).list_shadow_receipts(tenant="fixture")
            assert {receipt["status"] for receipt in receipts} == {"firing", "resolved"}
            assert not store.list_shadow_receipts(tenant="other")
        finally:
            subprocess.run(["docker", "stop", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
