import React, { useEffect, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';

interface ActiveAlert {
  alert_id: string;
  rule_id: string;
  entity_type: string;
  entity_id: string;
  severity: number;
  title: string;
  message: string;
  current_value: number;
  triggered_at: number;
  acknowledged: boolean;
  acknowledged_by?: string;
}

interface AlertRule {
  rule_id: string;
  name: string;
  metric_target: string;
  condition_operator: string;
  threshold_value: number;
  duration_seconds: number;
  severity: number;
  notification_channel: string;
}

interface NotificationOutboxItem {
  notification_id: string;
  incident_id: string;
  destination: string;
  channel: string;
  state: string;
  delivery_state?: string;
  payload_json: string;
  attempts: number;
  created_at: number;
  delivered_at?: number;
  last_error?: string;
}

export const AlertsPage: React.FC = () => {
  const { authHeader, activeSubSection, navigate } = useInvestigation();
  const [alerts, setAlerts] = useState<ActiveAlert[]>([]);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [outbox, setOutbox] = useState<NotificationOutboxItem[]>([]);
  const [loading, setLoading] = useState(true);
  const viewTab = activeSubSection === 'rules' || activeSubSection === 'outbox' ? activeSubSection : 'active';

  const fetchData = async () => {
    setLoading(true);
    try {
      const [alertsRes, rulesRes, outboxRes] = await Promise.all([
        fetch('/api/v1/alerts', { headers: authHeader }),
        fetch('/api/v1/alert-rules', { headers: authHeader }),
        fetch('/api/v1/alerts/outbox', { headers: authHeader }),
      ]);
      if (alertsRes.ok) {
        const aData = await alertsRes.json();
        setAlerts(aData.alerts || []);
      }
      if (rulesRes.ok) {
        const rData = await rulesRes.json();
        setRules(rData.rules || []);
      }
      if (outboxRes.ok) {
        const oData = await outboxRes.json();
        setOutbox(oData.outbox || []);
      }
    } catch (e) {
      console.error('Failed to fetch alerts', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, []);

  const handleAcknowledge = async (alertId: string) => {
    try {
      const res = await fetch(`/api/v1/alerts/${encodeURIComponent(alertId)}/ack`, {
        method: 'POST',
        headers: { ...authHeader, 'Content-Type': 'application/json' },
        body: JSON.stringify({ actor_id: 'noc_operator' }),
      });
      if (res.ok) {
        fetchData();
      }
    } catch (e) {
      console.error('Failed to acknowledge alert', e);
    }
  };

  const getSeverityBadge = (sev: number) => {
    switch (sev) {
      case 1:
        return <span className="status-badge status-critical">P1 Disaster</span>;
      case 2:
        return <span className="status-badge status-warning">P2 High</span>;
      case 3:
        return <span className="status-badge status-warning">P3 Average</span>;
      default:
        return <span className="status-badge status-stale">P4 Info</span>;
    }
  };

  return (
    <div className="page-container">
      <header className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1>Alerts & Notification Policies</h1>
          <p className="page-subtitle">
            Threshold breaches, latency anomalies, DNS resolution spikes, and automated escalation policies
          </p>
        </div>
        <button className="btn btn-secondary" onClick={fetchData} disabled={loading}>
          {loading ? 'Refreshing…' : '🔄 Refresh Alerts'}
        </button>
      </header>

      {/* View Switcher */}
      <div style={{ display: 'flex', gap: '0.75rem', marginBottom: '1.5rem' }}>
        <button
          className={`btn ${viewTab === 'active' ? 'btn-primary' : 'btn-secondary'}`}
          aria-pressed={viewTab === 'active'} onClick={() => navigate('events', 'active')}
        >
          Active Alerts ({alerts.filter((a) => !a.acknowledged).length})
        </button>
        <button
          className={`btn ${viewTab === 'rules' ? 'btn-primary' : 'btn-secondary'}`}
          aria-pressed={viewTab === 'rules'} onClick={() => navigate('events', 'rules')}
        >
          Configured Alert Rules ({rules.length})
        </button>
        <button
          className={`btn ${viewTab === 'outbox' ? 'btn-primary' : 'btn-secondary'}`}
          aria-pressed={viewTab === 'outbox'} onClick={() => navigate('events', 'outbox')}
        >
          Notification Outbox (Shadow Mode) ({outbox.length})
        </button>
      </div>

      {viewTab === 'active' ? (
        <section className="panel">
          <div className="panel-header">
            <h3>Active Triggered Alerts</h3>
          </div>
          {alerts.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '3rem', color: '#64748b' }}>
              <div style={{ fontSize: '2rem', marginBottom: '0.5rem' }}>✅</div>
              <p>No active alerts. All monitored network thresholds and synthetic SLAs are healthy.</p>
            </div>
          ) : (
            <div className="responsive-table" role="region" aria-label="Active alerts" tabIndex={0}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Severity</th>
                    <th>Title & Message</th>
                    <th>Entity</th>
                    <th>Current Value</th>
                    <th>Triggered At</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {alerts.map((a) => (
                    <tr key={a.alert_id}>
                      <td>{getSeverityBadge(a.severity)}</td>
                      <td>
                        <strong>{a.title}</strong>
                        <div style={{ fontSize: '0.8rem', color: '#64748b' }}>{a.message}</div>
                      </td>
                      <td>
                        <span className="badge-tag">{a.entity_type}</span> {a.entity_id}
                      </td>
                      <td>{a.current_value !== null ? `${a.current_value}` : '-'}</td>
                      <td>{new Date(a.triggered_at * 1000).toLocaleTimeString()}</td>
                      <td>
                        {a.acknowledged ? (
                          <span className="status-badge status-healthy">Ack by {a.acknowledged_by}</span>
                        ) : (
                          <span className="status-badge status-critical">Firing</span>
                        )}
                      </td>
                      <td>
                        {!a.acknowledged && (
                          <button
                            className="btn btn-secondary"
                            style={{ padding: '0.25rem 0.5rem', fontSize: '0.8rem' }}
                            onClick={() => handleAcknowledge(a.alert_id)}
                          >
                            Acknowledge
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : viewTab === 'rules' ? (
        <section className="panel">
          <div className="panel-header">
            <h3>Monitoring Threshold Policies & Rules</h3>
          </div>
          <div className="responsive-table" role="region" aria-label="Alert rules" tabIndex={0}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Rule Name</th>
                  <th>Metric Target</th>
                  <th>Condition</th>
                  <th>Duration</th>
                  <th>Severity</th>
                  <th>Notification Channel</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((r) => (
                  <tr key={r.rule_id}>
                    <td><strong>{r.name}</strong></td>
                    <td style={{ fontFamily: 'monospace' }}>{r.metric_target}</td>
                    <td>{r.condition_operator} {r.threshold_value}</td>
                    <td>{r.duration_seconds}s</td>
                    <td>{getSeverityBadge(r.severity)}</td>
                    <td>
                      <span className="badge-tag">{r.notification_channel.toUpperCase()}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : (
        <section className="panel">
          <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h3>Durable Notification Outbox & Shadow Dispatcher</h3>
              <p style={{ margin: 0, fontSize: '0.85rem', color: '#64748b' }}>
                Stage 1: Shadow Mode Active — Centralized Alert Ingestion & Correlation Active. All outgoing pager notifications are safely suppressed from production paging and recorded to durable audit storage.
              </p>
            </div>
            <span className="status-badge status-healthy" style={{ padding: '0.4rem 0.8rem', fontSize: '0.85rem' }}>
              🛡️ Shadow Mode (0 External Paging)
            </span>
          </div>
          {outbox.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '3rem', color: '#64748b' }}>
              <div style={{ fontSize: '2rem', marginBottom: '0.5rem' }}>📬</div>
              <p>Notification outbox is currently empty. Ingested alerts will appear here in shadow mode.</p>
            </div>
          ) : (
            <div className="responsive-table" role="region" aria-label="Notification outbox" tabIndex={0}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>State</th>
                    <th>Notification ID</th>
                    <th>Incident ID</th>
                    <th>Destination / Channel</th>
                    <th>Attempts</th>
                    <th>Timestamp</th>
                    <th>Shadow Disposition</th>
                  </tr>
                </thead>
                <tbody>
                  {outbox.map((item) => (
                    <tr key={item.notification_id}>
                      <td>
                        <span className={`status-badge ${item.delivery_state === 'receipt_verified' ? 'status-healthy' : 'status-warning'}`}>
                          {(item.delivery_state ?? item.state).replaceAll('_', ' ')}
                        </span>
                      </td>
                      <td style={{ fontFamily: 'monospace', fontSize: '0.85rem' }}>{item.notification_id}</td>
                      <td style={{ fontFamily: 'monospace', fontSize: '0.85rem' }}>{item.incident_id}</td>
                      <td>
                        <span className="badge-tag">{item.destination}</span> via {item.channel}
                      </td>
                      <td>{item.attempts}</td>
                      <td>{new Date(item.created_at * 1000).toLocaleTimeString()}</td>
                      <td style={{ fontSize: '0.85rem', color: '#64748b' }}>
                        {item.last_error || 'Suppressed from production delivery'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
};
