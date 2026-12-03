"""Platform-source coverage reader. Availability execution belongs to Zabbix."""
import json

from .contracts import identifier


class PlatformDeepHealthChecker:
    def __init__(self, store):
        self.store = store

    def run_all_checks(self, tenant='fixture'):
        identifier(tenant)
        now = self.store.clock()
        components = {'disk_storage': {'status':'unknown','source':'netdata','latency_ms':None}}
        sources = {'alertmanager':'alertmanager','loki':'loki','tempo':'tempo','alloy':'alloy',
                   'netdataparent':'netdata_parent','zabbixweb':'zabbix_web'}
        try:
            with self.store.db.transaction() as session:
                session.one('SELECT 1 AS ready')
                rows=session.all('SELECT c.service_id,r.observed_at,r.status,r.raw_metrics_json,b.source_item_id '
                    'FROM test_results r JOIN synthetic_assurance_checks c ON c.tenant=r.tenant AND c.test_id=r.test_id '
                    'JOIN external_check_bindings b ON b.tenant=r.tenant AND b.test_id=r.test_id '
                    'WHERE r.tenant=? AND b.owner_system=? AND r.observed_at<=? ORDER BY r.observed_at DESC LIMIT 500',
                    (tenant,'zabbix',now))
            components['database']={'status':'healthy','source':'application_readiness','latency_ms':None}
        except Exception:
            rows=[]
            components['database']={'status':'unavailable','source':'application_readiness','latency_ms':None}
        for service,name in sources.items():
            row=next((row for row in rows if row['service_id']=='platform-'+service),None)
            if not row:
                components[name]={'status':'unknown','source':'zabbix','latency_ms':None,'coverage':'unconfigured'}
                continue
            raw=json.loads(row['raw_metrics_json'])
            stale=now-row['observed_at']>300
            components[name]={'status':'stale' if stale else row['status'],'source':'zabbix',
                'observed_at':row['observed_at'],'source_item_id':row['source_item_id'],
                'latency_ms':raw.get('http_total_ms'),'latency_label':'Source-owned HTTP response time',
                'http_status':raw.get('http_status')}
        states={component['status'] for component in components.values()}
        overall='degraded' if states & {'unavailable','failing','error'} else 'unknown' if states & {'unknown','stale'} else 'healthy'
        return {'timestamp':now,'tenant':tenant,'overall_status':overall,'components':components,
                'total_components_checked':len(components),'execution_owner':'zabbix'}
