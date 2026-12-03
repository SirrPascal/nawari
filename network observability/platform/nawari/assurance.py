"""Service and collaboration assurance based on measured, tenant-scoped evidence."""

from datetime import datetime, timezone
import json
import math

from .contracts import identifier, timestamp


def number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError("invalid_measurement")
    return value


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


def p95(values):
    return sorted(values)[math.ceil(len(values) * 0.95) - 1] if values else None


class Assurance:
    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.clock = store.clock

    def register(self, tenant, service_id, configuration):
        """Enroll a canonical service and explicitly authorize its existing journeys."""
        identifier(tenant)
        identifier(service_id)
        owner = identifier(configuration.get("owner"))
        sites = [identifier(site) for site in configuration.get("sites", [])]
        journeys = [identifier(journey) for journey in configuration.get("journeys", [])]
        dependencies = [
            {"kind": identifier(item["kind"]), "id": identifier(item["id"])}
            for item in configuration.get("dependencies", [])
        ]
        slo = configuration["slo"]
        environment = configuration["environment"]
        if environment not in {"production", "synthetic_lab", "fixture"}:
            raise ValueError("invalid_environment")
        config = {
            "owner": owner, "sites": sorted(set(sites)), "journeys": sorted(set(journeys)),
            "dependencies": dependencies, "environment": environment,
            "slo": {
                "success_pct": number(slo["success_pct"], 0, 100),
                "p95_ms": number(slo["p95_ms"], 1, 3600000),
                "window_seconds": number(slo["window_seconds"], 60, 7 * 86400),
                "max_age_seconds": number(slo["max_age_seconds"], 1, slo["window_seconds"]),
                "minimum_samples": number(slo["minimum_samples"], 1, 100000),
            },
        }
        with self.db.transaction() as session:
            lock = " FOR UPDATE" if session.postgres else ""
            if not session.one("SELECT service_id FROM services WHERE tenant=? AND service_id=?" + lock,
                               (tenant, service_id)):
                raise ValueError("unknown_service")
            existing = session.one("SELECT configuration FROM assurance_services WHERE tenant=? AND service_id=?",
                                   (tenant, service_id))
            if existing and json.loads(existing["configuration"])["environment"] != environment:
                raise ValueError("assurance_environment_is_fixed")
            for site in config["sites"]:
                if not session.one("SELECT site_id FROM sites WHERE tenant=? AND site_id=?", (tenant, site)):
                    raise ValueError("unknown_site")
            for journey in config["journeys"]:
                if not session.one("SELECT test_id FROM test_definitions WHERE tenant=? AND test_id=? AND test_type IN ('http','browser')", (tenant, journey)):
                    raise ValueError("unknown_journey")
            session.execute(
                "INSERT INTO assurance_services VALUES (?,?,?) ON CONFLICT (tenant,service_id) "
                "DO UPDATE SET configuration=excluded.configuration", (tenant, service_id, json.dumps(config)),
            )

    def observe(self, tenant, service_id, source, observations):
        """Accept only allowlisted scalar transaction metadata from a trusted adapter."""
        identifier(tenant)
        identifier(service_id)
        if source not in {"opentelemetry", "rum"} or not 1 <= len(observations) <= 10000:
            raise ValueError("invalid_observation_batch")
        now = self.clock()
        rows = []
        for item in observations:
            observed = timestamp(item["observed_at"])
            if not now - 7 * 86400 <= observed <= now or type(item["succeeded"]) is not bool:
                raise ValueError("invalid_observation")
            rows.append((tenant, service_id, source, identifier(item["id"]), observed,
                         number(item["duration_ms"], 0, 3600000), item["succeeded"]))
        with self.db.transaction() as session:
            for row in rows:
                session.execute("INSERT INTO assurance_observations VALUES (?,?,?,?,?,?,?) "
                                "ON CONFLICT (tenant,service_id,source,observation_id) DO NOTHING", row)
            session.execute("DELETE FROM assurance_observations WHERE tenant=? AND observed_at<?",
                            (tenant, now - 7 * 86400))

    def import_otlp(self, tenant, service_id, payload):
        """Import OTLP JSON spans with an explicit business outcome and matching service.name."""
        observations = []
        for resource in payload.get("resourceSpans", []):
            attributes = {attr["key"]: attr["value"] for attr in resource.get("resource", {}).get("attributes", [])}
            if attributes.get("service.name", {}).get("stringValue") != service_id:
                continue
            for scope in resource.get("scopeSpans", []):
                for span in scope.get("spans", []):
                    outcome = next((item.get("value", {}).get("boolValue") for item in span.get("attributes", [])
                                    if item.get("key") == "nawari.transaction.success"), None)
                    if type(outcome) is not bool:
                        continue
                    start = int(span["startTimeUnixNano"])
                    end = int(span["endTimeUnixNano"])
                    observations.append({
                        "id": f'{span["traceId"]}-{span["spanId"]}',
                        "observed_at": iso(end / 1e9), "duration_ms": (end - start) / 1e6, "succeeded": outcome,
                    })
                    if len(observations) > 10000:
                        raise ValueError("invalid_observation_batch")
        if observations:
            self.observe(tenant, service_id, "opentelemetry", observations)
        return len(observations)

    def services(self, tenant):
        identifier(tenant)
        now = self.clock()
        results = []
        with self.db.transaction() as session:
            services = session.all(
                "SELECT s.service_id,s.name,s.category,s.tier,s.description,s.target_url,a.configuration "
                "FROM services s LEFT JOIN assurance_services a ON a.tenant=s.tenant AND a.service_id=s.service_id "
                "WHERE s.tenant=? ORDER BY s.tier,s.name,s.service_id", (tenant,),
            )
            for raw in services:
                service = dict(raw)
                configuration = service.pop("configuration")
                if not configuration:
                    results.append({**service,'owner':'unassigned','environment':'unclassified','sites':[],
                                    'journeys':[],'dependencies':[],'slo':None,'measurements':{},
                                    'coverage_state':'objective_not_configured'})
                    continue
                config = json.loads(configuration)
                slo = config["slo"]
                since = now - slo["window_seconds"]
                samples = session.all(
                    "SELECT source,observed_at,duration_ms,succeeded FROM assurance_observations "
                    "WHERE tenant=? AND service_id=? AND observed_at>=? AND observed_at<=?",
                    (tenant, service["service_id"], since, now),
                )
                sources = {source: [] for source in ("synthetic", "opentelemetry", "rum")}
                for sample in samples:
                    sources[sample["source"]].append(sample)
                for journey in config["journeys"]:
                    samples = session.all(
                        "SELECT r.observed_at,r.status,r.raw_metrics_json,d.test_type FROM test_results r "
                        "JOIN test_definitions d ON d.tenant=r.tenant AND d.test_id=r.test_id "
                        "WHERE r.tenant=? AND r.test_id=? AND r.observed_at>=? AND r.observed_at<=? "
                        "AND r.status<>'error' AND d.test_type IN ('http','browser')",
                        (tenant, journey, since, now),
                    )
                    for item in samples:
                        metrics = json.loads(item["raw_metrics_json"])
                        if metrics.get("service_id") and metrics.get("kind") != "browser":
                            continue
                        if item["test_type"] == "browser" and metrics.get("measurement_source") not in {"playwright","zabbix_external"}:
                            continue
                        sources["synthetic"].append({
                            "observed_at": item["observed_at"],
                            "duration_ms": metrics.get("functional_duration_ms", metrics.get("page_load_ms",
                                                       metrics.get("total_ms"))),
                            "succeeded": item["status"] in {"healthy", "degraded"},
                        })
                summary = {source: self._summary(samples, slo, now) for source, samples in sources.items()}
                results.append({**service, **config, "measurements": summary})
        return {"services": results, "evaluated_at": now}

    @staticmethod
    def _summary(samples, slo, now):
        count = len(samples)
        observed_at = max((sample["observed_at"] for sample in samples), default=None)
        rate = 100 * sum(sample["succeeded"] for sample in samples) / count if count else None
        latency = p95([sample["duration_ms"] for sample in samples
                       if sample["succeeded"] and sample["duration_ms"] is not None])
        state = "insufficient_data"
        if count >= slo["minimum_samples"] and observed_at >= now - slo["max_age_seconds"]:
            if rate < slo["success_pct"] or (latency is not None and latency > slo["p95_ms"]):
                state = "breached"
            elif latency is not None:
                state = "met"
        return {"samples": count, "last_observed_at": observed_at, "success_pct": rate,
                "p95_ms": latency, "state": state}


    def evaluate(self, tenant, teams_service=None, *, loss_pct=None, minimum_streams=5):
        """Publish measured breaches to Nawari's existing shadow-only incident pipeline."""
        from .microsoft_graph import teams_summary

        services = self.services(tenant)["services"]
        teams = None
        if teams_service:
            teams = next((item for item in services if item["service_id"] == teams_service), None)
            if not teams:
                raise ValueError("unknown_teams_service")
            threshold = number(loss_pct, 0, 100)
            minimum = number(minimum_streams, 1, 10000)
        outcome = []
        for service in services:
            for source, measurement in service["measurements"].items():
                if measurement["state"] == "insufficient_data":
                    continue
                outcome.append(self._alert(
                    tenant, service, f"service-slo-{source}", "Business service SLO breach",
                    measurement["state"] == "breached", measurement["last_observed_at"], measurement,
                ))
        if teams:
            window = teams["slo"]["window_seconds"]
            summary = teams_summary(self.store, tenant, window_seconds=window, include_all_calls=True)
            call_sync = summary["sync"].get("call")
            if call_sync is not None and call_sync >= self.clock() - teams["slo"]["max_age_seconds"]:
                eligible = [call for call in summary["calls"] if call["metrics"]["loss_pct"]["streams"] >= minimum]
                if eligible:
                    breaches = sum(call["metrics"]["loss_pct"]["p95"] > threshold for call in eligible)
                    if breaches:
                        outcome.append(self._alert(tenant, teams, "teams-quality", "Completed Teams call quality breach",
                                                   True, call_sync, {"breaches": breaches, "eligible_calls": len(eligible),
                                                                     "loss_threshold_pct": threshold, "window_seconds": window}))
                    else:
                        outcome.append(self._alert(tenant, teams, "teams-quality", "Completed Teams call quality recovered",
                                                   False, call_sync, {"eligible_calls": len(eligible), "window_seconds": window}))
        return outcome

    def _alert(self, tenant, service, key, title, breached, observed_at, details):
        if not breached:
            # Recover an existing breach without generating unmatched resolutions on healthy services.
            with self.db.transaction() as session:
                previous = session.one(
                    "SELECT 1 AS present FROM alert_source_events WHERE tenant=? AND source=? "
                    "AND source_event_id=? AND status='firing' AND observed_at<?",
                    (tenant, "nawari_assurance", f"{service['environment']}:{service['service_id']}:{key}", observed_at),
                )
            if not previous:
                return {"status": "healthy"}
        return self.store.ingest_alert(tenant, {
            "source": "nawari_assurance", "source_event_id": f"{service['environment']}:{service['service_id']}:{key}",
            "entity_id": service["service_id"], "entity_type": "service", "name": title,
            "status": "firing" if breached else "resolved", "observed_at": observed_at,
            "environment": service["environment"], "details": details,
        }, producer_id="nawari-assurance", shadow_mode=True, auto_dispatch=False)
