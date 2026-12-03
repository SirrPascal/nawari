"""Netdata Live Telemetry and MCP Bridge.

Provides a safe, non-disruptive proof-of-concept bridge connecting Nawari to local Netdata
Agent and Parent instances via official REST APIs and Model Context Protocol (MCP).
Includes a hardened NetdataSecurityGateway enforcing bounds validation, concurrency limits,
tenant-scoped rate limiting, sensitive attribute redaction, and audit logging.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger("nawari.netdata_bridge")

SAFE_MCP_TOOLS = {
    "list_nodes",
    "list_metrics",
    "get_metrics_details",
    "get_nodes_details",
    "list_raised_alerts",
    "list_running_alerts",
    "list_alert_transitions",
    "query_metrics",
    "find_anomalous_metrics",
    "find_correlated_metrics",
    "find_unstable_metrics",
}

SAFE_FUNCTIONS = {
    "sensors",
    "docker:container-ls",
    "netdata-metrics-cardinality",
}

SENSITIVE_KEYS = {
    "token",
    "secret",
    "password",
    "claim_token",
    "cloud_bearer",
    "stream_key",
    "certificate",
    "api_key",
    "auth",
}


class NetdataSecurityGateway:
    """Security gateway enforcing argument bounds, concurrency, rate limits, redaction, and audit logging."""

    def __init__(
        self,
        max_concurrent: int = 5,
        rate_limit_per_minute: int = 30,
        store: Optional[Any] = None,
    ):
        self.semaphore = threading.Semaphore(max_concurrent)
        self.rate_limit_per_minute = rate_limit_per_minute
        self.store = store
        self._lock = threading.Lock()
        self._request_history: Dict[str, List[float]] = {}
        self._audit_log: List[Dict[str, Any]] = []

    def check_rate_limit(self, client_id: str = "default", tenant: str = "default", tool_name: str = "query", target: str = "netdata") -> Optional[str]:
        """Enforces sliding-window rate limit per tenant/client (database-backed if store provided) and returns reservation ID."""
        if self.store and hasattr(self.store, "check_and_reserve_mcp_rate_limit"):
            return self.store.check_and_reserve_mcp_rate_limit(
                tenant=tenant,
                client_id=client_id,
                tool_name=tool_name,
                target=target,
                max_per_minute=self.rate_limit_per_minute,
            )
        elif self.store and hasattr(self.store, "check_mcp_rate_limit"):
            self.store.check_mcp_rate_limit(tenant=tenant, client_id=client_id, max_per_minute=self.rate_limit_per_minute)
            return None

        now = time.time()
        with self._lock:
            history = self._request_history.setdefault(client_id, [])
            cutoff = now - 60.0
            self._request_history[client_id] = [t for t in history if t > cutoff]
            if len(self._request_history[client_id]) >= self.rate_limit_per_minute:
                raise PermissionError("rate_limit_exceeded: maximum 30 requests per minute allowed")
            self._request_history[client_id].append(now)
        return None

    def validate_arguments(self, tool_name: str, arguments: Dict[str, Any]) -> None:
        """Bounds-checks arguments for MCP tools and functions."""
        if not isinstance(arguments, dict):
            raise ValueError("arguments_must_be_dict")

        # 1. points
        if "points" in arguments:
            pts = arguments["points"]
            if not isinstance(pts, int) or pts < 1 or pts > 2000:
                raise ValueError("argument_points_out_of_bounds: must be integer between 1 and 2000")

        # 2. after and before
        if "after" in arguments:
            after = arguments["after"]
            if isinstance(after, (int, float)):
                if abs(after) > 1e11:
                    raise ValueError("argument_after_out_of_bounds")
            elif isinstance(after, str):
                if len(after) > 64:
                    raise ValueError("argument_after_too_long")

        if "before" in arguments:
            before = arguments["before"]
            if isinstance(before, (int, float)):
                if abs(before) > 1e11:
                    raise ValueError("argument_before_out_of_bounds")
            elif isinstance(before, str):
                if len(before) > 64:
                    raise ValueError("argument_before_too_long")

        # 3. group
        if "group" in arguments:
            grp = arguments["group"]
            valid_groups = {"average", "min", "max", "sum", "median", "stddev", "cv"}
            if grp not in valid_groups:
                raise ValueError(f"invalid_grouping_function: must be one of {valid_groups}")

        # 4. metric_context
        if "metric_context" in arguments:
            mc = arguments["metric_context"]
            if not isinstance(mc, str) or len(mc) > 128:
                raise ValueError("invalid_metric_context: must be string under 128 chars")

        # 5. function / name for execute_function
        if tool_name == "execute_function":
            fn = arguments.get("function") or arguments.get("name")
            if not fn or fn not in SAFE_FUNCTIONS:
                raise PermissionError(f"function_forbidden: '{fn}' is not in safe functions allowlist ({SAFE_FUNCTIONS})")

    @classmethod
    def redact_sensitive_data(cls, data: Any) -> Any:
        """Recursively redacts credentials and sensitive attributes."""
        if isinstance(data, dict):
            redacted = {}
            for k, v in data.items():
                if any(s in k.lower() for s in SENSITIVE_KEYS):
                    redacted[k] = "[REDACTED]"
                else:
                    redacted[k] = cls.redact_sensitive_data(v)
            return redacted
        elif isinstance(data, list):
            return [cls.redact_sensitive_data(item) for item in data]
        return data

    def record_audit(
        self,
        tenant: str,
        tool_name: str,
        target: str,
        duration_ms: float,
        status: str,
        error: Optional[str] = None,
        client_id: str = "default",
        audit_id: Optional[str] = None,
    ) -> None:
        """Records an audit trail event for Netdata MCP/function invocations (durable if store provided)."""
        entry = {
            "timestamp": time.time(),
            "tenant": tenant,
            "tool_name": tool_name,
            "target": target,
            "duration_ms": round(duration_ms, 2),
            "status": status,
            "error": error,
            "client_id": client_id,
            "audit_id": audit_id,
        }
        with self._lock:
            self._audit_log.append(entry)
            if len(self._audit_log) > 200:
                self._audit_log.pop(0)

        if self.store and hasattr(self.store, "record_mcp_audit_log"):
            try:
                self.store.record_mcp_audit_log(
                    tenant=tenant,
                    tool_name=tool_name,
                    target=target,
                    duration_ms=duration_ms,
                    status=status,
                    error=error,
                    client_id=client_id,
                    audit_id=audit_id,
                )
            except Exception as e:
                logger.warning("Failed to persist MCP audit log to store: %s", e)

        logger.info("NETDATA_MCP_AUDIT: %s", json.dumps(entry))

    def get_audit_log(self, tenant: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieves durable audit logs from store if available, or in-memory fallback."""
        if self.store and hasattr(self.store, "list_mcp_audit_logs"):
            try:
                return self.store.list_mcp_audit_logs(tenant=tenant or "default", limit=limit)
            except Exception as e:
                logger.warning("Failed to read audit logs from store: %s", e)
        with self._lock:
            logs = list(self._audit_log)
        if tenant:
            logs = [e for e in logs if e.get("tenant") == tenant]
        return logs[-limit:]


