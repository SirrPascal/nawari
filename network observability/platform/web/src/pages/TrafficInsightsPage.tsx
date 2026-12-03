import React, { useEffect, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';

interface TrafficSummary {
  tenant: string;
  collector_status: string;
  required_port: number;
  protocols_supported: string[];
  sampling_rate: string;
  applications: Array<{ name: string; port: number; protocol: string; bytes_pct: number }>;
  flows_total: number;
}

export const TrafficInsightsPage: React.FC = () => {
  const { authHeader } = useInvestigation();
  const [data, setData] = useState<TrafficSummary | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchTraffic = async () => {
    setLoading(true);
    try {
      const res = await fetch('/api/v1/traffic/flows', { headers: authHeader });
      if (res.ok) {
        const json = await res.json();
        setData(json);
      }
    } catch (e) {
      console.error('Failed to fetch traffic flows', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchTraffic();
  }, []);

  return (
    <div className="page-container">
      <header className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1>Traffic Insights & Volumetric Flows</h1>
          <p className="page-subtitle">
            NetFlow v9, IPFIX, and sFlow telemetry for application traffic distribution and bandwidth consumption
          </p>
        </div>
        <button className="btn btn-secondary" onClick={fetchTraffic} disabled={loading}>
          {loading ? 'Refreshing…' : '🔄 Refresh Flows'}
        </button>
      </header>

      {/* Exporter Status Banner */}
      <section
        className="panel"
        style={{
          borderLeft: '4px solid #3b82f6',
          borderTop: '1px solid var(--border-light)',
          borderRight: '1px solid var(--border-light)',
          borderBottom: '1px solid var(--border-light)',
          background: 'var(--light-slate)',
          padding: '1rem 1.5rem',
          marginBottom: '1.5rem',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <h4 style={{ margin: '0 0 0.25rem 0', color: 'var(--text-primary)' }}>Flow source requires configuration</h4>
            <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              Listening on UDP port <strong>{data?.required_port || 2055}</strong>. Supported formats:{' '}
              {data?.protocols_supported?.join(', ') || 'NetFlow v9, IPFIX, sFlow'}. Sampling rate: {data?.sampling_rate || '1:1000'}.
            </p>
          </div>
          <span className="status-badge status-healthy">Daemon Ready</span>
        </div>
      </section>

      {/* Application Protocol Breakdown */}
      <section className="panel">
        <div className="panel-header">
          <h3>Application Traffic Distribution</h3>
        </div>
        <div style={{ padding: '1rem 0' }}>
          {data?.applications?.map((app) => (
            <div key={app.name} style={{ marginBottom: '1rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.9rem', marginBottom: '0.25rem' }}>
                <span>
                  <strong>{app.name}</strong> ({app.protocol} / Port {app.port || 'Any'})
                </span>
                <span style={{ fontWeight: 600 }}>{app.bytes_pct}%</span>
              </div>
              <div style={{ width: '100%', height: 8, background: '#e2e8f0', borderRadius: 4, overflow: 'hidden' }}>
                <div
                  style={{
                    width: `${app.bytes_pct}%`,
                    height: '100%',
                    background: app.bytes_pct > 50 ? '#3b82f6' : app.bytes_pct > 10 ? '#10b981' : '#64748b',
                  }}
                />
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Telemetry Integration Requirements */}
      <section className="panel" style={{ marginTop: '1.5rem' }}>
        <div className="panel-header">
          <h3>Connecting Enterprise Switch Exporters</h3>
        </div>
        <p style={{ fontSize: '0.9rem', color: '#64748b', lineHeight: 1.5 }}>
          To visualize individual conversations and Sankey-style traffic flows, configure your Cisco Catalyst core switches or edge firewalls
          to export IPFIX or NetFlow records to this host. Nawari aggregates normalized flow records without storing raw packet payloads.
        </p>
        <pre
          style={{
            background: '#1e293b',
            color: '#f8fafc',
            padding: '1rem',
            borderRadius: 6,
            fontSize: '0.85rem',
            overflowX: 'auto',
          }}
        >
          {`! Cisco IOS-XE Flexible NetFlow Exporter Configuration:
flow exporter NAWARI-EXPORTER
 destination 127.0.0.1
 transport udp 2055
 export-protocol ipfix
!
flow monitor NAWARI-MONITOR
 record netflow ipv4 original-input
 exporter NAWARI-EXPORTER
 cache timeout active 60`}
        </pre>
      </section>
    </div>
  );
};
