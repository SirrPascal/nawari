import io
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from nawari.assurance import iso
from nawari.microsoft_graph import CALLS, HEALTH, GraphClient, TeamsCollector, enqueue_notifications, teams_summary
from nawari.server import make_server
from nawari.store import Store


DIRECTORY = "7abd3149-c55a-4a69-9421-8c508c6f0ad3"
CALL_ID = "f5ba0f66-409c-4af4-a6fa-0fc63150ddc1"
SUBSCRIPTION_ID = "35aa79e4-25de-464c-a2c8-033147a50dd1"


@pytest.fixture
def store(tmp_path):
    return Store(os.environ.get("NAWARI_ASSURANCE_TEST_DB", str(tmp_path / "assurance.db")))


def register(store, tenant):
    store.create_service(tenant, "booking", "Booking", "internal", "tier_1", "", "https://booking.invalid/")
    store.assurance.register(tenant, "booking", {
        "owner": "business-it", "environment": "fixture",
        "slo": {"success_pct": 95, "p95_ms": 200, "window_seconds": 3600, "max_age_seconds": 600,
                "minimum_samples": 2},
    })


def test_service_measurements_shadow_and_recovery(store):
    tenant = "assurance-service-test"
    register(store, tenant)
    now = store.clock()
    assert store.assurance.services(tenant)["services"][0]["measurements"]["rum"]["state"] == "insufficient_data"
    bad = [{"id": f"invoke-{idx}", "observed_at": iso(now - 100), "succeeded": False, "duration_ms": 500}
           for idx in range(2)]
    store.assurance.observe(tenant, "booking", "rum", bad)
    store.assurance.observe(tenant, "booking", "rum", bad)
    measurement = store.assurance.services(tenant)["services"][0]["measurements"]["rum"]
    assert measurement["samples"] == 2
    assert measurement["state"] == "breached"
    store.assurance.evaluate(tenant)
    with store.db.transaction() as session:
        assert session.one("SELECT entity_type FROM active_alerts WHERE tenant=?", (tenant,))["entity_type"] == "service"
        assert session.one("SELECT COUNT(*) AS n FROM notification_outbox WHERE tenant=? AND state='pending'",
                           (tenant,))["n"] == 0
        session.execute("UPDATE assurance_observations SET observed_at=? WHERE tenant=?", (now - 3700, tenant))
    good = [{"id": f"good-{idx}", "observed_at": iso(now - 1), "succeeded": True, "duration_ms": 70}
            for idx in range(2)]
    store.assurance.observe(tenant, "booking", "rum", good)
    store.assurance.evaluate(tenant)
    assert store.list_active_alerts(tenant) == []


def test_otlp_import_selects_explicit_service_and_transaction_outcome(store):
    tenant = "assurance-otlp-test"
    register(store, tenant)
    end = int((store.clock() - 1) * 1e9)
    span = {"traceId": "c" * 32, "spanId": "d" * 16, "startTimeUnixNano": str(end - 37_000_000),
            "endTimeUnixNano": str(end), "attributes": [
                {"key": "nawari.transaction.success", "value": {"boolValue": True}},
            ]}
    resources = [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": name}}]},
                  "scopeSpans": [{"spans": [span, {**span, "attributes": []}]}]}
                 for name in ("booking", "unrelated")]
    assert store.assurance.import_otlp(tenant, "booking", {"resourceSpans": resources}) == 1
    metric = store.assurance.services(tenant)["services"][0]["measurements"]["opentelemetry"]
    assert metric["samples"] == 1
    assert metric["p95_ms"] == 37
    assert metric["state"] == "insufficient_data"