class NetdataLiveBridge:
    """Read-only bridge to local Netdata Agent REST APIs and MCP interface."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:19999",
        timeout: float = 2.5,
        gateway: Optional[NetdataSecurityGateway] = None,
        store: Optional[Any] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.store = store
        self.gateway = gateway or NetdataSecurityGateway(store=store)

    def _http_get_json(self, path: str) -> Optional[Dict[str, Any]]:
        url = f"{self.base_url}{path}"
        try:
            req = urllib.request.Request(
                url,
                headers={"Accept": "application/json", "User-Agent": "Nawari-Netdata-Bridge/1.0"},
            )
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            logger.debug(f"Failed to fetch {url}: {e}")
        return None

    def get_live_telemetry(self, interface="en0") -> Dict[str, Any]:
        """Discovers node identity, active metrics, genuine alerts, and ML anomaly rates."""
        info = self._http_get_json("/api/v1/info")
        if not info:
            return {"status": "unavailable", "message": "Netdata agent is offline or unreachable."}

        # 1. Host Metadata
        hostname = info.get("mirrored_hosts", ["unknown"])[0]
        node_id = (info.get("mirrored_hosts_status") or [{}])[0].get("node_id", "unknown")
        guid = info.get("uid", "unknown")
        version = info.get("version", "unknown")
        os_name = info.get("os_name", "unknown")
        cores = int(info.get("cores_total") or 1)
        total_ram_gb = round(float(info.get("ram_total") or 0) / (1024**3), 2)
        total_disk_gb = round(float(info.get("total_disk_space") or 0) / (1024**3), 2)
        cloud_status = "claimed" if info.get("agent-claimed") else "unclaimed"
        cloud_online = bool(info.get("cloud-available"))
        streams_to = (info.get("host_labels") or {}).get("_streams_to")

        # 2. Storage & ML Info
        ml_info = info.get("ml-info") or {}
        ml_enabled = ml_info.get("enabled", False)
        storage_quota_mb = info.get("multidb-disk-quota", 1024)
        page_cache_mb = info.get("page-cache-size", 32)
        charts_count = info.get("charts-count", 0)
        metrics_count = info.get("metrics-count", 0)

        # 3. Active Health Alarms
        alarms_raw = self._http_get_json("/api/v1/alarms") or {}
        active_alarms = []
        for name, a in (alarms_raw.get("alarms") or {}).items():
            status = a.get("status", "NORMAL")
            if status in {"WARNING", "CRITICAL"}:
                active_alarms.append({
                    "alarm_id": name,
                    "name": a.get("name") or name,
                    "chart": a.get("chart"),
                    "status": status.lower(),
                    "family": a.get("family"),
                    "info": a.get("info"),
                    "value": a.get("value"),
                    "units": a.get("units"),
                    "last_updated": a.get("last_updated"),
                })

        # 4. CPU Utilization History (last 60 seconds, 10 samples)
        now = int(time.time())
        cpu_raw = self._http_get_json(f"/api/v1/data?chart=system.cpu&after={now - 60}&before={now}&points=10&group=average&format=json")
        cpu_samples = []
        latest_cpu_user = 0.0
        latest_cpu_system = 0.0
        if cpu_raw and cpu_raw.get("data"):
            labels = cpu_raw.get("labels", [])
            user_idx = labels.index("user") if "user" in labels else 1
            sys_idx = labels.index("system") if "system" in labels else 3
            for row in reversed(cpu_raw["data"]):
                t, u, s = row[0], float(row[user_idx] or 0), float(row[sys_idx] or 0)
                cpu_samples.append({"time": t, "user_pct": round(u, 2), "system_pct": round(s, 2), "total_pct": round(u + s, 2)})
            if cpu_samples:
                latest_cpu_user = cpu_samples[-1]["user_pct"]
                latest_cpu_system = cpu_samples[-1]["system_pct"]

        # 5. RAM Utilization History
        ram_raw = self._http_get_json(f"/api/v1/data?chart=system.ram&after={now - 60}&before={now}&points=10&group=average&format=json")
        ram_samples = []
        latest_ram_used_mb = 0.0
        if ram_raw and ram_raw.get("data"):
            labels = ram_raw.get("labels", [])
            used_idx = labels.index("used") if "used" in labels else 1
            free_idx = labels.index("free") if "free" in labels else 2
            for row in reversed(ram_raw["data"]):
                t = row[0]
                used = float(row[used_idx] or 0)
                free = float(row[free_idx] or 0) if len(row) > free_idx else 0
                ram_samples.append({"time": t, "used_mb": round(used, 1), "free_mb": round(free, 1)})
            if ram_samples:
                latest_ram_used_mb = ram_samples[-1]["used_mb"]

        # 6. Network Traffic (net.en0 or active interface)
        net_raw = self._http_get_json(f"/api/v1/data?chart=net.{interface}&after={now - 60}&before={now}&points=10&group=average&format=json")
        net_samples = []
        latest_net_in_kbps = 0.0
        latest_net_out_kbps = 0.0
        if net_raw and net_raw.get("data"):
            labels = net_raw.get("labels", [])
            rec_idx = labels.index("received") if "received" in labels else 1
            sent_idx = labels.index("sent") if "sent" in labels else 2
            for row in reversed(net_raw["data"]):
                t = row[0]
                rec = abs(float(row[rec_idx] or 0))
                sent = abs(float(row[sent_idx] or 0))
                net_samples.append({"time": t, "in_kbps": round(rec, 1), "out_kbps": round(sent, 1)})
            if net_samples:
                latest_net_in_kbps = net_samples[-1]["in_kbps"]
                latest_net_out_kbps = net_samples[-1]["out_kbps"]

        # 7. ML Anomaly Rate and Top Anomalous Metrics
        anomaly_rate_pct = 0.0
        anomalies_list = []
        try:
            mcp_res = self.mcp_query("find_anomalous_metrics", {"after": -1800, "before": 0})
            if mcp_res and "results" in mcp_res:
                results = mcp_res.get("results") or []
                for r in results[:8]:
                    anomalies_list.append({
                        "anomaly_rate_pct": round(float(r[0]), 2),
                        "metric_context": r[7],
                        "dimension": r[9],
                        "samples": int(r[4]),
                        "anomalous_samples": int(r[5]),
                    })
                if anomalies_list:
                    anomaly_rate_pct = round(max((a["anomaly_rate_pct"] for a in anomalies_list), default=0.0), 2)
        except Exception:
            pass

        # Read the agent's state without initiating a connection to a parent.
        streaming_enabled = bool(info.get("stream-enabled"))
        streaming_info = {
            "configured": streaming_enabled,
            "destination": streams_to,
            "status": "reported" if streams_to else "unknown" if streaming_enabled else "disabled",
            "status_description": "Parent reported by the local Netdata agent" if streams_to else
                                  "The agent did not report a connected parent",
            "local_storage_mode": "dbengine",
            "local_disk_quota_mb": storage_quota_mb,
            "page_cache_mb": page_cache_mb,
        }

        disk = self._http_get_json(f"/api/v1/data?chart=disk_space.%2F&after={now - 60}&before={now}&points=3&format=json") or {}
        disk_used = None
        if "used" in disk.get("labels", []):
            index = disk["labels"].index("used")
            disk_used = next((round(float(row[index]), 2) for row in disk.get("data", [])
                              if len(row) > index and row[index] is not None), None)

        return {
            "status": "connected",
            "node": {
                "hostname": hostname,
                "node_id": node_id,
                "machine_guid": guid,
                "agent_version": version,
                "os_name": os_name,
                "cores": cores,
                "ram_total_gb": total_ram_gb,
                "disk_total_gb": total_disk_gb,
            },
            "cloud": {
                "claimed": cloud_status == "claimed",
                "available": cloud_online,
                "streams_to": streams_to,
            },
            "streaming": streaming_info,
            "database_engine": {
                "mode": "dbengine",
                "disk_quota_mb": storage_quota_mb,
                "page_cache_mb": page_cache_mb,
                "charts_count": charts_count,
                "metrics_count": metrics_count,
            },
            "kpis": {
                "cpu_utilization_pct": round(latest_cpu_user + latest_cpu_system, 1) if cpu_samples else None,
                "disk_used_gib": disk_used,
                "network_interface": interface,
                "ram_used_gb": round(latest_ram_used_mb / 1024, 2) if ram_samples else None,
                "net_in_mbps": round(latest_net_in_kbps / 1000, 2) if net_samples else None,
                "net_out_mbps": round(latest_net_out_kbps / 1000, 2) if net_samples else None,
                "active_alarm_count": len(active_alarms),
                "max_anomaly_rate_pct": anomaly_rate_pct,
            },
            "series": {
                "cpu": cpu_samples,
                "ram": ram_samples,
                "network": net_samples,
            },
            "alarms": active_alarms,
            "anomalies": anomalies_list,
            "ml_info": {
                "enabled": ml_enabled,
                "training_window_hours": round(ml_info.get("training-window", 21600) / 3600, 1),
                "kmeans_iterations": ml_info.get("max-kmeans-iters", 1000),
                "anomaly_threshold": ml_info.get("dimension-anomaly-score-threshold", 0.99),
            },
            "queried_at": time.time(),
        }

    def _execute_mcp_rpc(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Dispatches an MCP tool call to the local Netdata JSON-RPC endpoint."""
        payload = {
            "jsonrpc": "2.0",
            "id": int(time.time() * 1000),
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }

        req = urllib.request.Request(
            f"{self.base_url}/mcp",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "Nawari-MCP-Bridge/1.0"},
        )

        with urllib.request.urlopen(req, timeout=self.timeout + 2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if "error" in data:
                raise RuntimeError(data["error"].get("message") or "mcp_tool_execution_failed")
            content = data.get("result", {}).get("content", [])
            if content and content[0].get("type") == "text":
                return json.loads(content[0]["text"])
            return data.get("result", {})

    def mcp_query(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        tenant: str = "default",
        client_id: str = "default",
    ) -> Dict[str, Any]:
        """Executes a safe read-only Netdata MCP tool query or safe function via JSON-RPC / REST."""
        if tool_name not in SAFE_MCP_TOOLS and tool_name != "execute_function":
            raise PermissionError(f"mcp_tool_forbidden: '{tool_name}' is not in the safe read-only allowlist")

        self.gateway.validate_arguments(tool_name, arguments)
        audit_id = self.gateway.check_rate_limit(
            client_id=client_id,
            tenant=tenant,
            tool_name=tool_name,
            target=str(arguments.get("endpoint_id") or arguments.get("chart") or arguments.get("function") or "local_parent"),
        )

        start_time = time.time()
        acquired = self.gateway.semaphore.acquire(timeout=5.0)
        if not acquired:
            raise TimeoutError("concurrency_limit_exceeded: maximum concurrent Netdata operations reached")

        try:
            if tool_name == "execute_function":
                fn = arguments.get("function") or arguments.get("name")
                # Try REST API directly first (unauthenticated safe function support)
                res = self._http_get_json(f"/api/v1/function?function={urllib.parse.quote(str(fn))}")
                if not res or res.get("status") in (401, 403, 412, 500):
                    # Fall back to MCP tool
                    res = self._execute_mcp_rpc("execute_function", arguments)
            else:
                res = self._execute_mcp_rpc(tool_name, arguments)

            duration_ms = (time.time() - start_time) * 1000.0
            self.gateway.record_audit(
                tenant=tenant,
                tool_name=tool_name,
                target=str(arguments),
                duration_ms=duration_ms,
                status="success",
                client_id=client_id,
                audit_id=audit_id,
            )
            return self.gateway.redact_sensitive_data(res)
        except Exception as exc:
            duration_ms = (time.time() - start_time) * 1000.0
            self.gateway.record_audit(
                tenant=tenant,
                tool_name=tool_name,
                target=str(arguments),
                duration_ms=duration_ms,
                status="failed",
                error=str(exc),
                client_id=client_id,
                audit_id=audit_id,
            )
            raise
        finally:
            self.gateway.semaphore.release()
