"""Regressions for API boundaries and PostgreSQL execution paths."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from nawari.server import make_server
from nawari.store import Store


def test_authentication_boundaries_and_log_explorer(tmp_path):
    store=Store(str(tmp_path/'audit.db'))
    reader='fixture-reader-credential-for-reliability'
    operator='fixture-operator-credential-for-reliability'
    store.operator(reader,'alpha','reader');store.operator(operator,'alpha','operator')
    def query_logs(selector,limit,tenant=None):
        assert selector=='{service="api"}' and tenant=='alpha'
        return {'status':'success','data':{'result':[
            {'stream':{'tenant':'alpha'},'values':[['123000000000','own']]},
            {'stream':{'tenant':'other'},'values':[['124000000000','other']]}]}}
    store.query_telemetry_logs=query_logs
    with make_server(store,port=0) as server:
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        root=f'http://127.0.0.1:{server.server_port}'
        def request(path,data=None,credential=operator):
            with urlopen(Request(root+path,data=data,headers={'Authorization':f'Bearer {credential}'}),timeout=3) as response:return json.load(response)
        try:
            assert request('/readyz')=={'status':'ready'}
            assert [row['message'] for row in request('/api/v1/telemetry/scoped-logs?service=api')['logs']]==['own']
            for path,body,expected in [
                ('/api/v1/services?tenant=other',None,403),('/api/v1/telemetry/logs',None,403),
                ('/api/v1/inventory/canonical',None,403),('/api/v1/dr/backup',b'{}',403),
                ('/api/v1/tests/missing/execute',b'{}',403),('/api/v1/auth/login',b'{}',403),
                ('/api/v1/services?tenant=alpha&tenant=other',None,400)]:
                with pytest.raises(HTTPError) as failure:request(path,body,reader)
                assert failure.value.code==expected
            with store.db.transaction() as session:session.execute('DELETE FROM schema_migrations WHERE version=21')
            with pytest.raises(HTTPError) as failure:request('/readyz')
            assert failure.value.code==503
        finally:server.shutdown();worker.join()


def test_registries_reject_environment_and_time_regressions(tmp_path):
    dsn = os.getenv("NAWARI_DEPENDABILITY_TEST_DSN") or str(tmp_path / "audit.db")
    store = Store(dsn)
    inventory = store.get_canonical_inventory()
    data = {"name": "audit-core", "management_ip": "192.0.2.10", "source_system": "zabbix", "source_id": "1"}
    core = inventory.reconcile_device(**data, observed_at=20)
    assert inventory.reconcile_device(**data, observed_at=10)["status"] == "stale_observation"
    with pytest.raises(ValueError, match="canonical_environment_conflict"):
        inventory.reconcile_device(**data, environment="synthetic")
    lab = inventory.reconcile_device("audit-lab", "fixtures", "2", environment="lab")
    topology = store.get_evidence_topology()
    with pytest.raises(ValueError, match="topology_environment_mismatch"):
        topology.add_link(core["canonical_id"], "eth1", lab["canonical_id"], "eth1")
    peer = inventory.reconcile_device("audit-peer", "zabbix", "3")
    topology.add_link(core["canonical_id"], "eth1", peer["canonical_id"], "eth1")
    inventory.register_interface(core["canonical_id"], "eth1", "zabbix")
    assert store.get_source_ownership_matrix().list_rules()
    assert store.get_alert_ownership_registry().list_ownership()
    assert store.get_escalation_engine().list_policies()
    assert store.get_telemetry_lifecycle().list_policies()
    watchdog = store.get_alert_watchdog()
    assert watchdog.check_health()["status"] == "unhealthy"
    watchdog.record_pulse()
    assert Store(dsn).get_alert_watchdog().check_health()["status"] == "healthy"
    security = store.get_security_manager()
    assert security.authenticate_user("admin", "unconfigured") is None
    security.create_user("audit-fixture", "local-fixture-password", "operator", "alpha")
    assert security.authenticate_user("audit-fixture", "local-fixture-password")["tenant"] == "alpha"


def test_one_bootstrap_token_issues_one_enrollment(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    dsn = os.getenv("NAWARI_DEPENDABILITY_TEST_DSN") or str(tmp_path / "enroll.db")
    store = Store(dsn)
    tenant = "bootstrap-race"
    bootstrap = store.create_bootstrap_enrollment(tenant)["bootstrap_token"]
    barrier = threading.Barrier(2)

    def enroll(index):
        nonce = store.create_enrollment_challenge(tenant)["nonce"]
        barrier.wait(timeout=5)
        try:
            store.enroll_endpoint(tenant, {
                "hostname": f"race-{index}", "nonce": nonce, "bootstrap_token": bootstrap,
            }, operator_role="unauthenticated")
            return True
        except ValueError as error:
            assert "bootstrap_token_already_used" in str(error)
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(enroll, range(2))) == 1
    with store.db.transaction() as session:
        assert session.one("SELECT COUNT(*) AS n FROM enrollments WHERE tenant=?", (tenant,))["n"] == 2


def test_explicit_migration_overrides_startup_migration_setting(tmp_path):
    database = str(tmp_path / "migration.db")
    env = {**os.environ, "NAWARI_AUTO_MIGRATE": "0", "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "platform")}
    subprocess.run([sys.executable, "-m", "nawari", "migrate", "--database", database],
                   env=env, check=True, capture_output=True)
    with Store(database, migrate=False).db.transaction() as session:
        assert session.one("SELECT version FROM schema_migrations WHERE version=21") == {"version": 21}