class FixtureGraph:
    directory = DIRECTORY
    version = 2
    issue_open = True

    def __init__(self, now):
        self.now = now

    def collection(self, path):
        if path == HEALTH + "/healthOverviews":
            return iter([{"id": "teams", "service": "Microsoft Teams", "status": "serviceDegradation"}])
        if path.startswith(HEALTH + "/issues"):
            return iter([{"id": "issue-1", "service": "Microsoft Teams", "status": "investigating",
                          "isResolved": False, "startDateTime": iso(self.now - 500)}] if self.issue_open else [])
        if "getDirectRoutingCalls" in path:
            return iter([{"id": "routing-1", "startDateTime": iso(self.now - 180),
                          "trunkFullyQualifiedDomainName": "voice.private.invalid", "successfulCall": False,
                          "finalSipCode": 503, "callerNumber": "+123456789", "userDisplayName": "Private Name"}])
        assert path.startswith(CALLS + "?")
        return iter([{"id": CALL_ID}])

    def call(self, record_id):
        assert record_id == CALL_ID
        return {"id": record_id, "version": self.version, "startDateTime": iso(self.now - 300),
                "endDateTime": iso(self.now - 240), "modalities": ["audio"], "participants": ["private@invalid"],
                "sessions": [{"segments": [{"media": [{"callerNetwork": {"ipAddress": "10.1.2.3"}, "streams": [
                    {"streamDirection": "callerToCallee", "audioCodec": "opus", "averagePacketLossRate": 0.03,
                     "averageJitter": "PT0.012S", "averageRoundTripTime": "PT0.1S"},
                    {"streamDirection": "calleeToCaller", "averagePacketLossRate": 0},
                ]}]}]}]}

    def request(self, path, method, payload):
        assert method == "POST"
        assert path == "/v1.0/subscriptions"
        assert payload["changeType"] == "updated"
        return {"id": SUBSCRIPTION_ID, "expirationDateTime": payload["expirationDateTime"]}


def test_graph_sync_pagination_contract_privacy_and_tenant_scope(store):
    graph = FixtureGraph(store.clock())
    tenant = "assurance-teams-test"
    store.create_site(tenant, "nairobi", "Nairobi fixture")
    collector = TeamsCollector(store, tenant, graph, b"p" * 32, sbc_map={"voice.private.invalid": "sbc-nairobi"},
                               site_prefixes={"10.1.0.0/16": "nairobi"})
    assert collector.collect("call") == 1
    graph.version = 1
    collector.collect("call")
    collector.collect("health")
    snapshot = teams_summary(store, tenant)
    assert snapshot["issues"][0]["status"] == "investigating"
    assert snapshot["calls"][0]["overlapping_active_cloud_issues"] == 1
    assert snapshot["calls_by_mapped_site"] == {"nairobi": 1}
    graph.issue_open = False
    collector.collect("health")
    collector.collect("direct_routing")
    data = teams_summary(store, tenant)
    assert data["issues"] == []
    assert data["completed_call_count"] == 1
    assert data["calls"][0]["metrics"]["loss_pct"] == {"p95": 3.0, "streams": 2}
    assert data["calls"][0]["metrics"]["jitter_ms"] == {"p95": 12.0, "streams": 1}
    assert data["direct_routing"][0]["sbc"] == "sbc-nairobi"
    assert teams_summary(store, "other-tenant")["calls"] == []
    with store.db.transaction() as session:
        records = session.all("SELECT * FROM teams_assurance_records WHERE tenant=?", (tenant,))
    assert next(row for row in records if row["kind"] == "call")["version"] == 2
    for secret in (CALL_ID, "private@invalid", "10.1.2.3", "Private Name", "+123456789", "voice.private.invalid"):
        assert secret not in json.dumps(records)


def test_teams_quality_shadow_alert_uses_aggregate_evidence(store):
    tenant = "assurance-teams-alert-test"
    graph = FixtureGraph(store.clock())
    graph.directory = "da10c00b-5429-4391-a24c-c9c94ea3b9d5"
    register(store, tenant)
    TeamsCollector(store, tenant, graph, b"r" * 32).collect("call")

    store.assurance.evaluate(tenant, "booking", loss_pct=2, minimum_streams=2)
    store.assurance.evaluate(tenant, "booking", loss_pct=2, minimum_streams=2)
    alerts = store.list_active_alerts(tenant)
    assert len(alerts) == 1
    assert alerts[0]["entity_type"] == "service"
    records = store.list_alert_source_events(tenant)
    assert records[0]["is_shadow"]
    payload = json.loads(records[0]["raw_payload_json"])
    assert payload["details"]["breaches"] == 1
    assert payload["details"]["eligible_calls"] == 1
    assert "record_id" not in payload["details"]
    assert CALL_ID not in json.dumps(records)


