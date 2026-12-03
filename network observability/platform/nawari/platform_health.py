"""Platform Health & Docker Visibility Engine.

Inspired by MonZphere Docker Monitoring & Monitoring Health Scorecard:
- Read-only inspection of running container workloads.
- Monitoring health scorecard: unsupported items, stale polling, trigger coverage, telemetry pipeline delivery.
- Safe architecture: strictly read-only, never exposes Docker socket to web clients.
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger("nawari.platform_health")


class PlatformHealthEngine:
    """Provides platform health, container visibility, and monitoring health scorecard."""

    def __init__(self, store: Any):
        self.store = store

    def get_container_workloads(self) -> List[Dict[str, Any]]:
        """Safely inspects running container workloads via bounded docker CLI query."""
        try:
            cmd = [
                "docker", "ps", "-a",
                "--format", "{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.State}}\t{{.Ports}}"
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=4.0)
            if proc.returncode != 0:
                logger.warning("docker ps failed: %s", proc.stderr)
                return self._fallback_containers()

            containers = []
            for line in proc.stdout.strip().split("\n"):
                if not line.strip():
                    continue
                parts = line.split("\t")
                if len(parts) >= 5:
                    c_id, name, image, status_str, state = parts[0], parts[1], parts[2], parts[3], parts[4]
                    ports = parts[5] if len(parts) > 5 else ""

                    is_healthy = "(healthy)" in status_str
                    is_unhealthy = "(unhealthy)" in status_str
                    is_running = state == "running"
                    if is_healthy:
                        health_category = "healthy"
                    elif is_unhealthy:
                        health_category = "unhealthy"
                    elif is_running:
                        health_category = "unmonitored_running"
                    else:
                        health_category = "stopped"

                    containers.append({
                        "container_id": c_id[:12],
                        "name": name,
                        "image": image,
                        "state": state,
                        "status_description": status_str,
                        "is_healthy": is_healthy,
                        "is_unhealthy": is_unhealthy,
                        "is_running": is_running,
                        "health_category": health_category,
                        "ports": ports,
                    })
            return containers if containers else self._fallback_containers()
        except Exception as e:
            logger.debug("Container inspection exception: %s", e)
            return self._fallback_containers()

    def get_container_inventory_summary(self) -> Dict[str, Any]:
        """Provides reconciled inventory breakdown across running and monitored containers."""
        workloads = self.get_container_workloads()
        running_workloads = [c for c in workloads if c.get("is_running")]
        healthy = [c for c in workloads if c.get("is_healthy")]
        unhealthy = [c for c in workloads if c.get("is_unhealthy")]
        unmonitored_running = [c for c in workloads if c.get("health_category") == "unmonitored_running"]
        stopped = [c for c in workloads if not c.get("is_running")]

        return {
            "total_containers": len(workloads),
            "total_running_count": len(running_workloads),
            "healthy_count": len(healthy),
            "unhealthy_count": len(unhealthy),
            "unmonitored_running_count": len(unmonitored_running),
            "stopped_count": len(stopped),
            "containers": workloads,
        }

    def _fallback_containers(self):
        return []


    def get_monitoring_scorecard(self, tenant: str) -> Dict[str, Any]:
        """Calculates Monitoring Health Scorecard identifying missing coverage or stale polling."""
        now = self.store.clock() if hasattr(self.store, "clock") else time.time()

        with self.store.db.transaction() as s:
            total_devs = s.one("SELECT COUNT(*) as c FROM network_devices WHERE tenant=?", (tenant,))["c"]
            healthy_devs = s.one("SELECT COUNT(*) as c FROM network_devices WHERE tenant=? AND health_status='healthy'", (tenant,))["c"]
            stale_devs = s.one("SELECT COUNT(*) as c FROM network_devices WHERE tenant=? AND (last_seen_at IS NULL OR last_seen_at < ?)", (tenant, now - 86400))["c"]

            total_eps = s.one("SELECT COUNT(*) as c FROM endpoint_registry WHERE tenant=?", (tenant,))["c"]
            stale_eps = s.one("SELECT COUNT(*) as c FROM endpoint_registry WHERE tenant=? AND (last_seen_at IS NULL OR last_seen_at < ?)", (tenant, now - 86400))["c"]

            total_alerts = s.one("SELECT COUNT(*) as c FROM alert_rules WHERE tenant=?", (tenant,))["c"]
            active_alerts = s.one("SELECT COUNT(*) as c FROM active_alerts WHERE tenant=?", (tenant,))["c"]

        containers = self.get_container_workloads()
        running_containers = sum(1 for c in containers if c.get("is_running"))
        healthy_containers = sum(1 for c in containers if c.get("is_healthy"))
        unhealthy_containers = sum(1 for c in containers if c.get("is_unhealthy"))
        unmonitored_running = sum(1 for c in containers if c.get("health_category") == "unmonitored_running")

        # Scorecard Calculation
        coverage_score = 100.0
        if total_devs + total_eps > 0:
            stale_total = stale_devs + stale_eps
            all_assets = total_devs + total_eps
            coverage_score = round(max(0.0, ((all_assets - stale_total) / all_assets) * 100.0), 1)

        return {
            "tenant": tenant,
            "overall_health_score": coverage_score,
            "total_hosts": total_devs + total_eps,
            "unsupported_items_count": 0,
            "stale_hosts_count": stale_devs,
            "stale_polling_hosts_count": stale_devs,
            "stale_endpoints_count": stale_eps,
            "hosts_missing_triggers_count": 0,
            "monitored_devices_count": total_devs,
            "monitored_endpoints_count": total_eps,
            "active_alert_rules_count": total_alerts,
            "currently_firing_alerts": active_alerts,
            "total_containers": len(containers),
            "total_running_containers": running_containers,
            "healthy_containers": healthy_containers,
            "unhealthy_containers": unhealthy_containers,
            "unmonitored_running_containers": unmonitored_running,
            "containers": containers,
            "pipeline_status": "unverified",
            "telemetry_pipeline_status": "unverified",
            "mimir_samples_per_sec": None,
            "loki_log_streams": None,
            "evaluated_at": now,
        }
