"""Read only aggregate measurements from an explicitly bound native Netdata RUM job."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from .contracts import identifier

METRICS = {
    "lcp": "rum_lcp_population",
    "inp": "rum_inp_population",
    "cls": "rum_cls_population",
    "fcp": "rum_fcp_population",
    "ttfb": "rum_ttfb_population",
    "load": "rum_load_population",
    "sessions": "rum_observed_sessions",
    "traffic": "rum_window_totals",
    "ingress": "rum_ingress_state",
}
DIMENSIONS = {"observed", "good", "needs_improvement", "poor", "document_views",
              "application_views", "js_errors", "available", "unavailable"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class NativeRUM:
    def __init__(self, base, tenant, service, job, environment, window, maximum_age=60):
        parsed = urlsplit(base)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or
                parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            raise ValueError("invalid_dem_origin")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", job):
            raise ValueError("invalid_dem_job")
        if environment not in {"production", "staging", "synthetic_lab", "fixture"} or not 60 <= window <= 3600:
            raise ValueError("invalid_dem_scope")
        self.base, self.tenant, self.service, self.job = base.rstrip("/"), identifier(tenant), identifier(service), job
        self.environment, self.window, self.maximum_age = environment, window, maximum_age

    @classmethod
    def configured(cls):
        names = ["URL", "TENANT", "SERVICE", "JOB", "ENVIRONMENT", "WINDOW_SECONDS"]
        values = [os.getenv(f"NAWARI_DEM_{name}", "") for name in names]
        if not any(values):
            return None
        if not all(values):
            raise ValueError("incomplete_native_dem_binding")
        return cls(*values[:5], int(values[5]))

    def _read(self, chart, now):
        query = urlencode({"chart": f"rum_{self.job}.{chart}", "after": int(now) - self.maximum_age,
                           "before": int(now), "points": self.maximum_age, "format": "json"})
        try:
            with build_opener(NoRedirect()).open(f"{self.base}/api/v1/data?{query}", timeout=2) as result:
                raw = result.read(65537)
            if len(raw) > 65536:
                return None
            frame = json.loads(raw)
            labels = frame["labels"]
            if not isinstance(labels, list) or not labels or labels[0] != "time":
                return None
            series = []
            for row in frame["data"]:
                if (not isinstance(row, list) or len(row) != len(labels) or
                        type(row[0]) is not int or not now - self.maximum_age <= row[0] <= now):
                    continue
                values = {dim: value for dim, value in zip(labels[1:], row[1:]) if
                          dim in DIMENSIONS and type(value) in (int, float) and 0 <= value <= 1_000_000_000}
                if values:
                    series.append((row[0], values))
            return max(series, key=lambda item: item[0], default=None)
        except (ValueError, KeyError, TypeError, OSError):
            return None

    def snapshot(self, now):
        with ThreadPoolExecutor(max_workers=len(METRICS)) as pool:
            raw = dict(zip(METRICS, pool.map(lambda chart: self._read(chart, now), METRICS.values())))
        ingress = raw["ingress"]
        available = ingress and ingress[1].get("available") == 1
        observations = {}
        for metric, item in raw.items():
            if metric != "ingress" and item is not None and available:
                stamp, dimensions = item
                observations[metric] = {"observed_at": stamp, **dimensions}
        response = {"source": "Netdata native RUM", "service_id": self.service, "environment": self.environment,
                    "window_seconds": self.window, "ingress_observed_at": ingress[0] if ingress else None,
                    "measurements": observations}
        population = [value.get("observed", 0) for value in observations.values()]
        traffic = observations.get("traffic", {})
        if not available:
            state = "source_unavailable"
        elif not (any(population) or any(traffic.get(key, 0) for key in ("document_views", "application_views", "js_errors"))):
            state = "no_observations"
        else:
            state = "observations_available"
        return {**response, "state": state}


def read_experience(store, tenant, fixture, adapter):
    """A browser-provided service, job, origin, or tenant can never select upstream data."""
    now = store.clock()
    if adapter is None or adapter.tenant != tenant or (adapter.environment == "fixture") != fixture:
        return {"state": "not_configured", "source": "Netdata native RUM", "measurements": {}, "evaluated_at": now}
    with store.db.transaction() as session:
        registered = session.one("SELECT name FROM services WHERE tenant=? AND service_id=?", (tenant, adapter.service))
        if not registered:
            return {"state": "not_configured", "source": "Netdata native RUM", "measurements": {}, "evaluated_at": now}
        checks = session.all(
            "SELECT c.test_id,d.name,d.test_type,l.definition FROM synthetic_assurance_checks c "
            "JOIN test_definitions d ON d.tenant=c.tenant AND d.test_id=c.test_id "
            "JOIN synthetic_probe_locations l ON l.tenant=c.tenant AND l.location_id=c.location_id "
            "WHERE c.tenant=? AND c.service_id=? AND d.enabled=TRUE ORDER BY c.test_id LIMIT 50", (tenant, adapter.service),
        )
    related = [{key: check[key] for key in ("test_id", "name", "test_type")} for check in checks
               if json.loads(check["definition"])["environment"] == adapter.environment]
    return {**adapter.snapshot(now), "evaluated_at": now, "service_name": registered["name"], "related_checks": related}
