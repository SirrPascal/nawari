import { useEffect, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { EndpointExperience, EndpointRecord, PathTestRun } from '../types';

type EvidenceRow = { id: string; observed_at: number; collector: string; payload: Record<string, any> };
type EndpointEvidence = {
  endpoint_id: string; generated_at: number;
  identity: { primary_hostname: string; aliases: string[]; platform: string; os_version?: string | null;
    os_version_state: string; architecture?: string | null; source_host_id?: string | null };
  agent: { state: string; type?: string; observed_at?: number | null };
  experience?: EndpointExperience;
  resource_health?: { cpu_utilization_pct?: number | null; ram_used_gb?: number | null; ram_total_gb?: number | null;
    swap_utilization_pct?: number | null; observed_at?: number | null;
    filesystems?: { volume?: string; mountpoint?: string; used_pct?: number | null }[] };
  interfaces: Record<string, any>[]; service_executions: EvidenceRow[]; path_runs: PathTestRun[];
  path_execution_policy: { test_id: string; target: string; owner_system: string }[];
  problems: { alarm_id?: string; name?: string; status?: string }[];
  findings: { classification: string; confidence: string; statement: string }[];
  unavailable_reasons: Record<string, string | null>;
};
type Rum = { state: string; mode: string; measurements?: Record<string, any>; service_name?: string };

const observed = (value: number | null | undefined, unit = '') => value == null ? 'Not measured' : `${value.toLocaleString()}${unit}`;
const time = (value?: number | null) => value ? new Date(value * 1000).toLocaleString() : 'No source timestamp';
const stateClass = (state?: string) => state === 'connected' || state === 'healthy' || state === 'reachable'
  ? 'status-healthy' : state === 'failing' || state === 'unreachable' ? 'status-critical' : 'status-warning';

export function DigitalExperiencePage() {
  const { tenant, authHeader, navigate } = useInvestigation();
  const [endpoints, setEndpoints] = useState<EndpointRecord[]>([]);
  const [selected, setSelected] = useState('');
  const [response, setResponse] = useState<{ endpoint: string; data?: EndpointEvidence; error?: string }>();
  const [rum, setRum] = useState<Rum>();

  useEffect(() => {
    const request = new AbortController();
    setEndpoints([]); setSelected(''); setResponse(undefined);
    fetch('/api/v1/endpoints', { headers: authHeader, signal: request.signal })
      .then((res) => res.ok ? res.json() : Promise.reject(new Error('Endpoint inventory is unavailable')))
      .then((body) => {
        if (request.signal.aborted) return;
        const rows = body.endpoints || [];
        setEndpoints(rows);
        setSelected(rows[0]?.endpoint_id || '');
      }).catch(() => {});
    return () => request.abort();
  }, [tenant, authHeader]);

  useEffect(() => {
    if (!selected) return;
    const request = new AbortController();
    setResponse({ endpoint: selected });
    fetch(`/api/v1/endpoints/${encodeURIComponent(selected)}/evidence`, { headers: authHeader, signal: request.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || 'Endpoint evidence is unavailable');
        return res.json() as Promise<EndpointEvidence>;
      })
      .then((data) => !request.signal.aborted && setResponse({ endpoint: selected, data }))
      .catch((error) => !request.signal.aborted && setResponse({ endpoint: selected, error: error.message }));
    return () => request.abort();
  }, [selected, authHeader]);

  useEffect(() => {
    const request = new AbortController();
    fetch('/api/v1/dem', { headers: authHeader, signal: request.signal })
      .then((res) => res.ok ? res.json() : undefined).then((data) => !request.signal.aborted && setRum(data)).catch(() => {});
    return () => request.abort();
  }, [authHeader]);

  const data = response?.endpoint === selected ? response.data : undefined;
  const exp = data?.experience;
  const gateway = exp?.gateway_metrics;
  const dns = exp?.dns_metrics;
  const wifi = exp?.wifi_metrics;
  const network = exp?.network_context;
  const resources = data?.resource_health;

  return <div className="page-container">
    <header className="page-header assurance-heading">
      <h1>Digital Employee Experience</h1>
      <p className="page-subtitle">Canonical endpoint health, connection context and retained service evidence. Browser RUM is optional and independent.</p>
    </header>

    <section className="panel">
      <div className="assurance-filters">
        <label>Endpoint <select value={selected} onChange={(event) => setSelected(event.target.value)} disabled={!endpoints.length}>
          {endpoints.map((endpoint) => <option key={endpoint.endpoint_id} value={endpoint.endpoint_id}>
            {endpoint.primary_hostname} · {endpoint.os_family}{endpoint.os_version ? ` ${endpoint.os_version}` : ''}
          </option>)}
        </select></label>
        {selected && <button className="btn btn-secondary" onClick={() => navigate('endpoints', 'inventory', selected)}>Open endpoint detail</button>}
        {selected && <button className="btn btn-secondary" onClick={() => navigate('endpoints', 'path', selected)}>Network path</button>}
      </div>
      {!selected && <p>No reconciled endpoint is available.</p>}
      {selected && !data && !response?.error && <p role="status">Loading canonical endpoint evidence…</p>}
      {response?.error && <p role="alert">{response.error}</p>}
      {data && <p><strong>{data.identity.primary_hostname}</strong> · {data.identity.platform}
        {data.identity.os_version ? ` ${data.identity.os_version}` : data.identity.os_version_state === 'conflicting' ? ' · version unverified' : ''}
        {data.identity.architecture ? ` · ${data.identity.architecture}` : ''} · Zabbix host {data.identity.source_host_id || 'not bound'}
        {data.identity.aliases.length > 1 ? ` · ${data.identity.aliases.length} reconciled aliases` : ''}</p>}
    </section>

    {data && <>
      <div className="overview-kpi-grid">
        <div className="kpi-card"><div className="kpi-label">Zabbix agent</div>
          <div className="kpi-value"><span className={`status-badge ${stateClass(data.agent.state)}`}>{data.agent.state}</span></div>
          <div className="kpi-subtext">{data.agent.type || 'Source type unavailable'} · {time(data.agent.observed_at)}</div></div>
        <div className="kpi-card"><div className="kpi-label">Default gateway</div>
          <div className="kpi-value">{gateway?.gateway_ip || 'Not measured'}</div>
          <div className="kpi-subtext">{observed(gateway?.rtt_ms, ' ms')} · {gateway?.state || 'unknown'} · {gateway?.source_interface || 'interface unknown'} · {time(gateway?.tested_at)}</div></div>
        <div className="kpi-card"><div className="kpi-label">DNS observation</div>
          <div className="kpi-value"><span className={`status-badge ${stateClass(dns?.state)}`}>{dns?.state || 'unknown'}</span></div>
          <div className="kpi-subtext">{observed(dns?.dns_lookup_ms, ' ms')} · {dns?.target_host || dns?.server_ip || 'target unavailable'} · {time(dns?.tested_at)}</div></div>
        <div className="kpi-card"><div className="kpi-label">Selected egress</div>
          <div className="kpi-value">{network?.active_interface || 'Not measured'}</div>
          <div className="kpi-subtext">{network?.interface_type || 'type unavailable'} · {network?.ip_address || 'address unavailable'} · VPN {network?.vpn_active == null ? 'unknown' : network.vpn_active ? 'active' : 'not active'}</div></div>
      </div>

      <section className="panel"><h2>Connection and interface evidence</h2>
        <p>Wi-Fi radio quality is shown separately from the interface selected for gateway and service probes.</p>
        <dl className="synthetic-coverage">
          <div><dt>Wi-Fi state</dt><dd>{wifi?.state || 'Not measured'}</dd></div>
          <div><dt>Wi-Fi RF</dt><dd>{wifi?.rssi_dbm != null ? `${wifi.rssi_dbm} dBm` : wifi?.signal_quality_pct != null ? `${wifi.signal_quality_pct}% quality` : 'Not measured'}{wifi?.phy_mode ? ` · ${wifi.phy_mode}` : ''}</dd></div>
          <div><dt>SSID / BSSID</dt><dd>{wifi?.ssid || wifi?.bssid ? [wifi.ssid, wifi.bssid].filter(Boolean).join(' · ') : 'Permission restricted or unavailable'}</dd></div>
          <div><dt>Gateway probe interface</dt><dd>{gateway?.source_interface || 'Not established by source evidence'}</dd></div>
        </dl>
        {data.interfaces.length ? <div className="assurance-table-wrap"><table><thead><tr><th>Interface</th><th>Type</th><th>State</th><th>Addresses</th><th>Inbound</th><th>Outbound</th></tr></thead>
          <tbody>{data.interfaces.map((row, index) => <tr key={row.name || row.interface_name || index}><td>{row.name || row.interface_name || 'Unknown'}</td>
            <td>{row.type || row.interface_type || 'Unknown'}</td><td>{row.state || row.operational || 'Unknown'}</td>
            <td>{(row.addresses || [row.ip_address]).filter(Boolean).join(', ') || 'Not measured'}</td>
            <td>{observed(row.in_bps, ' bps')}</td><td>{observed(row.out_bps, ' bps')}</td></tr>)}</tbody></table></div> : <p>No fresh interface observations are available.</p>}
      </section>

      <details className="panel" style={{ marginTop: '1rem', background: '#fafbfc', border: '1px solid #cbd5e1' }}>
        <summary style={{ cursor: 'pointer', fontWeight: 600, fontSize: '0.95rem', padding: '0.4rem 0.2rem' }}>
          ⚙️ Advanced Host Resource Pressure (CPU, Memory, Swap, Filesystems)
        </summary>
        <div style={{ marginTop: '1rem' }}>
          <dl className="synthetic-coverage">
            <div><dt>CPU</dt><dd>{observed(resources?.cpu_utilization_pct, '%')}</dd></div>
            <div><dt>Memory used</dt><dd>{observed(resources?.ram_used_gb, ' GiB')} of {observed(resources?.ram_total_gb, ' GiB')}</dd></div>
            <div><dt>Swap utilization</dt><dd>{observed(resources?.swap_utilization_pct, '%')} · allocation alone does not prove current memory pressure</dd></div>
            <div><dt>Source time</dt><dd>{time(resources?.observed_at)}</dd></div>
          </dl>
          {!!resources?.filesystems?.length && <ul>{resources.filesystems.map((fs, index) => <li key={fs.volume || index}>{fs.mountpoint || fs.volume || 'Volume'} · {observed(fs.used_pct, '% used')}</li>)}</ul>}
        </div>
      </details>

      <section className="panel"><h2>Endpoint-originated service assurance</h2>
        {data.service_executions.length ? <div className="assurance-table-wrap"><table><thead><tr><th>Observed</th><th>Execution</th><th>Destination</th><th>Outcome</th><th>Duration</th></tr></thead>
          <tbody>{data.service_executions.slice(0, 20).map((row) => <tr key={row.id}><td>{time(row.observed_at)}</td><td>{row.id}<small className="synthetic-measures">{row.collector}</small></td>
            <td>{row.payload.fqdn || row.payload.destination_ip || 'Unavailable'}</td><td>{String(row.payload.test_result || 'unknown').replaceAll('_', ' ')}</td><td>{observed(row.payload.total_ms, ' ms')}</td></tr>)}</tbody></table></div>
          : <p>No retained endpoint service executions exist. The endpoint test policy or its Zabbix schedule has not produced evidence for this endpoint.</p>}
      </section>

      <section className="panel"><h2>Network path evidence</h2>
        <p>{data.path_runs.length ? `${data.path_runs.length} retained real trace execution(s).` : data.path_execution_policy.length
          ? 'A path policy exists, but it has not produced a retained execution.'
          : 'No authorized endpoint path policy is configured. No route is claimed as observed.'}</p>
        <button className="btn btn-secondary" onClick={() => navigate('endpoints', 'path', selected)}>Open Network Path Visualization</button>
      </section>

      <section className="panel"><h2>Evidence-guided investigation</h2>
        {data.findings.length ? <ul>{data.findings.map((finding) => <li key={finding.classification}><strong>{finding.classification.replaceAll('_', ' ')}</strong> · {finding.statement} <small>({finding.confidence})</small></li>)}</ul>
          : <p>No cross-signal hypothesis is supported by the currently fresh evidence. This is not a declaration that the endpoint is healthy.</p>}
        {!!data.problems.length && <><h3>Relevant Zabbix problems</h3><ul>{data.problems.map((problem, index) => <li key={problem.alarm_id || index}>{problem.name || 'Unnamed source problem'} · {problem.status}</li>)}</ul></>}
      </section>
    </>}

    <section className="panel"><h2>Optional browser Real User Monitoring</h2>
      <p>RUM is an independent, privacy-approved application or browser integration. It is not required for endpoint DEX and TCP timing is not presented as page-load experience.</p>
      {!rum && <p>No browser RUM source response is available.</p>}
      {rum?.state === 'observations_available' ? <p>{rum.service_name || 'Configured application'} has authorized browser observations.</p>
        : <p>No authorized browser observations are configured for this scope.</p>}
    </section>
  </div>;
}
