import PathView, { type DisplayHop } from '../PathView';
import { useEffect, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import type { EndpointExperience } from '../types';

type Connection = {
  interface?: string; interface_type?: string; default_interface?: string; default_interface_type?: string; default_gateway?: string;
  gateway?: string; local_ip?: string; wifi_state?: string; wifi_ssid?: string; wifi_bssid?: string;
  wifi_signal_dbm?: number; wifi_noise_dbm?: number; wifi_channel?: string; wifi_phy?: string; wifi_transmit_mbps?: number;
  vpn_state?: string; media?: string; default_route_changed?: boolean;
};
type Echo = { status: string; rtt_ms?: number; loss_pct?: number; received: number; sent?: number };
type Test = {
  method?: string; fqdn?: string; destination_ip?: string; total_ms?: number; http_status?: number; test_result: string;
  phases?: Record<string, { state: string; duration_ms?: number }>; network?: Connection; icmp?: Echo;
};
type Observation<T> = { id: string; observed_at: number; collector: string; version?: string; service_id?: string; payload: T };
type Trace = { diagnostic_method: string; destination_ip: string; source_ip?: string; interface?: string; hops: DisplayHop[] };
type Evidence = {
  endpoint_id: string; generated_at: number;
  identity: { primary_hostname: string; platform: string; os_version?: string | null; source_host_id?: string | null };
  agent: { state: string; type?: string; observed_at?: number | null };
  experience?: EndpointExperience;
  connection_observations: Observation<Connection>[];
  service_executions: Observation<Test>[];
  path_executions: Observation<Trace>[];
  path_execution_policy: { test_id: string; target: string; owner_system: string }[];
};
type Endpoint = { endpoint_id: string; primary_hostname: string };

const duration = (reading?: number | null) => reading == null ? 'Not measured' : reading.toFixed(2) + ' ms';
const labels: Record<string, string> = { wifi: 'Wi-Fi', ethernet: 'Ethernet', vpn: 'VPN', tunnel: 'Tunnel', loopback: 'Loopback' };
const label = (kind?: string) => kind && labels[kind.toLowerCase()] || kind || 'Unknown';
const time = (at?: number | null) => at ? new Date(at * 1000).toLocaleString() : 'No source timestamp';
const wifiState = (context?: Connection) => context?.wifi_state === 'permission_required' ? 'Permission required' :
  context?.wifi_state === 'disconnected' ? 'Disconnected' : 'Not measured';

export function EndpointConnectionEvidence({ endpointId, serviceId }: { endpointId?: string; serviceId?: string }) {
  const { authHeader, tenant } = useInvestigation();
  const token = authHeader.Authorization;
  const [endpoints, setEndpoints] = useState<Endpoint[]>([]);
  const [selected, setSelected] = useState('');
  const [response, setResponse] = useState<{ key: string; data?: Evidence; error?: string }>();
  const id = endpointId || selected || endpoints[0]?.endpoint_id;
  const key = JSON.stringify([tenant, id, serviceId, token]);

  useEffect(() => {
    if (endpointId) return;
    const request = new AbortController();
    setEndpoints([]); setSelected(''); setResponse(undefined);
    fetch('/api/v1/endpoints', { headers: token ? { Authorization: token } : {}, signal: request.signal })
      .then((res) => res.ok ? res.json() : Promise.reject(new Error('Endpoint inventory is unavailable')))
      .then((body) => { if (!request.signal.aborted) setEndpoints(body?.endpoints || []); })
      .catch(() => {});
    return () => request.abort();
  }, [endpointId, tenant, token]);

  useEffect(() => {
    setResponse(undefined);
    if (!id) return;
    const request = new AbortController();
    const query = serviceId ? '?' + new URLSearchParams({ service: serviceId }) : '';
    const load = () => fetch('/api/v1/endpoints/' + encodeURIComponent(id) + '/evidence' + query,
      { headers: token ? { Authorization: token } : {}, signal: request.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || 'Endpoint evidence is unavailable');
        return await res.json() as Evidence;
      })
      .then((data) => { if (!request.signal.aborted) setResponse({ key, data }); })
      .catch((error) => { if (!request.signal.aborted) setResponse({ key, error: error.message }); });
    void load();
    const timer = window.setInterval(load, 30_000);
    return () => { request.abort(); window.clearInterval(timer); };
  }, [id, key, token]);

  const data = response?.key === key ? response.data : undefined;
  const exp = data?.experience;
  const network = exp?.network_context;
  const gateway = exp?.gateway_metrics;
  const wifi = exp?.wifi_metrics;
  const retainedConnections = data?.connection_observations || [];
  const last = retainedConnections[0];
  const tests = data?.service_executions || [];
  const trace = data?.path_executions?.[0];
  const previous = retainedConnections.filter((item, index, all) => {
    const newer = all[index - 1]?.payload;
    return newer && [item.payload.default_interface, item.payload.wifi_state, item.payload.wifi_ssid, item.payload.wifi_bssid].join('|') !==
      [newer.default_interface, newer.wifi_state, newer.wifi_ssid, newer.wifi_bssid].join('|');
  });
  const groups = [...new Set(tests.map((row) => label(row.payload.network?.interface_type)))];

  return <section className="panel">
    <h2>Endpoint connection experience</h2>
    {!endpointId && !!endpoints.length && <label>Endpoint <select value={id} onChange={(event) => setSelected(event.target.value)}>
      {endpoints.map((endpoint) => <option key={endpoint.endpoint_id} value={endpoint.endpoint_id}>{endpoint.primary_hostname}</option>)}
    </select></label>}
    {!id && <p>No reconciled endpoint has been selected.</p>}
    {id && !data && !response?.error && <p role="status">Loading canonical endpoint evidence…</p>}
    {response?.error && <p role="alert">{response.error}</p>}
    {data && <>
      <p><strong>{data.identity.primary_hostname}</strong> · {data.identity.platform}{data.identity.os_version ? ` ${data.identity.os_version}` : ''} · Zabbix host {data.identity.source_host_id || 'not bound'}</p>
      <dl className="synthetic-coverage">
        <div><dt>Selected connection</dt><dd>{label(network?.interface_type)}{network?.active_interface && ' · ' + network.active_interface}</dd></div>
        <div><dt>Default gateway</dt><dd>{gateway?.gateway_ip || network?.gateway_ip || 'Not measured'}{gateway?.source_interface && ` · via ${gateway.source_interface}`}</dd></div>
        <div><dt>Gateway probe</dt><dd>{gateway?.state || 'Not measured'} · {duration(gateway?.rtt_ms)} · {time(gateway?.tested_at)}</dd></div>
        <div><dt>Wi-Fi SSID / BSSID</dt><dd>{[wifi?.ssid, wifi?.bssid].filter(Boolean).join(' · ') || wifi?.state || 'Permission restricted or unavailable'}</dd></div>
        <div><dt>Wi-Fi radio</dt><dd>{[
          wifi?.rssi_dbm != null && wifi.rssi_dbm + ' dBm RSSI',
          wifi?.noise_dbm != null && wifi.noise_dbm + ' dBm noise',
          wifi?.channel && 'Channel ' + wifi.channel,
          wifi?.phy_mode,
          wifi?.tx_rate_mbps != null && wifi.tx_rate_mbps + ' Mbps transmit rate',
        ].filter(Boolean).join(' · ') || 'Not measured'}</dd></div>
        <div><dt>VPN</dt><dd>{network?.vpn_active == null ? 'Unknown' : network.vpn_active ? 'Active' : 'Not active'}</dd></div>
        <div><dt>Zabbix endpoint agent</dt><dd>{data.agent.state || 'Unknown'}{data.agent.type && ' · ' + data.agent.type} · {time(data.agent.observed_at)}</dd></div>
      </dl>
      {last && <p>Latest retained connection-context event: {time(last.observed_at)} · {last.collector}</p>}
      {!last && <p>No retained connection-change events exist. Current connection fields above come from the endpoint's verified Zabbix projection.</p>}
      {previous?.length ? <details><summary>Recent connection changes</summary><ul>
        {previous.map((item) => {
          const newer = retainedConnections[retainedConnections.indexOf(item) - 1];
          return <li key={item.id}>{time(newer.observed_at)} · {item.payload.default_interface || wifiState(item.payload)} → {newer.payload.default_interface || wifiState(newer.payload)}
            {newer.payload.wifi_ssid && ' · ' + newer.payload.wifi_ssid}{newer.payload.wifi_bssid && ' · ' + newer.payload.wifi_bssid}</li>;
        })}
      </ul></details> : null}
      {trace && <details><summary>Latest endpoint traceroute</summary>
        <p>{time(trace.observed_at)} · {trace.payload.diagnostic_method.replaceAll('_', ' ')} · {trace.payload.destination_ip}</p>
        <PathView hops={trace.payload.hops} sourceNode={{ label: data.identity.primary_hostname, ip: trace.payload.source_ip, interfaceName: trace.payload.interface }} />
      </details>}
      {!trace && <p>{data.path_execution_policy.length
        ? 'An authorized endpoint path policy exists, but it has not produced retained trace evidence for this selection.'
        : 'No authorized endpoint path policy is configured. No route is claimed as observed.'}</p>}
      {!tests.length && <p>No retained endpoint service runs match this selection. The endpoint test policy or its Zabbix schedule has not produced evidence.</p>}
      {groups.map((group) => <div key={group}>
        <h3>{group} service history</h3>
        <div className="assurance-table" tabIndex={0} aria-label={group + ' service history'}>
          <table><thead><tr><th>Observed</th><th>Destination</th><th>Effective interface</th><th>DNS</th><th>TCP</th>
            <th>TLS</th><th>HTTPS response</th><th>ICMP RTT</th><th>ICMP loss</th><th>Outcome</th></tr></thead>
            <tbody>{tests.filter((row) => label(row.payload.network?.interface_type) === group).slice(0, 12).map((row) => {
              const { payload } = row;
              const testNetwork = payload.network;
              const phase = (name: string) => payload.phases?.[name]?.state === 'performed' ? duration(payload.phases[name].duration_ms) : 'Not measured';
              return <tr key={row.id}>
                <td>{time(row.observed_at)}<small className="synthetic-measures">{row.collector} · {row.id}</small></td>
                <td>{payload.fqdn || 'Destination unavailable'}{payload.method && ' · ' + payload.method}<small className="synthetic-measures">{payload.destination_ip || 'IP unavailable'}</small></td>
                <td>{testNetwork?.interface || 'Unknown'}<small className="synthetic-measures">
                  {[testNetwork?.local_ip, testNetwork?.wifi_ssid, testNetwork?.wifi_bssid, testNetwork?.media].filter(Boolean).join(' · ')}
                  {testNetwork?.default_route_changed && ' · Default route changed during the test'}
                </small></td>
                <td>{phase('dns')}</td><td>{phase('connect')}</td><td>{phase('tls')}</td>
                <td>{payload.http_status ? duration(payload.total_ms) : 'Not measured'}</td>
                <td>{payload.icmp?.status === 'unreachable' ? 'Unreachable' : duration(payload.icmp?.rtt_ms)}</td>
                <td>{payload.icmp?.loss_pct == null ? 'Not measured' : payload.icmp.loss_pct + '%'}</td>
                <td>{String(payload.test_result || 'unknown').replaceAll('_', ' ')}{payload.http_status && ' · ' + payload.http_status}</td>
              </tr>;
            })}</tbody>
          </table>
        </div>
      </div>)}
    </>}
  </section>;
}
