import React, { useEffect, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';

interface CloudProviderInfo {
  provider: string;
  status: string;
  region: string;
  direct_connect_status?: string;
  expressroute_status?: string;
  vpcs?: number;
  vnets?: number;
  subnets: number;
  avg_interconnect_rtt_ms: number;
}

interface CloudData {
  tenant: string;
  providers: CloudProviderInfo[];
  transit_gateways: number;
  route_tables_synced: number;
}

export const CloudInsightsPage: React.FC = () => {
  const { authHeader } = useInvestigation();
  const [cloud, setCloud] = useState<CloudData | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchCloud = async () => {
    setLoading(true);
    try {
      const res = await fetch('/api/v1/cloud/resources', { headers: authHeader });
      if (res.ok) {
        const json = await res.json();
        setCloud(json);
      }
    } catch (e) {
      console.error('Failed to fetch cloud resources', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchCloud();
  }, [authHeader]);

  return (
    <div className="page-container">
      <header className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1>Cloud Insights & Interconnect Telemetry</h1>
          <p className="page-subtitle">
            Hybrid connectivity monitoring across AWS DirectConnect, Azure ExpressRoute, and multi-region transit gateways
          </p>
        </div>
        <button className="btn btn-secondary" onClick={fetchCloud} disabled={loading}>
          {loading ? 'Refreshing…' : '🔄 Refresh Cloud'}
        </button>
      </header>

      {!loading && !cloud?.providers?.length && <p role="status">Cloud source not configured. Interconnect and route measurements are unavailable.</p>}
      {/* Cloud KPIs */}
      <section className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-title">Connected Cloud Providers</div>
          <div className="kpi-value">{cloud?.providers?.length || 0}</div>
          <div className="kpi-subtext">AWS & Azure Dedicated Interconnects</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-title">Transit Gateways</div>
          <div className="kpi-value" style={{ color: '#3b82f6' }}>{cloud?.transit_gateways ?? 'Not measured'}</div>
          <div className="kpi-subtext">Synchronized routing hubs</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-title">Route Tables Synchronized</div>
          <div className="kpi-value" style={{ color: '#10b981' }}>{cloud?.route_tables_synced ?? 'Not measured'}</div>
          <div className="kpi-subtext">VPC / VNet route entries monitored</div>
        </div>
      </section>

      {/* Cloud Interconnects Table */}
      <section className="panel" style={{ marginTop: '1.5rem' }}>
        <div className="panel-header">
          <h3>Direct Interconnect Circuits & Virtual Private Gateways</h3>
        </div>
        <div className="responsive-table" role="region" aria-label="Cloud interconnect circuits" tabIndex={0}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Cloud Provider</th>
                <th>Primary Region</th>
                <th>Interconnect Type</th>
                <th>Circuit State</th>
                <th>VPCs / VNets</th>
                <th>Subnets</th>
                <th>Interconnect Latency</th>
              </tr>
            </thead>
            <tbody>
              {cloud?.providers?.map((p) => (
                <tr key={p.provider}>
                  <td>
                    <strong>{p.provider} Cloud</strong>
                  </td>
                  <td>{p.region}</td>
                  <td>{p.provider === 'AWS' ? 'DirectConnect 10Gbps' : 'ExpressRoute 10Gbps'}</td>
                  <td>
                    <span className="status-badge status-healthy">
                      {p.direct_connect_status || p.expressroute_status || 'UP'}
                    </span>
                  </td>
                  <td>{p.vpcs || p.vnets || 0}</td>
                  <td>{p.subnets}</td>
                  <td>
                    <strong style={{ color: '#10b981' }}>{p.avg_interconnect_rtt_ms} ms</strong>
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
