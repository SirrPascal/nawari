"""Zabbix-owned service checks with explicit tenant and probe bindings."""
from .external_execution import ExternalEvidenceSynchronizer, request_execution


class ZabbixSyntheticAdapter:
    def __init__(self, store, connector=None, tenant="default"):
        self.store = store
        self.connector = connector
        self.tenant = tenant
        self.synchronizer = ExternalEvidenceSynchronizer(store)

    def sync_test_results(self, tenant=None):
        result = self.synchronizer.run_cycle(tenant or self.tenant)
        return {**result, "synced_count": result["imported"]}

    def execute_on_demand(self, tenant, test_id, actor_id="operator"):
        return request_execution(self.store, tenant, test_id)

    def discover_mappings(self, force=False):
        with self.store.db.transaction() as session:
            return {row["test_id"]: row for row in session.all(
                "SELECT * FROM external_check_bindings WHERE tenant=?", (self.tenant,))}
