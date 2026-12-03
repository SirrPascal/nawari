"""Delegate work to monitoring owners and project their evidence into legacy views."""

import hashlib
import json
import logging
import math
import os
from pathlib import Path
import threading
import time
import uuid
from urllib.parse import urlsplit

from . import contracts, synthetic_service
from .zabbix_connector import ZabbixConnector

logger = logging.getLogger(__name__)


def connector():
    url = os.getenv("NAWARI_EXECUTION_ZABBIX_URL")
    token_file = os.getenv("NAWARI_EXECUTION_ZABBIX_TOKEN_FILE")
    if not url or not token_file:
        raise ValueError("zabbix_execution_source_unconfigured")
    return ZabbixConnector(url, Path(token_file).read_text().strip(), timeout=8, max_retries=1)


def request_execution(store, tenant, test_id):
    contracts.identifier(tenant)
    contracts.identifier(test_id)
    now = store.clock()
    with store.db.transaction() as session:
        binding = session.one(
            "SELECT b.*,d.enabled FROM external_check_bindings b JOIN test_definitions d "
            "ON d.tenant=b.tenant AND d.test_id=b.test_id WHERE b.tenant=? AND b.test_id=?",
            (tenant, test_id),
        )
        if not binding or not binding["enabled"]:
            raise ValueError("no_enabled_external_execution_binding")
        if binding["owner_system"] != "zabbix":
            raise ValueError("external_execution_not_supported")
    client = connector()
    result = client.execute_item_now(binding["source_item_id"])
    # A task ID acknowledges queueing. Completion requires a newer source sample.
    request_id = "request-" + uuid.uuid4().hex[:16]
    with store.db.transaction() as session:
        session.execute(
            "INSERT INTO external_check_requests "
            "(tenant,request_id,test_id,source_task_id,requested_at,source_clock,state) "
            "VALUES (?,?,?,?,?,?,'queued')",
            (tenant, request_id, test_id, result["task_id"], now, binding["last_clock"]),
        )
    return {
        "run_id": request_id,
        "request_id": request_id,
        "state": "queued",
        "status": "queued",
        "execution_owner": "zabbix",
        "task_id": result["task_id"],
        "item_id": binding["source_item_id"],
        "agent_id": binding["location_id"],
        "observed_at": now,
    }


