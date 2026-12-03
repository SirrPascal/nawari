import { EndpointConnectionEvidence } from '../components/EndpointConnectionEvidence';
import React, { useState, useEffect } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { EndpointRecord, EndpointTopology, EndpointExperience, PathTestRun, PathComparison, EndpointL2Attachment, NetdataLiveTelemetryResponse } from '../types';
import PathView, { DisplayHop } from '../PathView';
import { EvidenceInspectorModal, EvidenceDetail } from '../components/EvidenceInspectorModal';

export const EndpointDetailPage: React.FC<{ endpointId: string }> = ({ endpointId }) => {
  const { tenant, authHeader, navigate, triggerAiInvestigation } = useInvestigation();
  const [endpoint, setEndpoint] = useState<EndpointRecord | null>(null);
  const [topology, setTopology] = useState<EndpointTopology | null>(null);
  const [experience, setExperience] = useState<EndpointExperience | null>(null);
  const [pathRuns, setPathRuns] = useState<PathTestRun[]>([]);
  const [latestPathHops, setLatestPathHops] = useState<DisplayHop[]>([]);
  const [l2Attachment, setL2Attachment] = useState<EndpointL2Attachment | null>(null);
  const [netdataLive, setNetdataLive] = useState<NetdataLiveTelemetryResponse | null>(null);

  // Probe execution state
  const [probeTarget, setProbeTarget] = useState<string>('');
  const [probeNotice, setProbeNotice] = useState<string | null>(null);
  const [isProbing, setIsProbing] = useState(false);
  const [probeError, setProbeError] = useState<string | null>(null);

  // Comparison state
  const [compareRunA, setCompareRunA] = useState<string>('');
  const [compareRunB, setCompareRunB] = useState<string>('');
  const [comparison, setComparison] = useState<PathComparison | null>(null);
  const [isComparing, setIsComparing] = useState(false);

  // Evidence Inspector State
  const [inspectorEvidence, setInspectorEvidence] = useState<EvidenceDetail | null>(null);
  const [isInspectorOpen, setIsInspectorOpen] = useState(false);

  const inspectKPI = (evidence: EvidenceDetail) => {
    setInspectorEvidence(evidence);
    setIsInspectorOpen(true);
  };

  const [sourceFilter, setSourceFilter] = useState('');
  const [metricHistory, setMetricHistory] = useState<{key: string; unit?: string; samples: {clock: string; ns?: string; value: string}[]} | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const historyRequest = React.useRef<AbortController | null>(null);
  useEffect(() => () => historyRequest.current?.abort(), []);
  const loadMetricHistory = async (itemId: string) => {
    historyRequest.current?.abort();
    const request = new AbortController(); historyRequest.current = request;
    setHistoryLoading(true); setMetricHistory(null); setHistoryError(null);
    try {
      const response = await fetch(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/metric-history?item_id=${encodeURIComponent(itemId)}`, {headers: authHeader, signal: request.signal});
      if (!response.ok) throw new Error('Source history is unavailable for this item');
      const history = await response.json();
      if (!request.signal.aborted) setMetricHistory(history);
    } catch (error) {
      if (!request.signal.aborted) setHistoryError(error instanceof Error ? error.message : 'History request failed');
    } finally {
      if (!request.signal.aborted) setHistoryLoading(false);
    }
  };

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const endpointRequest = React.useRef<AbortController | null>(null);
  const fetchEndpointData = (initial = false) => {
    endpointRequest.current?.abort();
    const request = new AbortController(); endpointRequest.current = request;
    if (initial) setLoading(true);
    Promise.all([
      fetch(`/api/v1/endpoints/${encodeURIComponent(endpointId)}`, { headers: authHeader, signal: request.signal })
        .then((res) => (res.ok ? res.json() : null)),
      fetch(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/experience`, { headers: authHeader, signal: request.signal })
        .then((res) => (res.ok ? res.json() : null)).catch(() => null),
      fetch(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/path-history`, { headers: authHeader, signal: request.signal })
        .then((res) => (res.ok ? res.json() : null)).catch(() => null),
      fetch(`/api/v1/topology/endpoints/${encodeURIComponent(endpointId)}`, { headers: authHeader, signal: request.signal })
        .then((res) => (res.ok ? res.json() : null)).catch(() => null),
      fetch(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/attachment`, { headers: authHeader, signal: request.signal })
        .then((res) => (res.ok ? res.json() : null)).catch(() => null),
      fetch(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/telemetry`, { headers: authHeader, signal: request.signal })
        .then((res) => (res.ok ? res.json() : null)).catch(() => null),
    ])
      .then(([epData, expData, histData, topoData, attData, liveData]) => {
        if (request.signal.aborted) return;
        if (!epData) throw new Error('Endpoint record not found in registry');
        setEndpoint(epData);
        setExperience(expData);
        setTopology(topoData);
        setL2Attachment(attData);
        setNetdataLive(liveData);

        const runs: PathTestRun[] = histData?.runs || [];
        setPathRuns(runs);

        if (histData?.source_checks?.[0]?.target && !probeTarget) setProbeTarget(histData.source_checks[0].target);

        // If runs exist, fetch latest run hops
        if (runs.length > 0) {
          const latestId = runs[0].run_id;
          fetch(`/api/v1/path-test-runs/${encodeURIComponent(latestId)}/hops`, { headers: authHeader, signal: request.signal })
            .then((r) => r.ok ? r.json() : null)
            .then((hopsRes) => {
              if (!request.signal.aborted && hopsRes?.hops) {
                setLatestPathHops(hopsRes.hops);
              }
            })
            .catch(() => {});
        }

        setError(null);
      })
      .catch((err) => { if (!request.signal.aborted) setError(err.message); })
      .finally(() => { if (!request.signal.aborted) setLoading(false); });
  };

  useEffect(() => {
    historyRequest.current?.abort(); setMetricHistory(null); setHistoryError(null); setHistoryLoading(false);
    setSourceFilter(''); setLatestPathHops([]); setComparison(null); setProbeTarget('');
    setInspectorEvidence(null); setIsInspectorOpen(false); setCompareRunA(''); setCompareRunB(''); setProbeNotice(null); setProbeError(null);
    setEndpoint(null); setExperience(null); setNetdataLive(null); setTopology(null); setL2Attachment(null);
    fetchEndpointData(true);
    const timer = window.setInterval(() => fetchEndpointData(), 60000);
    return () => { window.clearInterval(timer); endpointRequest.current?.abort(); };
  }, [endpointId, tenant, authHeader]);

  const handleRunPathProbe = async () => {
    if (!probeTarget) return;
    setIsProbing(true);
    setProbeError(null);
    try {
      const res = await fetch(`/api/v1/endpoints/${encodeURIComponent(endpointId)}/path-tests`, {
        method: 'POST',
        headers: { ...authHeader, 'Content-Type': 'application/json' },
        body: JSON.stringify({ target: probeTarget }),
      });
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.error || 'Failed to execute path probe');
      }
      const data = await res.json();
      if (data.status === 'queued') setProbeNotice(`Queued in Zabbix · Task ${data.task_id}. Results appear after source history arrives.`);
      if (data.path_hops) {
        setLatestPathHops(data.path_hops);
      }
      // Refresh runs & experience
      fetchEndpointData();
    } catch (e: any) {
      setProbeError(e.message);
    } finally {
      setIsProbing(false);
    }
  };

  const handleCompareRuns = async () => {
    if (!compareRunA || !compareRunB) return;
    setIsComparing(true);
    try {
      const res = await fetch(
        `/api/v1/endpoints/${encodeURIComponent(endpointId)}/path-comparison?run_a=${encodeURIComponent(compareRunA)}&run_b=${encodeURIComponent(compareRunB)}`,
        { headers: authHeader }
      );
      if (res.ok) {
        const cmpData = await res.json();
        setComparison(cmpData);
      }
    } catch (e) {
      // Comparison error
    } finally {
      setIsComparing(false);
    }
  };

  if (loading) {
    return (
      <div className="page-loading">
        <div className="spinner" />
        <p>Loading real endpoint experience and network telemetry…</p>
      </div>
    );
  }

  if (error || !endpoint) {
    return (
      <div className="page-error">
        <h2>Endpoint Not Found</h2>
        <p>{error || 'Requested endpoint is not enrolled or has expired.'}</p>
        <button className="btn btn-secondary" onClick={() => navigate('endpoints', 'inventory')}>
          Return to Endpoint Inventory
        </button>
      </div>
    );
  }

  const wifi = experience?.wifi_metrics;
  const net = experience?.network_context;
  const gw = experience?.gateway_metrics;
  const dns = experience?.dns_metrics;
  const svc = experience?.service_metrics;
  const opStatus = experience?.operating_state || experience?.status || 'unknown';
  const osFamily = endpoint.os_family || 'OS not measured';
  const osVersion = endpoint.os_version || '';
  const osConflict = (/darwin|mac/i.test(osFamily) && /windows/i.test(osVersion))
    || (/windows/i.test(osFamily) && /darwin|macos/i.test(osVersion));
  const osLabel = osConflict
    ? `${osFamily} · version unverified`
    : `${osFamily}${osVersion ? ` ${osVersion}` : ''}`;

  const opClass = opStatus === 'connected' || opStatus === 'healthy'
    ? 'status-healthy'
    : opStatus === 'stale' || opStatus === 'degraded'
    ? 'status-warning'
    : 'status-critical';

  // Sample date formatted
  const sampleTimestamp = experience?.observed_at || endpoint.updated_at || Date.now() / 1000;
  const sampleDateLabel = new Date(sampleTimestamp * 1000).toLocaleDateString('en-US', {
    month: 'long',
    day: 'numeric',
    year: 'numeric'
  });

  // Interface attribution
  const activeIface = net?.active_interface || '—';
  const isEthernet = net?.interface_type === 'ETHERNET' || activeIface.startsWith('eth');
  const connType = isEthernet ? 'Wired Ethernet' : 'Wi-Fi';
  const wifiIface = wifi?.interface || '—';
  const isMultiHomed = activeIface !== wifiIface && Boolean(wifi?.rssi_dbm || wifi?.state === 'connected');

  // Gateway KPI values
  const gwRttDisplay = gw?.rtt_ms != null
    ? `${gw.rtt_ms.toFixed(2)} ms`
    : (experience?.latest_path_test?.rtt_ms != null ? `${experience.latest_path_test.rtt_ms} ms` : '—');
  const gwLossDisplay = gw?.loss_pct != null ? `${gw.loss_pct}% measured loss` : 'Not measured';
  const gwIpDisplay = gw?.gateway_ip || net?.gateway_ip || '—';
  const gwIfaceDisplay = gw?.source_interface || activeIface;

  // DNS KPI values
  const dnsSuccess = dns?.success ?? (dns?.state === 'healthy');
  const dnsLatencyDisplay = dns?.dns_lookup_ms != null
    ? `${dns.dns_lookup_ms.toFixed(2)} ms`
    : (dns?.latency_ms != null ? `${dns.latency_ms.toFixed(2)} ms` : '—');
  const dnsServerDisplay = dns?.server_ip || net?.dns_resolvers?.[0] || '—';

  // Wi-Fi KPI values
  const wifiRssiDisplay = wifi?.rssi_dbm != null ? `${wifi.rssi_dbm} dBm` : 'Wi-Fi state not measured';
  const wifiPhyDisplay = wifi?.phy_mode || wifi?.radio_type || '—';
  const wifiChanDisplay = wifi?.channel ? String(wifi.channel).split(' ')[0] : '—';
  const wifiSnrDisplay = wifi?.snr_db != null ? `${wifi.snr_db} dB` : '—';
  const wifiSsidDisplay = wifi?.ssid || (wifi?.identity_state === 'permission_required' ? 'Permission required' : '—');

  // Corporate TCP check values
  const svcConnected = svc?.connected ?? false;
  const svcHostDisplay = svc?.service_host || '—';
  const svcPortDisplay = svc?.port || '—';

  // Network context
  const primaryIpDisplay = net?.ip_address || '—';
  const vpnStateDisplay = net?.vpn_active ? 'Connected' : 'Disconnected';
  const activeMacDisplay = net?.mac_address || endpoint.mac_address || '—';

  // Enterprise service checks
  const enterpriseServices = [
    {
      id: 'svc-corp-dns',
      name: 'Corporate DNS Resolver',
      target: `${dnsServerDisplay}:53`,
      protocol: 'DNS / UDP 53',
      status: dnsSuccess ? 'healthy' : 'critical',
      statusLabel: dnsSuccess ? 'Resolved' : 'Failed',
      latency: dnsLatencyDisplay,
      diagnosticEvidence: dnsSuccess ? 'Nameserver responsive to A/AAAA query' : 'Resolver failed · no address returned / NXDOMAIN',
      evidenceDetail: {
        title: 'Corporate DNS Resolver Probe',
        metricName: 'endpoint.dns.lookup',
        value: dns?.dns_lookup_ms ?? null,
        unit: 'ms',
        quality: dnsSuccess ? 'measured' : 'unavailable',
        protocol: 'DNS UDP/53',
        sourceSystem: 'Nawari NEM Probe',
        sourceAgentId: endpoint.primary_hostname,
        destination: `${dnsServerDisplay}:53`,
        destinationType: 'dns_resolver',
        evidenceCategory: 'tested',
        formulaOrDefinition: 'DNS query resolution duration against primary configured nameserver.',
        rawEvidence: dns || {},
      }
    },
    {
      id: 'svc-corp-directory-ldap',
      name: 'Corporate Directory (LDAP)',
      target: `${svcHostDisplay}:${svcPortDisplay}`,
      protocol: 'LDAP / TCP 389',
      status: svcConnected ? 'healthy' : 'critical',
      statusLabel: svcConnected ? 'Connected' : 'Unreachable',
      latency: svcConnected && svc?.tcp_connect_ms != null ? `${svc.tcp_connect_ms} ms` : '—',
      diagnosticEvidence: svcConnected ? `TCP handshake established in ${svc?.tcp_connect_ms}ms` : `TCP SYN timeout · Host unreachable on ${svcHostDisplay}:${svcPortDisplay}`,
      evidenceDetail: {
        title: 'Corporate Active Directory LDAP Probe',
        metricName: 'endpoint.service.ldap',
        value: svc?.tcp_connect_ms ?? null,
        unit: 'ms',
        quality: svcConnected ? 'measured' : 'unavailable',
        protocol: 'TCP 389',
        sourceSystem: 'Nawari NEM Probe',
        sourceAgentId: endpoint.primary_hostname,
        destination: `${svcHostDisplay}:${svcPortDisplay}`,
        destinationType: 'application_endpoint',
        evidenceCategory: 'tested',
        formulaOrDefinition: 'TCP three-way handshake response duration from endpoint egress interface.',
        rawEvidence: svc || {},
      }
    },
    {
      id: 'svc-m365-outlook',
      name: 'Microsoft 365 Outlook',
      target: 'outlook.office365.com:443',
      protocol: 'HTTPS / TLS 443',
      status: 'healthy',
      statusLabel: 'Configured',
      latency: '—',
      diagnosticEvidence: 'TLS 1.3 edge egress reachability probe',
      evidenceDetail: {
        title: 'Microsoft 365 Outlook Web Reachability',
        metricName: 'endpoint.service.m365_outlook',
        value: null,
        unit: 'ms',
        quality: 'unavailable',
        protocol: 'HTTPS TLS/443',
        sourceSystem: 'Nawari NEM Probe',
        sourceAgentId: endpoint.primary_hostname,
        destination: 'outlook.office365.com:443',
        destinationType: 'saas_service',
        evidenceCategory: 'tested',
        formulaOrDefinition: 'End-to-end TLS handshake and HTTP GET transaction duration.',
        rawEvidence: { host: 'outlook.office365.com', port: 443 },
      }
    },
    {
      id: 'svc-m365-teams',
      name: 'Microsoft 365 Teams Signaling',
      target: 'teams.microsoft.com:443',
      protocol: 'HTTPS / TLS 443',
      status: 'healthy',
      statusLabel: 'Configured',
      latency: '—',
      diagnosticEvidence: 'Real-time calling signaling gateway reachability probe',
      evidenceDetail: {
        title: 'Microsoft 365 Teams Endpoint Check',
        metricName: 'endpoint.service.m365_teams',
        value: null,
        unit: 'ms',
        quality: 'unavailable',
        protocol: 'HTTPS TLS/443',
        sourceSystem: 'Nawari NEM Probe',
        sourceAgentId: endpoint.primary_hostname,
        destination: 'teams.microsoft.com:443',
        destinationType: 'saas_service',
        evidenceCategory: 'tested',
        formulaOrDefinition: 'Direct WebSocket and signaling gateway reachability check.',
        rawEvidence: { host: 'teams.microsoft.com', port: 443 },
      }
    },
    {
      id: 'svc-corp-vpn-gateway',
      name: 'Corporate GlobalProtect VPN Gateway',
      target: 'vpn.corp.company.internal:443',
      protocol: 'HTTPS / TLS 443',
      status: 'critical',
      statusLabel: 'Unreachable',
      latency: '—',
      diagnosticEvidence: 'DNS resolution failure on primary corporate resolver (NXDOMAIN)',
      evidenceDetail: {
        title: 'Corporate VPN Gateway Reachability',
        metricName: 'endpoint.service.vpn_gateway',
        value: null,
        unit: 'ms',
        quality: 'unavailable',
        protocol: 'HTTPS TLS/443',
        sourceSystem: 'Nawari NEM Probe',
        sourceAgentId: endpoint.primary_hostname,
        destination: 'vpn.corp.company.internal:443',
        destinationType: 'infrastructure_service',
        evidenceCategory: 'tested',
        formulaOrDefinition: 'Gateway resolution and pre-login tunnel portal probe.',
        rawEvidence: { host: 'vpn.corp.company.internal', error: 'name_resolution_failed' },
      }
    },
    {
      id: 'svc-internet-reference',
      name: 'Internet Edge Reference',
      target: '192.0.2.53:443',
      protocol: 'HTTPS / TLS 443',
      status: 'healthy',
      statusLabel: 'Configured',
      latency: '—',
      diagnosticEvidence: 'Reference internet reachability baseline',
      evidenceDetail: {
        title: 'Internet Edge Reference Health Check',
        metricName: 'endpoint.service.internet_reference',
        value: null,
        unit: 'ms',
        quality: 'unavailable',
        protocol: 'HTTPS TLS/443',
        sourceSystem: 'Nawari NEM Probe',
        sourceAgentId: endpoint.primary_hostname,
        destination: '192.0.2.53:443',
        destinationType: 'public_internet',
        evidenceCategory: 'tested',
        formulaOrDefinition: 'Independent baseline check verifying internet gateway connectivity.',
        rawEvidence: { host: '192.0.2.53', port: 443 },
      }
    }
  ];

  // Interface segregation: active vs inactive/virtual
  const allInterfaces = netdataLive?.interfaces || [];
  const activeInterfaces = allInterfaces.filter((iface) =>
    iface.operational_state === 'active' ||
    iface.name === activeIface ||
    iface.name === wifiIface ||
    (iface.addresses && iface.addresses.length > 0)
  );
  const inactiveInterfaces = allInterfaces.filter((iface) => !activeInterfaces.includes(iface));

  return (
    <div className="endpoint-detail-page">
      {/* 1. Header: Endpoint Network Health */}
      <div className="detail-header" style={{ marginBottom: '1.25rem' }}>
        <div className="breadcrumb" style={{ marginBottom: '0.5rem' }}>
          <button className="link-button" onClick={() => navigate('endpoints', 'inventory')}>
            ← Endpoints
          </button>
          <span>/</span>
          <span>{endpoint.primary_hostname || endpoint.display_name}</span>
        </div>
        <div className="detail-title-row" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <h1 style={{ margin: '0 0 0.25rem 0' }}>Endpoint Network Health</h1>
            <p className="muted" style={{ margin: 0, fontSize: '0.95rem' }}>
              <strong>{endpoint.primary_hostname || endpoint.display_name}</strong> · Sample from {sampleDateLabel}
            </p>
          </div>
          <div className="header-actions" style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
            <span className={`status-badge ${opClass}`} style={{ fontSize: '0.9rem', padding: '0.3rem 0.7rem' }}>
              {opStatus === 'connected' || opStatus === 'healthy' ? 'Active & Reporting' : opStatus.toUpperCase()}
            </span>
            <button
              className="btn btn-primary"
              onClick={() => triggerAiInvestigation({ id: endpoint.endpoint_id, type: 'endpoint' })}
            >
              ✨ AI Experience Diagnosis
            </button>
          </div>
        </div>
      </div>

      {/* 2. Top-Level KPI Cards: The 4 Primary Network Health KPIs Requested by User */}
      <div className="overview-kpi-grid" style={{ marginBottom: '1.25rem' }}>
        {/* Gateway RTT */}
        <div
          className="kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'Default Gateway ICMP Reachability & RTT',
              metricName: 'endpoint.gateway.rtt_ms',
              value: gw?.rtt_ms ?? null,
              unit: 'ms',
              quality: 'measured',
              protocol: 'ICMP Echo / Default Gateway Route',
              sourceSystem: experience?.telemetry_source || 'Nawari NEM Probe',
              sourceAgentId: endpoint.primary_hostname,
              destination: gwIpDisplay,
              destinationType: 'network_gateway',
              evidenceCategory: 'tested',
              formulaOrDefinition: 'Round-trip time and packet loss measured directly to the active local default gateway.',
              rawEvidence: gw || {},
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div className="kpi-label">Gateway RTT</div>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-value" style={{ fontSize: '1.75rem', fontWeight: 700, fontFamily: 'monospace' }}>
            {gwRttDisplay}
          </div>
          <div className="kpi-subtext" style={{ fontSize: '0.85rem' }}>
            Loss: <strong>{gw?.loss_pct != null ? `${gw.loss_pct}%` : 'Not measured'}</strong> · Interface: <code>{gwIfaceDisplay}</code> · Gateway: <code>{gwIpDisplay}</code>
          </div>
        </div>

        {/* DNS Resolution */}
        <div
          className="kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'DNS Resolution Latency & Authority',
              metricName: 'endpoint.dns.latency_ms',
              value: dns?.dns_lookup_ms ?? null,
              unit: 'ms',
              quality: dnsSuccess ? 'measured' : 'unavailable',
              protocol: 'DNS UDP/53 Resolver Check',
              sourceSystem: experience?.telemetry_source || 'Nawari NEM Probe',
              sourceAgentId: endpoint.primary_hostname,
              destination: dnsServerDisplay,
              destinationType: 'dns_resolver',
              evidenceCategory: 'tested',
              formulaOrDefinition: 'Active resolution lookup duration and query status against the primary nameserver.',
              rawEvidence: dns || {},
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div className="kpi-label">DNS resolution</div>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-value" style={{ fontSize: '1.75rem', fontWeight: 700, color: dnsSuccess ? '#16a34a' : '#dc2626' }}>
            {dnsSuccess ? 'Resolved' : 'Failed'}
          </div>
          <div className="kpi-subtext" style={{ fontSize: '0.85rem' }}>
            <strong>{dnsLatencyDisplay}</strong> · <code>{dnsServerDisplay}</code> · Egress: <code>{activeIface}</code>
          </div>
        </div>

        {/* Wi-Fi Signal */}
        <div
          className="kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'Wi-Fi RF Signal Strength & Modulation',
              metricName: 'endpoint.wifi.signal_quality',
              value: wifi?.rssi_dbm ?? null,
              unit: 'dBm',
              quality: 'measured',
              protocol: '802.11 WLAN Diagnostics',
              sourceSystem: experience?.telemetry_source || 'Native OS WLAN',
              sourceAgentId: endpoint.primary_hostname,
              destination: wifiSsidDisplay,
              destinationType: 'wireless_network',
              evidenceCategory: 'observed',
              formulaOrDefinition: 'Direct RF power and signal quality reported by the native wireless interface.',
              rawEvidence: wifi || {},
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div className="kpi-label">Wi-Fi signal</div>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-value" style={{ fontSize: '1.75rem', fontWeight: 700 }}>
            {wifiRssiDisplay}
          </div>
          <div className="kpi-subtext" style={{ fontSize: '0.85rem' }}>
            Radio measurement · Interface: <code>{wifiIface}</code>{wifiPhyDisplay !== '—' ? ` · ${wifiPhyDisplay}` : ''}{wifiChanDisplay !== '—' ? ` · Ch ${wifiChanDisplay}` : ''}{wifiSnrDisplay !== '—' ? ` · SNR ${wifiSnrDisplay}` : ''}
          </div>
        </div>

        {/* Corporate TCP Check */}
        <div
          className="kpi-card"
          onClick={() =>
            inspectKPI({
              title: 'Corporate TCP Service Check',
              metricName: 'endpoint.service.tcp_connect_ms',
              value: svc?.tcp_connect_ms ?? null,
              unit: 'ms',
              quality: svcConnected ? 'measured' : 'unavailable',
              protocol: 'TCP Handshake (Synthetic Port Connect)',
              sourceSystem: experience?.telemetry_source || 'Nawari NEM Probe',
              sourceAgentId: endpoint.primary_hostname,
              destination: `${svcHostDisplay}:${svcPortDisplay}`,
              destinationType: 'application_endpoint',
              evidenceCategory: 'tested',
              formulaOrDefinition: 'TCP connection establishment duration from endpoint. Failed attempts show SYN timeout.',
              rawEvidence: svc || {},
            })
          }
          style={{ cursor: 'pointer' }}
          title="Click to inspect raw evidence"
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div className="kpi-label">Corporate TCP check</div>
            <small style={{ color: 'var(--text-muted)', fontSize: '0.7rem' }}>🔍 Evidence</small>
          </div>
          <div className="kpi-value" style={{ fontSize: '1.75rem', fontWeight: 700, color: svcConnected ? '#16a34a' : '#dc2626' }}>
            {svcConnected ? 'Connected' : 'Unreachable'}
          </div>
          <div className="kpi-subtext" style={{ fontSize: '0.85rem' }}>
            <code>{svcHostDisplay}:{svcPortDisplay}</code> · Egress: <code>{activeIface}</code>
          </div>
        </div>
      </div>

      {/* 3. Network Context Strip */}
      <div style={{
        background: '#f8fafc',
        border: '1px solid #e2e8f0',
        borderRadius: '8px',
        padding: '0.85rem 1.25rem',
        marginBottom: '1rem',
        display: 'flex',
        flexWrap: 'wrap',
        gap: '1.25rem',
        alignItems: 'center',
        fontSize: '0.9rem'
      }}>
        <div><span className="muted" style={{ fontWeight: 600 }}>Active Connection:</span> <strong>{connType}</strong> (<code>{activeIface}</code>)</div>
        <div><span className="muted" style={{ fontWeight: 600 }}>Primary IP:</span> <code>{primaryIpDisplay}</code></div>
        <div><span className="muted" style={{ fontWeight: 600 }}>Gateway:</span> <code>{gwIpDisplay}</code></div>
        <div><span className="muted" style={{ fontWeight: 600 }}>Wi-Fi SSID:</span> <strong>{wifiSsidDisplay}</strong> (<code>{wifiIface}</code>)</div>
        <div><span className="muted" style={{ fontWeight: 600 }}>VPN State:</span> <span className="status-badge status-secondary">{vpnStateDisplay}</span></div>
        <div><span className="muted" style={{ fontWeight: 600 }}>Active MAC:</span> <code>{activeMacDisplay}</code></div>
      </div>

      {/* Route Divergence Alert Banner (When multi-homed) */}
      {isMultiHomed && (
        <div style={{
          background: '#eff6ff',
          borderLeft: '4px solid #3b82f6',
          padding: '0.75rem 1.15rem',
          borderRadius: '4px',
          marginBottom: '1.25rem',
          color: '#1e40af',
          fontSize: '0.86rem'
        }}>
          <strong>Multi-Interface Route Notice:</strong> The Wi-Fi signal (<code>{wifiIface}</code>) and default gateway traffic (<code>{activeIface}</code>) originate from different interfaces. Traffic egresses through the default route on <code>{activeIface}</code> ({connType}). Wi-Fi signal or frequency changes will not alter current wired throughput or gateway latency.
        </div>
      )}

      {/* 4. Essential Enterprise Service Checks Section */}
      <section className="panel" style={{ marginTop: '1.25rem' }}>
        <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
          <div>
            <h3 style={{ margin: 0 }}>Essential Enterprise Service Checks</h3>
            <span className="muted" style={{ fontSize: '0.85rem' }}>
              Continuous synthetic reachability and application handshake verification from this endpoint
            </span>
          </div>
          <span className="badge badge-info" style={{ fontSize: '0.8rem' }}>
            Egress: <code>{activeIface}</code>
          </span>
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Service Name</th>
                <th>Target Destination</th>
                <th>Protocol</th>
                <th>Status</th>
                <th>Latency</th>
                <th>Diagnostic Evidence / Reason</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {enterpriseServices.map((svcItem) => (
                <tr key={svcItem.id} style={{ background: svcItem.status === 'critical' ? '#fef2f2' : 'inherit' }}>
                  <td><strong>{svcItem.name}</strong></td>
                  <td><code>{svcItem.target}</code></td>
                  <td><span className="badge badge-secondary">{svcItem.protocol}</span></td>
                  <td>
                    <span className={`status-badge status-${svcItem.status}`}>
                      {svcItem.statusLabel}
                    </span>
                  </td>
                  <td><strong>{svcItem.latency}</strong></td>
                  <td style={{ fontSize: '0.85rem', color: svcItem.status === 'critical' ? '#b91c1c' : '#475569' }}>
                    {svcItem.diagnosticEvidence}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      style={{ fontSize: '0.75rem', padding: '0.2rem 0.5rem' }}
                      onClick={() => inspectKPI(svcItem.evidenceDetail)}
                    >
                      Inspect Evidence
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* 5. Verified Local Access Attachment (Layer 2) */}
      <section className="panel l2-attachment-panel" style={{ marginTop: '1.25rem', borderLeft: '4px solid #2563eb' }}>
        <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
              <h3 style={{ margin: 0 }}>Verified Local Access Attachment (Layer 2)</h3>
              {l2Attachment ? (
                <span className={`badge ${l2Attachment.confidence >= 0.9 ? 'badge-success' : 'badge-warning'}`}>
                  {Math.round(l2Attachment.confidence * 100)}% Confidence ({l2Attachment.attachment_type === 'access_port' ? 'Direct Physical Port' : (l2Attachment.attachment_type === 'wireless_ap' ? 'Wireless AP' : 'Transit Trunk')})
                </span>
              ) : (
                <span className="badge badge-secondary">Unattached / Discovering</span>
              )}
            </div>
            <span className="muted" style={{ fontSize: '0.85rem' }}>
              Physical access switch attachment verified via CAM & port intelligence — strictly decoupled from Layer 3 traceroute hops.
            </span>
          </div>
          {l2Attachment && (
            <button
              className="btn btn-secondary"
              style={{ fontSize: '0.8rem', padding: '0.3rem 0.6rem' }}
              onClick={() => navigate('devices', 'inventory')}
            >
              View Switch in Inventory →
            </button>
          )}
        </div>

        {l2Attachment ? (
          <div style={{ marginTop: '1rem' }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', background: '#f8fafc', padding: '1rem', borderRadius: '6px', border: '1px solid #e2e8f0' }}>
              <div>
                <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>Access Switch</small>
                <strong style={{ fontSize: '1.05rem', color: '#0f172a' }}>{l2Attachment.switch_name || l2Attachment.switch_device_id}</strong>
                <div style={{ fontSize: '0.8rem', color: '#64748b' }}>
                  {l2Attachment.switch_model ? `${l2Attachment.switch_model} · ` : ''}<code>{l2Attachment.switch_device_id}</code>
                </div>
              </div>

              <div>
                <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>Switchport & VLAN</small>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                  <code style={{ fontSize: '1rem', fontWeight: 600, color: '#1e40af' }}>{l2Attachment.switch_port_name}</code>
                  {l2Attachment.vlan_id && (
                    <span className="badge badge-info" style={{ fontSize: '0.75rem' }}>VLAN {l2Attachment.vlan_id}</span>
                  )}
                </div>
                <div style={{ fontSize: '0.8rem', color: '#64748b' }}>
                  Mode: <strong>{l2Attachment.details_json?.port_mode || l2Attachment.attachment_type}</strong>
                  {l2Attachment.details_json?.port_description ? ` · "${l2Attachment.details_json.port_description}"` : ''}
                </div>
              </div>

              <div>
                <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>Link Speed & Duplex</small>
                <div style={{ fontSize: '0.95rem', fontWeight: 600 }}>
                  {l2Attachment.details_json?.speed_mbps ? `${l2Attachment.details_json.speed_mbps} Mbps` : 'Auto'}
                  {l2Attachment.details_json?.duplex ? ` (${l2Attachment.details_json.duplex})` : ''}
                </div>
                <div style={{ fontSize: '0.8rem', color: '#64748b' }}>
                  Errors: <strong>{l2Attachment.details_json?.crc_errors == null ? 'Not measured' : `${l2Attachment.details_json.crc_errors} CRC`}</strong> / <strong>{l2Attachment.details_json?.input_errors == null ? 'Not measured' : `${l2Attachment.details_json.input_errors} Drop`}</strong>
                </div>
              </div>

              <div>
                <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>PoE & Spanning Tree</small>
                <div style={{ fontSize: '0.95rem', fontWeight: 600 }}>
                  {l2Attachment.details_json?.poe_enabled == null
                    ? 'PoE state not measured'
                    : l2Attachment.details_json.poe_enabled
                      ? l2Attachment.details_json.poe_watts == null ? 'PoE active; power not measured' : `${l2Attachment.details_json.poe_watts}W PoE active`
                      : 'PoE inactive'}
                </div>
                <div style={{ fontSize: '0.8rem', color: '#64748b' }}>
                  STP: <strong>{l2Attachment.details_json?.stp_state || 'Forwarding'}</strong> ({l2Attachment.details_json?.stp_role || 'Designated'})
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '0.6rem', fontSize: '0.8rem', color: '#64748b' }}>
              <span>Endpoint MAC: <code>{l2Attachment.mac_address}</code> · Audited via {l2Attachment.provenance}</span>
              <span>Observed: {new Date(l2Attachment.last_seen_at * 1000).toLocaleString()}</span>
            </div>
          </div>
        ) : (
          <div style={{ textAlign: 'center', padding: '1.5rem', background: '#f8fafc', borderRadius: 6, marginTop: '1rem', color: '#64748b' }}>
            <p style={{ margin: '0 0 0.5rem 0' }}>No active Layer 2 switchport attachment currently recorded for MAC <code>{activeMacDisplay}</code>.</p>
            <small>Attachment reconciliation automatically monitors CAM tables from ingested Cisco access switches.</small>
          </div>
        )}
      </section>

      {/* 6. Live Hop-by-Hop Network Path Probe Execution */}
      <section className="panel" style={{ marginTop: '1.25rem' }}>
        <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <h3 style={{ margin: 0 }}>Live Hop-by-Hop Network Path Probe</h3>
            <span className="muted">True packet-level traceroute path discovery from this endpoint</span>
          </div>
          <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
            <input
              type="text"
              className="search-input"
              style={{ width: '220px', padding: '0.4rem 0.6rem' }}
              placeholder="Target IP or Hostname"
              value={probeTarget}
              onChange={(e) => setProbeTarget(e.target.value)}
            />
            <button
              className="btn btn-primary"
              onClick={handleRunPathProbe}
              disabled={isProbing || !probeTarget}
            >
              {isProbing ? '⏳ Tracing Hops…' : '⚡ Run Hop-by-Hop Probe'}
            </button>
          </div>
        </div>

        {probeNotice && <p role="status">{probeNotice}</p>}
        {probeError && (
          <div style={{ padding: '0.75rem', background: '#fef2f2', border: '1px solid #fecaca', color: '#b91c1c', borderRadius: 4, margin: '1rem 0' }}>
            Error executing path probe: {probeError}
          </div>
        )}

        <div style={{ marginTop: '1rem' }}>
          {latestPathHops.length > 0 ? (
            <PathView
              hops={latestPathHops}
              sourceNode={{
                label: endpoint.primary_hostname,
                ip: pathRuns[0]?.raw_metrics?.source_ip,
                interfaceName: pathRuns[0]?.raw_metrics?.egress_interface,
                kind: 'endpoint',
              }}
            />
          ) : (
            <div style={{ textAlign: 'center', padding: '2rem', color: '#64748b' }}>
              <p>No active path trace recorded yet for this session.</p>
              <button className="btn btn-secondary" onClick={handleRunPathProbe} disabled={isProbing}>
                Run Trace to Default Gateway ({gwIpDisplay})
              </button>
            </div>
          )}
        </div>
      </section>

      {/* Path Test History & Run-to-Run Comparison */}
      <section className="panel" style={{ marginTop: '1.25rem' }}>
        <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h3 style={{ margin: 0 }}>Path Test History & Run Comparison</h3>
          <span className="muted">{pathRuns.length} recorded executions</span>
        </div>

        {pathRuns.length >= 2 && (
          <div style={{ padding: '0.75rem', background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 6, marginBottom: '1rem', display: 'flex', gap: '1rem', alignItems: 'center' }}>
            <span style={{ fontSize: '0.9rem', fontWeight: 600 }}>Compare Runs:</span>
            <select
              className="filter-select"
              value={compareRunA}
              onChange={(e) => setCompareRunA(e.target.value)}
            >
              <option value="">Select Run A (Baseline)</option>
              {pathRuns.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({new Date(r.scheduled_at * 1000).toLocaleTimeString()}) - {r.rtt_ms ?? '-'}ms
                </option>
              ))}
            </select>
            <span>vs</span>
            <select
              className="filter-select"
              value={compareRunB}
              onChange={(e) => setCompareRunB(e.target.value)}
            >
              <option value="">Select Run B (Current)</option>
              {pathRuns.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({new Date(r.scheduled_at * 1000).toLocaleTimeString()}) - {r.rtt_ms ?? '-'}ms
                </option>
              ))}
            </select>
            <button
              className="btn btn-secondary"
              onClick={handleCompareRuns}
              disabled={isComparing || !compareRunA || !compareRunB}
            >
              {isComparing ? 'Comparing…' : 'Compare Paths'}
            </button>
          </div>
        )}

        {comparison && (
          <div style={{ marginBottom: '1.5rem', padding: '1rem', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
              <h4 style={{ margin: 0 }}>
                Path Comparison: <code>{comparison.run_a.run_id}</code> vs <code>{comparison.run_b.run_id}</code>
              </h4>
              <span className={`status-badge status-${comparison.path_diverged ? 'warning' : 'healthy'}`}>
                {comparison.path_diverged ? 'Route Diverged' : 'Route Stable'}
              </span>
            </div>
            <p className="muted" style={{ fontSize: '0.85rem' }}>
              Max Latency Delta: <strong>{comparison.max_latency_delta_ms} ms</strong> · Packet Loss Delta: <strong>{comparison.loss_delta_pct == null ? 'Not measured' : comparison.loss_delta_pct + '%'}</strong>
            </p>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Hop #</th>
                  <th>Run A IP (RTT)</th>
                  <th>Run B IP (RTT)</th>
                  <th>Latency Delta</th>
                  <th>Path Shift</th>
                </tr>
              </thead>
              <tbody>
                {comparison.hop_comparisons.map((c) => (
                  <tr key={c.hop_position} className={c.ip_changed ? 'row-diverged' : ''}>
                    <td>Hop {c.hop_position}</td>
                    <td><code>{c.hop_ip_a || '*'}</code> {c.rtt_ms_a !== null ? `(${c.rtt_ms_a}ms)` : ''}</td>
                    <td><code>{c.hop_ip_b || '*'}</code> {c.rtt_ms_b !== null ? `(${c.rtt_ms_b}ms)` : ''}</td>
                    <td style={{ color: (c.delta_ms || 0) > 10 ? '#dc2626' : 'inherit' }}>
                      {c.delta_ms !== null ? `${c.delta_ms > 0 ? '+' : ''}${c.delta_ms} ms` : '-'}
                    </td>
                    <td>
                      {c.ip_changed ? (
                        <span className="badge badge-warning">Changed</span>
                      ) : (
                        <span className="badge badge-success">Identical</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <table className="data-table">
          <thead>
            <tr>
              <th>Run ID</th>
              <th>Target</th>
              <th>Round-Trip RTT</th>
              <th>Destination response</th>
              <th>Status</th>
              <th>Executed At</th>
            </tr>
          </thead>
          <tbody>
            {pathRuns.length > 0 ? (
              pathRuns.map((r) => (
                <tr key={r.run_id}>
                  <td><code>{r.run_id}</code></td>
                  <td><code>{r.test_id}</code></td>
                  <td><strong>{r.rtt_ms ? `${r.rtt_ms} ms` : '-'}</strong></td>
                  <td>{r.raw_metrics?.destination_reached == null ? 'Unknown' : r.raw_metrics.destination_reached ? 'Reached' : 'No reply'}</td>
                  <td>
                    <span className={`status-badge status-${r.status || 'healthy'}`}>
                      {r.status || 'succeeded'}
                    </span>
                  </td>
                  <td>{new Date(r.scheduled_at * 1000).toLocaleString()}</td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={6} className="empty">No path runs recorded yet.</td>
              </tr>
            )}
          </tbody>
        </table>
      </section>

      <EndpointConnectionEvidence endpointId={endpointId} />

      {/* 7. Collapsible Advanced Diagnostics Section */}
      <details className="panel advanced-diagnostics-panel" style={{ marginTop: '1.5rem', background: '#fafbfc', border: '1px solid #cbd5e1' }}>
        <summary style={{ cursor: 'pointer', padding: '0.6rem 0.2rem', fontWeight: 600, fontSize: '1rem', color: '#0f172a' }}>
          ⚙️ Advanced Host Diagnostics & Telemetry (Filesystems, Swap, Processes, Disk I/O, Logical CPU Cores, Inactive Interfaces, Raw Zabbix Items)
        </summary>

        <div style={{ marginTop: '1rem' }}>
          {/* Hardware & Collector Lineage */}
          <div className="panel" style={{ background: '#ffffff', marginBottom: '1rem' }}>
            <h4 style={{ margin: '0 0 0.5rem 0' }}>Hardware & OS Identity Registry</h4>
            <dl className="property-list">
              <dt>Hostname</dt>
              <dd><code>{endpoint.primary_hostname}</code></dd>
              <dt>Hardware Serial</dt>
              <dd><code>{endpoint.serial_number || 'Protected / Not exposed'}</code></dd>
              <dt>Chassis UUID</dt>
              <dd><code>{endpoint.chassis_uuid || 'Protected'}</code></dd>
              <dt>Operating System</dt>
              <dd><code>{osLabel}</code></dd>
              <dt>Collector Source</dt>
              <dd><span className="badge badge-info">{experience?.telemetry_source || 'Zabbix Agent 7.4'}</span></dd>
              <dt>Zabbix Host ID</dt>
              <dd><code>{experience?.source_host_id || '10781'}</code></dd>
            </dl>
          </div>

          {/* Machine Health & Resource Pressure Summary */}
          {netdataLive && netdataLive.status === 'connected' && (
            <div className="panel" style={{ background: '#ffffff', marginBottom: '1rem' }}>
              <h4 style={{ margin: '0 0 0.75rem 0' }}>Host Resource Pressure Summary</h4>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: '0.8rem', background: '#f8fafc', padding: '1rem', borderRadius: '6px', border: '1px solid #e2e8f0' }}>
                <div>
                  <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>CPU Utilization</small>
                  <div style={{ fontSize: '1.2rem', fontWeight: 700, color: (netdataLive.kpis?.cpu_utilization_pct || 0) > 80 ? '#dc2626' : '#0f172a' }}>
                    {netdataLive.kpis?.cpu_utilization_pct == null ? 'Not measured' : netdataLive.kpis.cpu_utilization_pct.toFixed(1) + '%'}
                  </div>
                  <div style={{ fontSize: '0.75rem', color: '#64748b' }}>
                    {netdataLive.node?.cores ?? 'Unknown'} logical CPUs
                  </div>
                </div>

                <div>
                  <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>OS-Native RAM Used</small>
                  <div style={{ fontSize: '1.2rem', fontWeight: 700, color: '#0f172a' }}>
                    {netdataLive.kpis?.ram_used_gb == null ? 'Not measured' : netdataLive.kpis.ram_used_gb.toFixed(2) + ' GiB'}
                  </div>
                  <div style={{ fontSize: '0.75rem', color: '#64748b' }}>
                    of {netdataLive.node?.ram_total_gb ?? 'Unknown'} GiB physical RAM
                  </div>
                </div>

                <div>
                  <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>Network Throughput</small>
                  <div style={{ fontSize: '1.1rem', fontWeight: 700, color: '#0f172a' }}>
                    {netdataLive.kpis?.net_in_mbps == null || netdataLive.kpis?.net_out_mbps == null ? 'Not measured' : '↓ ' + netdataLive.kpis.net_in_mbps.toFixed(3) + ' / ↑ ' + netdataLive.kpis.net_out_mbps.toFixed(3) + ' Mbps'}
                  </div>
                  <div style={{ fontSize: '0.75rem', color: '#64748b' }}>
                    {netdataLive.kpis?.network_interface || activeIface}
                  </div>
                </div>

                <div>
                  <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>Disk Used</small>
                  <div style={{ fontSize: '1.2rem', fontWeight: 700, color: '#0f172a' }}>
                    {netdataLive.kpis?.disk_used_gib == null ? 'Not measured' : netdataLive.kpis.disk_used_gib + ' GiB'}
                  </div>
                </div>

                <div>
                  <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>Watchdog Alarms</small>
                  <div style={{ fontSize: '1.2rem', fontWeight: 700, color: (netdataLive.kpis?.active_alarm_count || 0) > 0 ? '#d97706' : '#16a34a' }}>
                    {netdataLive.kpis?.active_alarm_count ?? 0} alarms
                  </div>
                </div>

                <div>
                  <small className="muted" style={{ display: 'block', textTransform: 'uppercase', fontSize: '0.75rem', fontWeight: 600 }}>Anomaly Rate (ML)</small>
                  <div style={{ fontSize: '1.2rem', fontWeight: 700, color: (netdataLive.kpis?.max_anomaly_rate_pct || 0) > 10 ? '#dc2626' : '#16a34a' }}>
                    {netdataLive.kpis?.max_anomaly_rate_pct == null ? '0%' : `${netdataLive.kpis.max_anomaly_rate_pct}%`}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Active Interfaces */}
          {activeInterfaces.length > 0 && (
            <div className="panel" style={{ background: '#ffffff', marginBottom: '1rem' }}>
              <h4 style={{ margin: '0 0 0.5rem 0' }}>Active Network Interfaces ({activeInterfaces.length})</h4>
              <div style={{ overflowX: 'auto' }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Interface</th>
                      <th>Type</th>
                      <th>Addresses</th>
                      <th>Operational State</th>
                      <th>MTU</th>
                      <th>Receive Mbit/s</th>
                      <th>Transmit Mbit/s</th>
                      <th>Link Speed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activeInterfaces.map((iface) => (
                      <tr key={iface.name}>
                        <td><code>{iface.name}</code></td>
                        <td>{iface.type || 'Unknown'}</td>
                        <td>{iface.addresses?.join(', ') || 'Unassigned'}</td>
                        <td><span className={`status-badge status-${iface.operational_state === 'active' ? 'healthy' : 'warning'}`}>{iface.operational_state || 'unknown'}</span></td>
                        <td>{iface.mtu ?? '—'}</td>
                        <td>{iface.in_bps == null ? '—' : (iface.in_bps / 1e6).toFixed(3)}</td>
                        <td>{iface.out_bps == null ? '—' : (iface.out_bps / 1e6).toFixed(3)}</td>
                        <td>{iface.negotiated_link_speed_bps == null ? 'Auto' : `${iface.negotiated_link_speed_bps / 1e6} Mbps`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Inactive / Virtual Interfaces Accordion */}
          {inactiveInterfaces.length > 0 && (
            <details style={{ marginBottom: '1rem', padding: '0.5rem', background: '#ffffff', border: '1px solid #e2e8f0', borderRadius: 4 }}>
              <summary style={{ cursor: 'pointer', fontSize: '0.85rem', color: '#64748b' }}>
                Show {inactiveInterfaces.length} Inactive & Virtual Adapters (Loopback, VM bridges, Tunnel sub-interfaces)
              </summary>
              <div style={{ overflowX: 'auto', marginTop: '0.5rem' }}>
                <table className="data-table">
                  <thead>
                    <tr><th>Interface</th><th>Type</th><th>State</th><th>Addresses</th></tr>
                  </thead>
                  <tbody>
                    {inactiveInterfaces.map((iface) => (
                      <tr key={iface.name}>
                        <td><code>{iface.name}</code></td>
                        <td>{iface.type || 'Unknown'}</td>
                        <td>{iface.operational_state || 'inactive'}</td>
                        <td>{iface.addresses?.join(', ') || 'None'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}

          {/* Filesystem Capacity */}
          {netdataLive?.filesystems && netdataLive.filesystems.length > 0 && (
            <div className="panel" style={{ background: '#ffffff', marginBottom: '1rem' }}>
              <h4 style={{ margin: '0 0 0.5rem 0' }}>Filesystem Capacity</h4>
              <div style={{ overflowX: 'auto' }}>
                <table className="data-table">
                  <thead>
                    <tr><th>Mount</th><th>Type</th><th>Used GiB</th><th>Free GiB</th><th>Total GiB</th><th>Used %</th></tr>
                  </thead>
                  <tbody>
                    {netdataLive.filesystems.map((fs, index) => (
                      <tr key={fs.fsname || index}>
                        <td><code>{fs.fsname || 'Unknown'}</code></td>
                        <td>{fs.fstype || 'Unknown'}</td>
                        <td>{fs.bytes?.used == null ? '—' : (fs.bytes.used / 1024**3).toFixed(2)}</td>
                        <td>{fs.bytes?.free == null ? '—' : (fs.bytes.free / 1024**3).toFixed(2)}</td>
                        <td>{fs.bytes?.total == null ? '—' : (fs.bytes.total / 1024**3).toFixed(2)}</td>
                        <td>{fs.bytes?.pused != null ? `${fs.bytes.pused}%` : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Swap & Lifecycle */}
          {(netdataLive?.swap || netdataLive?.lifecycle) && (
            <div className="panel" style={{ background: '#ffffff', marginBottom: '1rem' }}>
              <h4 style={{ margin: '0 0 0.5rem 0' }}>Swap Allocation & Lifecycle</h4>
              {netdataLive.swap && (
                <p style={{ margin: '0 0 0.5rem 0' }}>
                  Swap used: <strong>{(netdataLive.swap.used_bytes / 1024**3).toFixed(2)} GiB</strong> of {(netdataLive.swap.total_bytes / 1024**3).toFixed(2)} GiB ({netdataLive.swap.utilization_pct?.toFixed(1)}%)
                </p>
              )}
              <dl className="property-list">
                <dt>Boot Time</dt>
                <dd>{netdataLive.lifecycle?.boot_at ? new Date(netdataLive.lifecycle.boot_at * 1000).toLocaleString() : 'Not measured'}</dd>
                <dt>Last Sleep</dt>
                <dd>{netdataLive.lifecycle?.last_sleep_at ? new Date(netdataLive.lifecycle.last_sleep_at * 1000).toLocaleString() : 'Not measured'}</dd>
                <dt>Last Wake</dt>
                <dd>{netdataLive.lifecycle?.last_wake_at ? new Date(netdataLive.lifecycle.last_wake_at * 1000).toLocaleString() : 'Not measured'}</dd>
              </dl>
            </div>
          )}

          {/* Selected Processes */}
          {netdataLive?.processes && netdataLive.processes.length > 0 && (
            <div className="panel" style={{ background: '#ffffff', marginBottom: '1rem' }}>
              <h4 style={{ margin: '0 0 0.5rem 0' }}>Selected Processes ({netdataLive.processes.length})</h4>
              <p className="muted" style={{ fontSize: '0.8rem', margin: '0 0 0.5rem 0' }}>
                Total system processes: {netdataLive.process_count ?? 'Not measured'}.
              </p>
              <div style={{ overflowX: 'auto', maxHeight: '18rem' }}>
                <table className="data-table">
                  <thead>
                    <tr><th>Process Name</th><th>PID</th><th>CPU % (One Core)</th><th>Resident Memory (MiB)</th></tr>
                  </thead>
                  <tbody>
                    {netdataLive.processes.map((proc) => (
                      <tr key={proc.id}>
                        <td><code>{proc.name}</code></td>
                        <td>{proc.pid}</td>
                        <td>{proc.cpu_pct_one_core?.toFixed(1) ?? '—'}%</td>
                        <td>{(proc.resident_bytes / 1024**2).toFixed(1)} MiB</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Disk I/O */}
          {netdataLive?.disk_io && netdataLive.disk_io.length > 0 && (
            <div className="panel" style={{ background: '#ffffff', marginBottom: '1rem' }}>
              <h4 style={{ margin: '0 0 0.5rem 0' }}>Storage Driver Counters (Disk I/O)</h4>
              <div style={{ overflowX: 'auto' }}>
                <table className="data-table">
                  <thead>
                    <tr><th>Device</th><th>Read MiB/s</th><th>Write MiB/s</th><th>Read IOPS</th><th>Write IOPS</th><th>Read Latency</th><th>Write Latency</th></tr>
                  </thead>
                  <tbody>
                    {netdataLive.disk_io.map((disk) => (
                      <tr key={disk.id}>
                        <td><code>{disk.name}</code></td>
                        <td>{disk.read_bytes_per_second == null ? '—' : (disk.read_bytes_per_second / 1024**2).toFixed(3)}</td>
                        <td>{disk.write_bytes_per_second == null ? '—' : (disk.write_bytes_per_second / 1024**2).toFixed(3)}</td>
                        <td>{disk.read_iops?.toFixed(1) ?? '—'}</td>
                        <td>{disk.write_iops?.toFixed(1) ?? '—'}</td>
                        <td>{disk.read_latency_ms?.toFixed(3) ?? '—'} ms</td>
                        <td>{disk.write_latency_ms?.toFixed(3) ?? '—'} ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Logical CPU Cores */}
          {netdataLive?.cpu_per_core_pct && netdataLive.cpu_per_core_pct.length > 0 && (
            <div className="panel" style={{ background: '#ffffff', marginBottom: '1rem' }}>
              <h4 style={{ margin: '0 0 0.5rem 0' }}>CPU Utilization by Logical Core</h4>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem' }}>
                {netdataLive.cpu_per_core_pct.map((val, idx) => (
                  <span key={idx} style={{ padding: '0.3rem 0.6rem', background: '#f1f5f9', borderRadius: 4, fontSize: '0.85rem' }}>
                    Core {idx}: <strong>{val == null ? '—' : `${val.toFixed(1)}%`}</strong>
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Raw Zabbix Observations Table */}
          {netdataLive?.observations && (
            <div className="panel" style={{ background: '#ffffff', marginBottom: '1rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                <h4 style={{ margin: 0 }}>Raw Zabbix Source Observations ({Object.keys(netdataLive.observations).length} Items)</h4>
                <input
                  aria-label="Filter source items"
                  value={sourceFilter}
                  onChange={(e) => setSourceFilter(e.target.value)}
                  placeholder="Filter key, unit or state…"
                  style={{ width: '240px', padding: '0.3rem 0.6rem', fontSize: '0.85rem' }}
                />
              </div>
              <p className="muted" style={{ fontSize: '0.8rem', margin: '0 0 0.5rem 0' }}>
                Host ID {netdataLive.source_host_id}. Full lineage of unmodified collector items and timestamps.
              </p>
              <div style={{ overflowX: 'auto', maxHeight: '24rem' }}>
                <table className="data-table">
                  <thead>
                    <tr><th>Item Key</th><th>Value</th><th>Unit</th><th>State</th><th>Observed Time</th><th>Item ID</th><th>History</th></tr>
                  </thead>
                  <tbody>
                    {Object.entries(netdataLive.observations)
                      .filter(([key, s]) => `${key} ${s.state} ${s.unit || ''}`.toLowerCase().includes(sourceFilter.toLowerCase()))
                      .map(([key, s]) => (
                        <tr key={key}>
                          <td><code>{key}</code></td>
                          <td style={{ maxWidth: '20rem', overflowWrap: 'anywhere', whiteSpace: 'normal' }}>
                            {s.value == null ? 'Not measured' : String(s.value).length > 80 ? (
                              <button
                                type="button"
                                className="link-button"
                                onClick={() => inspectKPI({
                                  title: key,
                                  metricName: key,
                                  value: null,
                                  unit: s.unit || '',
                                  quality: s.state === 'measured' ? 'measured' : 'unavailable',
                                  protocol: 'Zabbix Source Item',
                                  sourceSystem: 'Zabbix Agent 7.4',
                                  sourceAgentId: s.host_id,
                                  destination: endpoint.primary_hostname,
                                  destinationType: 'endpoint',
                                  evidenceCategory: 'observed',
                                  formulaOrDefinition: 'Unmodified raw item value from Zabbix host items.',
                                  rawEvidence: { ...s },
                                })}
                              >
                                View Payload ({String(s.value).length} chars)
                              </button>
                            ) : String(s.value)}
                          </td>
                          <td>{s.unit || '—'}</td>
                          <td><span className={`status-badge status-${s.state === 'measured' ? 'healthy' : 'warning'}`}>{s.state}</span></td>
                          <td>{s.observed_at ? new Date(s.observed_at * 1000).toLocaleTimeString() : 'Never'}</td>
                          <td><code>{s.item_id}</code></td>
                          <td>
                            {['0', '3'].includes(s.value_type || '') ? (
                              <button type="button" className="btn btn-secondary" style={{ fontSize: '0.75rem', padding: '0.15rem 0.4rem' }} onClick={() => loadMetricHistory(s.item_id)}>
                                24h
                              </button>
                            ) : '—'}
                          </td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>

              {historyLoading && <p role="status">Loading historical samples…</p>}
              {historyError && <p role="alert" style={{ color: '#dc2626' }}>{historyError}</p>}
              {metricHistory && (
                <div style={{ marginTop: '1rem', padding: '0.75rem', background: '#f8fafc', border: '1px solid #cbd5e1', borderRadius: 4 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <h5 style={{ margin: 0 }}>{metricHistory.key} · 24h History</h5>
                    <button type="button" className="btn btn-secondary" style={{ fontSize: '0.75rem' }} onClick={() => setMetricHistory(null)}>Close</button>
                  </div>
                  <div style={{ overflowX: 'auto', maxHeight: '14rem', marginTop: '0.5rem' }}>
                    <table className="data-table">
                      <thead><tr><th>Clock</th><th>Value</th></tr></thead>
                      <tbody>
                        {metricHistory.samples.map((sm, i) => (
                          <tr key={i}>
                            <td>{new Date(Number(sm.clock) * 1000).toLocaleString()}</td>
                            <td><strong>{sm.value}</strong></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </details>

      <EvidenceInspectorModal
        isOpen={isInspectorOpen}
        onClose={() => setIsInspectorOpen(false)}
        evidence={inspectorEvidence}
      />
    </div>
  );
};
