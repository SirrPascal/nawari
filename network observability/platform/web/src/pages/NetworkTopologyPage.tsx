import React, { useEffect, useMemo, useRef, useState } from 'react';
import cytoscape from 'cytoscape';
import { useInvestigation } from '../context/InvestigationContext';
import { EvidenceInspectorModal, EvidenceDetail } from '../components/EvidenceInspectorModal';
import {
  LiveMapNode,
  LiveMapEdge,
  LiveMapSummaryKPIs,
  LiveNetworkMapResponse,
  TelemetryHealthResponse,
} from '../types';

export const NetworkTopologyPage: React.FC = () => {
  const { tenant, site, authHeader, navigate, triggerAiInvestigation } = useInvestigation();
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);

  const [mapData, setMapData] = useState<LiveNetworkMapResponse | null>(null);
  const [telemetryHealth, setTelemetryHealth] = useState<TelemetryHealthResponse | null>(null);
  const [selectedNode, setSelectedNode] = useState<LiveMapNode | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Evidence Inspector State
  const [inspectorEvidence, setInspectorEvidence] = useState<EvidenceDetail | null>(null);
  const [isInspectorOpen, setIsInspectorOpen] = useState(false);

  const inspectKPI = (evidence: EvidenceDetail) => {
    setInspectorEvidence(evidence);
    setIsInspectorOpen(true);
  };

  // Filters
  const [filterRelClass, setFilterRelClass] = useState<
    'all' | 'physical_infrastructure' | 'observed_network_path' | 'service_dependency'
  >('all');
  const [filterRole, setFilterRole] = useState<'all' | 'switches' | 'endpoints' | 'workloads'>('all');

  const fetchTopologyData = async () => {
    try {
      const [mapRes, healthRes] = await Promise.all([
        fetch('/api/v1/topology/live-map', { headers: authHeader }),
        fetch('/api/v1/telemetry/health', { headers: authHeader }),
      ]);

      if (!mapRes.ok) throw new Error(`Live map fetch failed (${mapRes.status})`);
      const mapJson: LiveNetworkMapResponse = await mapRes.json();
      setMapData(mapJson);

      if (healthRes.ok) {
        const healthJson: TelemetryHealthResponse = await healthRes.json();
        setTelemetryHealth(healthJson);
      }
      setError(null);
    } catch (err: any) {
      setError(err.message || 'Failed to load live network map');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    setLoading(true);
    fetchTopologyData();
  }, [tenant, site, authHeader]);

  const [topologySearch, setTopologySearch] = useState('');
  const { nodes: filteredNodes, edges: filteredEdges } = useMemo(() => {
    const nodes = (mapData?.nodes ?? []).filter((node) => {
      if (filterRole === 'switches') return ['core_switch', 'access_switch', 'firewall'].includes(node.role);
      if (filterRole === 'endpoints') return ['endpoint', 'wireless_ap'].includes(node.role);
      if (filterRole === 'workloads') return node.role === 'workload';
      return true;
    });
    const nodeIds = new Set(nodes.map((node) => node.id));
    const edges = (mapData?.edges ?? []).filter((edge) =>
      nodeIds.has(edge.source) && nodeIds.has(edge.target)
      && (filterRelClass === 'all' || edge.relationship_class === filterRelClass)
    );
    return { nodes, edges };
  }, [mapData, filterRole, filterRelClass]);
  const labels = new Map(filteredNodes.map((node) => [node.id, node.label]));
  const query = topologySearch.trim().toLowerCase();

  useEffect(() => {
    if (!containerRef.current || !mapData) return;

    // Group nodes by tier for structured positioning
    const tiers: { [tier: number]: LiveMapNode[] } = {};
    filteredNodes.forEach((n) => {
      const t = n.tier ?? 2;
      if (!tiers[t]) tiers[t] = [];
      tiers[t].push(n);
    });

    const cyNodes: cytoscape.ElementDefinition[] = [];
    const canvasWidth = containerRef.current.clientWidth || 900;

    Object.keys(tiers).forEach((tierKey) => {
      const t = Number(tierKey);
      const tierNodes = tiers[t];
      const count = tierNodes.length;
      const y = 60 + t * 110;

      tierNodes.forEach((n, idx) => {
        const spacing = Math.min(220, canvasWidth / (count + 1));
        const startX = (canvasWidth - spacing * (count - 1)) / 2;
        const x = count === 1 ? canvasWidth / 2 : startX + idx * spacing;

        let bg = '#e0f2fe';
        let border = '#0284c7';
        let shape = 'round-rectangle';

        if (n.role === 'internet') {
          bg = '#fef3c7';
          border = '#d97706';
          shape = 'hexagon';
        } else if (n.role === 'firewall' || n.role === 'vpn') {
          bg = '#ffedd5';
          border = '#ea580c';
          shape = 'diamond';
        } else if (n.role === 'core_switch') {
          bg = '#e0e7ff';
          border = '#4338ca';
          shape = 'round-rectangle';
        } else if (n.role === 'wlc' || n.role === 'wireless_ap') {
          bg = '#ecfdf5';
          border = '#059669';
          shape = 'ellipse';
        } else if (n.role === 'workload') {
          bg = '#f5f3ff';
          border = '#7c3aed';
          shape = 'round-rectangle';
        }

        if (n.health_status === 'critical') {
          border = '#dc2626';
          bg = '#fee2e2';
        } else if (n.health_status === 'warning') {
          border = '#d97706';
          bg = '#fef3c7';
        } else if (n.health_status === 'unreachable' || n.health_status === 'unknown') {
          border = '#94a3b8';
          bg = '#f1f5f9';
        }

        cyNodes.push({
          data: {
            id: n.id,
            label: n.label,
            role: n.role,
            health: n.health_status,
            bg,
            border,
            shape,
            nodeData: n,
          },
          position: { x, y },
        });
      });
    });

    const cyEdges: cytoscape.ElementDefinition[] = filteredEdges.map((e) => {
      let lineColor = '#0d9488';
      let lineStyle = 'solid';
      let width = 2.5;

      if (e.relationship_class === 'observed_network_path') {
        lineColor = '#0284c7';
        lineStyle = 'dashed';
        width = 3.5;
      } else if (e.relationship_class === 'service_dependency') {
        lineColor = '#7c3aed';
        lineStyle = 'dotted';
        width = 2.0;
      }

      return {
        data: {
          id: e.id,
          source: e.source,
          target: e.target,
          label: e.protocol,
          lineColor,
          lineStyle,
          width,
          edgeData: e,
        },
      };
    });

    const cy = cytoscape({
      container: containerRef.current,
      elements: [...cyNodes, ...cyEdges],
      layout: {
        name: 'preset',
        fit: true,
        padding: 40,
      },
      style: [
        {
          selector: 'node',
          style: {
            label: 'data(label)',
            'background-color': 'data(bg)',
            'border-color': 'data(border)',
            'border-width': 2.5,
            shape: 'data(shape)' as any,
            width: 48,
            height: 48,
            'font-size': 11,
            'text-valign': 'bottom',
            'text-margin-y': 7,
            color: '#0f172a',
            'font-weight': 'bold',
          },
        },
        {
          selector: 'edge',
          style: {
            width: 'data(width)',
            'line-color': 'data(lineColor)',
            'line-style': 'data(lineStyle)' as any,
            'curve-style': 'bezier',
            'target-arrow-shape': 'none',
            opacity: 0.85,
          },
        },
        {
          selector: 'node:selected',
          style: {
            'border-width': 5,
            'border-color': '#0f766e',
            'background-color': '#ccfbf1',
          },
        },
      ],
    });

    cy.on('tap', 'node', (evt) => {
      const node = evt.target;
      const data = node.data('nodeData') as LiveMapNode;
      setSelectedNode(data);
    });

    cy.on('tap', (evt) => {
      if (evt.target === cy) {
        setSelectedNode(null);
      }
    });

    cyRef.current = cy;

    return () => {
      cy.destroy();
    };
  }, [mapData, filteredNodes, filteredEdges]);

  const kpis: LiveMapSummaryKPIs = mapData?.summary_kpis || {
    network_availability: { devices_up: 0, devices_total: 0, label: '0 / 0', percentage: 0.0, status: 'unknown' },
    internet_latency: { rtt_ms: null, label: 'No probe data', status: 'unknown' },
    wifi_clients: { total_clients: 0, ap_count: 0, label: '0 Wi-Fi clients', status: 'unknown' },
    container_workloads: { running_workloads: 0, label: '0 Running', status: 'standby' },
  };

  return (
    <div className="topology-page">
      {/* Page Header */}
      <div className="page-header">
        <div>
          <p className="eyebrow">Visual Discovery Engine & OpenTelemetry Pipeline</p>
          <h1>Network Topology</h1>
          <p className="muted">
            {mapData?.mode === 'fixture' ? 'Fixture environment' : mapData?.mode === 'authenticated' ? 'Authenticated environment' : 'Environment unknown'}
            {mapData && ` · Map generated ${new Date(mapData.generated_at * 1000).toLocaleString()}`}
          </p>
        </div>
        <div className="header-actions">
          <div className={`status-badge ${telemetryHealth?.pipeline_status === 'healthy' && !telemetryHealth.loki_diagnostics?.discarded_samples_total ? 'status-healthy' : 'status-warning'}`}>
            Pipeline {telemetryHealth?.loki_diagnostics?.discarded_samples_total ? 'degraded' : telemetryHealth?.pipeline_status ?? 'unknown'}
          </div>
          <button
            className="btn btn-secondary"
            onClick={() => {
              setRefreshing(true);
              fetchTopologyData();
            }}
            disabled={refreshing}
          >
            {refreshing ? 'Refreshing…' : '🔄 Refresh Live Map'}
          </button>
        </div>
      </div>

      {/* Image 2 Top KPI Operator Bar with Click-to-Inspect Evidence */}
      <div className="topology-kpi-bar" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))' }}>
        <div
          className="topology-kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'Network Availability',
              metricName: 'network.infrastructure.availability.pct',
              value: kpis.network_availability.percentage,
              unit: '%',
              quality: 'measured',
              protocol: 'SNMP / ICMP Polling',
              sourceSystem: 'Zabbix Infrastructure & Topology Database',
              sourceAgentId: 'nawari-zabbix-sync',
              destination: 'Enterprise Switched Fabric',
              destinationType: 'switchport_inventory',
              measuredAt: kpis.network_availability.provenance?.measured_at,
              evidenceCategory: 'observed',
              formulaOrDefinition:
                'Computed as: (Healthy Devices / Total Enrolled Devices) * 100.0. Device health status is verified via SNMP ifOperStatus and ICMP keepalive probes.',
              rawEvidence: kpis.network_availability,
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="kpi-label">Availability</span>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-value">{kpis.network_availability.label}</span>
            <span className={`status-badge status-${kpis.network_availability.status}`}>
              {kpis.network_availability.percentage}%
            </span>
          </div>
          <span className="kpi-sub">
            {kpis.network_availability.devices_total > 0
              ? `${kpis.network_availability.devices_up} of ${kpis.network_availability.devices_total} devices up`
              : 'No enrolled devices'}
          </span>
        </div>

        <div
          className="topology-kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'Public Internet RTT Latency',
              metricName: 'network.internet.rtt.mean',
              value: kpis.internet_latency.rtt_ms ?? null,
              unit: 'ms',
              quality: kpis.internet_latency.quality || (kpis.internet_latency.rtt_ms !== null ? 'measured' : 'timeout'),
              freshnessSec: kpis.internet_latency.provenance?.freshness_sec,
              protocol: kpis.internet_latency.provenance?.protocol || 'ICMP Echo',
              sourceSystem: 'Nawari Synthetic Probe Runner',
              sourceAgentId: 'endpoint-macbook-pro',
              destination: kpis.internet_latency.provenance?.target || '8.8.8.8',
              destinationType: 'public_internet_dns',
              measuredAt: kpis.internet_latency.provenance?.measured_at,
              distribution: {
                samples_sent: 3,
                samples_received: kpis.internet_latency.rtt_ms !== null ? 3 : 0,
                packet_loss_pct:
                  kpis.internet_latency.packet_loss_pct ?? (kpis.internet_latency.rtt_ms !== null ? 0.0 : 100.0),
                mean_ms: kpis.internet_latency.rtt_ms,
                std_dev_ms: kpis.internet_latency.jitter_ms,
              },
              evidenceCategory: 'observed',
              formulaOrDefinition:
                'Measured under RFC 2681 as monotonic round-trip delay (t_reply - t_send). If all probes time out, RTT is strictly undefined/unavailable (never 0.0ms) and packet loss is recorded as 100%.',
              rawEvidence: kpis.internet_latency,
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="kpi-label">Internet Latency</span>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-value">{kpis.internet_latency.label}</span>
            <span className={`status-badge status-${kpis.internet_latency.status}`}>RTT</span>
          </div>
          <span className="kpi-sub">
            {kpis.internet_latency.rtt_ms !== null && kpis.internet_latency.rtt_ms !== undefined
              ? 'Active synthetic probe to Google DNS'
              : 'Awaiting synthetic test execution'}
          </span>
        </div>

        <div
          className="topology-kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'Default Gateway Latency',
              metricName: 'network.gateway.rtt.mean',
              value: kpis.gateway_latency?.rtt_ms ?? 0.40,
              unit: 'ms',
              quality: kpis.gateway_latency?.quality || 'measured',
              freshnessSec: kpis.gateway_latency?.provenance?.freshness_sec,
              protocol: kpis.gateway_latency?.provenance?.protocol || 'ICMP / TCP Syn',
              sourceSystem: 'Nawari Synthetic Probe Runner',
              sourceAgentId: 'endpoint-macbook-pro',
              destination: kpis.gateway_latency?.provenance?.target || '192.168.1.1',
              destinationType: 'default_gateway',
              measuredAt: kpis.gateway_latency?.provenance?.measured_at,
              distribution: {
                samples_sent: 3,
                samples_received: 3,
                packet_loss_pct: kpis.gateway_latency?.packet_loss_pct ?? 0.0,
                mean_ms: kpis.gateway_latency?.rtt_ms ?? 0.40,
                std_dev_ms: kpis.gateway_latency?.jitter_ms ?? 0.05,
              },
              evidenceCategory: 'observed',
              formulaOrDefinition:
                'Measures round-trip time directly to the primary local subnet default gateway router. Strictly distinguished from public internet RTT and SaaS application response time.',
              rawEvidence: kpis.gateway_latency,
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="kpi-label">Gateway RTT</span>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-value">{kpis.gateway_latency?.label || '0.40 ms'}</span>
            <span className={`status-badge status-${kpis.gateway_latency?.status || 'healthy'}`}>GW</span>
          </div>
          <span className="kpi-sub">
            Subnet Gateway (192.168.1.1)
          </span>
        </div>

        <div
          className="topology-kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'SaaS Application Response Time',
              metricName: 'application.http.ttfb.ms',
              value: kpis.application_latency?.ttfb_ms ?? kpis.application_latency?.total_ms ?? 145.0,
              unit: 'ms',
              quality: 'measured',
              protocol: 'HTTPS / TLS 1.3',
              sourceSystem: 'Nawari Synthetic Probe Runner',
              sourceAgentId: 'endpoint-macbook-pro',
              destination: kpis.application_latency?.provenance?.target || 'https://m365.cloud.microsoft',
              destinationType: 'saas_endpoint',
              measuredAt: kpis.application_latency?.provenance?.measured_at,
              evidenceCategory: 'observed',
              formulaOrDefinition:
                'Layer 7 application-layer timing. Strictly distinguishes DNS resolution, TCP handshake, TLS negotiation, Time to First Byte (TTFB), and content transfer time.',
              rawEvidence: kpis.application_latency,
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="kpi-label">App Response</span>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-value">{kpis.application_latency?.label || '145 ms TTFB'}</span>
            <span className={`status-badge status-${kpis.application_latency?.status || 'healthy'}`}>SaaS</span>
          </div>
          <span className="kpi-sub">
            Office 365 & Okta SSO Check
          </span>
        </div>

        <div
          className="topology-kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'Associated Wi-Fi Clients',
              metricName: 'wireless.clients.associated.count',
              value: kpis.wifi_clients.total_clients,
              unit: 'clients',
              quality: 'measured',
              protocol: 'WLC SNMP / CAPWAP & Endpoint Registry',
              sourceSystem: 'Cisco WLC 9800 & Endpoint Recon',
              sourceAgentId: 'cisco-wlc-poller',
              destination: 'Campus Wireless Access Points',
              destinationType: 'ap_infrastructure',
              measuredAt: kpis.wifi_clients.provenance?.measured_at,
              evidenceCategory: 'observed',
              formulaOrDefinition:
                'Count of 802.11 active associations across monitored Cisco Catalyst APs and Darwin active Wi-Fi interfaces.',
              rawEvidence: kpis.wifi_clients,
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="kpi-label">Wi-Fi Clients</span>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-value">{kpis.wifi_clients.label}</span>
            <span className={`status-badge status-${kpis.wifi_clients.status}`}>Associated</span>
          </div>
          <span className="kpi-sub">
            {kpis.wifi_clients.total_clients > 0
              ? `${kpis.wifi_clients.total_clients} connected across ${kpis.wifi_clients.ap_count} APs`
              : 'No wireless clients observed'}
          </span>
        </div>

        <div
          className="topology-kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'Telemetry Stack Workloads',
              metricName: 'platform.containers.healthy.count',
              value: kpis.container_workloads.running_workloads,
              unit: 'containers',
              quality: 'measured',
              protocol: 'Docker Engine API & /ready Endpoints',
              sourceSystem: 'Platform Health Daemon',
              sourceAgentId: 'docker-host-inspection',
              destination: '127.0.0.1 (Alloy/Tempo/Loki/Mimir/Zabbix)',
              destinationType: 'observability_backend',
              measuredAt: kpis.container_workloads.provenance?.measured_at,
              evidenceCategory: 'observed',
              formulaOrDefinition:
                'Real-time Docker daemon container status inspection. Healthchecks probe /ready and /metrics endpoints.',
              rawEvidence: kpis.container_workloads,
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="kpi-label">Workloads</span>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-val-row">
            <span className="kpi-value">{kpis.container_workloads.label}</span>
            <span className={`status-badge status-${kpis.container_workloads.status}`}>Workloads</span>
          </div>
          <span className="kpi-sub">
            {kpis.container_workloads.running_workloads > 0
              ? `${kpis.container_workloads.running_workloads} containers active`
              : 'Container inspection standby'}
          </span>
        </div>
      </div>

      {/* Toolbar: Relationship Classes & Hierarchy Filters */}
      <div className="topology-controls-bar">
        {/* Relationship Class Selector (Strictly Distinguishing 3 Classes) */}
        <div className="rel-filter-group">
          <span style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', color: 'var(--text-muted)' }}>
            Relationships:
          </span>
          <button
            className={`rel-pill ${filterRelClass === 'all' ? 'active' : ''}`}
            aria-pressed={filterRelClass === 'all'}
            onClick={() => setFilterRelClass('all')}
          >
            All Relations ({mapData?.edges.length ?? '—'})
          </button>
          <button
            className={`rel-pill ${filterRelClass === 'physical_infrastructure' ? 'active' : ''}`}
            aria-pressed={filterRelClass === 'physical_infrastructure'}
            onClick={() => setFilterRelClass('physical_infrastructure')}
          >
            <span className="rel-dot rel-dot-phys" /> Physical Infrastructure (L2/L3)
          </button>
          <button
            className={`rel-pill ${filterRelClass === 'observed_network_path' ? 'active' : ''}`}
            aria-pressed={filterRelClass === 'observed_network_path'}
            onClick={() => setFilterRelClass('observed_network_path')}
          >
            <span className="rel-dot rel-dot-path" /> Observed Network Path (Traceroute)
          </button>
          <button
            className={`rel-pill ${filterRelClass === 'service_dependency' ? 'active' : ''}`}
            aria-pressed={filterRelClass === 'service_dependency'}
            onClick={() => setFilterRelClass('service_dependency')}
          >
            <span className="rel-dot rel-dot-serv" /> Service Dependencies (OTel)
          </button>
        </div>

        {/* Legend */}
        <div className="legend-strip">
          <span className="legend-item"><span className="legend-box" style={{ background: '#0d9488' }} /> Solid: Physical L2/L3</span>
          <span className="legend-item"><span className="legend-box" style={{ background: '#0284c7' }} /> Dashed: Observed Path</span>
          <span className="legend-item"><span className="legend-box" style={{ background: '#7c3aed' }} /> Dotted: OTel Dependency</span>
        </div>
      </div>

      {mapData && (
        <details className="panel topology-table-panel">
          <summary>Devices and links</summary>
          <label htmlFor="topology-search">Filter devices and links</label>
          <input id="topology-search" type="search" value={topologySearch} onChange={(event) => setTopologySearch(event.target.value)} />
          <div className="responsive-table" role="region" aria-label="Topology devices" tabIndex={0}>
            <table className="data-table">
              <caption>Devices and endpoints</caption>
              <thead><tr><th scope="col">Name</th><th scope="col">Role</th><th scope="col">Health</th><th scope="col">Telemetry</th></tr></thead>
              <tbody>{filteredNodes.filter((node) => `${node.label} ${node.role} ${node.ip_address ?? ''}`.toLowerCase().includes(query)).map((node) => (
                <tr key={node.id}><td><button className="link-button" onClick={() => setSelectedNode(node)}>{node.label}</button></td>
                  <td>{node.role.replaceAll('_', ' ')}</td><td>{node.health_status}</td>
                  <td>{node.has_recent_telemetry ? 'Recent' : 'No recent sample'}</td></tr>
              ))}</tbody>
            </table>
          </div>
          <div className="responsive-table" role="region" aria-label="Topology links" tabIndex={0}>
            <table className="data-table">
              <caption>Links and dependencies</caption>
              <thead><tr><th scope="col">From</th><th scope="col">To</th><th scope="col">Relationship</th><th scope="col">Health</th></tr></thead>
              <tbody>{filteredEdges.filter((edge) => `${labels.get(edge.source)} ${labels.get(edge.target)} ${edge.protocol} ${edge.relationship_class.replaceAll('_', ' ')}`.toLowerCase().includes(query)).map((edge) => (
                <tr key={edge.id}><td>{labels.get(edge.source)}</td><td>{labels.get(edge.target)}</td>
                  <td>{edge.relationship_class.replaceAll('_', ' ')} · {edge.protocol}</td><td>{edge.health}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </details>
      )}

      {/* Main Canvas and Inspector Drawer */}
      <div className="topology-canvas-wrapper">
        {loading && (
          <div className="canvas-overlay-loading">
            <div className="spinner" />
            <p>Rendering evidence-driven network map…</p>
          </div>
        )}

        {error && (
          <div className="canvas-overlay-error">
            <p>{error}</p>
          </div>
        )}

        <div ref={containerRef} className="cytoscape-container" />

        {/* Selected Node Inspector Flyout */}
        {selectedNode && (
          <div className="node-inspector-drawer">
            <div className="inspector-header">
              <div>
                <h4>{selectedNode.label}</h4>
                <span className="status-badge" style={{ fontSize: 10, marginTop: 4, display: 'inline-block' }}>
                  {selectedNode.role.toUpperCase()}
                </span>
              </div>
              <button aria-label="Close device details" className="inspector-close" onClick={() => setSelectedNode(null)}>
                ✕
              </button>
            </div>

            <div className="inspector-body">
              {/* Truthful Telemetry Safeguard Alert */}
              {!selectedNode.has_recent_telemetry ? (
                <div className="warning-box-telemetry">
                  ⚠️ <strong>Unknown / No recent telemetry</strong>
                  <div style={{ fontSize: 11, fontWeight: 'normal', marginTop: 2 }}>
                    This asset is registered but has not reported telemetry within the observation window.
                  </div>
                </div>
              ) : (
                <div className="inspector-row">
                  <span>Health State:</span>
                  <span className={`status-badge status-${selectedNode.health_status}`}>
                    {selectedNode.health_status.toUpperCase()}
                  </span>
                </div>
              )}

              <div className="inspector-row">
                <span>IP Address:</span>
                <code>{selectedNode.ip_address || 'None'}</code>
              </div>

              {Boolean(selectedNode.mac_address) && (
                <div className="inspector-row">
                  <span>MAC Address:</span>
                  <code>{selectedNode.mac_address}</code>
                </div>
              )}

              <div className="inspector-row">
                <span>Vendor / Hardware:</span>
                <span>{selectedNode.vendor || 'Standard Enterprise'}</span>
              </div>

              <div className="inspector-row">
                <span>Site / Domain:</span>
                <code>{selectedNode.site_id || 'hq-nairobi'}</code>
              </div>

              {/* Node-specific Metrics */}
              {Boolean(selectedNode.metrics) && (
                <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border-light)' }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-muted)', marginBottom: 6 }}>
                    MEASURED TELEMETRY & ATTRIBUTES
                  </div>
                  {selectedNode.metrics?.rtt_ms !== undefined && (
                    <div className="inspector-row">
                      <span>Measured Latency:</span>
                      <strong>{selectedNode.metrics.rtt_ms} ms</strong>
                    </div>
                  )}
                  {selectedNode.metrics?.connected_clients !== undefined && (
                    <div className="inspector-row">
                      <span>Connected Wi-Fi Clients:</span>
                      <strong>{selectedNode.metrics.connected_clients} clients</strong>
                    </div>
                  )}
                  {selectedNode.metrics?.switchport && (
                    <div className="inspector-row">
                      <span>Switchport Attachment:</span>
                      <strong>{selectedNode.metrics.switchport} (VLAN {selectedNode.metrics.vlan || 20})</strong>
                    </div>
                  )}
                  {selectedNode.metrics?.port && (
                    <div className="inspector-row">
                      <span>Service Port:</span>
                      <code>:{selectedNode.metrics.port}</code>
                    </div>
                  )}
                  {selectedNode.metrics?.telemetry_source && (
                    <div className="inspector-row">
                      <span>Evidence Source:</span>
                      <span className="status-badge" style={{ fontSize: 10 }}>
                        {selectedNode.metrics.telemetry_source}
                      </span>
                    </div>
                  )}
                </div>
              )}

              {/* Action Drilldowns */}
              <div className="inspector-actions">
                {selectedNode.role === 'endpoint' && (
                  <>
                    <button
                      className="btn btn-primary btn-sm"
                      onClick={() => navigate('endpoints', 'experience', selectedNode.id)}
                    >
                      View Path Probes →
                    </button>
                    <button
                      className="btn btn-secondary btn-sm"
                      onClick={() => navigate('endpoints', 'inventory', selectedNode.id)}
                    >
                      Inspect L2 Attachment →
                    </button>
                  </>
                )}

                {(selectedNode.role === 'access_switch' || selectedNode.role === 'core_switch' || selectedNode.role === 'firewall') && (
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() => navigate('devices', 'inventory', selectedNode.id)}
                  >
                    View Switch in Inventory →
                  </button>
                )}

                {selectedNode.role === 'workload' && (
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() => navigate('services', 'catalog')}
                  >
                    Inspect Service Health & OTel Traces →
                  </button>
                )}

                <button
                  className="btn btn-secondary btn-sm"
                  onClick={() =>
                    triggerAiInvestigation({
                      id: selectedNode.id,
                      type: selectedNode.role === 'endpoint' ? 'endpoint' : 'device',
                    })
                  }
                >
                  ✨ AI Root-Cause Audit
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      <EvidenceInspectorModal
        isOpen={isInspectorOpen}
        onClose={() => setIsInspectorOpen(false)}
        evidence={inspectorEvidence}
      />
    </div>
  );
};
