"""Synthetic definition and historical evidence compatibility views.

Active execution is owned by Zabbix or the specialist AVTEST service.
This module contains no probe implementation or independent scheduler.
"""

import json
import uuid
from typing import Any, Dict, List, Optional

from . import contracts
from .external_execution import ExternalEvidenceSynchronizer, request_execution
from .synthetic_measurement import result_fields


class SyntheticTestEngine:
    """Retained definition and history API over canonical source references."""

    def __init__(self, store):
        self.store = store

    def create_test(
        self,
        tenant: str,
        name: str,
        test_type: str,
        target: str,
        protocol: str = "HTTPS",
        port: Optional[int] = None,
        interval_seconds: int = 60,
        timeout_seconds: float = 5.0,
        target_objective_ms: float = 100.0,
        config: Optional[Dict[str, Any]] = None,
        test_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Registers a new synthetic test definition in the control plane."""
        contracts.identifier(tenant)
        tid = test_id or f"test-{uuid.uuid4().hex[:12]}"
        if tid.startswith("svc-check-"):
            raise ValueError("managed_check_id_reserved")
        now = self.store.clock()

        with self.store.db.transaction() as s:
            s.execute(
                "INSERT INTO test_definitions (tenant, test_id, name, test_type, target, protocol, port, "
                "interval_seconds, timeout_seconds, enabled, target_objective_ms, config_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (tenant, test_id) DO UPDATE SET "
                "name=excluded.name, target=excluded.target, protocol=excluded.protocol, port=excluded.port, "
                "interval_seconds=excluded.interval_seconds, target_objective_ms=excluded.target_objective_ms, "
                "config_json=excluded.config_json, updated_at=excluded.updated_at",
                (
                    tenant,
                    tid,
                    name,
                    test_type,
                    target,
                    protocol,
                    port,
                    interval_seconds,
                    timeout_seconds,
                    True,
                    target_objective_ms,
                    json.dumps(config or {}),
                    now,
                    now,
                ),
            )

        return self.get_test(tenant, tid)

    def get_test(self, tenant: str, test_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves a single test definition with its assigned agents and latest execution result."""
        contracts.identifier(tenant)
        with self.store.db.transaction() as s:
            row = s.one(
                "SELECT * FROM test_definitions WHERE tenant=? AND test_id=?", (tenant, test_id)
            )
            if not row:
                return None

            assignments = s.all(
                "SELECT agent_id, assigned_at FROM test_agent_assignments WHERE tenant=? AND test_id=?",
                (tenant, test_id),
            )
            latest_result = s.one(
                "SELECT * FROM test_results WHERE tenant=? AND test_id=? ORDER BY observed_at DESC LIMIT 1",
                (tenant, test_id),
            )

        row["assigned_agents"] = [a["agent_id"] for a in assignments]
        row["config"] = json.loads(row.get("config_json") or "{}")
        row["latest_result"] = latest_result
        return row

    def list_tests(
        self, tenant: str, test_type: Optional[str] = None, enabled_only: bool = False
    ) -> List[Dict[str, Any]]:
        """Lists test definitions with filtering and recent performance status."""
        contracts.identifier(tenant)
        filters = ["tenant=?"]
        params: List[Any] = [tenant]
        if test_type:
            filters.append("test_type=?")
            params.append(test_type)
        if enabled_only:
            filters.append("enabled=TRUE")

        where_clause = " AND ".join(filters)
        with self.store.db.transaction() as s:
            rows = s.all(
                f"SELECT * FROM test_definitions WHERE {where_clause} ORDER BY name ASC",
                tuple(params),
            )
            results = []
            for r in rows:
                latest = s.one(
                    "SELECT status, raw_metrics_json, observed_at FROM test_results WHERE tenant=? AND test_id=? ORDER BY observed_at DESC LIMIT 1",
                    (tenant, r["test_id"]),
                )
                binding = s.one('SELECT owner_system,source_item_id FROM external_check_bindings WHERE tenant=? AND test_id=?',(tenant,r['test_id']))
                r['execution_owner'] = binding['owner_system'] if binding else None
                r['source_item_id'] = binding['source_item_id'] if binding else None
                r["config"] = json.loads(r.get("config_json") or "{}")
                r["latest_status"] = latest["status"] if latest else "unknown"
                measured = result_fields(
                    json.loads(latest["raw_metrics_json"] or "{}") if latest else {}
                )
                r["latest_rtt_ms"] = measured["rtt_ms"]
                r["latest_loss_pct"] = measured["packet_loss_pct"]
                r["latest_latency_ms"] = measured["latency_ms"]
                r["latest_latency_label"] = measured["latency_label"]
                r["last_tested_at"] = latest["observed_at"] if latest else None
                results.append(r)
        return results

    def assign_agent(self, tenant: str, test_id: str, agent_id: str) -> None:
        """Assigns an authorized probe agent to execute a test definition."""
        contracts.identifier(tenant)
        now = self.store.clock()
        with self.store.db.transaction() as s:
            s.execute(
                "INSERT INTO test_agent_assignments (tenant, test_id, agent_id, assigned_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                (tenant, test_id, agent_id, now),
            )

    def list_runs(self, tenant: str, test_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieves historical test runs for a test definition."""
        contracts.identifier(tenant)
        with self.store.db.transaction() as s:
            rows = s.all(
                "SELECT r.*, res.status, res.rtt_ms, res.packet_loss_pct, res.http_status, res.raw_metrics_json "
                "FROM test_runs r "
                "LEFT JOIN test_results res ON r.run_id = res.run_id "
                "WHERE r.tenant=? AND r.test_id=? ORDER BY r.scheduled_at DESC LIMIT ?",
                (tenant, test_id, limit),
            )

        for row in rows:
            row["raw_metrics"] = json.loads(row.get("raw_metrics_json") or "{}")
            row.update(result_fields(row["raw_metrics"]))
            if not row.get("trace_id") and hasattr(self.store, "get_trace_correlation"):
                corr = self.store.get_trace_correlation(tenant, "synthetic_run", row["run_id"])
                if corr:
                    row["trace_id"] = corr["trace_id"]
        return rows

    def get_run_details(self, tenant: str, run_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves full details of a single test run including individual path hops."""
        contracts.identifier(tenant)
        with self.store.db.transaction() as s:
            run = s.one("SELECT * FROM test_runs WHERE tenant=? AND run_id=?", (tenant, run_id))
            if not run:
                return None
            result = s.one("SELECT * FROM test_results WHERE run_id=?", (run_id,))
            hops = s.all(
                "SELECT * FROM test_path_hops WHERE run_id=? ORDER BY hop_position ASC", (run_id,)
            )

        if not run.get("trace_id") and hasattr(self.store, "get_trace_correlation"):
            corr = self.store.get_trace_correlation(tenant, "synthetic_run", run_id)
            if corr:
                run["trace_id"] = corr["trace_id"]

        if result:
            result.update(result_fields(json.loads(result.get("raw_metrics_json") or "{}")))
        run["result"] = result
        run["path_hops"] = hops
        return run

    def record_agent_run_result(self, *args, **kwargs):
        raise ValueError("legacy_agent_execution_retired_use_external_source_history")

    def execute_test(
        self, tenant, test_id, agent_id="default-agent", config_override=None, **options
    ):
        if config_override:
            raise ValueError("execution_configuration_owned_by_external_source")
        return request_execution(self.store, tenant, test_id)


# Backward-compatible startup name. It synchronizes source history only.
SyntheticScheduler = ExternalEvidenceSynchronizer
