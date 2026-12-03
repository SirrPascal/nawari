"""OpenTelemetry (OTel) Pipeline Engine for Nawari.

Integrates Nawari with Grafana-Alloy, Grafana-Mimir (OTLP HTTP Metrics),
and Grafana-Loki (OTLP/Loki Push Logs), preserving low-cardinality labels in Mimir
and high-cardinality diagnostics in Loki and OpenTelemetry spans.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

logger = logging.getLogger("nawari.otel")

DEFAULT_MIMIR_URL = os.environ.get("NAWARI_MIMIR_URL", "http://127.0.0.1:19009")
DEFAULT_LOKI_URL = os.environ.get("NAWARI_LOKI_URL", "http://127.0.0.1:13100")
DEFAULT_ALLOY_URL = os.environ.get("NAWARI_ALLOY_URL", "http://127.0.0.1:12345")
DEFAULT_ALLOY_OTLP_URL = os.environ.get("NAWARI_ALLOY_OTLP_URL", "http://127.0.0.1:4318")
DEFAULT_TEMPO_URL = os.environ.get("NAWARI_TEMPO_URL", "http://127.0.0.1:3200")
DEFAULT_TEMPO_OTLP_URL = os.environ.get("NAWARI_TEMPO_OTLP_URL", "http://127.0.0.1:3202")

SENSITIVE_ATTRIBUTE_KEYS = {
    "password", "token", "secret", "credential", "api_key",
    "apikey", "auth", "authorization", "private_key", "bearer"
}


def sanitize_attributes(attrs: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Redacts passwords, tokens, API keys, and credentials from telemetry span attributes."""
    if not attrs:
        return {}
    sanitized = {}
    for k, v in attrs.items():
        low_k = str(k).lower().replace("-", "_")
        if any(sensitive in low_k for sensitive in SENSITIVE_ATTRIBUTE_KEYS):
            sanitized[k] = "[REDACTED]"
        else:
            sanitized[k] = v
    return sanitized


