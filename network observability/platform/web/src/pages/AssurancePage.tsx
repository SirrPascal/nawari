import { useEffect, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { VoiceEvidence } from './VoiceEvidence';

type Measurement = {
  samples: number;
  last_observed_at: number | null;
  success_pct: number | null;
  p95_ms: number | null;
  state: 'met' | 'breached' | 'insufficient_data';
};

type Services = {
  mode: string;
  services: Array<{
    service_id: string; name: string; owner: string; tier: string; environment: string;
    sites: string[]; journeys: string[]; dependencies: Array<{ kind: string; id: string }>;
    slo: { success_pct: number; p95_ms: number; window_seconds: number } | null;
    measurements: Record<string, Measurement>;
  }>;
};

type Teams = {
  mode: string;
  source: string;
  sync: Partial<Record<'call' | 'health' | 'direct_routing', number>>;
  window_seconds: number;
  completed_call_count: number;
  calls_by_mapped_site: Record<string, number>;
  direct_routing_count: number;
  calls: Array<{
    record_id: string; observed_at: number; sites: string[]; modalities: string[];
    stream_count: number; endpoint_candidate: boolean; overlapping_active_cloud_issues: number;
    metrics: Record<string, { p95: number | null; streams: number }>;
  }>;
  health: Array<{ record_id: string; status: string | null }>;
  issues: Array<{ record_id: string; status: string | null; started_at: number }>;
  direct_routing: Array<{
    record_id: string; observed_at: number; sbc: string | null; sip_code: number | null; succeeded: boolean | null;
  }>;
  quality_alerts?: Array<{
    alert_id: string; category: string; severity: string;
    condition: string; site: string; status: string; observed_at: number;
  }>;
  silent_tests?: Array<{
    test_id: string; subnet: string | null; endpoint_os: string;
    duration_seconds: number | null; status: string; metrics: { loss_pct: number | null; jitter_ms: number | null; rtt_ms: number | null; mos_score: number | null };
    observed_at: number;
  }>;
  network_readiness?: Array<{
    traffic_class: string; client_ports: string; recommended_dscp: string;
    endpoint_policy: string; switch_queue_drops: number | null; status: string;
  }>;
  cqd_summary?: {
    total_audio_streams: number;
    poor_audio_streams: number;
    poor_stream_percentage: number | null;
    good_stream_percentage: number | null;
    poor_reasons: { high_jitter: number; packet_loss: number; high_rtt: number };
    poor_streams_by_site: Record<string, number>;
    thresholds: { jitter_ms: number; loss_pct: number; rtt_ms: number };
  };
};

const time = (value: number | null | undefined) => value == null ? '—' : new Date(value * 1000).toLocaleString();
const valueWithUnit = (value: number | null, unit: string) => value == null ? '—' : `${value.toFixed(1)}${unit}`;
const displayStatus = (status: string | null) => status?.replace(/([a-z])([A-Z])/g, '$1 $2') || 'Status unavailable';
const labels: Record<string, string> = { synthetic: 'Authorized synthetics', opentelemetry: 'OpenTelemetry', rum: 'Real-user monitoring' };

export function AssurancePage({ view }: { view: 'services' | 'teams' | 'voice' }) {
  return view === 'voice' ? <VoiceAssurance /> : <ServiceAssurance view={view} />;
}

function VoiceAssurance() {
  const { token } = useInvestigation();
  return <div className="page-container">
    <header className="page-header assurance-heading">
      <h1>SIP Signaling &amp; HOMER</h1>
      <p className="page-subtitle">Inspect captured SIP messages, Avaya traces and call media quality.</p>
    </header>
    <VoiceEvidence key={token} />
  </div>;
}

function ServiceAssurance({ view }: { view: 'services' | 'teams' }) {
  const { authHeader } = useInvestigation();
  const authorization = authHeader.Authorization;
  const [request, setRequest] = useState<{ key: string; data?: Services | Teams; error?: string }>();
  const requestKey = `${view}:${authorization || ''}`;
  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/v1/assurance/${view}`, {
      headers: authorization ? { Authorization: authorization } : undefined,
      signal: controller.signal,
    }).then((response) => {
      if (response.status === 401 || response.status === 403) throw new Error('Sign in with an authorized operator token.');
      if (!response.ok) throw new Error('Assurance evidence could not be loaded.');
      return response.json() as Promise<Services | Teams>;
    }).then((data) => {
      if (!controller.signal.aborted) setRequest({ key: requestKey, data });
    }).catch((error) => {
      if (!controller.signal.aborted) setRequest({ key: requestKey, error: error instanceof Error ? error.message : 'Assurance evidence could not be loaded.' });
    });
    return () => controller.abort();
  }, [authorization, requestKey, view]);
  const active = request?.key === requestKey ? request : undefined;
  const data = active?.data;
  return (
    <div className="page-container">
      <header className="page-header assurance-heading">
        <h1>{view === 'services' ? 'Business Service Assurance' : 'Microsoft Teams Assurance'}</h1>
        <p className="page-subtitle">{view === 'services' ? 'Service objectives and transaction evidence by source' :
          'Completed calls, submitted quality evidence, Microsoft 365 health and Direct Routing'}</p>
      </header>
      {!active && <p role="status">Loading assurance evidence…</p>}
      {active?.error && <p className="assurance-callout" role="alert">{active.error}</p>}
      {data && ('services' in data ? <ServiceEvidence data={data} /> : <TeamsEvidence data={data} />)}
    </div>
  );
}

function ServiceEvidence({ data }: { data: Services }) {
  if (!data.services.length) {
    return (
      <section className="panel">
        <div className="assurance-callout" style={{ textAlign: 'center', padding: '2rem' }}>
          <p style={{ fontSize: '1rem', fontWeight: 600, color: 'var(--text-primary)', margin: '0 0 0.5rem' }}>No business services registered</p>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', margin: 0 }}>Register corporate services (e.g. ERP, Core Banking, Avaya Voice, Portal) to track SLO fulfillment and transaction evidence.</p>
        </div>
      </section>
    );
  }
  return data.services.map((service) => (
    <section key={service.service_id} className="panel">
      <h2>{service.name}</h2>
      <p>{service.tier.replace('_', ' ')} · {service.environment.replaceAll('_', ' ')} · Owner {service.owner}</p>
      {service.slo ? <p>Objective {service.slo.success_pct}% successful · P95 ≤ {service.slo.p95_ms} ms · {service.slo.window_seconds / 60} min window</p> : <p>Service objective not configured. View source-owned check coverage in Service Assurance.</p>}
      <p>Sites {service.sites.join(', ') || 'Unmapped'} · Authorized journeys {service.journeys.join(', ') || 'None'}</p>
      {service.dependencies.length > 0 && <p>Dependencies {service.dependencies.map((item) => `${item.kind} ${item.id}`).join(', ')}</p>}
      <div className="assurance-table">
        <table>
          <caption>Evidence for {service.name}</caption>
          <thead><tr><th>Source</th><th>Objective</th><th>Samples</th><th>Success</th><th>P95</th><th>Last measured</th></tr></thead>
          <tbody>{Object.entries(service.measurements).map(([source, metric]) => (
            <tr key={source}>
              <th scope="row">{labels[source] || source}</th><td>{metric.state.replaceAll('_', ' ')}</td>
              <td>{metric.samples}</td><td>{valueWithUnit(metric.success_pct, '%')}</td>
              <td>{valueWithUnit(metric.p95_ms, ' ms')}</td><td>{time(metric.last_observed_at)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  ));
}

function TeamsEvidence({ data }: { data: Teams }) {
  const [activeTab, setActiveTab] = useState<'alerts' | 'completed' | 'cqd' | 'readiness' | 'silent' | 'phone' | 'health'>('completed');

  const alertsCount = data.quality_alerts?.length || 0;
  const callsCount = data.completed_call_count || 0;
  const routesCount = data.direct_routing_count || 0;
  const silentCount = data.silent_tests?.length || 0;

  return (
    <div className="teams-assurance-container">
      {/* Sub-navigation Tabs */}
      <div className="assurance-tabs-bar">
        <button
          className={`assurance-tab-btn ${activeTab === 'alerts' ? 'active' : ''}`}
          onClick={() => setActiveTab('alerts')}
          style={activeTab === 'alerts' ? { background: '#dc2626', borderColor: '#b91c1c', color: '#fff' } : {}}
        >
          <span>🚨</span> Submitted Quality Alerts {alertsCount > 0 && <span className="assurance-tab-badge">{alertsCount}</span>}
        </button>
        <button
          className={`assurance-tab-btn ${activeTab === 'completed' ? 'active' : ''}`}
          onClick={() => setActiveTab('completed')}
        >
          <span>📞</span> Completed Calls ({callsCount})
        </button>
        <button
          className={`assurance-tab-btn ${activeTab === 'cqd' ? 'active' : ''}`}
          onClick={() => setActiveTab('cqd')}
        >
          <span>📊</span> Graph Audio Quality
        </button>
        <button
          className={`assurance-tab-btn ${activeTab === 'readiness' ? 'active' : ''}`}
          onClick={() => setActiveTab('readiness')}
        >
          <span>🛡️</span> Network Readiness &amp; QoS
        </button>
        <button
          className={`assurance-tab-btn ${activeTab === 'silent' ? 'active' : ''}`}
          onClick={() => setActiveTab('silent')}
        >
          <span>🧪</span> Silent Testing ({silentCount})
        </button>
        <button
          className={`assurance-tab-btn ${activeTab === 'phone' ? 'active' : ''}`}
          onClick={() => setActiveTab('phone')}
        >
          <span>📟</span> Teams Phone &amp; SBC ({routesCount})
        </button>
        <button
          className={`assurance-tab-btn ${activeTab === 'health' ? 'active' : ''}`}
          onClick={() => setActiveTab('health')}
        >
          <span>☁️</span> M365 Cloud Health
        </button>
      </div>

      {/* TAB 1: ACTIVE QUALITY ALERTS (In-Progress Webhooks) */}
      {activeTab === 'alerts' && (
        <section className="panel">
          <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h2 style={{ fontSize: '1.05rem', fontWeight: 600, color: 'var(--text-primary)', margin: 0 }}>
                Submitted Teams Quality Alerts
              </h2>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', margin: '4px 0 0' }}>
                Operator-authorized submissions from an external alert source.
              </p>
            </div>
            <span className="badge badge-danger">
              Source: submitted evidence
            </span>
          </div>

          {data.quality_alerts && data.quality_alerts.length > 0 ? (
            <div className="assurance-table">
              <table>
                <caption>Reported quality alerts in this window</caption>
                <thead>
                  <tr>
                    <th>Detected</th>
                    <th>Severity</th>
                    <th>Category</th>
                    <th>Condition Triggered</th>
                    <th>Site Context</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.quality_alerts.map((alert) => (
                    <tr key={alert.alert_id}>
                      <th scope="row">{time(alert.observed_at)}</th>
                      <td>
                        <span style={{ color: alert.severity === 'critical' ? '#ef4444' : '#f59e0b', fontWeight: 600 }}>
                          {alert.severity.toUpperCase()}
                        </span>
                      </td>
                      <td><strong>{alert.category.toUpperCase()}</strong></td>
                      <td style={{ color: '#ef4444' }}>{alert.condition.replaceAll('_', ' ')}</td>
                      <td>{alert.site}</td>
                      <td><span className="badge badge-success">{alert.status.toUpperCase()}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="assurance-callout" style={{ textAlign: 'center', padding: '1.5rem', marginTop: '1rem' }}>
              <p style={{ color: '#059669', fontSize: '1rem', fontWeight: 600, margin: 0 }}>No submitted quality alerts in this window.</p>
            </div>
          )}
        </section>
      )}

      {/* TAB 2: COMPLETED CALLS (Graph Call Records API) */}
      {activeTab === 'completed' && (
        <section className="panel">
          <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h2 style={{ fontSize: '1.05rem', fontWeight: 600, color: 'var(--text-primary)', margin: 0 }}>
                Completed Call Quality Diagnostics
              </h2>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', margin: '4px 0 0' }}>
                Source: Microsoft Graph Call Records API (<code>/communications/callRecords</code>). Measurements become available after calls complete.
              </p>
            </div>
            <span className="badge badge-dimmed">
              Window: {data.window_seconds / 3600} hours · Last Sync: {time(data.sync.call)}
            </span>
          </div>

          {Object.keys(data.calls_by_mapped_site).length > 0 && (
            <p style={{ marginTop: '0.75rem', fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              <strong style={{ color: 'var(--text-primary)' }}>Calls by Canonical Site:</strong> {Object.entries(data.calls_by_mapped_site).map(([site, count]) => `${site} (${count})`).join(', ')}
            </p>
          )}

          {data.calls.length ? (
            <div className="assurance-table">
              <table>
                <caption>{data.calls.length} of {data.completed_call_count} completed calls · P95 per call</caption>
                <thead>
                  <tr><th>Call ended</th><th>Site context</th><th>Media</th><th>Loss %</th><th>Jitter ms</th><th>RTT ms</th></tr>
                </thead>
                <tbody>
                  {data.calls.map((call) => (
                    <tr key={call.record_id}>
                      <th scope="row">{time(call.observed_at)}</th>
                      <td>
                        {call.sites.join(', ') || 'Unmapped'}
                        {call.endpoint_candidate && <small style={{ color: 'var(--teal-primary)' }}> · Endpoint candidate</small>}
                        {call.overlapping_active_cloud_issues > 0 && <small style={{ color: '#ef4444' }}> · Cloud issue overlapped</small>}
                      </td>
                      <td>{call.modalities.join(', ') || 'Unknown'} · {call.stream_count} streams</td>
                      {(['loss_pct', 'jitter_ms', 'rtt_ms'] as const).map((name) => (
                        <td key={name}>
                          {valueWithUnit(call.metrics[name].p95, name === 'loss_pct' ? '%' : ' ms')}
                          {' '}<small style={{ color: 'var(--text-muted)' }}>({call.metrics[name].streams})</small>
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p style={{ marginTop: '1rem', color: 'var(--text-muted)' }}>{data.sync.call ? 'No completed calls in this window.' : 'Awaiting the first successful call sync.'}</p>
          )}
        </section>
      )}

      {/* TAB 3: ORGANIZATION QUALITY (CQD ANALYTICS) */}
      {activeTab === 'cqd' && (
        <section className="panel">
          <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h2 style={{ fontSize: '1.05rem', fontWeight: 600, color: 'var(--text-primary)', margin: 0 }}>
                Graph Audio Stream Quality
              </h2>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', margin: '4px 0 0' }}>
                Nawari evaluates Graph audio streams that contain jitter, packet loss and RTT. Thresholds are 30 ms, 10% and 500 ms respectively.
              </p>
            </div>
          </div>

          <div className="assurance-cards-grid" style={{ marginTop: '1.25rem' }}>
            <div className="assurance-stat-card">
              <div className="assurance-stat-label">Total Audio Streams</div>
              <div className="assurance-stat-value">
                {data.cqd_summary?.total_audio_streams || 0}
              </div>
              <div className="assurance-stat-meta">Completed media streams evaluated</div>
            </div>

            <div className="assurance-stat-card">
              <div className="assurance-stat-label">Good Stream Rate</div>
              <div className="assurance-stat-value" style={{ color: '#059669' }}>
                {valueWithUnit(data.cqd_summary?.good_stream_percentage ?? null, '%')}
              </div>
              <div className="assurance-stat-meta">Within the screening thresholds</div>
            </div>

            <div className="assurance-stat-card">
              <div className="assurance-stat-label">Poor Stream Rate</div>
              <div className="assurance-stat-value" style={{ color: (data.cqd_summary?.poor_stream_percentage || 0) > 2.0 ? '#dc2626' : '#d97706' }}>
                {valueWithUnit(data.cqd_summary?.poor_stream_percentage ?? null, '%')}
              </div>
              <div className="assurance-stat-meta">One or more thresholds exceeded</div>
            </div>

            <div className="assurance-stat-card">
              <div className="assurance-stat-label">Poor Streams Count</div>
              <div className="assurance-stat-value">
                {data.cqd_summary?.poor_audio_streams || 0}
              </div>
              <div className="assurance-stat-meta">Exceeded jitter, loss or RTT</div>
            </div>
          </div>

          <div className="assurance-callout" style={{ marginTop: '1.25rem' }}>
            <h3 style={{ fontSize: '0.95rem', fontWeight: 600, color: 'var(--text-primary)', margin: '0 0 0.5rem' }}>Observed Threshold Breaches</h3>
            <div style={{ display: 'flex', gap: '2rem', flexWrap: 'wrap' }}>
              <div><strong>High Jitter (&gt; 30 ms):</strong> {data.cqd_summary?.poor_reasons.high_jitter || 0} streams</div>
              <div><strong>Packet Loss (&gt; 10%):</strong> {data.cqd_summary?.poor_reasons.packet_loss || 0} streams</div>
              <div><strong>High Round-Trip Time (&gt; 500 ms):</strong> {data.cqd_summary?.poor_reasons.high_rtt || 0} streams</div>
            </div>
          </div>

          <div className="assurance-callout" style={{ marginTop: '1rem' }}>
            ℹ️ <strong>Architectural Note:</strong> Microsoft's supported CQD Power BI connector uses DirectQuery and strictly requires interactive OAuth user authentication. Headless service-principal automation is not supported by Microsoft for CQD. Nawari programmatic collection is therefore powered by Microsoft Graph Call Records, reconciled with Stage 3 canonical building and subnet mappings.
          </div>
        </section>
      )}

      {/* TAB 4: NETWORK READINESS & QOS */}
      {activeTab === 'readiness' && (
        <section className="panel">
          <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h2 style={{ fontSize: '1.05rem', fontWeight: 600, color: 'var(--text-primary)', margin: 0 }}>
                Teams Network Readiness, QoS &amp; Best-Practice Configurations
              </h2>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', margin: '4px 0 0' }}>
                Microsoft Teams marks the recommended traffic classes below. Observed policy and queue data require an evidence feed.
              </p>
            </div>
            <span className="badge badge-success">
              QoS Standard: DSCP Prioritization
            </span>
          </div>

          <div className="assurance-table">
            <table>
              <caption>Microsoft Teams Recommended Traffic Classes, Port Ranges &amp; Marking Policies</caption>
              <thead>
                <tr>
                  <th>Teams Traffic Class</th>
                  <th>Client Source Ports</th>
                  <th>Recommended DSCP</th>
                  <th>Endpoint Policy Status</th>
                  <th>Switch Queue Drops</th>
                  <th>Network Compliance</th>
                </tr>
              </thead>
              <tbody>
                {data.network_readiness?.map((row, idx) => (
                  <tr key={idx}>
                    <th scope="row"><strong>{row.traffic_class}</strong></th>
                    <td><code>{row.client_ports}</code></td>
                    <td><span style={{ fontWeight: 600, color: 'var(--teal-primary)' }}>{row.recommended_dscp}</span></td>
                    <td><span className="badge badge-dimmed">{row.endpoint_policy.toUpperCase()}</span></td>
                    <td>{row.switch_queue_drops == null ? 'Unmeasured' : row.switch_queue_drops === 0 ? <span style={{ color: '#059669', fontWeight: 600 }}>0 (No Drops)</span> : <span style={{ color: '#dc2626', fontWeight: 600 }}>{row.switch_queue_drops} drops</span>}</td>
                    <td><span className="badge badge-success">{row.status.toUpperCase()}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="assurance-callout" style={{ marginTop: '1.25rem' }}>
            ⚠️ <strong>Verification Precaution:</strong> A configured endpoint QoS policy does not prove that markings are preserved along the complete path, nor does DSCP guarantee priority treatment across the public internet. A deployed policy and queue observations are needed to investigate end-to-end impact.
          </div>
        </section>
      )}

      {/* TAB 5: SILENT TESTING (Proactive Assurance) */}
      {activeTab === 'silent' && (
        <section className="panel">
          <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h2 style={{ fontSize: '1.05rem', fontWeight: 600, color: 'var(--text-primary)', margin: 0 }}>
                Teams Silent Testing (Proactive Service Assurance)
              </h2>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', margin: '4px 0 0' }}>
                Measurements submitted by an authorized test source.
              </p>
            </div>
            <span className="badge badge-info">
              Capability: Pre-Complaint Voice Verification
            </span>
          </div>

          {data.silent_tests && data.silent_tests.length > 0 ? (
            <div className="assurance-table">
              <table>
                <caption>Submitted silent test results</caption>
                <thead>
                  <tr>
                    <th>Executed</th>
                    <th>Target Subnet</th>
                    <th>Endpoint OS</th>
                    <th>Duration</th>
                    <th>Packet Loss %</th>
                    <th>Jitter ms</th>
                    <th>RTT ms</th>
                    <th>Estimated MOS</th>
                    <th>Result</th>
                  </tr>
                </thead>
                <tbody>
                  {data.silent_tests.map((test) => (
                    <tr key={test.test_id}>
                      <th scope="row">{time(test.observed_at)}</th>
                      <td><code>{test.subnet}</code></td>
                      <td>{test.endpoint_os}</td>
                      <td>{valueWithUnit(test.duration_seconds, ' s')}</td>
                      <td>{valueWithUnit(test.metrics.loss_pct, '%')}</td>
                      <td>{valueWithUnit(test.metrics.jitter_ms, ' ms')}</td>
                      <td>{valueWithUnit(test.metrics.rtt_ms, ' ms')}</td>
                      <td><strong>{valueWithUnit(test.metrics.mos_score, ' / 5.0')}</strong></td>
                      <td><span className={`badge ${test.status === 'passed' ? 'badge-success' : 'badge-danger'}`}>{test.status.toUpperCase()}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="assurance-callout" style={{ textAlign: 'center', padding: '1.5rem', marginTop: '1rem' }}>
              <p style={{ color: 'var(--teal-primary)', fontSize: '1rem', fontWeight: 600, margin: '0 0 0.25rem' }}>No silent test measurements in this window</p>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', margin: 0 }}>
                Submit measured results through the authorized intake to populate this view.
              </p>
            </div>
          )}
        </section>
      )}

      {/* TAB 6: TEAMS PHONE & DIRECT ROUTING */}
      {activeTab === 'phone' && (
        <section className="panel">
          <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h2 style={{ fontSize: '1.05rem', fontWeight: 600, color: 'var(--text-primary)', margin: 0 }}>
                Teams Phone &amp; Direct Routing Health
              </h2>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', margin: '4px 0 0' }}>
                Source: Microsoft Graph Direct Routing Calls API (<code>/communications/callRecords/getDirectRoutingCalls</code>) &amp; SBC Telemetry.
              </p>
            </div>
            <span className="badge badge-dimmed">
              Last Sync: {time(data.sync.direct_routing)}
            </span>
          </div>

          {data.direct_routing.length ? (
            <div className="assurance-table">
              <table>
                <caption>{data.direct_routing.length} of {data.direct_routing_count} routing records</caption>
                <thead><tr><th>Measured</th><th>SBC Alias</th><th>SIP code</th><th>Outcome</th></tr></thead>
                <tbody>
                  {data.direct_routing.map((row) => (
                    <tr key={row.record_id}>
                      <th scope="row">{time(row.observed_at)}</th>
                      <td>{row.sbc || 'Unmapped'}</td>
                      <td><code>{row.sip_code ?? '—'}</code></td>
                      <td>
                        <span style={{ color: row.succeeded ? '#059669' : '#dc2626', fontWeight: 600 }}>
                          {row.succeeded == null ? 'Unknown' : row.succeeded ? 'Succeeded' : 'Attempt failed'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p style={{ marginTop: '1rem', color: 'var(--text-muted)' }}>{data.sync.direct_routing ? 'No Direct Routing records in this window.' : 'Awaiting the first Direct Routing sync.'}</p>
          )}

          <div className="assurance-callout" style={{ marginTop: '1rem' }}>
            ℹ️ <strong>Direct Routing Note:</strong> These records show provider-reported signaling results. Use SBC-side evidence to investigate trunk, TLS and certificate failures.
          </div>
        </section>
      )}

      {/* TAB 7: MICROSOFT 365 CLOUD HEALTH */}
      {activeTab === 'health' && (
        <section className="panel">
          <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <h2 style={{ fontSize: '1.05rem', fontWeight: 600, color: 'var(--text-primary)', margin: 0 }}>
                Microsoft 365 Teams Service Health
              </h2>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', margin: '4px 0 0' }}>
                Source: Microsoft Graph Service Communications API (<code>/admin/serviceAnnouncement/healthOverviews</code>).
              </p>
            </div>
            <span className="badge badge-dimmed">
              Last Sync: {time(data.sync.health)}
            </span>
          </div>

          <div style={{ marginTop: '1rem' }}>
            {data.health.length ? data.health.map((entry) => (
              <div key={entry.record_id} className="badge badge-dimmed" style={{ display: 'inline-block', marginRight: '0.75rem', marginBottom: '0.5rem', padding: '6px 12px', fontSize: '0.85rem' }}>
                Status: <strong>{displayStatus(entry.status)}</strong>
              </div>
            )) : (
              <p style={{ color: 'var(--text-muted)' }}>No recent Teams cloud status is available.</p>
            )}

            {data.issues.length > 0 && (
              <div style={{ marginTop: '1rem' }}>
                <h3 style={{ fontSize: '0.95rem', fontWeight: 600, color: '#dc2626', margin: '0 0 0.5rem' }}>Active / Recent Microsoft Cloud Incidents</h3>
                {data.issues.map((issue) => (
                  <div key={issue.record_id} style={{ padding: '0.75rem 1rem', background: '#fee2e2', borderLeft: '4px solid #ef4444', marginTop: '0.5rem', borderRadius: '0 6px 6px 0', color: '#991b1b', fontSize: '0.85rem' }}>
                    <strong>{displayStatus(issue.status)}</strong> · Started {time(issue.started_at)}
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
