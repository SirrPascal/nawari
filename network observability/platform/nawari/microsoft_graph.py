"""Microsoft Graph v1.0 collection with bounded reads and metadata-only retention."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import hmac
import ipaddress
import json
import re
import time
from typing import Dict, Any
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid4

from .assurance import iso, number, p95
from .contracts import identifier, timestamp

GRAPH = "https://graph.microsoft.com"
CALLS = "/v1.0/communications/callRecords"
HEALTH = "/v1.0/admin/serviceAnnouncement"
DURATION = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?")
ENUM = re.compile(r"[A-Za-z][A-Za-z0-9]{0,63}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GraphError(RuntimeError):
    def __init__(self, status):
        super().__init__(f"microsoft_graph_http_{status}")
        self.status = status


class GraphClient:
    def __init__(self, directory, client_id, secret, *, opener=None, sleep=time.sleep, clock=time.time):
        self.directory = str(UUID(directory))
        self.client_id = str(UUID(client_id))
        self.secret = secret
        self.opener = opener or build_opener(NoRedirect())
        self.clock = clock
        self.sleep = sleep
        self.token = ""
        self.expires = 0

    def _request(self, request):
        for attempt in range(4):
            try:
                with self.opener.open(request, timeout=15) as response:
                    raw = response.read(8 * 1024 * 1024 + 1)
                    if len(raw) > 8 * 1024 * 1024:
                        raise ValueError("graph_response_too_large")
                    result = json.loads(raw)
                    if not isinstance(result, dict):
                        raise ValueError("invalid_graph_response")
                    return result
            except HTTPError as error:
                status = error.code
                retry_after = error.headers.get("Retry-After")
                error.close()
                if status not in {429, 500, 502, 503, 504} or attempt == 3:
                    raise GraphError(status) from None
                delay = 2 ** attempt
                if retry_after:
                    try:
                        delay = float(retry_after) if retry_after.isdigit() else (
                            parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)
                        ).total_seconds()
                    except (ValueError, TypeError, OverflowError):
                        pass
                if delay > 60:
                    raise GraphError(status) from None
                self.sleep(max(0, delay))

    def _access_token(self):
        if self.clock() >= self.expires or not self.token:
            url = f"https://login.microsoftonline.com/{self.directory}/oauth2/v2.0/token"
            body = urlencode({"grant_type": "client_credentials", "client_id": self.client_id,
                              "client_secret": self.secret, "scope": GRAPH + "/.default"}).encode()
            result = self._request(Request(url, data=body))
            self.token = result["access_token"]
            self.expires = self.clock() + max(0, int(result["expires_in"]) - 60)
        return self.token

    def request(self, path, method="GET", payload=None):
        url = GRAPH + path if path.startswith("/") else path
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com" or not parsed.path.startswith("/v1.0/"):
            raise ValueError("untrusted_graph_url")
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode()
        return self._request(Request(url, data=data, headers=headers, method=method))

    def get(self, path):
        return self.request(path)

    def collection(self, path):
        seen = set()
        while path:
            if path in seen or len(seen) >= 1000:
                raise ValueError("graph_pagination_limit")
            seen.add(path)
            page = self.get(path)
            rows = page.get("value")
            if not isinstance(rows, list):
                raise ValueError("invalid_graph_collection")
            yield from rows
            path = page.get("@odata.nextLink") or page.get("sessions@odata.nextLink")

    def call(self, record_id):
        path = f"{CALLS}/{quote(record_id, safe='')}"
        record = self.get(path)
        if record.get("id") != record_id:
            raise ValueError("graph_call_identity_mismatch")
        record["sessions"] = list(self.collection(f"{path}/sessions?%24expand=segments"))
        for session in record["sessions"]:
            next_link = session.get("segments@odata.nextLink")
            if next_link:
                session["segments"] = [*(session.get("segments") or []), *self.collection(next_link)]
        return record


def metric(value, maximum, scale=1):
    try:
        return number(value, 0, maximum) * scale
    except ValueError:
        return None


def milliseconds(value):
    match = DURATION.fullmatch(value) if isinstance(value, str) and len(value) <= 48 else None
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds = (float(part or 0) for part in match.groups())
    return metric(hours * 3600 + minutes * 60 + seconds, 3600, 1000)


def enum(value):
    return value if isinstance(value, str) and ENUM.fullmatch(value) else None


class TeamsCollector:
    def __init__(self, store, tenant, client, key, *, site_prefixes=None, sbc_map=None, retention_days=30):
        self.db = store.db
        self.clock = store.clock
        self.tenant = identifier(tenant)
        self.client = client
        if len(key) < 32:
            raise ValueError("pseudonym_key_too_short")
        self.key = key
        self.prefixes = [(ipaddress.ip_network(prefix), identifier(site))
                         for prefix, site in (site_prefixes or {}).items()]
        self.sbcs = {hostname.lower().rstrip("."): identifier(alias)
                     for hostname, alias in (sbc_map or {}).items()}
        self.retention_days = number(retention_days, 1, 30)
        with self.db.transaction() as session:
            fingerprint = hashlib.sha256(key).hexdigest()
            session.execute("INSERT INTO teams_assurance_bindings VALUES (?,?,?) "
                            "ON CONFLICT (tenant) DO NOTHING", (tenant, self.client.directory, fingerprint))
            binding = session.one("SELECT * FROM teams_assurance_bindings WHERE tenant=?", (tenant,))
            if (binding["directory_id"], binding["key_fingerprint"]) != (self.client.directory, fingerprint):
                raise ValueError("teams_tenant_binding_mismatch")
            for site in {site for _, site in self.prefixes}:
                if not session.one("SELECT site_id FROM sites WHERE tenant=? AND site_id=?", (tenant, site)):
                    raise ValueError("unknown_site")

    def pseudonym(self, kind, value):
        if not isinstance(value, str) or not value or len(value) > 512:
            raise ValueError("invalid_graph_id")
        data = "\0".join((self.tenant, self.client.directory, kind, value)).encode()
        return hmac.new(self.key, data, hashlib.sha256).hexdigest()

    def _site(self, network):
        try:
            address = ipaddress.ip_address(network.get("ipAddress"))
        except ValueError:
            return None
        matches = [(prefix.prefixlen, site) for prefix, site in self.prefixes if address in prefix]
        if not matches:
            return None
        best = max(length for length, _ in matches)
        sites = {site for length, site in matches if length == best}
        return next(iter(sites)) if len(sites) == 1 else None

    def _endpoint_candidate(self, network, site, start):
        if not site:
            return False
        with self.db.transaction() as session:
            rows = session.all(
                "SELECT DISTINCT n.endpoint_id FROM endpoint_network_observations n JOIN endpoint_registry e "
                "ON n.tenant=e.tenant AND n.endpoint_id=e.endpoint_id WHERE n.tenant=? AND e.site_id=? "
                "AND n.ip_address=? AND n.observed_at<=? AND n.valid_until>=? LIMIT 2",
                (self.tenant, site, network.get("ipAddress"), start, start),
            )
        return len(rows) == 1

    def normalize_call(self, record):
        start, end = timestamp(record["startDateTime"]), timestamp(record["endDateTime"])
        if start > end:
            raise ValueError("invalid_call_interval")
        streams = []
        endpoint_candidate = False
        for session in record["sessions"]:
            for segment in session.get("segments") or []:
                for media in segment.get("media") or []:
                    networks = [media.get(role) or {} for role in ("callerNetwork", "calleeNetwork")]
                    mapped = [(network, self._site(network)) for network in networks]
                    sites = sorted({site for _, site in mapped if site})
                    if not endpoint_candidate:
                        endpoint_candidate = any(self._endpoint_candidate(network, site, start)
                                                 for network, site in mapped)
                    for stream in media.get("streams") or []:
                        streams.append({
                            "sites": sites, "direction": enum(stream.get("streamDirection")),
                            "audio_codec": enum(stream.get("audioCodec")),
                            "video_codec": enum(stream.get("videoCodec")),
                            "loss_pct": metric(stream.get("averagePacketLossRate"), 1, 100),
                            "jitter_ms": milliseconds(stream.get("averageJitter")),
                            "rtt_ms": milliseconds(stream.get("averageRoundTripTime")),
                            "audio_degradation": metric(stream.get("averageAudioDegradation"), 5),
                        })
        return {"started_at": start, "ended_at": end, "session_count": len(record["sessions"]),
                "modalities": sorted({name for value in (record.get("modalities") or []) if (name := enum(value))}),
                "streams": streams, "endpoint_candidate": endpoint_candidate}

    def _write(self, session, kind, source_id, version, observed_at, now, data):
        session.execute(
            "INSERT INTO teams_assurance_records VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT (tenant,kind,record_id) DO UPDATE SET version=excluded.version,"
            "observed_at=excluded.observed_at,collected_at=excluded.collected_at,evidence=excluded.evidence "
            "WHERE excluded.version>teams_assurance_records.version OR "
            "(excluded.version=teams_assurance_records.version AND "
            "excluded.collected_at>=teams_assurance_records.collected_at)",
            (self.tenant, kind, self.pseudonym(kind, source_id), version, observed_at, now, json.dumps(data)),
        )

    def _save(self, kind, source_id, version, observed_at, data):
        now = self.clock()
        if observed_at < now - self.retention_days * 86400:
            return
        if observed_at > now + 300:
            raise ValueError("future_graph_record")
        with self.db.transaction() as session:
            self._write(session, kind, source_id, version, observed_at, now, data)

    def _collect_call(self, record_id):
        try:
            record = self.client.call(record_id)
        except GraphError as error:
            if error.status == 410:
                return False
            raise
        evidence = self.normalize_call(record)
        version = record["version"]
        if type(version) is not int or not 1 <= version <= 2**63 - 1:
            raise ValueError("invalid_graph_record_version")
        self._save("call", record["id"], version, evidence["ended_at"], evidence)
        return True

    def _drain_queue(self):
        with self.db.transaction() as session:
            pending = session.all(
                "SELECT * FROM teams_assurance_queue WHERE tenant=? AND retry_at<=? ORDER BY retry_at LIMIT 200",
                (self.tenant, self.clock()),
            )
        for item in pending:
            try:
                self._collect_call(item["provider_id"])
            except GraphError as error:
                if error.status != 404:
                    raise
                with self.db.transaction() as session:
                    session.execute(
                        "UPDATE teams_assurance_queue SET retry_at=?,attempts=attempts+1 "
                        "WHERE tenant=? AND provider_id=? AND generation=?",
                        (self.clock() + 30 * 2 ** min(8, item["attempts"]), self.tenant,
                         item["provider_id"], item["generation"]),
                    )
                continue
            with self.db.transaction() as session:
                session.execute("DELETE FROM teams_assurance_queue WHERE tenant=? AND provider_id=? AND generation=?",
                                (self.tenant, item["provider_id"], item["generation"]))

    def subscription(self, url, client_state):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("invalid_notification_url")
        if not 32 <= len(client_state) <= 128:
            raise ValueError("invalid_client_state")
        configuration_digest = hashlib.sha256((url + "\0" + client_state).encode()).hexdigest()
        now = self.clock()
        expires = iso(now + 48 * 3600)
        with self.db.transaction() as session:
            current = session.one("SELECT * FROM teams_assurance_subscriptions WHERE tenant=?", (self.tenant,))
        if current and current["expires_at"] > now:
            if current["configuration_digest"] != configuration_digest:
                raise ValueError("existing_subscription_configuration_differs")
            if current["expires_at"] >= now + 12 * 3600:
                return current["expires_at"]
            try:
                data = self.client.request("/v1.0/subscriptions/" + quote(current["subscription_id"], safe=""),
                                           "PATCH", {"expirationDateTime": expires})
            except GraphError as error:
                if error.status != 404:
                    raise
                current = None
        else:
            current = None
        if not current:
            data = self.client.request("/v1.0/subscriptions", "POST", {
                "resource": "/communications/callRecords", "changeType": "updated", "notificationUrl": url,
                "expirationDateTime": expires, "clientState": client_state,
            })
        expiry = timestamp(data["expirationDateTime"])
        with self.db.transaction() as session:
            session.execute("INSERT INTO teams_assurance_subscriptions VALUES (?,?,?,?) ON CONFLICT (tenant) "
                            "DO UPDATE SET subscription_id=excluded.subscription_id,expires_at=excluded.expires_at,"
                            "configuration_digest=excluded.configuration_digest",
                            (self.tenant, str(UUID(data["id"])), expiry, configuration_digest))
        return expiry

    def _complete(self, feed, *, snapshot=None):
        now = self.clock() if snapshot is None else snapshot[0]
        with self.db.transaction() as session:
            session.execute("INSERT INTO teams_assurance_sync VALUES (?,?,?) ON CONFLICT (tenant,feed) "
                            "DO UPDATE SET last_success_at=excluded.last_success_at "
                            "WHERE excluded.last_success_at>teams_assurance_sync.last_success_at",
                            (self.tenant, feed, now))
            if snapshot is not None:
                for kind, source_id, evidence in snapshot[1]:
                    self._write(session, kind, source_id, 1, now, now, evidence)
            cutoff = now - self.retention_days * 86400
            session.execute("DELETE FROM teams_assurance_records WHERE tenant=? AND observed_at<?",
                            (self.tenant, cutoff))
            session.execute("DELETE FROM teams_assurance_queue WHERE tenant=? AND queued_at<?",
                            (self.tenant, cutoff))

    def collect(self, feed, lookback_hours=24):
        now = self.clock()
        start = iso(now - number(lookback_hours, 1, self.retention_days * 24) * 3600)
        count = 0
        if feed == "call":
            self._drain_queue()
            query = urlencode({"$filter": f"startDateTime ge {start}"})
            for summary in self.client.collection(f"{CALLS}?{query}"):
                try:
                    count += self._collect_call(summary["id"])
                except GraphError as error:
                    if error.status != 404:
                        raise
        elif feed == "health":
            snapshot = []
            for service in self.client.collection(HEALTH + "/healthOverviews"):
                if service.get("service", "").casefold() == "microsoft teams":
                    snapshot.append(("health", service["id"], {"status": enum(service.get("status"))}))
                    count += 1
            query = urlencode({"$filter": "isResolved eq false"})
            for issue in self.client.collection(f"{HEALTH}/issues?{query}"):
                if issue.get("service", "").casefold() == "microsoft teams" and issue.get("isResolved") is False:
                    snapshot.append(("issue", issue["id"], {"status": enum(issue.get("status")),
                                     "started_at": timestamp(issue["startDateTime"])}))
            self._complete(feed, snapshot=(now, snapshot))
            return count
        elif feed == "direct_routing":
            end = iso(now)
            path = f"{CALLS}/getDirectRoutingCalls(fromDateTime={start},toDateTime={end})"
            for row in self.client.collection(path):
                observed = timestamp(row.get("failureDateTime") or row["startDateTime"])
                hostname = row.get("trunkFullyQualifiedDomainName") or ""
                self._save("direct_routing", row["id"], 1, observed, {
                    "sbc": self.sbcs.get(hostname.lower().rstrip(".")),
                    "succeeded": row.get("successfulCall") if type(row.get("successfulCall")) is bool else None,
                    "sip_code": metric(row.get("finalSipCode"), 699),
                    "duration_seconds": metric(row.get("duration"), 86400),
                })
                count += 1
        else:
            raise ValueError("invalid_graph_feed")
        self._complete(feed)
        return count



def enqueue_notifications(store, tenant, client_state, notifications):
    if not isinstance(notifications, list) or not 1 <= len(notifications) <= 1000:
        raise ValueError("invalid_notifications")
    now = store.clock()
    with store.db.transaction() as session:
        subscription = session.one(
            "SELECT s.subscription_id,b.directory_id FROM teams_assurance_subscriptions s "
            "JOIN teams_assurance_bindings b ON s.tenant=b.tenant WHERE s.tenant=? AND s.expires_at>?",
            (tenant, now),
        )
        if not subscription:
            raise ValueError("subscription_unavailable")
        for item in notifications:
            state = item.get("clientState")
            if (not isinstance(state, str) or not hmac.compare_digest(state.encode(), client_state.encode())
                    or item.get("tenantId") != subscription["directory_id"]
                    or item.get("subscriptionId") != subscription["subscription_id"]):
                raise ValueError("unverified_notification")
            resource = item.get("resource") or ""
            match = re.fullmatch(r"/?communications/callRecords/([0-9A-Fa-f-]{36})", resource, re.IGNORECASE)
            if not match:
                raise ValueError("invalid_notification_resource")
            call_id = str(UUID(match[1]))
            session.execute(
                "INSERT INTO teams_assurance_queue (tenant,provider_id,generation,queued_at,retry_at) "
                "VALUES (?,?,?,?,?) ON CONFLICT (tenant,provider_id) DO UPDATE SET "
                "queued_at=excluded.queued_at,generation=excluded.generation,retry_at=excluded.retry_at,attempts=0",
                (tenant, call_id, uuid4().hex, now, now),
            )

def teams_summary(store, tenant, window_seconds=86400, *, include_all_calls=False):
    now = store.clock()
    with store.db.transaction() as session:
        sync = {row["feed"]: row["last_success_at"] for row in session.all(
            "SELECT feed,last_success_at FROM teams_assurance_sync WHERE tenant=?", (tenant,)
        )}
        rows = session.all("SELECT * FROM teams_assurance_records WHERE tenant=? AND observed_at>=? "
                           "AND observed_at<=? ORDER BY observed_at DESC,record_id",
                           (tenant, now - window_seconds, now))
    calls, health, issues, routes = [], [], [], []
    quality_alerts, silent_tests, network_readiness = [], [], []
    latest_health_sync = sync.get("health", 0)

    total_audio_streams = 0
    poor_audio_streams = 0
    poor_reasons = {"high_jitter": 0, "packet_loss": 0, "high_rtt": 0}
    site_poor_streams = {}

    for row in rows:
        data = json.loads(row["evidence"])
        data.update({"record_id": row["record_id"], "observed_at": row["observed_at"],
                     "collected_at": row["collected_at"]})
        kind = row["kind"]
        if kind == "call":
            streams = data.pop("streams")
            data["sites"] = sorted({site for stream in streams for site in stream["sites"]})
            data["stream_count"] = len(streams)
            data["metrics"] = {}
            for name in ("loss_pct", "jitter_ms", "rtt_ms", "audio_degradation"):
                values = [stream[name] for stream in streams if stream[name] is not None]
                data["metrics"][name] = {"p95": p95(values), "streams": len(values)}

            # This is a local threshold screen over covered Graph audio streams.
            for s in streams:
                jitter, loss, rtt = (s.get(key) for key in ("jitter_ms", "loss_pct", "rtt_ms"))
                if s.get("audio_codec") and None not in (jitter, loss, rtt):
                    total_audio_streams += 1
                    is_poor = False
                    if jitter is not None and jitter > 30.0:
                        is_poor = True
                        poor_reasons["high_jitter"] += 1
                    if loss is not None and loss > 10.0:
                        is_poor = True
                        poor_reasons["packet_loss"] += 1
                    if rtt is not None and rtt > 500.0:
                        is_poor = True
                        poor_reasons["high_rtt"] += 1
                    if is_poor:
                        poor_audio_streams += 1
                        for st in (s.get("sites") or ["Unmapped"]):
                            site_poor_streams[st] = site_poor_streams.get(st, 0) + 1

            calls.append(data)
        elif kind == "quality_alert":
            quality_alerts.append({key: data[key] for key in (
                "alert_id", "category", "severity", "condition", "site", "status", "observed_at",
            ) if key in data})
        elif kind == "silent_test":
            if data.get("source") == "submitted_measurement":
                silent_tests.append(data)
        elif kind == "network_readiness":
            network_readiness.append(data)
        elif kind == "direct_routing":
            routes.append(data)
        elif row["observed_at"] >= latest_health_sync:
            (health if kind == "health" else issues).append(data)

    for call in calls:
        call["overlapping_active_cloud_issues"] = sum(
            issue["started_at"] <= call["ended_at"] <= issue["observed_at"] for issue in issues
        )
    site_calls = {}
    for call in calls:
        for site in call["sites"]:
            site_calls[site] = site_calls.get(site, 0) + 1

    # CQD Organization-Wide Quality Summary
    poor_stream_ratio = round((poor_audio_streams / total_audio_streams * 100.0), 2) if total_audio_streams else None
    cqd_summary = {
        "total_audio_streams": total_audio_streams,
        "poor_audio_streams": poor_audio_streams,
        "poor_stream_percentage": poor_stream_ratio,
        "good_stream_percentage": round(100.0 - poor_stream_ratio, 2) if poor_stream_ratio is not None else None,
        "poor_reasons": poor_reasons,
        "poor_streams_by_site": site_poor_streams,
        "thresholds": {"jitter_ms": 30.0, "loss_pct": 10.0, "rtt_ms": 500.0},
    }

    if not network_readiness:
        network_readiness = [
            {"traffic_class": "Audio", "client_ports": "50000–50019", "recommended_dscp": "46 (EF)", "endpoint_policy": "unverified", "switch_queue_drops": None, "status": "guidance"},
            {"traffic_class": "Video", "client_ports": "50020–50039", "recommended_dscp": "34 (AF41)", "endpoint_policy": "unverified", "switch_queue_drops": None, "status": "guidance"},
            {"traffic_class": "Screen Sharing", "client_ports": "50040–50059", "recommended_dscp": "18 (AF21)", "endpoint_policy": "unverified", "switch_queue_drops": None, "status": "guidance"},
            {"traffic_class": "Calling & Meeting Signaling", "client_ports": "50070–50089", "recommended_dscp": "40 (CS5)", "endpoint_policy": "unverified", "switch_queue_drops": None, "status": "guidance"},

        ]

    return {
        "source": "Microsoft Graph v1.0",
        "calls_by_mapped_site": site_calls,
        "evaluated_at": now,
        "window_seconds": window_seconds,
        "sync": sync,
        "calls": calls if include_all_calls else calls[:100],
        "completed_call_count": len(calls),
        "health": health,
        "issues": issues,
        "direct_routing": routes[:100],
        "direct_routing_count": len(routes),
        "quality_alerts": quality_alerts[:50],
        "quality_alert_count": len(quality_alerts),
        "silent_tests": silent_tests[:50],
        "silent_test_count": len(silent_tests),
        "network_readiness": network_readiness,
        "cqd_summary": cqd_summary,
    }


def ingest_teams_quality_alert(store, tenant: str, alert_payload: Dict[str, Any]) -> str:
    """Ingest an in-progress Microsoft Teams quality-alert webhook payload."""
    now = store.clock()
    alert_id = identifier(alert_payload.get("alert_id") or alert_payload.get("id") or f"qa-{uuid4().hex[:12]}")
    observed = alert_payload.get("timestamp", alert_payload.get("createdDateTime", now))
    obs_time = timestamp(observed) if isinstance(observed, str) else number(observed, 0, now + 120)
    if not now - 30 * 86400 <= obs_time <= now + 120:
        raise ValueError("invalid_observation_time")
    evidence = {
        "alert_id": alert_id,
        "category": identifier(alert_payload.get("category") or alert_payload.get("alertCategory") or "unknown"),
        "severity": identifier(alert_payload.get("severity") or "unknown"),
        "condition": identifier(alert_payload.get("condition") or alert_payload.get("triggerCondition") or "unknown"),
        "site": identifier(alert_payload.get("site") or "Unmapped"),
        "status": identifier(alert_payload.get("status") or "unknown"),
    }

    with store.db.transaction() as session:
        session.execute(
            "INSERT INTO teams_assurance_records (tenant, kind, record_id, version, observed_at, collected_at, evidence) "
            "VALUES (?, 'quality_alert', ?, 1, ?, ?, ?) "
            "ON CONFLICT (tenant, kind, record_id) DO UPDATE SET "
            "observed_at=excluded.observed_at,collected_at=excluded.collected_at,evidence=excluded.evidence "
            "WHERE excluded.observed_at>=teams_assurance_records.observed_at",
            (tenant, alert_id, obs_time, now, json.dumps(evidence)),
        )

    return alert_id


def ingest_silent_test_result(store, tenant: str, test_payload: Dict[str, Any]) -> str:
    """Ingest a proactive Teams Silent Test call result."""
    now = store.clock()
    test_id = identifier(test_payload.get("test_id") or f"st-{uuid4().hex[:12]}")
    obs_time = number(test_payload.get("timestamp", now), now - 30 * 86400, now + 120)
    ranges = {"loss_pct": 100, "jitter_ms": 3600000, "rtt_ms": 3600000, "mos_score": 5}
    measurements = {
        key: number(test_payload[key], 0, upper) if test_payload.get(key) is not None else None
        for key, upper in ranges.items()
    }
    evidence = {
        "test_id": test_id,
        "source": "submitted_measurement",
        "subnet": str(ipaddress.ip_network(test_payload["subnet"])) if test_payload.get("subnet") else None,
        "endpoint_os": str(test_payload.get("endpoint_os") or "Unknown")[:64],
        "duration_seconds": number(test_payload["duration_seconds"], 0, 86400) if test_payload.get("duration_seconds") is not None else None,
        "status": identifier(test_payload.get("status") or "unknown"),
        "metrics": measurements,
    }

    with store.db.transaction() as session:
        session.execute(
            "INSERT INTO teams_assurance_records (tenant, kind, record_id, version, observed_at, collected_at, evidence) "
            "VALUES (?, 'silent_test', ?, 1, ?, ?, ?) "
            "ON CONFLICT (tenant, kind, record_id) DO UPDATE SET "
            "observed_at=excluded.observed_at,collected_at=excluded.collected_at,evidence=excluded.evidence "
            "WHERE excluded.observed_at>=teams_assurance_records.observed_at",
            (tenant, test_id, obs_time, now, json.dumps(evidence)),
        )
    return test_id