def import_sample(store, tenant, binding, sample):
    """Idempotent compatibility projection. The source history remains authoritative."""
    clock, ns = int(sample["clock"]), int(sample.get("ns", 0))
    metrics = json.loads(sample["value"])
    if metrics.get("execution_owner") != "zabbix" or metrics.get("check_id") != binding["test_id"]:
        raise ValueError("external_sample_identity_mismatch")
    if metrics.get("probe_id") != binding["location_id"]:
        raise ValueError("external_sample_location_mismatch")
    if type(metrics.get('success')) is not bool or not 0 <= ns < 1_000_000_000 or clock < 0:
        raise ValueError('invalid_external_sample')
    if clock > store.clock() + 120:
        raise ValueError('external_sample_from_future')
    for key in ('icmp_rtt_ms','icmp_loss_pct','dns_lookup_ms','tcp_connect_ms','tls_handshake_ms','ttfb_ms','http_total_ms'):
        value = metrics.get(key)
        if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value < 0):
            raise ValueError('invalid_external_measurement')
    if metrics.get('icmp_loss_pct',0) > 100:
        raise ValueError('invalid_external_packet_loss')
    observed = float(metrics["observed_at"])
    if not math.isfinite(observed) or abs(clock - observed) > 120:
        raise ValueError("external_sample_timestamp_mismatch")
    identity = f"{tenant}:{binding['source_item_id']}:{clock}:{ns}"
    run_id = "zabbix-" + hashlib.sha256(identity.encode()).hexdigest()[:24]
    metrics.update(
        execution_owner="zabbix",
        fqdn=metrics.get("fqdn") or urlsplit(metrics.get("target", "")).hostname,
        source_item_id=binding["source_item_id"],
        source_clock=clock,
        source_ns=ns,
        measurement_source="zabbix_external",
    )
    status = (
        "healthy"
        if metrics.get("success")
        else "error"
        if metrics.get("status") == "error"
        else "failing"
    )
    if metrics.get("success") and metrics.get("status") == "degraded":
        status = "degraded"
    with store.db.transaction() as session:
        # Serialize importers for a binding before testing the deterministic run identity.
        lock = " FOR UPDATE" if session.postgres else ""
        current = session.one(
            "SELECT * FROM external_check_bindings WHERE tenant=? AND test_id=?"
            + lock,
            (tenant, binding["test_id"]),
        )
        if not current or current['source_item_id'] != binding['source_item_id'] or current['location_id'] != binding['location_id']:
            raise ValueError('external_binding_mismatch')
        if current and (clock, ns) < (current["last_clock"], current["last_ns"]):
            return None
        if session.one(
            "SELECT run_id FROM test_runs WHERE tenant=? AND run_id=?", (tenant, run_id)
        ):
            return run_id
        config = session.one(
            "SELECT definition FROM synthetic_assurance_checks WHERE tenant=? AND test_id=?",
            (tenant, binding["test_id"]),
        )
        if not config:
            raise ValueError("external_check_definition_missing")
        policy = json.loads(config["definition"])
        metrics["fqdn"] = policy.get("host")
        metrics.update(
            {key: policy[key] for key in ("kind", "site", "environment") if key in policy}
        )
        state = "succeeded" if status in {"healthy", "degraded"} else "failed"
        session.execute(
            "INSERT INTO test_runs (run_id,tenant,test_id,agent_id,scheduled_at,started_at,completed_at,state,error_message) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (
                run_id,
                tenant,
                binding["test_id"],
                binding["location_id"],
                observed,
                observed,
                metrics.get("completed_at", clock),
                state,
                metrics.get("error"),
            ),
        )
        session.execute(
            "INSERT INTO test_results "
            "(result_id,run_id,tenant,test_id,agent_id,observed_at,status,rtt_ms,packet_loss_pct,"
            "dns_lookup_ms,tcp_connect_ms,tls_handshake_ms,ttfb_ms,http_status,raw_metrics_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "res-" + run_id,
                run_id,
                tenant,
                binding["test_id"],
                binding["location_id"],
                observed,
                status,
                metrics.get("icmp_rtt_ms"),
                metrics.get("icmp_loss_pct", 0),
                metrics.get("dns_lookup_ms"),
                metrics.get("tcp_connect_ms"),
                metrics.get("tls_handshake_ms"),
                metrics.get("ttfb_ms"),
                metrics.get("http_status"),
                json.dumps(metrics),
            ),
        )
        for hop in metrics.get("path_hops", []):
            session.execute(
                "INSERT INTO test_path_hops "
                "(hop_id,run_id,tenant,test_id,hop_position,hop_ip,rtt_ms,probe_protocol,responded,provenance,attributes_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"{run_id}-hop-{hop['position']}",
                    run_id,
                    tenant,
                    binding["test_id"],
                    hop["position"],
                    hop.get("ip"),
                    hop.get("rtt_ms"),
                    "UDP",
                    hop.get("responded", False),
                    "zabbix_agent",
                    json.dumps({"source_item_id": binding["source_item_id"], "node_type": "target" if metrics.get("destination_reached") and hop.get("ip")==metrics.get("resolved_target_ip") else "router" if hop.get("responded") else "nonresponsive"}),
                ),
            )
        session.execute(
            "UPDATE external_check_bindings SET last_clock=?,last_ns=?,updated_at=? "
            "WHERE tenant=? AND test_id=?",
            (clock, ns, store.clock(), tenant, binding["test_id"]),
        )
        session.execute(
            "UPDATE external_check_requests SET state='observed',source_run_id=? "
            "WHERE tenant=? AND test_id=? AND state='queued' AND requested_at<=? AND source_clock<?",
            (run_id, tenant, binding["test_id"], observed, clock),
        )
        session.execute(
            "UPDATE synthetic_probe_locations SET heartbeat_at=? WHERE tenant=? AND location_id=?",
            (clock, tenant, binding["location_id"]),
        )
    return run_id


def execution_request(store, tenant, request_id):
    contracts.identifier(tenant)
    contracts.identifier(request_id)
    with store.db.transaction() as session:
        row = session.one(
            "SELECT * FROM external_check_requests WHERE tenant=? AND request_id=?",
            (tenant, request_id),
        )
    if not row:
        return None
    return {
        **row,
        "execution_owner": "zabbix",
        "completion_evidence": row["source_run_id"],
        "message": "Source history observed after request; Zabbix does not correlate a history row to a task ID.",
    }


class ExternalEvidenceSynchronizer:
    """Polls history APIs. No test due-time logic or active measurement lives here."""

    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()

    def run_cycle(self, tenant):
        if not self.lock.acquire(blocking=False):
            return {"state": "busy", "imported": 0, "execution_owner": "zabbix"}
        try:
            client = connector()
            with self.store.db.transaction() as session:
                bindings = session.all(
                    "SELECT * FROM external_check_bindings WHERE tenant=? AND owner_system='zabbix'",
                    (tenant,),
                )
            imported = 0
            for binding in bindings:
                values = client.call(
                    "history.get",
                    {
                        "history": 4,
                        "itemids": [binding["source_item_id"]],
                        "time_from": max(0, binding["last_clock"] - 1),
                        "sortfield": ["clock", "ns"],
                        "sortorder": "ASC",
                        "limit": 100,
                    },
                )
                for sample in values:
                    if (int(sample["clock"]), int(sample.get("ns", 0))) <= (
                        binding["last_clock"],
                        binding["last_ns"],
                    ):
                        continue
                    try:
                        import_sample(self.store, tenant, binding, sample)
                        imported += 1
                    except (ValueError, KeyError, TypeError):
                        logger.warning(
                            "Rejected malformed external sample for item %s",
                            binding["source_item_id"],
                        )
            return {"state": "synchronized", "imported": imported, "execution_owner": "zabbix"}
        finally:
            self.lock.release()

    def serve(self, tenant, stop_event):
        while not stop_event.is_set():
            try:
                self.run_cycle(tenant)
            except Exception as error:
                logger.warning(
                    "External evidence synchronization unavailable (%s)", type(error).__name__
                )
            stop_event.wait(15)
