import { useExternalRequest } from '../hooks/useExternalRequest';
import { EndpointConnectionEvidence } from '../components/EndpointConnectionEvidence';
import { useEffect, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';

type BrowserStep = { step: number; duration_ms: number; http_status: number };
type Sample = {
  run_id: string; agent_id: string; observed_at: number; status: string; started_at?: number; completed_at?: number; trigger_type?: string;
  metrics: Record<string, string | number | boolean | null | string[] | number[] | BrowserStep[]>;
};
type Service = {
  service_id: string; name: string; category: string; state: string;
  description?: string; owner?: string; criticality?: string; environment?: string; proposed_targets?: string[]; dependencies?: string[];
};
type Check = {
  test_id: string; service_id: string; location_id: string; name: string; kind: string; target: string;
  execution_owner?: string; source_item_id?: string;
  enabled: boolean; approved: boolean; interval_seconds: number; timeout_seconds: number;
  expected_status: number[]; selector?: string; contains?: string; follow_redirects?: boolean;
  alert_policy: string; maintenance_until: number;
  slo?: { success_pct: number; minimum_samples: number; window_seconds: number };
  steps: Array<{ path: string; selector: string }>;
  latest: Sample | null; state: string; availability: { eligible: number; successful: number };
  attainment?: { state: string; successful: number; eligible: number; excluded: number; success_pct: number | null; functional_p95_ms: number | null };
};
type Location = { location_id: string; site: string; scope: string; environment: string; state: string; heartbeat_at: number | null };
type Workspace = {
  services: Service[]; checks: Check[]; locations: Location[]; history: Sample[];
  can_configure: boolean; can_run: boolean; mode: string; local_probe: string; evaluated_at: number;
  deferrals: { deferred_at: number; reason: string }[];
  executions: { run_id: string; state: string; started_at: number; completed_at: number | null; trigger_type: string }[];
  timelines: Record<string, Sample[]>; incidents: { incident_id: string; service_id: string; title: string; state: string }[];
  microsoft_catalog: { version: string; observed_at: number } | null;
};

const VIEWS = ['Overview', 'Critical applications', 'FQDN quality', 'Business transactions', 'Sites', 'History', 'Configuration'] as const;
type View = typeof VIEWS[number];
const MEASURES: Record<string, [string, string][]> = {
  icmp: [['icmp_rtt_ms', 'ICMP echo RTT']],
  dns: [['dns_lookup_ms', 'DNS']],
  tcp: [['dns_lookup_ms', 'DNS'], ['tcp_connect_ms', 'TCP']],
  tls: [['dns_lookup_ms', 'DNS'], ['tcp_connect_ms', 'TCP'], ['tls_handshake_ms', 'TLS']],
  http: [['dns_lookup_ms', 'DNS'], ['tcp_connect_ms', 'TCP'], ['tls_handshake_ms', 'TLS'], ['ttfb_ms', 'TTFB'], ['http_total_ms', 'HTTP total']],
  browser: [['functional_duration_ms', 'Transaction']],
  udp: [['udp_rtt_ms', 'Echo RTT'], ['udp_rtt_variation_ms', 'RTT variation']],
};
const time = (value: number | null | undefined) => value == null ? '—' : new Date(value * 1000).toLocaleString();
const state = (sample: Sample | null) => !sample ? 'Awaiting observation' :
  ({ healthy: 'Succeeded', failing: 'Failed', error: 'Probe unavailable', degraded: 'Degraded' }[sample.status] || sample.status);

export function SyntheticServicePage({ initialKind = '' }: { initialKind?: 'http' | 'dns' | '' }) {
  const { authHeader, selectedEntityId, navigate } = useInvestigation();
  const authorization = authHeader.Authorization;
  const [view, setView] = useState<View>(initialKind ? 'FQDN quality' : 'Overview');
  const [serviceId, setServiceId] = useState('');
  const [filter, setFilter] = useState('');
  const [siteFilter, setSiteFilter] = useState('');
  const [kindFilter, setKindFilter] = useState(initialKind as string);
  const [sortByLatest, setSortByLatest] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [response, setResponse] = useState<{ key: string; value?: Workspace; error?: string }>();
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [runningId, setRunningId] = useState('');
  const applicationId = selectedEntityId?.startsWith('application:') ? selectedEntityId.slice(12) : '';
  const checkId = applicationId ? '' : selectedEntityId || '';
  const requestKey = JSON.stringify([authorization, checkId, applicationId]);
  const current = response?.key === requestKey ? response : undefined;
  const data = current?.value;

  useEffect(() => {
    const controller = new AbortController();
    const headers = authorization ? { Authorization: authorization } : undefined;
    fetch('/api/v1/synthetic-service?' + new URLSearchParams({ check: checkId, service: applicationId }), { headers, signal: controller.signal })
      .then((result) => {
        if (!result.ok) throw new Error(result.status === 401 ? 'Sign in to load synthetic assurance.' : 'Synthetic assurance is unavailable.');
        return result.json() as Promise<Workspace>;
      }).then((value) => {
        if (!controller.signal.aborted) setResponse({ key: requestKey, value });
      }).catch((error: Error) => {
        if (!controller.signal.aborted) setResponse({ key: requestKey, error: error.message });
      });
    return () => controller.abort();
  }, [authorization, applicationId, checkId, refresh, requestKey]);

  const [requestId, setRequestId] = useState('');
  const execution = useExternalRequest(requestId, authHeader.Authorization);
  useEffect(() => {
    if (execution?.state === 'observed') {
      setMessage(`New Zabbix source evidence observed · ${execution.source_run_id}. Task-to-sample correlation is not supplied by Zabbix.`);
      setRefresh(value => value + 1);
    } else if (execution?.error) setMessage(execution.error);
  }, [execution]);

  const save = async (path: string, payload: object) => {
    setBusy(true);
    if (path === 'run' && 'test_id' in payload && typeof payload.test_id === 'string') setRunningId(payload.test_id);
    setMessage(path === 'run' ? 'Running check…' : 'Saving configuration…');
    try {
      const result = await fetch(`/api/v1/synthetic-service/${path}`, {
        method: 'POST', headers: { ...authHeader, 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      });
      const body = await result.json();
      if (!result.ok) throw new Error(String(body.error || 'Request failed').replaceAll('_', ' '));
      if (path === 'run') {
        if (body.status === 'queued') {
          setMessage(`Queued in Zabbix · Task #${body.task_id}. Waiting for source history.`);
          setRequestId(body.request_id);
        } else {
          setMessage(`Check finished · ${state(body)} · ${body.run_id}`);
        }
      } else {
        setMessage('Configuration saved.');
      }
      setRefresh((value) => value + 1);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Request failed.');
    } finally {
      if (path === 'run') setRunningId('');
      setBusy(false);
    }
  };

  const checks = data?.checks.filter((check) =>
    (!serviceId || check.service_id === serviceId) &&
    (!siteFilter || check.location_id === siteFilter) && (!kindFilter || check.kind === kindFilter) &&
    [check.name, check.target, check.location_id].some((value) => value.toLowerCase().includes(filter.trim().toLowerCase()))) || [];
  const selected = data?.checks.find((check) => check.test_id === checkId);
  const active = applicationId ? 'Application' : checkId ? 'History' : view;
  const application = data?.services.find((service) => service.service_id === applicationId);
  const applicationChecks = data?.checks.filter((check) => check.service_id === applicationId) || [];
  const showApplication = (id: string) => navigate('synthetics', 'service-assurance', 'application:' + id);
  useEffect(() => {
    const timer = window.setInterval(() => setRefresh((value) => value + 1), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  const run = (id: string) => void save('run', { test_id: id });
  const showHistory = (id: string) => {
    setView('History');
    navigate('synthetics', 'service-assurance', id);
  };

  return <div className="page-container">
    <header className="page-header assurance-heading">
      <h1>Synthetic Service Assurance</h1>
      <p className="page-subtitle">Approved service checks, business transactions and probe locations</p>
    </header>
    {current?.error && <p role="alert">{current.error}</p>}
    {!current && <p role="status">Loading service assurance…</p>}
    {data && <>
      <nav className="synthetic-views" aria-label="Synthetic assurance views">
        {VIEWS.filter((item) => item !== 'Configuration' || data.can_configure).map((item) =>
          <button key={item} className="btn btn-secondary" aria-pressed={active === item} onClick={() => {
            setView(item);
            setServiceId('');
            setFilter('');
            if (checkId || applicationId) navigate('synthetics', 'service-assurance');
          }}>{item}</button>,
        )}
      </nav>
      {message && <p role="status">{message}</p>}
      {runningId && <button className="btn btn-secondary" onClick={async () => {
        try {
          const response = await fetch('/api/v1/synthetic-service/cancel', {
            method: 'POST', headers: { ...authHeader, 'Content-Type': 'application/json' },
            body: JSON.stringify({ test_id: runningId }),
          });
          setMessage(response.ok ? 'Cancellation requested' : 'The check has no cancellable execution.');
        } catch {
          setMessage('The cancellation request could not reach Nawari.');
        }
      }}>Cancel run</button>}
      {active === 'Overview' && <>
        <section className="panel">
          <h2>Coverage</h2>
          <dl className="synthetic-coverage">
            <div><dt>Catalog entries</dt><dd>{data.services.length}</dd></div>
            <div><dt>Enabled checks</dt><dd>{data.checks.filter((check) => check.enabled).length}</dd></div>
            <div><dt>Latest successes</dt><dd>{data.checks.filter((check) => check.state === 'Healthy').length}</dd></div>
            <div><dt>Latest failures</dt><dd>{data.checks.filter((check) => ['Failed', 'Unreachable'].includes(check.state)).length}</dd></div>
            <div><dt>Unknown or stale checks</dt><dd>{data.checks.filter((check) => ['Unknown','Stale'].includes(check.state)).length}</dd></div>
            <div><dt>Active service incidents</dt><dd>{new Set(data.incidents.map((incident) => incident.incident_id)).size}</dd></div>
            <div><dt>Unavailable or stale probes</dt><dd>{data.locations.filter((point) => point.state !== 'Reporting').length}</dd></div>
          </dl>
          <p>Evaluated {time(data.evaluated_at)} · Microsoft endpoint catalog {data.microsoft_catalog ?
            `${data.microsoft_catalog.version} · retrieved ${time(data.microsoft_catalog.observed_at)}` : 'awaiting import'}</p>
        </section>
        <CheckTable checks={checks} data={data} inspect={showHistory} run={(id) => void save('run', { test_id: id })} busy={busy} />
      </>}
      {active === 'Critical applications' && <section className="panel">
        <h2>Critical Applications</h2>
        <div className="assurance-filters">
          <label>Search applications <input type="search" value={filter} onChange={(event) => setFilter(event.target.value)} /></label>
          <label>Category <select value={serviceId} onChange={(event) => setServiceId(event.target.value)}>
            <option value="">All categories</option>
            {[...new Set(data.services.map((item) => item.category))].sort().map((category) =>
              <option key={category}>{category}</option>)}
          </select></label>
          <label>Sort by <select value={sortByLatest ? 'latest' : 'name'} onChange={(event) => setSortByLatest(event.target.value === 'latest')}>
            <option value="name">Name</option><option value="latest">Latest observation</option>
          </select></label>
        </div>
        <div className="assurance-table" tabIndex={0} aria-label="Critical applications table"><table>
          <thead><tr><th>Application</th><th>FQDN</th><th>Coverage</th><th>DNS</th><th>TCP</th><th>TLS</th><th>HTTPS</th>
            <th>ICMP echo RTT</th><th>ICMP loss</th><th>Probe</th><th>Latest observation</th><th>HTTPS availability · 24 h</th></tr></thead>
          <tbody>{data.services.map((service) => {
            const related = data.checks.filter((check) => check.service_id === service.service_id);
            return { service, related, latest: Math.max(0, ...related.map((check) => check.latest?.observed_at || 0)) };
          }).filter(({ service, related }) => (!serviceId || service.category === serviceId) &&
              [service.name, ...related.map((check) => check.target)].some((value) => value.toLowerCase().includes(filter.toLowerCase())))
            .sort((a, b) => sortByLatest ? b.latest - a.latest : a.service.name.localeCompare(b.service.name))
            .map(({ service, related, latest }) => {
              const https = related.find((check) => check.kind === 'http');
              return <tr key={service.service_id}><th scope="row"><button className="link-button" onClick={() => showApplication(service.service_id)}>{service.name}</button>
                <small className="synthetic-measures">{service.category}</small></th>
                <td>{[...new Set(related.map((check) => new URL(check.target).hostname))].join(', ') || 'Not configured'}</td>
                <td>{https?.state || (related.length ? related[0].state : 'Not configured')}</td>
                {QUALITY_METRICS.map(([kind, key, , unit]) =>
                  <td key={key}>{qualityValue(related, kind, key, unit)}</td>)}
                <td>{[...new Set(related.map((check) => check.location_id))].join(', ') || '—'}</td>
                <td>{time(latest || null)}</td><td>{availability(https)}</td></tr>;
            })}</tbody>
        </table></div>
      </section>}
      {active === 'Application' && (application ? <>
        <section className="panel"><button className="link-button" onClick={() => { setServiceId(''); setFilter(''); setView('Critical applications'); navigate('synthetics', 'service-assurance'); }}>Critical Applications</button>
          <h2>{application.name}</h2><p>{application.description || application.category}</p>
          {!!application.dependencies?.length && <p>Dependencies {application.dependencies.join(', ')}</p>}
          {!applicationChecks.length && <p>No central probes are scheduled for this service.</p>}
          <p>Browser workflow coverage {applicationChecks.some((check) => check.kind === 'browser') ? 'Configured' : 'Not configured'}</p>
          <p>HTTPS availability over 24 hours {availability(applicationChecks.find((check) => check.kind === 'http'))}</p>
          <div className="assurance-filters">
            <button className="btn btn-secondary" onClick={() => navigate('overview', 'map', 'service:' + application.service_id)}>View service coverage on map</button>
            <button className="btn btn-secondary" onClick={() => navigate('endpoints', 'experience', 'application:' + application.service_id)}>Digital Employee Experience</button>
            {application.service_id === 'm365-authentication' && <button className="btn btn-secondary" onClick={() => showApplication('entra-id')}>View Microsoft identity endpoint</button>}
            {['teams','teams-media','teams-phone'].includes(application.service_id) &&
              <button className="btn btn-secondary" onClick={() => navigate('cloud', 'teams')}>Teams Assurance</button>}
            {['avaya','sip-trunks','contact-center'].includes(application.service_id) &&
              <button className="btn btn-secondary" onClick={() => navigate('synthetics', 'sip')}>Communications Assurance</button>}
          </div>
        </section>
        <NetworkQuality checks={applicationChecks} />
        <EndpointConnectionEvidence serviceId={applicationId} />
        <CheckTable checks={applicationChecks} data={data} inspect={showHistory} run={run} busy={busy} />
        <section className="panel"><h2>Central probe history</h2>
          <div className="synthetic-trends">{applicationChecks.filter((check) => PRIMARY[check.kind]).map((check) =>
            <Trend key={check.test_id} field={PRIMARY[check.kind]} samples={data.timelines[check.test_id] || []}
              probe={check.location_id} target={new URL(check.target).hostname} />)}</div>
          {!applicationChecks.length && <p>No measurements recorded.</p>}
        </section>
        <section className="panel"><h2>Related incidents</h2>
          {data.incidents.filter((incident) => incident.service_id === applicationId).map((incident) =>
            <p key={incident.incident_id}><button className="link-button" onClick={() => navigate('events', 'incidents', incident.incident_id)}>{incident.title}</button> · {incident.state}</p>)}
          {!data.incidents.some((incident) => incident.service_id === applicationId) && <p>No linked active incidents.</p>}
        </section>
      </> : <p>Application unavailable.</p>)}
      {['FQDN quality', 'Business transactions', 'Sites'].some((tab) => tab === active) && <>
        <section className="panel assurance-filters">
          <label>Application <select value={serviceId} onChange={(event) => setServiceId(event.target.value)}>
            <option value="">All applications</option>
            {data.services.map((service) => <option key={service.service_id} value={service.service_id}>{service.name}</option>)}
          </select></label>
          <label>Probe <select value={siteFilter} onChange={(event) => setSiteFilter(event.target.value)}>
            <option value="">All probes</option>{data.locations.map((point) => <option key={point.location_id} value={point.location_id}>{point.site}</option>)}
          </select></label>
          <label>Check type <select value={kindFilter} onChange={(event) => setKindFilter(event.target.value)}>
            <option value="">All types</option>{Object.keys(MEASURES).map((kind) => <option key={kind}>{kind}</option>)}
          </select></label>
          <label>Filter checks <input value={filter} onChange={(event) => setFilter(event.target.value)} /></label>
        </section>
        {active === 'FQDN quality' && serviceId && <NetworkQuality checks={checks} />}
        {active === 'Sites' && <section className="panel"><h2>Probe locations</h2>
          {data.locations.length ? <ul>{data.locations.map((point) =>
            <li key={point.location_id}>{point.site} · {point.location_id} · {point.state} · {time(point.heartbeat_at)}</li>)}</ul>
            : <p>No probe locations are registered.</p>}
          <p>Compare the same destination and check type across locations.</p>
        </section>}
        <CheckTable checks={checks.filter((check) => active === 'Sites' || (active === 'Business transactions' ? check.kind === 'browser' : check.kind !== 'browser'))}
          data={data} inspect={showHistory} run={(id) => void save('run', { test_id: id })} busy={busy} />
      </>}
      {active === 'History' && <section className="panel">
        <h2>Execution history</h2>
        <label>Check <select value={selected?.test_id || ''} onChange={(event) => showHistory(event.target.value)}>
          <option value="">Select a check</option>
          {data.checks.map((check) => <option key={check.test_id} value={check.test_id}>{check.name} · {check.location_id}</option>)}
        </select></label>
        {selected && <>
          <p>{selected.target} · {selected.kind.toUpperCase()} · {selected.timeout_seconds} s timeout · Every {selected.interval_seconds} s</p>
          {selected.kind === 'browser' && <p>Required page marker <code>{selected.selector}</code>
            {selected.steps?.map((step) => <span key={step.path + step.selector}> · {step.path} <code>{step.selector}</code></span>)}</p>}
          {selected.kind === 'http' && <p>Expected HTTP status {selected.expected_status.join(', ')}
            {selected.contains && ` · Response contains ${selected.contains}`}</p>}
          {!!data.deferrals?.length && <details><summary>Schedule deferrals</summary>
            <ul>{data.deferrals.map((item) => <li key={item.deferred_at}>{time(item.deferred_at)} · {item.reason.replaceAll('_', ' ')}</li>)}</ul>
          </details>}
          {data.executions.map((execution) => <p key={execution.run_id}>{execution.state} · {execution.trigger_type} · {execution.run_id} · {time(execution.started_at)}</p>)}
          {data.history.length ? <ul className="synthetic-history">{data.history.map((sample) =>
            <li key={sample.run_id}><strong>{state(sample)}</strong> · {time(sample.observed_at)} · {sample.agent_id} · {sample.trigger_type || 'Legacy run'}
              <details><summary>Execution {sample.run_id}</summary><p>Started {time(sample.started_at)} · Completed {time(sample.completed_at)}</p>
                {sample.completed_at && sample.started_at && <p>Elapsed {duration((sample.completed_at - sample.started_at) * 1000)}</p>}
                {selected.kind === 'icmp' && Array.isArray(sample.metrics.icmp_samples_ms) && sample.metrics.icmp_samples_ms.length > 0 &&
                  <p>Echo reply samples {sample.metrics.icmp_samples_ms.map(duration).join(', ')}</p>}
                {typeof sample.metrics.trace_id === 'string' && <p>Trace {sample.metrics.trace_id}</p>}
              </details>
              <Measurement check={selected} sample={sample} />
            </li>)}</ul> : <p>No runs have been recorded.</p>}
        </>}
      </section>}
      {active === 'Configuration' && data.can_configure && <section className="panel"><h2>Source configuration</h2>
        <p>Zabbix owns test definitions, schedules and execution. Imported results retain their source item and probe identity.</p>
        <p>Canonical applications and endpoint identities remain available through the inventory APIs.</p>
      </section>}
    </>}
  </div>;
}

const PRIMARY: Record<string, [string, string]> = {
  icmp: ['icmp_rtt_ms','ICMP echo RTT'], dns: ['dns_lookup_ms','DNS resolution'], tcp: ['tcp_connect_ms','TCP connection'],
  tls: ['tls_handshake_ms','TLS handshake'], http: ['http_total_ms','HTTPS response'],
  udp: ['udp_rtt_ms','UDP echo RTT'], browser: ['functional_duration_ms','Browser journey'],
};
const duration = (value: unknown) => typeof value === 'number' ? value.toFixed(2) + ' ms' : 'Not measured';
const availability = (check?: Check) => check?.availability.eligible ?
  (100 * check.availability.successful / check.availability.eligible).toFixed(1) + '% (' + check.availability.successful + '/' + check.availability.eligible + ')' :
  'Not measured';

const QUALITY_METRICS = [
  ['dns', 'dns_lookup_ms', 'DNS resolution', 'ms'],
  ['tcp', 'tcp_connect_ms', 'TCP connect', 'ms'],
  ['tls', 'tls_handshake_ms', 'TLS handshake', 'ms'],
  ['http', 'http_total_ms', 'HTTPS response', 'ms'],
  ['icmp', 'icmp_rtt_ms', 'ICMP echo RTT', 'ms'],
  ['icmp', 'icmp_loss_pct', 'ICMP packet loss', '%'],
] as const;

function qualityValue(checks: Check[], kind: string, key: string, unit: string) {
  const matches = checks.filter((check) => check.kind === kind && check.enabled);
  if (matches.length > 1) return 'Multiple destinations or probes';
  const check = matches[0];
  if (!check?.latest) return 'Not measured';
  if (check.state === 'Stale') return 'Stale';
  const value = check.latest.metrics[key];
  if (typeof value === 'number') return unit === '%' ? value.toFixed(1) + '%' : duration(value);
  return check.state === 'Unreachable' ? 'Unreachable' : 'Not measured';
}

function NetworkQuality({ checks }: { checks: Check[] }) {
  const targets = new Map<string, { probe: string; hostname: string; checks: Check[] }>();
  for (const check of checks.filter((item) => item.enabled)) {
    const hostname = new URL(check.target).hostname;
    const key = check.location_id + '/' + hostname;
    const group = targets.get(key) || { probe: check.location_id, hostname, checks: [] };
    group.checks.push(check);
    targets.set(key, group);
  }
  return <section className="panel"><h2>Network quality</h2>
    {!targets.size && <p>Not measured. No active probes are configured.</p>}
    {[...targets].map(([target, group]) => <div key={target}>
      <h3>{group.hostname} · {group.probe}</h3>
      <dl className="synthetic-coverage">{QUALITY_METRICS.map(([kind, key, label, unit]) => {
        const local = group.checks.filter((check) => check.kind === kind);
        const sample = local.length === 1 ? local[0].latest : null;
        const metricLabel = kind === 'http' && local.some((check) => check.target.startsWith('http:')) ? 'HTTP response' : label;
        return <div key={key}><dt>{metricLabel}</dt><dd>{qualityValue(local, kind, key, unit)}</dd>
          {sample && <small>{time(sample.observed_at)}{typeof sample.metrics.resolved_ip === 'string' && ' · ' + sample.metrics.resolved_ip}</small>}
        </div>;
      })}</dl>
    </div>)}
  </section>;
}

function Trend({ field: [key, label], samples, probe, target }: {
  field: [string, string]; samples: Sample[]; probe: string; target: string;
}) {
  const points = [...samples].reverse().map((sample) => ({ ...sample, value: sample.metrics[key] }));
  const values = points.flatMap(({ value }) => typeof value === 'number' ? [value] : []);
  const max = Math.max(1, ...values);
  const start = points[0]?.observed_at || 0;
  const end = points[points.length - 1]?.observed_at || start;
  const passed = points.filter((point) => point.status === 'healthy' || point.status === 'degraded').length;
  const failed = points.filter((point) => point.status === 'failing').length;
  return <article className="synthetic-trend">
    <h3>{label}</h3>
    <p>{target} · {probe}</p>
    {values.length ? <>
      <p>Scale 0–{max.toFixed(1)} ms</p>
      <div className="synthetic-chart" aria-label={label + ' in milliseconds'}>

        {points.map((point) => typeof point.value === 'number' && <span key={point.run_id}
          className={point.status === 'failing' ? 'failed' : ''}
          style={{ left: (start === end ? 50 : 4 + 92 * (point.observed_at - start) / (end - start)) + '%', bottom: 8 + 81 * point.value / max + '%' }}
          title={time(point.observed_at) + ' · ' + duration(point.value)} />)}
      </div>
      <p>{time(start)} to {time(end)}</p>
      <details><summary>Recorded values</summary><ul>{points.map((point) =>
        <li key={point.run_id}>{time(point.observed_at)} · {duration(point.value)} · {state(point)}</li>)}</ul></details>
    </> : <p>Not measured</p>}
    <p>{passed} succeeded · {failed} failed · {points.length - passed - failed} inconclusive</p>
  </article>;
}

function Measurement({ check, sample }: { check: Check; sample: Sample }) {
  const metrics = sample.metrics;
  const values = (MEASURES[check.kind] || []).flatMap(([key, label]) =>
    typeof metrics[key] === 'number' ? [`${key === 'ttfb_ms' && metrics.measurement_source === 'nawari_fqdn' && !metrics.ttfb_method ? 'Response headers' : label} ${metrics[key].toFixed(2)} ms`] : []);
  if (check.kind === 'icmp') {
    const sent = metrics.icmp_packets_sent;
    const received = metrics.icmp_packets_received;
    if (typeof sent === 'number' && typeof received === 'number') values.push(received + '/' + sent + ' ICMP replies');
    if (typeof metrics.icmp_loss_pct === 'number') values.push(metrics.icmp_loss_pct + '% ICMP loss');
    if (typeof metrics.icmp_rtt_ms !== 'number') values.push(metrics.error === 'icmp_no_reply' ? 'ICMP unreachable' : 'ICMP RTT not measured');
  }
  if (typeof metrics.resolved_ip === 'string') values.push('IP ' + metrics.resolved_ip);
  if (check.kind === 'udp' && typeof metrics.packet_loss_pct === 'number') values.push(`Echo loss ${metrics.packet_loss_pct}%`);
  if (typeof metrics.redirect_host === 'string') values.push('Redirect to ' + metrics.redirect_host);
  if (typeof metrics.tls_protocol === 'string') values.push(metrics.tls_protocol);
  if (typeof metrics.http_status === 'number') values.push(`HTTP ${metrics.http_status}`);
  if (Array.isArray(metrics.address_families)) values.push(metrics.address_families.join('/'));
  if (typeof metrics.certificate_expires_at === 'number') values.push(`Certificate expires ${time(metrics.certificate_expires_at)}`);
  if (metrics.certificate_valid === false) values.push('Certificate validation failed');
  if (typeof metrics.failure_detail === 'string') values.push(metrics.failure_detail.replaceAll('_', ' '));
  if (Array.isArray(metrics.resolved_addresses) && metrics.resolved_addresses.length) values.push(metrics.resolved_addresses.join(', '));
  if (typeof metrics.error === 'string') values.push(metrics.error.replaceAll('_', ' '));
  if (typeof metrics.failed_step_number === 'number') values.push(`Step ${metrics.failed_step_number}`);
  if (Array.isArray(metrics.browser_steps)) for (const step of metrics.browser_steps) {
    if (typeof step === 'object') values.push(`Step ${step.step} · ${step.duration_ms.toFixed(1)} ms`);
  }
  return <small className="synthetic-measures">{values.join(' · ') || 'No measured values'} · {typeof metrics.measurement_source === 'string' ? metrics.measurement_source : 'Probe engine'}</small>;
}

function CheckTable({ checks, data, inspect, run, busy }: {
  checks: Check[]; data: Workspace; inspect: (id: string) => void; run: (id: string) => void; busy: boolean;
}) {
  return <section className="panel"><h2>Check results</h2>
    {checks.length ? <div className="assurance-table" tabIndex={0} aria-label="Synthetic check results"><table>
      <thead><tr><th>Check</th><th>Probe location</th><th>Observation</th><th>Objective</th><th>Actions</th></tr></thead>
      <tbody>{checks.map((check) => {
        const point = data.locations.find((location) => location.location_id === check.location_id);
        const stale = check.latest && data.evaluated_at - check.latest.observed_at > 2 * check.interval_seconds;
        return <tr key={check.test_id}>
          <th scope="row"><button className="link-button" onClick={() => inspect(check.test_id)}>{check.name}</button>
            <small className="synthetic-measures">{check.kind.toUpperCase()} · {check.target}</small></th>
          <td>{point?.site || check.location_id}<small className="synthetic-measures">{check.location_id} · {point?.state || 'Unavailable'}</small></td>
          <td>{check.state || (check.enabled ? state(check.latest) : 'Disabled')}
            {check.latest && <><small className="synthetic-measures">{time(check.latest.observed_at)}{stale && ' · Stale result'}</small>
              <Measurement check={check} sample={check.latest} /></>}
          </td>
          <td>{check.attainment ? <>{check.attainment.state}
            <small className="synthetic-measures">{check.attainment.successful}/{check.attainment.eligible} succeeded · {check.attainment.excluded} excluded</small>
            </> : 'Not configured'}</td>
          <td><button className="link-button" onClick={() => inspect(check.test_id)}>View history</button>{' '}
            {data.can_run && check.enabled && check.execution_owner === 'zabbix' && check.source_item_id &&
            <button className="btn btn-secondary" disabled={busy} onClick={() => run(check.test_id)}>Run Now</button>}</td>
        </tr>;
      })}</tbody>
    </table></div> : <p>No configured checks match this view.</p>}
  </section>;
}
