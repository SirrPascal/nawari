import React, { useEffect, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';

interface WanCircuit {
  circuit_id: string;
  name: string;
  carrier: string;
  circuit_type: string;
  site_a_id: string;
  site_b_id?: string;
  committed_bandwidth_mbps: number;
  status: 'active' | 'degraded' | 'down' | 'maintenance' | 'unverified';
  latency_ms: number | null;
  loss_pct: number | null;
  jitter_ms: number | null;
}

export const WanInsightsPage: React.FC = () => {
  const { authHeader } = useInvestigation();
  const [circuits, setCircuits] = useState<WanCircuit[]>([]);
  const [loading, setLoading] = useState(true);

  const fetchCircuits = async () => {
    setLoading(true);
    try {
      const res = await fetch('/api/v1/wan/circuits', { headers: authHeader });
      if (res.ok) {
        const data = await res.json();
        setCircuits(data.circuits || []);
      }
    } catch (e) {
      console.error('Failed to fetch WAN circuits', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchCircuits();
  }, [authHeader]);

  return (
    <div className="page-container">
      <header className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1>WAN Insights & Overlay Circuits</h1>
          <p className="page-subtitle">
            Carrier circuits, MPLS links, IPsec tunnels, committed bandwidth, and multi-path QoS comparison
          </p>
        </div>
        <button className="btn btn-secondary" onClick={fetchCircuits} disabled={loading}>
          {loading ? 'Refreshing…' : '🔄 Refresh Circuits'}
        </button>
      </header>

      {/* Circuit KPIs */}
      <section className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-title">Configured WAN Circuits</div>
          <div className="kpi-value">{circuits.length}</div>
          <div className="kpi-subtext">MPLS, IPsec & Dedicated DIA Links</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-title">Aggregated Committed Bandwidth</div>
          <div className="kpi-value" style={{ color: '#3b82f6' }}>
            {circuits.reduce((acc, c) => acc + c.committed_bandwidth_mbps, 0)} Mbps
          </div>
          <div className="kpi-subtext">Configured capacity; source measurements require a circuit binding</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-title">Average Core Latency</div>
          <div className="kpi-value" style={{ color: '#10b981' }}>
            {circuits.some(c => c.latency_ms != null)
              ? (circuits.reduce((acc, c) => acc + (c.latency_ms ?? 0), 0) / circuits.filter(c => c.latency_ms != null).length).toFixed(1) + ' ms'
              : 'Not measured'}
          </div>
          <div className="kpi-subtext">Measured round-trip time</div>
        </div>
      </section>

      {/* Circuits Table */}
      <section className="panel" style={{ marginTop: '1.5rem' }}>
        <div className="panel-header">
          <h3>Enterprise WAN Circuits & Tunnel Inventory</h3>
        </div>
        <div className="responsive-table" role="region" aria-label="WAN circuits and tunnels" tabIndex={0}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Circuit Name</th>
                <th>Carrier</th>
                <th>Type</th>
                <th>Endpoints</th>
                <th>Bandwidth</th>
                <th>Latency</th>
                <th>Loss %</th>
                <th>Jitter</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {circuits.map((c) => (
                <tr key={c.circuit_id}>
                  <td>
                    <strong>{c.name}</strong>
                    <div style={{ fontSize: '0.8rem', color: '#64748b' }}>{c.circuit_id}</div>
                  </td>
                  <td>{c.carrier}</td>
                  <td>
                    <span className="badge-tag">{c.circuit_type.toUpperCase()}</span>
                  </td>
                  <td>
                    {c.site_a_id} {c.site_b_id ? `↔ ${c.site_b_id}` : '→ Internet'}
                  </td>
                  <td>{c.committed_bandwidth_mbps} Mbps</td>
                  <td>
                    <strong style={{ color: c.latency_ms != null && c.latency_ms > 50 ? '#f59e0b' : '#10b981' }}>
                      {c.latency_ms == null ? 'Not measured' : `${c.latency_ms} ms`}
                    </strong>
                  </td>
                  <td>{c.loss_pct == null ? 'Not measured' : `${c.loss_pct.toFixed(1)}%`}</td>
                  <td>{c.jitter_ms == null ? 'Not measured' : `${c.jitter_ms} ms`}</td>
                  <td>
                    <span
                      className={`status-badge ${
                        c.status === 'active' ? 'status-healthy' : c.status === 'degraded' ? 'status-warning' : 'status-critical'
                      }`}
                    >
                      {c.status.toUpperCase()}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};
