"""Bounded read-only Zabbix item evidence for HA capability assessment."""

from __future__ import annotations

from typing import Any

from .ha_freshness import is_fresh_observation


class ReadOnlyHAItems:
    """Fetch only configured host/item IDs; never grant the model raw API access."""

    def __init__(
        self,
        connector: Any,
        *,
        allowed_host_ids: set[str],
        allowed_keys: set[str],
        expected_intervals: dict[str, int] | None = None,
    ) -> None:
        if not allowed_host_ids or not allowed_keys or len(allowed_keys) > 100:
            raise ValueError("HA Zabbix allowlists must be nonempty and bounded")
        self.connector = connector
        self.allowed_host_ids = frozenset(allowed_host_ids)
        self.allowed_keys = frozenset(allowed_keys)
        self.expected_intervals = expected_intervals or {}

    def get_items(self, host_id: str, *, now: float) -> list[dict[str, Any]]:
        if host_id not in self.allowed_host_ids:
            raise PermissionError("host is outside the HA evidence allowlist")
        rows = (
            self.connector.call(
                "item.get",
                {
                    "hostids": [host_id],
                    "filter": {"key_": sorted(self.allowed_keys)},
                    "output": [
                        "itemid",
                        "hostid",
                        "name",
                        "key_",
                        "lastvalue",
                        "lastclock",
                        "status",
                        "state",
                        "type",
                        "delay",
                    ],
                    "limit": 100,
                },
            )
            or []
        )
        result = []
        for row in rows[:100]:
            key = row.get("key_")
            if str(row.get("hostid")) != host_id or key not in self.allowed_keys:
                continue
            try:
                observed_at = int(row.get("lastclock") or 0)
            except (TypeError, ValueError):
                observed_at = 0
            try:
                interval = int(self.expected_intervals.get(key) or row.get("delay") or 0)
            except (TypeError, ValueError):
                interval = 0
            if str(row.get("status")) != "0":
                freshness = "disabled"
            elif str(row.get("state")) != "0":
                freshness = "unsupported"
            elif not observed_at or not 0 < interval <= 3600:
                freshness = "unknown"
            elif not is_fresh_observation(observed_at, now=now, expected_interval_seconds=interval):
                freshness = "stale"
            else:
                freshness = "fresh"
            method = "trapper" if str(row.get("type")) == "2" else "other"
            result.append(
                {
                    "source_system": "zabbix",
                    "source_item_id": str(row.get("itemid")),
                    "host_id": host_id,
                    "metric_name": key,
                    "value": row.get("lastvalue") if freshness == "fresh" else None,
                    "observed_at": observed_at or None,
                    "expected_interval_seconds": interval or None,
                    "freshness": freshness,
                    "collection_method": method,
                    "evidence_quality": "unverified_collector"
                    if method == "trapper"
                    else "unverified_mapping",
                }
            )
        return result