def test_graph_notifications_retry_and_queue_dedup(store):
    tenant = "assurance-notification-test"
    graph = FixtureGraph(store.clock())
    graph.directory = "2f8344a0-8295-4668-aaf8-37418bb22d01"
    collector = TeamsCollector(store, tenant, graph, b"q" * 32)
    state = "a" * 32
    expiry = collector.subscription("https://webhook.invalid/notifications", state)
    assert collector.subscription("https://webhook.invalid/notifications", state) == expiry
    notice = {"resource": f"communications/callRecords/{CALL_ID}", "tenantId": graph.directory,
              "subscriptionId": SUBSCRIPTION_ID, "clientState": state}
    with pytest.raises(ValueError, match="unverified_notification"):
        enqueue_notifications(store, tenant, state, [{**notice, "tenantId": DIRECTORY}])
    enqueue_notifications(store, tenant, state, [notice, notice])
    with store.db.transaction() as session:
        assert len(session.all("SELECT * FROM teams_assurance_queue WHERE tenant=?", (tenant,))) == 1
    collector.collect("call")
    with store.db.transaction() as session:
        assert session.all("SELECT * FROM teams_assurance_queue WHERE tenant=?", (tenant,)) == []


def test_graph_client_retries_and_refuses_foreign_pagination():
    class FixtureOpener:
        def __init__(self):
            self.requests = []

        def open(self, request, timeout):
            self.requests.append(request)
            if len(self.requests) == 1:
                return io.BytesIO(b'{"access_token":"test-token","expires_in":3600}')
            if len(self.requests) == 2:
                raise HTTPError(request.full_url, 429, "", {"Retry-After": "1"}, None)
            if len(self.requests) == 3:
                return io.BytesIO(b'{"value":[{"id":1}],"@odata.nextLink":"https://graph.microsoft.com/v1.0/next"}')
            return io.BytesIO(b'{"value":[{"id":2}]}')

    opener = FixtureOpener()
    delays = []
    graph = GraphClient(DIRECTORY, CALL_ID, "test-secret", opener=opener, sleep=delays.append)
    assert list(graph.collection(CALLS)) == [{"id": 1}, {"id": 2}]
    assert delays == [1]
    assert opener.requests[-1].get_header("Authorization") == "Bearer test-token"
    with pytest.raises(ValueError, match="untrusted_graph_url"):
        graph.get("https://unexpected.invalid/v1.0/next")
    assert len(opener.requests) == 4


def test_assurance_api_uses_operator_tenant(store):
    register(store, "assurance-api-test")
    token = "local-testing-token-for-assurance-api"
    store.operator(token, "assurance-api-test")
    server = make_server(store, port=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/v1/assurance/services?tenant=other"
    try:
        with pytest.raises(HTTPError) as denied:
            urlopen(url)
        assert denied.value.code == 401
        with urlopen(Request(url, headers={"Authorization": f"Bearer {token}"})) as response:
            assert json.load(response)["services"][0]["service_id"] == "booking"
        assert store.list_services("empty-authenticated-tenant") == []
        assert store.get_service("empty-authenticated-tenant", "svc-erp") is None
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def test_browser_execution_requires_external_binding(store):
    store.create_synthetic_test('browser-owner', 'Booking entry','browser','https://booking.invalid',test_id='booking-entry')
    with pytest.raises(ValueError,match='external_execution_binding'):
        store.execute_synthetic_test('browser-owner','booking-entry')
