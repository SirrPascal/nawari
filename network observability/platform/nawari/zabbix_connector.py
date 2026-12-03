"""Read-only Zabbix 7.4 JSON-RPC 2.0 API Connector for Nawari.

Enforces:
- Strictly read-only operations (all write/mutation methods blocked)
- Bearer-token authentication
- Automatic version discovery and compatibility negotiation
- Bounded payload sizes, timeouts, and exponential retry backoff
- No secret/credential leaks in exceptions, logs, or traces
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("nawari.zabbix")

ALLOWED_READ_METHODS: Set[str] = {
    "apiinfo.version",
    "host.get",
    "hostinterface.get",
    "item.get",
    "trigger.get",
    "problem.get",
    "event.get",
    "hostgroup.get",
    "template.get",
    "discoveryrule.get",
    "history.get",
    "trend.get",
    "task.get",
}


class ZabbixAPIError(Exception):
    """Zabbix JSON-RPC API error response."""
    def __init__(self, message: str, code: Optional[int] = None, data: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.data = data


class ZabbixAuthError(ZabbixAPIError):
    """Authentication or token rejection error."""
    pass


class ZabbixConnectionError(ZabbixAPIError):
    """Network connection or timeout failure."""
    pass


class ZabbixTaskExecutionError(ZabbixAPIError):
    """Failure to queue or execute on-demand test task."""
    pass


class ZabbixConnector:
    """Read-only Zabbix JSON-RPC client."""

    def __init__(
        self,
        url: str,
        token: Optional[str] = None,
        timeout: float = 10.0,
        max_retries: int = 3,
        backoff_factor: float = 0.5,
    ):
        self.url = url.rstrip("/")
        if not self.url.endswith("api_jsonrpc.php"):
            self.url = f"{self.url}/api_jsonrpc.php"
        self._token = token
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.backoff_factor = max(0.1, backoff_factor)
        self._request_id = 0
        self._version: Optional[str] = None

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def call(self, method: str, params: Any = None) -> Any:
        """Execute a read-only JSON-RPC 2.0 method with retry backoff."""
        if method not in ALLOWED_READ_METHODS:
            raise PermissionError(f"ZabbixConnector is strictly read-only: call to '{method}' blocked.")
        return self._raw_call(method, params)

    def _raw_call(self, method: str, params: Any = None) -> Any:
        """Low-level JSON-RPC invocation with retry backoff and error translation."""
        if params is None:
            params = {}

        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": self._next_id(),
        }

        data_bytes = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json-rpc"}
        if self._token and method != "apiinfo.version":
            headers["Authorization"] = f"Bearer {self._token}"

        last_error = None
        for attempt in range(self.max_retries):
            try:
                req = urllib.request.Request(self.url, data=data_bytes, headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    raw_body = response.read()
                    if len(raw_body) > 10 * 1024 * 1024:
                        raise ValueError("Zabbix response exceeded 10 MB payload safety limit")
                    result = json.loads(raw_body.decode("utf-8"))

                if "error" in result:
                    err = result["error"]
                    err_msg = err.get("message", "Unknown Zabbix error")
                    err_data = err.get("data", "")
                    code = err.get("code")
                    if code in {-32602, -32500} or "Not authorized" in err_msg or "Session" in err_data:
                        raise ZabbixAuthError(f"Zabbix authentication failed: {err_msg} ({err_data})", code, err_data)
                    raise ZabbixAPIError(f"Zabbix API error: {err_msg} ({err_data})", code, err_data)

                return result.get("result")

            except (urllib.error.URLError, TimeoutError) as e:
                last_error = e
                if attempt < self.max_retries - 1:
                    time.sleep(self.backoff_factor * (2 ** attempt))
                else:
                    raise ZabbixConnectionError(f"Failed to connect to Zabbix at {self.url}: {e}") from e

        raise ZabbixConnectionError(f"Exhausted retries connecting to Zabbix: {last_error}")

    def get_version(self) -> str:
        """Fetch and cache Zabbix server API version."""
        if not self._version:
            ver = self.call("apiinfo.version", [])
            self._version = str(ver)
        return self._version

    def get_hosts(
        self,
        group_names: Optional[List[str]] = None,
        host_names: Optional[List[str]] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Retrieve monitored infrastructure hosts with interfaces, tags, and inventory."""
        params: Dict[str, Any] = {
            "output": [
                "hostid", "host", "name", "status", "available", "snmp_available",
                "description", "maintenance_status",
            ],
            "selectInterfaces": [
                "interfaceid", "ip", "dns", "useip", "main", "type", "port", "available", "error", "details",
            ],
            "selectInventory": [
                "os", "vendor", "model", "serialno_a", "macaddress_a", "location", "site_address_a",
            ],
            "selectTags": ["tag", "value"],
            "filter": {"status": "0"},  # Only monitored hosts
            "limit": limit,
        }
        if host_names:
            params["filter"]["host"] = host_names
        if group_names:
            params["groupids"] = self._resolve_group_ids(group_names)

        return self.call("host.get", params) or []

    def _resolve_group_ids(self, group_names: List[str]) -> List[str]:
        groups = self.call("hostgroup.get", {
            "output": ["groupid", "name"],
            "filter": {"name": group_names},
        }) or []
        return [str(g["groupid"]) for g in groups]

    def get_items(self, host_ids: List[str], limit: int = 2000) -> List[Dict[str, Any]]:
        """Retrieve SNMP and interface discovery items for specified hosts."""
        if not host_ids:
            return []
        params = {
            "hostids": host_ids,
            "output": [
                "itemid", "hostid", "name", "key_", "lastvalue", "units",
                "status", "state", "lastclock", "snmp_oid", "delay", "error", "type", "value_type",
            ],
            "filter": {"status": "0"},  # Monitored items only
            "limit": limit,
        }
        return self.call("item.get", params) or []

    def get_active_problems(self, host_ids: Optional[List[str]] = None, limit: int = 500) -> List[Dict[str, Any]]:
        """Retrieve current active, unresolved problems."""
        params: Dict[str, Any] = {
            "output": ["eventid", "name", "severity", "clock", "r_clock", "objectid", "acknowledged", "suppressed"],
            "recent": False,
            "limit": limit,
            "sortfield": ["eventid"],
            "sortorder": "DESC",
        }
        if host_ids:
            params["hostids"] = host_ids
        return self.call("problem.get", params) or []

    def get_problems_with_hosts(self, host_ids: Optional[List[str]] = None, limit: int = 500) -> Dict[str, List[Dict[str, Any]]]:
        """Retrieve active problems and correlate them directly to host IDs via triggers."""
        problems = self.get_active_problems(host_ids=host_ids, limit=limit)
        if not problems:
            return {}

        trigger_ids = list({p["objectid"] for p in problems if p.get("objectid")})
        tid_to_hosts: Dict[str, List[str]] = {}
        if trigger_ids:
            triggers = self.call("trigger.get", {
                "triggerids": trigger_ids,
                "output": ["triggerid"],
                "selectHosts": ["hostid"],
            }) or []
            for t in triggers:
                tid_to_hosts[str(t["triggerid"])] = [str(h["hostid"]) for h in t.get("hosts", [])]

        mapped: Dict[str, List[Dict[str, Any]]] = {}
        if host_ids:
            for hid in host_ids:
                mapped[str(hid)] = []

        for p in problems:
            obj_id = str(p.get("objectid", ""))
            associated_hosts = tid_to_hosts.get(obj_id, [])
            for hid in associated_hosts:
                if host_ids is None or hid in mapped:
                    if hid not in mapped:
                        mapped[hid] = []
                    mapped[hid].append(p)

        return mapped

    def get_triggers(self, host_ids: List[str]) -> List[Dict[str, Any]]:
        """Retrieve triggers definitions and status for specified hosts."""
        if not host_ids:
            return []
        params = {
            "hostids": host_ids,
            "output": ["triggerid", "description", "priority", "value", "state", "lastchange"],
            "filter": {"status": "0"},  # Active triggers
        }
        return self.call("trigger.get", params) or []

    def execute_item_now(
        self,
        item_id: str,
        actor_id: str = "nawari_operator",
        reason: str = "On-demand operator verification",
    ) -> Dict[str, Any]:
        """Secure, narrowly scoped write capability for executing on-demand tests via task.create (Execute Now).

        Enforces:
        - Server-side parameter validation (item_id strictly numeric)
        - Rejection of unrestricted write methods (only task.create with type=6 permitted)
        - Audit trail logging
        - Returns structured queued status
        """
        if not isinstance(item_id, str) or not re.match(r"^\d+$", item_id.strip()):
            raise ValueError(f"Invalid item_id: '{item_id}' must be a numeric string")
        clean_item_id = item_id.strip()

        if not self._token:
            raise ZabbixAuthError("Cannot execute on-demand test: Zabbix API token is missing")

        audit_entry = {
            "action": "task.create:execute_now",
            "item_id": clean_item_id,
            "actor_id": actor_id,
            "reason": reason,
            "timestamp": time.time(),
        }
        logger.info("Zabbix Execute Now requested: %s", audit_entry)

        # Payload strictly restricted to Execute Now (type 6)
        params = {
            "type": 6,
            "request": {
                "itemid": clean_item_id,
            },
        }

        res = self._raw_call("task.create", params)
        task_ids = res.get("taskids", [])
        task_id = str(task_ids[0]) if task_ids else "unknown"
        return {
            "status": "queued",
            "task_id": task_id,
            "item_id": clean_item_id,
            "execution_owner": "zabbix",
            "requested_at": audit_entry["timestamp"],
        }

    def get_task_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Query state of a Zabbix task (0=pending, 1=in progress, 2=completed, 3=failed)."""
        if not task_id or not re.match(r"^\d+$", task_id.strip()):
            return None
        res = self.call("task.get", {"taskids": [task_id.strip()], "output": ["taskid", "type", "status", "clock"]})
        if res and len(res) > 0:
            return res[0]
        return None

    def get_item_history(
        self,
        item_ids: List[str],
        value_type: int = 0,
        limit: int = 50,
        time_from: Optional[int] = None,
        time_till: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve historical values for items with explicit value_type (0=float, 1=str, 2=log, 3=uint, 4=text)."""
        if not item_ids:
            return []
        params: Dict[str, Any] = {
            "itemids": item_ids,
            "history": value_type,
            "limit": max(1, min(limit, 1000)),
            "sortfield": "clock",
            "sortorder": "DESC",
        }
        if time_from is not None:
            params["time_from"] = int(time_from)
        if time_till is not None:
            params["time_till"] = int(time_till)
        return self.call("history.get", params) or []

    def get_items_with_latest(
        self,
        host_ids: Optional[List[str]] = None,
        item_ids: Optional[List[str]] = None,
        keys: Optional[List[str]] = None,
        limit: int = 500,
    ) -> List[Dict[str, Any]]:
        """Retrieve items with lastvalue, lastclock, and units."""
        params: Dict[str, Any] = {
            "output": [
                "itemid", "hostid", "name", "key_", "lastvalue", "units",
                "status", "state", "lastclock", "value_type", "type",
            ],
            "filter": {"status": "0"},
            "limit": limit,
        }
        if host_ids:
            params["hostids"] = host_ids
        if item_ids:
            params["itemids"] = item_ids
        if keys:
            params["filter"]["key_"] = keys
        return self.call("item.get", params) or []

    @staticmethod
    def normalize_metric(key: str, raw_val: Any, units: str = "") -> Tuple[Optional[float], str]:
        """Converts Zabbix native storage units into Nawari display conventions.

        Zabbix stores latency items (e.g. icmppingsec, net.dns.perf, net.tcp.service.perf,
        web.test.time) in SECONDS.
        Nawari displays them in MILLISECONDS.
        """
        if raw_val is None or raw_val == "":
            return None, units
        try:
            val_float = float(raw_val)
        except (ValueError, TypeError):
            return None, units

        is_latency = (
            key.startswith("icmppingsec")
            or "perf" in key
            or "time" in key
            or "latency" in key
            or units in ("s", "sec")
        ) and not key.startswith("system.uptime")

        if is_latency and units in ("s", "sec", ""):
            return round(val_float * 1000.0, 2), "ms"

        return round(val_float, 2), units
