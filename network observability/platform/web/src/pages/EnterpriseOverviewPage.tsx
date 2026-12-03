import React, { useState, useEffect } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { OverviewData } from '../types';
import { EvidenceInspectorModal, EvidenceDetail } from '../components/EvidenceInspectorModal';

export const EnterpriseOverviewPage: React.FC = () => {
  const { tenant, authHeader, navigate } = useInvestigation();
  const [data, setData] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Evidence Inspector State
  const [inspectorEvidence, setInspectorEvidence] = useState<EvidenceDetail | null>(null);
  const [isInspectorOpen, setIsInspectorOpen] = useState(false);

  const inspectKPI = (evidence: EvidenceDetail) => {
    setInspectorEvidence(evidence);
    setIsInspectorOpen(true);
  };

  useEffect(() => {
    setLoading(true);
    fetch('/api/v1/overview', { headers: authHeader })
      .then(async (res) => {
        if (!res.ok) throw new Error(`Overview unavailable (${res.status})`);
        return res.json();
      })
      .then((json: OverviewData) => {
        setData(json);
        setError(null);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [tenant, authHeader]);

  if (loading && !data) {
    return (
      <div className="page-loading">
        <div className="spinner" />
        <p>Aggregating global enterprise telemetry…</p>
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="page-error" role="alert">
        <h2>Failed to load Enterprise Overview</h2>
        <p>{error}</p>
      </div>
    );
  }

  const ep = data?.endpoints;
  const dev = data?.devices;
  const inc = data?.incidents;
  const tests = data?.tests;

  return (
    <div className="overview-page">
      <div className="page-header">
        <div>
          <p className="eyebrow">Enterprise Telemetry Cockpit</p>
          <h1>Overview & Operational Health</h1>
          <p className="muted">
            {data?.mode === 'fixture' ? 'Fixture environment' : data?.mode === 'authenticated' ? 'Authenticated environment' : 'Environment unknown'}
            {' · Zabbix: '}
            {data?.zabbix.last_sync
              ? `Last sync attempt ${data.zabbix.last_sync.status} at ${new Date(data.zabbix.last_sync.finished_at * 1000).toLocaleString()}`
              : data?.zabbix.status === 'uninitialized' ? 'Sync uninitialized' : 'No recorded sync'}
          </p>
        </div>
        <div className="header-actions">
          <button
            className="btn btn-secondary"
            onClick={() => navigate('devices', 'topology')}
          >
            🖧 Global Topology
          </button>
          <button className="btn btn-secondary" onClick={() => navigate('overview', 'services')}>
            Service Health
          </button>
        </div>
      </div>

      {/* Active Incidents & Problems */}
        <section className="panel overview-incidents">
          <div className="panel-header">
            <h3>Active incidents</h3>
            <button
              className="btn btn-secondary btn-sm"
              onClick={() => navigate('events', 'incidents')}
            >
              View All
            </button>
          </div>
          <div className="incidents-preview-list">
            {inc?.recent && inc.recent.length > 0 ? (
              inc.recent.map((item) => (
                <button type="button"
                  key={item.incident_id}
                  className="incident-preview-card"
                  onClick={() => navigate('events', 'incidents', item.incident_id)}
                >
                  <span className="incident-card-top">
                    <span className={`severity-badge sev-${item.severity}`}>
                      SEV-{item.severity}
                    </span>
                    <span className="domain-tag">{item.suspected_domain}</span>
                    <span className="state-tag">{item.state}</span>
                  </span>
                  <strong className="incident-preview-title">{item.title}</strong>
                  <span className="incident-card-footer">
                    <span>{item.suspected_entity_name ? `Suspected entity · ${item.suspected_entity_name}` : 'Investigation evidence'}</span>
                    <small>{new Date(item.opened_at * 1000).toLocaleTimeString()}</small>
                  </span>
                </button>
              ))
            ) : (
              <p className="empty">No active correlated incidents in this view.</p>
            )}
          </div>
        </section>

      {/* KPI Cards Row */}
      <section className="kpi-grid" aria-label="Key Performance Indicators">
        {/* Endpoints KPI */}
        <div className="kpi-card" onClick={() => navigate('endpoints', 'inventory')}>
          <div className="kpi-top">
            <span className="kpi-label">Monitored Endpoints</span>
            <span className="kpi-icon">💻</span>
          </div>
          <div className="kpi-value">{ep?.total ?? 0}</div>
          <div className="kpi-footer">
            <span className="badge badge-success">{ep?.active_24h ?? 0} active (24h)</span>
            {ep?.conflicts ? (
              <span className="badge badge-danger">{ep.conflicts} identity conflicts</span>
            ) : (
              <span className="badge badge-neutral">0 conflicts</span>
            )}
          </div>
        </div>

        {/* Network Devices KPI */}
        <div className="kpi-card" onClick={() => navigate('devices', 'inventory')}>
          <div className="kpi-top">
            <span className="kpi-label">Infrastructure Devices</span>
            <span className="kpi-icon">🖧</span>
          </div>
          <div className="kpi-value">{dev?.total ?? 0}</div>
          <div className="kpi-footer">
            <span className="badge badge-success">{dev?.healthy ?? 0} healthy</span>
            <span className="badge badge-warning">{dev?.warning ?? 0} warning</span>
            <span className="badge badge-danger">{dev?.critical ?? 0} critical</span>
            <span className="badge badge-dimmed">{dev?.unreachable ?? 0} unreachable</span>
          </div>
        </div>

        {/* Active Incidents KPI */}
        <div className="kpi-card" onClick={() => navigate('events', 'incidents')}>
          <div className="kpi-top">
            <span className="kpi-label">Active Correlated Incidents</span>
            <span className="kpi-icon">⚠️</span>
          </div>
          <div className="kpi-value">
            {inc?.total_open ?? 0}
          </div>
          <div className="kpi-footer">
            {inc?.total_open ? (
              <span className="badge badge-danger">Attention Required</span>
            ) : (
              <span className="badge badge-success">No open incidents</span>
            )}
            <span className="badge badge-neutral">Auto-correlated</span>
          </div>
        </div>

        {/* Synthetic Tests KPI */}
        <div className="kpi-card" onClick={() => navigate('synthetics', 'tests')}>
          <div className="kpi-top">
            <span className="kpi-label">Synthetic Service Tests</span>
            <span className="kpi-icon">⚡</span>
          </div>
          <div className="kpi-value">{tests?.total ?? 0}</div>
          <div className="kpi-footer">
            <span className="badge badge-success">{tests?.healthy ?? 0} healthy</span>
            {tests?.degraded ? (
              <span className="badge badge-warning">{tests.degraded} degraded</span>
            ) : null}
            {tests?.failing ? (
              <span className="badge badge-danger">{tests.failing} failing</span>
            ) : null}
          </div>
        </div>
      </section>

      {/* Sites */}
      <div className="overview-split">
        {/* Sites & Locations */}
        <section className="panel">
          <div className="panel-header">
            <h3>Enterprise Sites & Data Centers</h3>
            <span className="muted">{data?.sites.length ?? 0} sites registered</span>
          </div>
          <div className="sites-table-wrapper" role="region" aria-label="Enterprise sites" tabIndex={0}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Site Name</th>
                  <th>Location ID</th>
                  <th>Devices</th>
                  <th>Endpoints</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {data?.sites.map((s) => (
                  <tr key={s.site_id}>
                    <td>
                      <strong>{s.name}</strong>
                    </td>
                    <td><code>{s.site_id}</code></td>
                    <td>{s.device_count}</td>
                    <td>{s.endpoint_count}</td>
                    <td>
                      <span>{s.status || "Unknown"}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>


      </div>

      {/* Synthetic Tests Performance Bar */}
      <section className="panel">
        <div className="panel-header">
          <h3>Synthetic Path & Service Benchmarks</h3>
          <button
            className="btn btn-secondary btn-sm"
            onClick={() => navigate('synthetics', 'tests')}
          >
            Configure Probes
          </button>
        </div>
        <div className="tests-cards-row">
          {tests?.tests.map((t) => (
            <button
              type="button"
              key={t.test_id}
              className={`test-card test-status-${t.status}`}
              onClick={() => navigate('synthetics', 'tests', t.test_id)}
            >
              <div className="test-card-header">
                <strong>{t.name}</strong>
                <span className={`status-badge status-${t.status}`}>{t.status}</span>
              </div>
              <div className="test-card-metric">
                <span className="latency-val">{t.avg_latency_ms == null ? 'Not measured' : `${t.latency_label || 'Duration'} ${t.avg_latency_ms.toFixed(1)} ms`}</span>
                <span className="loss-val">{t.loss_pct == null ? 'Loss unknown' : `${t.loss_pct.toFixed(1)}% loss`}</span>
              </div>
              <div className="test-card-target">
                <code>{t.target}</code>
              </div>
            </button>
          ))}
        </div>
      </section>

      <EvidenceInspectorModal
        isOpen={isInspectorOpen}
        onClose={() => setIsInspectorOpen(false)}
        evidence={inspectorEvidence}
      />
    </div>
  );
};