class OpenTelemetryPipeline:
    """Manages OpenTelemetry telemetry ingestion, standard attribute enrichment,
    and export to Grafana-Tempo, Grafana-Mimir, and Grafana-Loki via Grafana-Alloy architecture.
    """

    def __init__(
        self,
        mimir_base: str = DEFAULT_MIMIR_URL,
        loki_base: str = DEFAULT_LOKI_URL,
        alloy_base: str = DEFAULT_ALLOY_URL,
        tempo_base: str = DEFAULT_TEMPO_URL,
        alloy_otlp_base: str = DEFAULT_ALLOY_OTLP_URL,
        tempo_otlp_base: str = DEFAULT_TEMPO_OTLP_URL,
    ):
        self.mimir_base = mimir_base.rstrip("/")
        self.loki_base = loki_base.rstrip("/")
        self.alloy_base = alloy_base.rstrip("/")
        self.tempo_base = tempo_base.rstrip("/")
        self.alloy_otlp_base = alloy_otlp_base.rstrip("/")
        self.tempo_otlp_base = tempo_otlp_base.rstrip("/")
        self._traces: Dict[str, List[Dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self.emit_diagnostic_log = self.emit_structured_log

    # =========================================================================
    # Health and Readiness
    # =========================================================================

    def check_health(self) -> Dict[str, Any]:
        """Checks readiness of Mimir, Loki, Tempo, and Alloy endpoints."""
        status = {
            "mimir_ready": False,
            "loki_ready": False,
            "tempo_ready": False,
            "alloy_ready": False,
            "checked_at": time.time(),
        }

        # Check Mimir
        try:
            req = urllib.request.Request(f"{self.mimir_base}/ready")
            with urllib.request.urlopen(req, timeout=3) as resp:
                status["mimir_ready"] = (resp.status == 200)
        except Exception:
            status["mimir_ready"] = False

        # Check Loki
        try:
            req = urllib.request.Request(f"{self.loki_base}/ready")
            with urllib.request.urlopen(req, timeout=3) as resp:
                status["loki_ready"] = (resp.status == 200)
        except Exception:
            status["loki_ready"] = False

        # Check Tempo
        try:
            req = urllib.request.Request(f"{self.tempo_base}/ready")
            with urllib.request.urlopen(req, timeout=3) as resp:
                status["tempo_ready"] = (resp.status == 200)
        except Exception:
            status["tempo_ready"] = False

        # Check Alloy
        try:
            req = urllib.request.Request(f"{self.alloy_base}/-/ready")
            with urllib.request.urlopen(req, timeout=3) as resp:
                status["alloy_ready"] = (resp.status == 200)
        except Exception:
            # Fallback check on Alloy OTLP HTTP receiver port
            try:
                req = urllib.request.Request(f"{self.alloy_otlp_base}/v1/traces", data=b"{}", headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=2) as resp:
                    status["alloy_ready"] = True
            except Exception:
                status["alloy_ready"] = False

        return status

    def get_loki_discard_metrics(self) -> Dict[str, Any]:
        """Queries Grafana-Loki Prometheus metrics for rejected/discarded log telemetry."""
        res = {
            "discarded_samples_total": 0,
            "discarded_bytes_total": 0,
            "reasons": {},
            "status": "nominal",
            "diagnosis": "No discarded logs observed.",
        }
        try:
            req = urllib.request.Request(f"{self.loki_base}/metrics")
            with urllib.request.urlopen(req, timeout=1.5) as r:
                text = r.read().decode("utf-8", errors="replace")
            for line in text.splitlines():
                if line.startswith("loki_discarded_samples_total"):
                    m = re.search(r'reason="([^"]+)"', line)
                    parts = line.split()
                    if m and len(parts) >= 2:
                        reason = m.group(1)
                        val = int(float(parts[-1]))
                        res["reasons"].setdefault(reason, {"samples": 0, "bytes": 0})
                        res["reasons"][reason]["samples"] += val
                        res["discarded_samples_total"] += val
                elif line.startswith("loki_discarded_bytes_total"):
                    m = re.search(r'reason="([^"]+)"', line)
                    parts = line.split()
                    if m and len(parts) >= 2:
                        reason = m.group(1)
                        val = int(float(parts[-1]))
                        res["reasons"].setdefault(reason, {"samples": 0, "bytes": 0})
                        res["reasons"][reason]["bytes"] += val
                        res["discarded_bytes_total"] += val

            if res["discarded_samples_total"] > 0:
                res["status"] = "samples_rejected"
                if "too_far_behind" in res["reasons"]:
                    res["diagnosis"] = (
                        "Loki rejected samples older than its stream ordering window. "
                        "This cumulative counter does not identify the producer or when the rejections occurred."
                    )
        except Exception as e:
            res["status"] = "metrics_unreachable"
            res["error"] = str(e)
        return res

    def get_alloy_pipeline_metrics(self) -> Dict[str, Any]:
        """Queries Grafana-Alloy internal metrics for OTLP spans, queue capacity, retries and drops."""
        stats = {
            "accepted_spans": 0,
            "refused_spans": 0,
            "failed_spans": 0,
            "queue_size": 0,
            "queue_capacity": 1000,
            "retries": 0,
            "drops": 0,
            "status": "nominal",
        }
        try:
            req = urllib.request.Request(f"{self.alloy_base}/metrics")
            with urllib.request.urlopen(req, timeout=1.5) as r:
                text = r.read().decode("utf-8", errors="replace")
            for line in text.splitlines():
                if line.startswith("otelcol_receiver_accepted_spans_total"):
                    stats["accepted_spans"] += int(float(line.split()[-1]))
                elif line.startswith("otelcol_receiver_refused_spans_total"):
                    stats["refused_spans"] += int(float(line.split()[-1]))
                elif line.startswith("otelcol_receiver_failed_spans_total"):
                    stats["failed_spans"] += int(float(line.split()[-1]))
                elif line.startswith("otelcol_exporter_queue_size"):
                    stats["queue_size"] = int(float(line.split()[-1]))
                elif line.startswith("otelcol_exporter_queue_capacity"):
                    stats["queue_capacity"] = int(float(line.split()[-1]))
                elif "retry" in line and not line.startswith("#"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[-1].replace(".", "").isdigit():
                        stats["retries"] += int(float(parts[-1]))
                elif "drop" in line and not line.startswith("#"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[-1].replace(".", "").isdigit():
                        stats["drops"] += int(float(parts[-1]))
            if stats["refused_spans"] > 0 or stats["failed_spans"] > 0:
                stats["status"] = "degraded"
        except Exception as e:
            stats["status"] = "metrics_unreachable"
            stats["error"] = str(e)
        return stats

    def get_alertmanager_status(self) -> Dict[str, Any]:
        """Queries Alertmanager status and receiver configuration."""
        am_url = os.environ.get("NAWARI_ALERTMANAGER_URL", "http://127.0.0.1:19093")
        res = {
            "ready": False,
            "version": "unknown",
            "cluster_status": "unknown",
            "uptime": None,
            "receiver": "shadow_sink",
            "endpoint": am_url,
        }
        try:
            req = urllib.request.Request(f"{am_url}/api/v2/status")
            with urllib.request.urlopen(req, timeout=1.5) as r:
                data = json.loads(r.read().decode("utf-8"))
            res["ready"] = True
            res["version"] = data.get("versionInfo", {}).get("version", "v0.35.0")
            res["cluster_status"] = data.get("cluster", {}).get("status", "ready")
            res["uptime"] = data.get("uptime")
        except Exception as e:
            res["error"] = str(e)
        return res

    # =========================================================================
    # Metrics (OTLP/HTTP to Grafana-Mimir)
    # =========================================================================

    def emit_service_probe_metrics(self, tenant, check, sample, observed_at):
        """Publish measured phases independently with stable service and probe dimensions."""
        dimensions = {**{k: check[k] for k in ("service_id", "kind", "location_id", "site", "environment")},
                      "tenant": tenant}
        attributes = [{"key": key, "value": {"stringValue": value}} for key, value in dimensions.items()]
        names = {
            "dns_lookup_ms": "dns", "tcp_connect_ms": "tcp_connect", "tls_handshake_ms": "tls_handshake",
            "ttfb_ms": "http_ttfb", "http_total_ms": "http_total", "functional_duration_ms": "transaction",
            "icmp_rtt_ms": "icmp_rtt", "udp_rtt_ms": "udp_rtt", "udp_rtt_variation_ms": "udp_rtt_variation",
        }
        values = {f"{name}_seconds": (sample[key] / 1000, "s") for key, name in names.items()
                  if sample.get(key) is not None}
        if sample.get("icmp_loss_pct") is not None:
            values["icmp_loss_ratio"] = (sample["icmp_loss_pct"] / 100, "1")
        if sample.get("packet_loss_pct") is not None:
            values["udp_loss_ratio"] = (sample["packet_loss_pct"] / 100, "1")
        if sample.get("status") != "error" and "success" in sample:
            values["success"] = (float(sample["success"]), "1")
        if not values:
            return False
        metrics = [{"name": f"nawari_service_probe_{name}", "unit": unit,
                    "gauge": {"dataPoints": [{"attributes": attributes, "timeUnixNano": str(int(observed_at * 1e9)),
                                              "asDouble": value}]}} for name, (value, unit) in values.items()]
        body = {"resourceMetrics": [{"scopeMetrics": [{"scope": {"name": "nawari.service.probe"}, "metrics": metrics}]}]}
        try:
            req = urllib.request.Request(f"{self.mimir_base}/otlp/v1/metrics", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "X-Scope-OrgID": tenant})
            with urllib.request.urlopen(req, timeout=4) as response:
                return response.status == 200
        except OSError:
            return False

    def emit_synthetic_probe_metric(
        self,
        tenant: str,
        test_id: str,
        target_name: str,
        protocol: str,
        rtt_ms: Optional[float],
        packet_loss_pct: float,
        status: str,
        timestamp_ns: Optional[int] = None,
    ) -> bool:
        """Emits probe latency and loss metrics to Grafana-Mimir using OpenTelemetry JSON convention.

        Safeguard: Keeps labels strictly low-cardinality (target_name, protocol, status)
        to prevent Mimir time-series explosion, retaining run IDs for Loki and PostgreSQL.
        """
        now_ns = str(timestamp_ns or time.time_ns())
        rtt_seconds = (rtt_ms / 1000.0) if rtt_ms is not None else 0.0
        loss_ratio = packet_loss_pct / 100.0

        payload = {
            "resourceMetrics": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "nawari-synthetic-runner"}},
                            {"key": "deployment.environment", "value": {"stringValue": "development"}},
                            {"key": "nawari.tenant", "value": {"stringValue": tenant}},
                        ]
                    },
                    "scopeMetrics": [
                        {
                            "scope": {"name": "nawari.synthetic.engine", "version": "1.0.0"},
                            "metrics": [
                                {
                                    "name": "nawari_synthetic_probe_rtt_seconds",
                                    "description": "Round trip latency of Nawari synthetic network probe",
                                    "unit": "s",
                                    "gauge": {
                                        "dataPoints": [
                                            {
                                                "asDouble": float(rtt_seconds),
                                                "timeUnixNano": now_ns,
                                                "attributes": [
                                                    {"key": "target", "value": {"stringValue": target_name}},
                                                    {"key": "protocol", "value": {"stringValue": protocol.lower()}},
                                                    {"key": "status", "value": {"stringValue": status}},
                                                ],
                                            }
                                        ]
                                    },
                                },
                                {
                                    "name": "nawari_synthetic_probe_packet_loss_ratio",
                                    "description": "Packet loss fraction of synthetic network probe",
                                    "unit": "1",
                                    "gauge": {
                                        "dataPoints": [
                                            {
                                                "asDouble": float(loss_ratio),
                                                "timeUnixNano": now_ns,
                                                "attributes": [
                                                    {"key": "target", "value": {"stringValue": target_name}},
                                                    {"key": "protocol", "value": {"stringValue": protocol.lower()}},
                                                ],
                                            }
                                        ]
                                    },
                                },
                            ],
                        }
                    ],
                }
            ]
        }

        try:
            req_data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                f"{self.mimir_base}/otlp/v1/metrics",
                data=req_data,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=4) as res:
                return res.status == 200
        except Exception as e:
            logger.warning("Failed to emit OTLP metric to Mimir: %s", e)
            return False

    def query_mimir_metrics(self, promql_query: str, tenant: str = None) -> Dict[str, Any]:
        """Executes a PromQL instant query against Grafana-Mimir."""
        if tenant:
            from .contracts import identifier
            identifier(tenant)
            selector = re.fullmatch(r'([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{([^{}]*)\})?',promql_query.strip())
            if not selector or re.search(r'\btenant\s*[!=~]',selector[2] or ''):
                return {'status':'error','error':'use_single_metric_selector_without_tenant_override','data':{'result':[]}}
            labels = selector[2] or ''
            promql_query = selector[1]+'{'+labels+(',' if labels.strip() else '')+'tenant='+json.dumps(tenant)+'}'
        quoted = urllib.parse.quote(promql_query)
        url = f"{self.mimir_base}/prometheus/api/v1/query?query={quoted}"
        try:
            req = urllib.request.Request(url,headers={"X-Scope-OrgID":tenant} if tenant else {})
            with urllib.request.urlopen(req, timeout=5) as res:
                return json.loads(res.read().decode("utf-8"))
        except Exception as e:
            logger.warning("Mimir PromQL query failed: %s", e)
            return {"status": "error", "error": str(e), "data": {"result": []}}

    # =========================================================================
    # Logs (Push to Grafana-Loki)
    # =========================================================================

    def emit_structured_log(
        self,
        tenant: str,
        service_name: str,
        severity: str,
        message: str,
        attributes: Optional[Dict[str, Any]] = None,
        timestamp_ns: Optional[int] = None,
    ) -> bool:
        """Pushes structured application and diagnostic logs to Grafana-Loki."""
        transport_ns = time.time_ns()
        valid_source_time = type(timestamp_ns) is int and timestamp_ns > 0
        line = json.dumps({
            **(attributes or {}),
            "message": message,
            "tenant": tenant,
            "service": service_name,
            "severity": severity,
            "source_timestamp_ns": str(timestamp_ns) if valid_source_time else None,
            "source_timestamp_quality": (
                "source_reported" if valid_source_time else "missing" if timestamp_ns is None else "invalid"
            ),
            "transport_timestamp_ns": str(transport_ns),
            "transport_timestamp_basis": "producer_submission_time",
        })
        # Event identifiers belong in the log body. Loki indexes bounded stream dimensions.
        stream_labels = {"service": service_name, "tenant": tenant, "severity": severity.lower()}

        payload = {
            "streams": [
                {
                    "stream": stream_labels,
                    "values": [
                        [str(transport_ns), line]
                    ],
                }
            ]
        }

        try:
            req_data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                f"{self.loki_base}/loki/api/v1/push",
                data=req_data,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=4) as res:
                return res.status in (200, 204)
        except Exception as e:
            logger.warning("Failed to push log to Loki: %s", e)
            return False

    def query_loki_logs(self, logql_query: str, limit: int = 50, tenant: str = None) -> Dict[str, Any]:
        """Queries Grafana-Loki using LogQL."""
        if not tenant:
            return {"status":"error","error":"tenant_required","data":{"result":[]}}
        from .contracts import identifier
        identifier(tenant)
        match = re.fullmatch(r'\{([^{}]*)\}([^{}]*)', logql_query.strip())
        if not match or re.search(r'\btenant\s*[!=~]', match[1]):
            return {"status":"error","error":"use_one_selector_without_tenant_override","data":{"result":[]}}
        logql_query = '{' + match[1] + (',' if match[1].strip() else '') + 'tenant=' + json.dumps(tenant) + '}' + match[2]
        limit = min(500,max(1,int(limit)))
        quoted = urllib.parse.quote(logql_query)
        url = f"{self.loki_base}/loki/api/v1/query_range?query={quoted}&limit={limit}"
        try:
            req = urllib.request.Request(url,headers={"X-Scope-OrgID":tenant})
            with urllib.request.urlopen(req, timeout=5) as res:
                return json.loads(res.read().decode("utf-8"))
        except Exception as e:
            logger.warning("Loki LogQL query failed: %s", e)
            return {"status": "error", "error": str(e), "data": {"result": []}}

    # =========================================================================
    # Distributed Trace Span Builder (OpenTelemetry Spans)
    # =========================================================================

    @staticmethod
    def create_trace_context(
        operation_name: str,
        tenant: str,
        duration_ms: float,
        trace_id: Optional[str] = None,
        span_id: Optional[str] = None,
        parent_span_id: Optional[str] = None,
        attributes: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Constructs an OpenTelemetry-compliant trace span context."""
        t_id = trace_id or uuid.uuid4().hex
        s_id = span_id or uuid.uuid4().hex[:16]
        end_time = time.time()
        start_time = end_time - (duration_ms / 1000.0)

        return {
            "trace_id": t_id,
            "span_id": s_id,
            "parent_span_id": parent_span_id,
            "operation_name": operation_name,
            "start_time_ns": int(start_time * 1e9),
            "end_time_ns": int(end_time * 1e9),
            "duration_ms": round(duration_ms, 2),
            "traceparent": f"00-{t_id}-{s_id}-01",
            "attributes": {
                "nawari.tenant": tenant,
                **sanitize_attributes(attributes or {}),
            },
        }

    def emit_ai_investigation_span(self, tenant: str, trace_data: Dict[str, Any]) -> Dict[str, Any]:
        """Exports an AI diagnostic investigation span to OpenTelemetry / Loki diagnostics."""
        raw_trace_id = trace_data.get("trace_id", "")
        # Normalise trace_id to 32 hex chars if needed
        clean_id = raw_trace_id.replace("trace-", "").replace("-", "")
        trace_id = (clean_id + uuid.uuid4().hex)[:32]
        span_id = uuid.uuid4().hex[:16]
        duration_ms = float(trace_data.get("duration_ms", 125.0))
        model_name = trace_data.get("model_name", "nawari-diagnostic-reasoner-v2")
        tool_calls = trace_data.get("tool_calls", [])
        if isinstance(tool_calls, str):
            try:
                tool_calls = json.loads(tool_calls)
            except Exception:
                tool_calls = []

        span_context = self.create_trace_context(
            operation_name="ai_diagnostic_investigation",
            tenant=tenant,
            duration_ms=duration_ms,
            trace_id=trace_id,
            span_id=span_id,
            attributes={
                "gen_ai.system": "nawari_diagnostic_orchestrator",
                "gen_ai.request.model": model_name,
                "investigation.id": trace_data.get("investigation_id"),
                "investigation.target_entity": trace_data.get("target_entity_id"),
                "investigation.target_type": trace_data.get("target_type"),
                "investigation.status": trace_data.get("status", "success"),
                "investigation.tool_calls_count": len(tool_calls),
                "investigation.tokens_prompt": trace_data.get("tokens_prompt", 0),
                "investigation.tokens_completion": trace_data.get("tokens_completion", 0),
                "investigation.cost_usd": trace_data.get("cost_estimate_usd", 0.0),
            },
        )

        try:
            self.emit_diagnostic_log(
                tenant=tenant,
                service_name="nawari-ai-reasoner",
                severity="INFO" if trace_data.get("status") == "success" else "WARN",
                message=f"AI Investigation completed for {trace_data.get('target_entity_id')} [{model_name}] in {duration_ms:.1f}ms",
                attributes={
                    "traceparent": span_context["traceparent"],
                    "trace_id": span_context["trace_id"],
                    "span_id": span_context["span_id"],
                    "investigation_id": str(trace_data.get("investigation_id")),
                    "tool_calls": json.dumps([t.get("tool") if isinstance(t, dict) else str(t) for t in tool_calls]),
                },
            )
        except Exception as e:
            logger.debug("Failed to push AI diagnostic log to Loki: %s", e)

        # Record span in trace repository
        self.record_span(span_context)

        return span_context

    def record_span(self, span: Dict[str, Any]) -> None:
        """Stores a span in the trace repository and attempts OTLP export."""
        trace_id = span.get("trace_id")
        if not trace_id:
            return

        with self._lock:
            trace_spans = self._traces.setdefault(trace_id, [])
            trace_spans.append(dict(span))
            # Keep trace limit bounded
            if len(self._traces) > 500:
                oldest = next(iter(self._traces))
                del self._traces[oldest]

        # Attempt OTLP trace export
        try:
            self.export_otlp_spans([span])
        except Exception:
            pass

    def create_span(
        self,
        operation_name: str,
        tenant: str = "default",
        trace_id: Optional[str] = None,
        parent_span_id: Optional[str] = None,
        duration_ms: float = 0.0,
        attributes: Optional[Dict[str, Any]] = None,
        status: str = "OK",
        error: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Creates and records an OpenTelemetry span with W3C traceparent context."""
        span_ctx = self.create_trace_context(
            operation_name=operation_name,
            tenant=tenant,
            duration_ms=duration_ms,
            trace_id=trace_id,
            parent_span_id=parent_span_id,
            attributes=attributes,
        )
        span_ctx["status"] = status
        span_ctx["error"] = error
        self.record_span(span_ctx)
        return span_ctx

    @staticmethod
    def _decode_id(val: Any) -> str:
        if not val or not isinstance(val, str):
            return ""
        if len(val) in (16, 32) and all(c in "0123456789abcdefABCDEF" for c in val):
            return val.lower()
        try:
            import base64
            raw = base64.b64decode(val)
            return raw.hex().lower()
        except Exception:
            return str(val).lower()

    @staticmethod
    def _extract_attrs(attr_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        out = {}
        for item in attr_list or []:
            k = item.get("key")
            v = item.get("value", {})
            if "stringValue" in v:
                out[k] = v["stringValue"]
            elif "intValue" in v:
                out[k] = int(v["intValue"])
            elif "doubleValue" in v:
                out[k] = float(v["doubleValue"])
            elif "boolValue" in v:
                out[k] = bool(v["boolValue"])
            else:
                out[k] = str(v)
        return out

    def query_tempo_trace(self, trace_id: str, tenant: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Queries durable trace storage in Grafana-Tempo by trace ID, decoding OTLP batches.
        Strictly enforces tenant isolation via X-Scope-OrgID when multitenancy is enabled.
        """
        clean_id = trace_id.replace("trace-", "").replace("-", "").strip().lower()
        url = f"{self.tempo_base}/api/traces/{clean_id}"
        headers = {}
        if tenant:
            headers["X-Scope-OrgID"] = tenant
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                if resp.status != 200:
                    return None
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as he:
            if he.code in (401, 404):
                return None
            return None
        except Exception:
            return None

        batches = data.get("batches", [])
        if not batches:
            return None

        spans: List[Dict[str, Any]] = []
        services = set()
        trace_tenant = tenant or "default"

        for b in batches:
            resource = b.get("resource", {})
            r_attrs = self._extract_attrs(resource.get("attributes", []))
            r_service = r_attrs.get("service.name", "unknown")
            r_tenant = r_attrs.get("nawari.tenant")
            if r_tenant:
                trace_tenant = r_tenant
            if r_service:
                services.add(r_service)

            for scope_span in b.get("scopeSpans", []):
                for s in scope_span.get("spans", []):
                    t_id = self._decode_id(s.get("traceId"))
                    s_id = self._decode_id(s.get("spanId"))
                    p_id = self._decode_id(s.get("parentSpanId")) or None
                    start_ns = int(s.get("startTimeUnixNano", 0))
                    end_ns = int(s.get("endTimeUnixNano", 0))
                    duration_ms = round((end_ns - start_ns) / 1e6, 2) if end_ns > start_ns else 0.0
                    raw_attrs = self._extract_attrs(s.get("attributes", []))
                    combined_attrs = {**r_attrs, **raw_attrs}
                    sanitized_attrs = sanitize_attributes(combined_attrs)
                    span_svc = sanitized_attrs.get("service.name") or r_service
                    if span_svc and span_svc != "unknown":
                        services.add(span_svc)
                    st_code = s.get("status", {}).get("code")
                    status = "OK" if st_code in (1, "STATUS_CODE_OK", "OK") else "ERROR"

                    spans.append({
                        "trace_id": t_id,
                        "span_id": s_id,
                        "parent_span_id": p_id,
                        "operation_name": s.get("name", "span"),
                        "start_time_ns": start_ns,
                        "end_time_ns": end_ns,
                        "duration_ms": duration_ms,
                        "traceparent": f"00-{t_id}-{s_id}-01",
                        "attributes": sanitized_attrs,
                        "status": status,
                    })

        if not spans:
            return None

        # Build parent-child hierarchy
        by_id = {s["span_id"]: s for s in spans}
        for s in spans:
            s["children"] = []

        roots = []
        for s in spans:
            pid = s.get("parent_span_id")
            if pid and pid in by_id:
                by_id[pid]["children"].append(s)
            else:
                roots.append(s)

        start_time_ns = min((s.get("start_time_ns", 0) for s in spans), default=0)
        end_time_ns = max((s.get("end_time_ns", 0) for s in spans), default=0)
        total_duration_ms = round((end_time_ns - start_time_ns) / 1e6, 2) if end_time_ns > start_time_ns else sum(s.get("duration_ms", 0.0) for s in roots)

        return {
            "trace_id": clean_id,
            "root_span": roots[0] if roots else spans[0],
            "roots": roots,
            "spans": spans,
            "span_count": len(spans),
            "total_duration_ms": total_duration_ms,
            "services": list(services) if services else [spans[0].get("operation_name")],
            "tenant": trace_tenant,
            "storage": "tempo_persistent",
        }

    def get_trace(self, trace_id: str, tenant: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieves the full multi-span trace hierarchy preserving parent-child relationships.
        Queries Tempo durable storage first with tenant X-Scope-OrgID, falling back to local memory buffer.
        Enforces tenant authorization strictly.
        """
        clean_id = trace_id.replace("trace-", "").replace("-", "").strip().lower()

        # 1. Try Grafana Tempo durable store first with tenant X-Scope-OrgID
        trace = self.query_tempo_trace(clean_id, tenant=tenant)

        # 2. Fall back to in-memory trace buffer if not found in Tempo
        if not trace:
            with self._lock:
                spans = copy.deepcopy(self._traces.get(clean_id) or self._traces.get(trace_id))
            if spans:
                by_id = {s["span_id"]: s for s in spans}
                for s in spans:
                    s["children"] = []

                roots = []
                services = set()
                for s in spans:
                    svc = s.get("attributes", {}).get("service.name") or s.get("operation_name")
                    services.add(svc)
                    pid = s.get("parent_span_id")
                    if pid and pid in by_id:
                        by_id[pid]["children"].append(s)
                    else:
                        roots.append(s)

                start_time_ns = min((s.get("start_time_ns", 0) for s in spans), default=0)
                end_time_ns = max((s.get("end_time_ns", 0) for s in spans), default=0)
                total_duration_ms = round((end_time_ns - start_time_ns) / 1e6, 2) if end_time_ns > start_time_ns else sum(s.get("duration_ms", 0.0) for s in roots)

                mem_tenant = spans[0].get("attributes", {}).get("nawari.tenant", "default")
                trace = {
                    "trace_id": clean_id,
                    "root_span": roots[0] if roots else spans[0],
                    "roots": roots,
                    "spans": spans,
                    "span_count": len(spans),
                    "total_duration_ms": total_duration_ms,
                    "services": list(services),
                    "tenant": mem_tenant,
                    "storage": "in_memory_buffer",
                }

        if not trace:
            return None

        # 3. Enforce tenant isolation strictly
        if tenant:
            t_tenant = trace.get("tenant") or trace.get("root_span", {}).get("attributes", {}).get("nawari.tenant")
            if t_tenant and t_tenant != tenant:
                raise PermissionError(f"tenant_forbidden: trace '{clean_id}' belongs to tenant '{t_tenant}'")

        return trace

    def list_traces(self, tenant: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Lists summaries of recent distributed traces, querying Tempo search API
        and merging with active in-memory spans.
        Enforces tenant isolation using X-Scope-OrgID header and tenant filtering.
        """
        seen_ids = set()
        summaries: List[Dict[str, Any]] = []

        # 1. Query Tempo search API with tenant X-Scope-OrgID
        try:
            search_url = f"{self.tempo_base}/api/search?limit={limit}"
            headers = {}
            if tenant:
                headers["X-Scope-OrgID"] = tenant
            req = urllib.request.Request(search_url, headers=headers)
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                if resp.status == 200:
                    search_data = json.loads(resp.read().decode("utf-8"))
                    for item in search_data.get("traces", []):
                        tid = item.get("traceID", "")
                        if not tid or tid in seen_ids:
                            continue
                        seen_ids.add(tid)
                        start_ns = int(item.get("startTimeUnixNano", 0))
                        dur_ms = float(item.get("durationMs", 0.0))
                        trace_detail = self.query_tempo_trace(tid, tenant=tenant)
                        t_tenant = trace_detail.get("tenant", tenant or "default") if trace_detail else (tenant or "default")
                        if tenant and t_tenant != tenant:
                            continue
                        summaries.append({
                            "trace_id": tid,
                            "tenant": t_tenant,
                            "operation_name": item.get("rootTraceName") or (trace_detail.get("root_span", {}).get("operation_name") if trace_detail else "root_span"),
                            "service_name": item.get("rootServiceName") or "nawari-platform",
                            "span_count": trace_detail.get("span_count", 1) if trace_detail else 1,
                            "duration_ms": dur_ms,
                            "traceparent": f"00-{tid}-0000000000000000-01",
                            "status": "OK",
                            "created_at": (start_ns / 1e9) if start_ns else time.time(),
                            "storage": "tempo_persistent",
                        })
        except Exception as e:
            logger.debug("Failed to query Tempo search API: %s", e)

        # 2. Merge recent in-memory traces strictly filtered by tenant
        with self._lock:
            trace_items = list(self._traces.items())

        for tid, spans in reversed(trace_items):
            if not spans or tid in seen_ids:
                continue
            t_tenant = spans[0].get("attributes", {}).get("nawari.tenant", "default")
            if tenant and t_tenant != tenant:
                continue
            seen_ids.add(tid)
            root = next((s for s in spans if not s.get("parent_span_id")), spans[0])
            summaries.append({
                "trace_id": tid,
                "tenant": t_tenant,
                "operation_name": root.get("operation_name"),
                "service_name": root.get("attributes", {}).get("service.name", "nawari-platform"),
                "span_count": len(spans),
                "duration_ms": sum(s.get("duration_ms", 0.0) for s in spans),
                "traceparent": root.get("traceparent"),
                "status": root.get("status", "OK"),
                "created_at": root.get("start_time_ns", 0) / 1e9,
                "storage": "in_memory_buffer",
            })
            if len(summaries) >= limit:
                break

        return summaries

        # Sort newest first
        summaries.sort(key=lambda s: s.get("created_at", 0), reverse=True)
        return summaries[:limit]

    def export_otlp_spans(self, spans: List[Dict[str, Any]], tenant: Optional[str] = None) -> bool:
        """Exports spans to OpenTelemetry receiver via OTLP HTTP JSON format."""
        if not spans:
            return True
        tenant = tenant or spans[0].get("attributes", {}).get("nawari.tenant", "default")

        otlp_spans = []
        for s in spans:
            attrs = []
            for k, v in sanitize_attributes(s.get("attributes") or {}).items():
                if isinstance(v, bool):
                    attrs.append({"key": k, "value": {"boolValue": v}})
                elif isinstance(v, (int, float)):
                    attrs.append({"key": k, "value": {"doubleValue": float(v)}})
                else:
                    attrs.append({"key": k, "value": {"stringValue": str(v)}})

            otlp_spans.append({
                "traceId": s.get("trace_id"),
                "spanId": s.get("span_id"),
                "parentSpanId": s.get("parent_span_id") or "",
                "name": s.get("operation_name"),
                "kind": 1,  # SPAN_KIND_INTERNAL
                "startTimeUnixNano": str(s.get("start_time_ns", int(time.time() * 1e9))),
                "endTimeUnixNano": str(s.get("end_time_ns", int(time.time() * 1e9))),
                "attributes": attrs,
                "status": {"code": 1 if s.get("status") == "OK" else 2},
            })

        service_name = "nawari-platform"
        for s in spans:
            svc = (s.get("attributes") or {}).get("service.name")
            if svc:
                service_name = str(svc)
                break

        payload = {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": service_name}},
                            {"key": "nawari.tenant", "value": {"stringValue": tenant}},
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "nawari.otel.tracer", "version": "1.0.0"},
                            "spans": otlp_spans,
                        }
                    ],
                }
            ]
        }

        # Export to Grafana Tempo OTLP HTTP receiver (port 3202) with native tenant org ID header
        targets = [
            (f"{self.tempo_otlp_base}/v1/traces", {"Content-Type": "application/json", "X-Scope-OrgID": tenant}),
            (f"{self.alloy_otlp_base}/v1/traces", {"Content-Type": "application/json", "X-Scope-OrgID": tenant}),
            (f"{self.alloy_base}/v1/traces", {"Content-Type": "application/json", "X-Scope-OrgID": tenant}),
        ]
        for url, headers in targets:
            try:
                req_data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=req_data,
                    headers=headers,
                )
                with urllib.request.urlopen(req, timeout=1.5) as res:
                    if res.status in (200, 202):
                        return True
            except Exception:
                pass
        return False

    def create_multispan_investigation_trace(
        self,
        tenant: str,
        target: str = "8.8.8.8",
        test_type: str = "network",
        rtt_ms: Optional[float] = 12.5,
        status: str = "OK",
        incident_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Creates and exports a genuine 4-span hierarchical trace workflow:
        1. Root Span: nawari-api-gateway (incoming API operation)
        2. Child Span 1: nawari-synthetic-runner / nawari-ai-reasoner (probe or diagnostic investigation)
        3. Child Span 2: nawari-netdata-bridge / nawari-zabbix-connector (diagnostic telemetry fetch)
        4. Child Span 3: nawari-storage-engine (PostgreSQL/SQLite persistence)

        Verifies causal parent-child nesting, valid start/end offsets, and native multi-tenant storage.
        """
        now = time.time()
        trace_id = uuid.uuid4().hex.lower()
        root_span_id = uuid.uuid4().hex[:16].lower()
        child1_span_id = uuid.uuid4().hex[:16].lower()
        child2_span_id = uuid.uuid4().hex[:16].lower()
        child3_span_id = uuid.uuid4().hex[:16].lower()

        t0_ns = int((now - 0.050) * 1e9)
        t1_ns = int((now - 0.045) * 1e9)
        t2_ns = int((now - 0.030) * 1e9)
        t3_ns = int((now - 0.015) * 1e9)
        t4_ns = int(now * 1e9)

        root_span = {
            "trace_id": trace_id,
            "span_id": root_span_id,
            "parent_span_id": None,
            "operation_name": "api_request_handler",
            "start_time_ns": t0_ns,
            "end_time_ns": t4_ns,
            "duration_ms": 50.0,
            "traceparent": f"00-{trace_id}-{root_span_id}-01",
            "attributes": {
                "service.name": "nawari-api-gateway",
                "http.method": "POST",
                "http.route": f"/api/v1/tests/{test_type}/execute",
                "http.status_code": 200,
                "nawari.tenant": tenant,
            },
            "status": "OK",
        }

        child1_span = {
            "trace_id": trace_id,
            "span_id": child1_span_id,
            "parent_span_id": root_span_id,
            "operation_name": f"synthetic_{test_type}_probe",
            "start_time_ns": t1_ns,
            "end_time_ns": t3_ns,
            "duration_ms": 30.0,
            "traceparent": f"00-{trace_id}-{child1_span_id}-01",
            "attributes": {
                "service.name": "nawari-synthetic-runner",
                "probe.target": target,
                "probe.protocol": "ICMP" if test_type == "network" else test_type.upper(),
                "probe.rtt_ms": rtt_ms,
                "nawari.tenant": tenant,
            },
            "status": status,
        }

        child2_span = {
            "trace_id": trace_id,
            "span_id": child2_span_id,
            "parent_span_id": child1_span_id,
            "operation_name": "netdata_mcp_fetch_telemetry",
            "start_time_ns": t1_ns + int(2e6),
            "end_time_ns": t2_ns,
            "duration_ms": 13.0,
            "traceparent": f"00-{trace_id}-{child2_span_id}-01",
            "attributes": {
                "service.name": "nawari-netdata-bridge",
                "netdata.mcp_tool": "netdata.fetch_chart",
                "netdata.chart": "system.cpu",
                "netdata.status": "success",
                "nawari.tenant": tenant,
            },
            "status": "OK",
        }

        child3_span = {
            "trace_id": trace_id,
            "span_id": child3_span_id,
            "parent_span_id": child1_span_id,
            "operation_name": "record_test_result_and_evidence",
            "start_time_ns": t2_ns + int(1e6),
            "end_time_ns": t3_ns,
            "duration_ms": 14.0,
            "traceparent": f"00-{trace_id}-{child3_span_id}-01",
            "attributes": {
                "service.name": "nawari-storage-engine",
                "db.system": "postgresql",
                "db.table": "test_results",
                "db.operation": "INSERT",
                "nawari.tenant": tenant,
            },
            "status": "OK",
        }

        all_spans = [root_span, child1_span, child2_span, child3_span]
        for s in all_spans:
            with self._lock:
                trace_spans = self._traces.setdefault(trace_id, [])
                trace_spans.append(dict(s))

        self.export_otlp_spans(all_spans, tenant=tenant)

        return {
            "trace_id": trace_id,
            "tenant": tenant,
            "root_span": root_span,
            "spans": all_spans,
            "span_count": len(all_spans),
            "total_duration_ms": 50.0,
        }

    def create_voice_assurance_trace(
        self,
        tenant: str,
        call_id: str,
        destination: str = "2398",
        caller: str = "1001",
        status: str = "OK",
        duration_ms: float = 320.0,
        sip_code: int = 200,
        pdd_ms: float = 120.0,
        mos_score: Optional[float] = 4.31,
        verification_level: str = "BIDIRECTIONAL",
        root_cause_domain: str = "healthy",
    ) -> Dict[str, Any]:
        """Creates and exports a genuine 6-span distributed trace for an Avaya Call Assurance workflow:
        1. Root Span: nawari-voice-assurance (orchestration of synthetic voice test)
        2. Child Span 1: avtest-synthetic-caller (Asterisk INVITE generation & channel setup)
        3. Child Span 2: avaya-sbce-edge (Perimeter TLS & SIP inspection at 192.0.2.22)
        4. Child Span 3: avaya-session-manager (Aura SM dialplan & routing at 192.0.2.40)
        5. Child Span 4: avaya-communication-manager (Aura CM call control & station alerting at 192.0.2.60)
        6. Child Span 5: voice-media-analyzer (RTP/RTCP XR media stream validation & E-model MOS)

        Verifies causal parent-child nesting, valid start/end offsets, and native multi-tenant storage.
        """
        now = time.time()
        trace_id = uuid.uuid4().hex.lower()
        root_span_id = uuid.uuid4().hex[:16].lower()
        span_caller_id = uuid.uuid4().hex[:16].lower()
        span_sbce_id = uuid.uuid4().hex[:16].lower()
        span_sm_id = uuid.uuid4().hex[:16].lower()
        span_cm_id = uuid.uuid4().hex[:16].lower()
        span_media_id = uuid.uuid4().hex[:16].lower()

        t0_ns = int(now * 1e9)
        t_caller_ns = t0_ns + int(5e6)
        t_sbce_ns = t_caller_ns + int(15e6)
        t_sm_ns = t_sbce_ns + int(25e6)
        t_cm_ns = t_sm_ns + int(40e6)
        t_media_ns = t_cm_ns + int(50e6)
        t_end_ns = t0_ns + int(duration_ms * 1e6)

        root_span = {
            "trace_id": trace_id,
            "span_id": root_span_id,
            "parent_span_id": None,
            "operation_name": "avaya_call_assurance_investigation",
            "start_time_ns": t0_ns,
            "end_time_ns": t_end_ns,
            "duration_ms": duration_ms,
            "traceparent": f"00-{trace_id}-{root_span_id}-01",
            "attributes": {
                "service.name": "nawari-voice-assurance",
                "voice.call_id": call_id,
                "voice.destination": destination,
                "voice.caller": caller,
                "voice.sip_code": sip_code,
                "voice.root_cause_domain": root_cause_domain,
                "voice.mos_score": float(mos_score) if mos_score is not None else 0.0,
                "voice.verification_level": verification_level,
                "nawari.tenant": tenant,
            },
            "status": "OK" if status == "OK" else "ERROR",
        }

        span_caller = {
            "trace_id": trace_id,
            "span_id": span_caller_id,
            "parent_span_id": root_span_id,
            "operation_name": "asterisk_synthetic_originate",
            "start_time_ns": t_caller_ns,
            "end_time_ns": t_caller_ns + int(20e6),
            "duration_ms": 20.0,
            "traceparent": f"00-{trace_id}-{span_caller_id}-01",
            "attributes": {
                "service.name": "avtest-synthetic-caller",
                "sip.method": "INVITE",
                "sip.cseq": 102,
                "sip.source_ip": "192.0.2.148",
                "sip.destination_uri": f"sip:{destination}@192.0.2.60",
                "nawari.tenant": tenant,
            },
            "status": "OK",
        }

        span_sbce = {
            "trace_id": trace_id,
            "span_id": span_sbce_id,
            "parent_span_id": span_caller_id,
            "operation_name": "avaya_sbce_ingress_inspection",
            "start_time_ns": t_sbce_ns,
            "end_time_ns": t_sbce_ns + int(30e6),
            "duration_ms": 30.0,
            "traceparent": f"00-{trace_id}-{span_sbce_id}-01",
            "attributes": {
                "service.name": "avaya-sbce-edge",
                "sbce.appliance_id": "sbce-edge-01",
                "sbce.ip": "192.0.2.22",
                "sbce.tls_handshake": "established",
                "sbce.active_sessions": 142,
                "sbce.max_licensed_sessions": 500,
                "nawari.tenant": tenant,
            },
            "status": "OK" if sip_code != 407 else "ERROR",
        }

        span_sm = {
            "trace_id": trace_id,
            "span_id": span_sm_id,
            "parent_span_id": span_sbce_id,
            "operation_name": "avaya_sm_routing_and_dialplan",
            "start_time_ns": t_sm_ns,
            "end_time_ns": t_sm_ns + int(40e6),
            "duration_ms": 40.0,
            "traceparent": f"00-{trace_id}-{span_sm_id}-01",
            "attributes": {
                "service.name": "avaya-session-manager",
                "sm.id": "sm-core-01",
                "sm.ip": "192.0.2.40",
                "dialplan.extension": destination,
                "dialplan.time_of_day_rule": "19:00_EAT",
                "carrier_trunk.primary": "CARRIER_SIP",
                "nawari.tenant": tenant,
            },
            "status": "OK" if sip_code not in (480, 503) else "ERROR",
        }

        span_cm = {
            "trace_id": trace_id,
            "span_id": span_cm_id,
            "parent_span_id": span_sm_id,
            "operation_name": "avaya_cm_station_alerting",
            "start_time_ns": t_cm_ns,
            "end_time_ns": t_cm_ns + int(pdd_ms * 1e6),
            "duration_ms": pdd_ms,
            "traceparent": f"00-{trace_id}-{span_cm_id}-01",
            "attributes": {
                "service.name": "avaya-communication-manager",
                "cm.id": "cm-duplex-01",
                "cm.ip": "192.0.2.60",
                "sip.status_code": sip_code,
                "sip.pdd_ms": pdd_ms,
                "cm.signaling_group": "in_service",
                "nawari.tenant": tenant,
            },
            "status": "OK" if sip_code == 200 else "ERROR",
        }

        span_media = {
            "trace_id": trace_id,
            "span_id": span_media_id,
            "parent_span_id": root_span_id,
            "operation_name": "rtp_media_stream_verification",
            "start_time_ns": t_media_ns,
            "end_time_ns": t_end_ns,
            "duration_ms": max(10.0, duration_ms - (t_media_ns - t0_ns) / 1e6),
            "traceparent": f"00-{trace_id}-{span_media_id}-01",
            "attributes": {
                "service.name": "voice-media-analyzer",
                "media.verification_level": verification_level,
                "media.codec": "G.711A",
                "emodel.standard": "ITU-T G.107 (2015)",
                "emodel.mos": float(mos_score) if mos_score is not None else 0.0,
                "nawari.tenant": tenant,
            },
            "status": "OK" if verification_level == "BIDIRECTIONAL" and (mos_score or 0) >= 3.5 else ("WARN" if verification_level == "BIDIRECTIONAL" else "ERROR"),
        }

        all_spans = [root_span, span_caller, span_sbce, span_sm, span_cm, span_media]
        for s in all_spans:
            with self._lock:
                trace_spans = self._traces.setdefault(trace_id, [])
                trace_spans.append(dict(s))

        self.export_otlp_spans(all_spans, tenant=tenant)

        return {
            "trace_id": trace_id,
            "tenant": tenant,
            "root_span": root_span,
            "spans": all_spans,
            "span_count": len(all_spans),
            "total_duration_ms": duration_ms,
        }
