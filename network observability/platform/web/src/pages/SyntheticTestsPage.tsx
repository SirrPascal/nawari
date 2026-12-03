import { AuthenticatedTraceButton } from '../components/AuthenticatedTraceButton';
import { useExternalRequest } from '../hooks/useExternalRequest';
import React, { useState, useEffect } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { SyntheticTest, SyntheticTestResult } from '../types';
import { EvidenceInspectorModal, EvidenceDetail } from '../components/EvidenceInspectorModal';

interface TestRunItem {
  run_id: string;
  test_id: string;
  agent_id: string;
  scheduled_at: number;
  completed_at?: number;
  state: string;
  status?: string;
  rtt_ms?: number;
  packet_loss_pct?: number | null;
  latency_ms?: number | null;
  latency_label?: string;
  http_status?: number;
  error_message?: string;
  raw_metrics?: Record<string, any>;
  trace_id?: string | null;
}

export const SyntheticTestsPage: React.FC = () => {
  const { tenant, authHeader, navigate, selectedEntityId } = useInvestigation();
  const [tests, setTests] = useState<SyntheticTest[]>([]);
  const [selectedTestId, setSelectedTestId] = useState<string>(selectedEntityId || '');
  const formatMs = (value: number | null | undefined) => value == null ? 'Not measured' : value.toFixed(1) + ' ms';
  const [results, setResults] = useState<SyntheticTestResult[]>([]);
  const [runs, setRuns] = useState<TestRunItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [executing, setExecuting] = useState(false);
  const [executeNotice, setExecuteNotice] = useState<string | null>(null);

  // Evidence Inspector State
  const [inspectorEvidence, setInspectorEvidence] = useState<EvidenceDetail | null>(null);
  const [isInspectorOpen, setIsInspectorOpen] = useState(false);

  const inspectRun = (run: TestRunItem) => {
    const active = tests.find((t) => t.test_id === run.test_id) || tests.find((t) => t.test_id === selectedTestId) || tests[0];
    const raw = run.raw_metrics || {};
    const isVoice = active?.test_type === 'voice';

    setInspectorEvidence({
      title: active ? active.name : `Synthetic Test Run: ${run.test_id}`,
      metricName: isVoice ? 'voice.itu_t_g107.mos_score' : run.latency_label || 'Probe duration',
      value: isVoice ? raw.estimated_mos ?? null : run.latency_ms ?? null,
      unit: isVoice ? 'MOS' : 'ms',
      quality: run.latency_ms != null || (isVoice && raw.estimated_mos != null) ? 'measured' : 'not measured',
      protocol: raw.measurement_type === 'icmp_echo' ? 'ICMP' : raw.protocol || active?.protocol,
      sourceSystem: raw.measurement_source || 'Historical source (unverified)',
      sourceAgentId: run.agent_id,
      destination: raw.resolved_ip || active?.target,
      destinationType: isVoice ? 'avaya_station' : 'network_target',
      measuredAt: run.scheduled_at,
      distribution: raw.measurement_type === 'icmp_echo' ? {
        samples_sent: raw.icmp_packets_sent, samples_received: raw.icmp_packets_received,
        packet_loss_pct: raw.icmp_loss_pct, mean_ms: raw.icmp_rtt_ms, raw_samples: raw.icmp_samples_ms,
      } : undefined,
      evidenceCategory: 'observed',
      rawEvidence: raw,
    });
    setIsInspectorOpen(true);
  };

  const fetchTests = () => {
    setLoading(true);
    fetch('/api/v1/tests', { headers: authHeader })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && data.tests) {
          setTests(data.tests);
          setSelectedTestId((previous) => {
            if (data.tests.some((test: SyntheticTest) => test.test_id === previous)) return previous;
            return data.tests[0]?.test_id || '';
          });
        }
      })
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    fetchTests();
  }, [tenant, authHeader]);

  useEffect(() => {
    if (selectedEntityId) setSelectedTestId(selectedEntityId);
  }, [selectedEntityId]);

  // Fetch runs and results when test selected
  const refreshActiveTest = () => {
    if (!selectedTestId) return;
    Promise.all([
      fetch(`/api/v1/tests/${encodeURIComponent(selectedTestId)}/results?points=60`, {
        headers: authHeader,
      }).then((res) => (res.ok ? res.json() : null)),
      fetch(`/api/v1/tests/${encodeURIComponent(selectedTestId)}/runs?limit=15`, {
        headers: authHeader,
      }).then((res) => (res.ok ? res.json() : null)),
    ]).then(([resData, runsData]) => {
      if (resData && resData.results) setResults(resData.results);
      if (runsData && runsData.runs) setRuns(runsData.runs);
    });
  };

  useEffect(() => {
    refreshActiveTest();
  }, [selectedTestId, authHeader]);

  const [requestId, setRequestId] = useState('');
  const execution = useExternalRequest(requestId, authHeader.Authorization);
  useEffect(() => {
    if (execution?.state === 'observed') {
      setExecuteNotice(`New source evidence observed · ${execution.source_run_id}. Source does not supply task-to-sample correlation.`);
      refreshActiveTest();
    } else if (execution?.error) setExecuteNotice(execution.error);
  }, [execution]);

  // Execute test now
  const handleExecuteNow = async () => {
    if (!selectedTestId || executing) return;
    setExecuting(true);
    setExecuteNotice(null);
    try {
      const res = await fetch(`/api/v1/tests/${encodeURIComponent(selectedTestId)}/execute`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader,
        },
        body: JSON.stringify({}),
      });
      if (res.ok) {
        const runRes = await res.json();
        const traceStr = runRes.trace_id ? ` · Trace: ${runRes.trace_id.slice(0, 8)}…` : '';
        const outcomeStr = runRes.call_outcome ? ` · Call: ${runRes.call_outcome}` : '';
        const mosStr = runRes.mos_score != null ? ` · MOS: ${runRes.mos_score} (${runRes.mos_rating || 'Good'})` : '';
        if (runRes.status === 'queued') {
          setRequestId(runRes.request_id);
          setExecuteNotice(
            `Test queued in Zabbix Poller: Task #${runRes.task_id} · ${runRes.message || 'Queued for immediate execution'} (Run ID: ${runRes.run_id})`
          );
        } else {
          setExecuteNotice(
            `Probe executed: Status: ${String(runRes.status || 'healthy').toUpperCase()}${outcomeStr}${mosStr} (Run ID: ${runRes.run_id})${traceStr}`
          );
        }
        refreshActiveTest();
        fetchTests();
      } else {
        const err = await res.json().catch(() => ({ error: 'Execution failed' }));
        setExecuteNotice(`Execution error: ${err.error}`);
      }
    } catch (e: any) {
      setExecuteNotice(`Execution failure: ${e.message}`);
    } finally {
      setExecuting(false);
    }
  };

  const activeTest = tests.find((t) => t.test_id === selectedTestId) || tests[0];
  const latestMetrics = runs[0]?.raw_metrics;
  const phaseMs = (key: string) => {
    const value = latestMetrics?.[key];
    return formatMs(typeof value === 'number' && value > 0 ? value : null);
  };

  return (
    <div className="synthetics-page">
      <div className="page-header">
        <div>
          <p className="eyebrow">Authoritative Source Evidence</p>
          <h1>Synthetic Evidence History</h1>
          <p className="muted">
            Results from authoritative monitoring sources, with retained execution evidence and protocol timings.
          </p>
        </div>
        <div className="header-actions">
          <button
            className="btn btn-primary"
            onClick={() => navigate('synthetics', 'service-assurance')}
          >
            View source-owned results
          </button>
          <button
            className="btn btn-secondary"
            onClick={() => navigate('endpoints', 'path')}
          >
            Hop Path Visualization
          </button>
        </div>
      </div>

      {executeNotice && (
        <div className="sync-result-banner" role="status" style={{ marginBottom: '16px' }}>
          <p>{executeNotice}</p>
        </div>
      )}

      {loading ? (
        <div className="page-loading">
          <div className="spinner" />
          <p>Loading synthetic test definitions…</p>
        </div>
      ) : (
        <div className="synthetics-layout">
          {/* Test Selection Sidebar */}
          <aside className="tests-sidebar">
            <div className="sidebar-title-row" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
              <h3 style={{ margin: 0 }}>Configured Suite ({tests.length})</h3>
              <button className="link-button" onClick={fetchTests} style={{ fontSize: '11px' }}>Refresh</button>
            </div>
            <div className="tests-list">
              {tests.map((t) => {
                const isSelected = t.test_id === selectedTestId;
                return (
                  <button
                    type="button"
                    key={t.test_id}
                    aria-pressed={isSelected}
                    className={`test-selector-card ${isSelected ? 'selected' : ''}`}
                    onClick={() => navigate('synthetics', 'tests', t.test_id)}
                  >
                    <div className="card-top">
                      <strong>{t.name}</strong>
                      <span className={`status-badge status-${t.status || 'unknown'}`}>
                        {t.status || 'unknown'}
                      </span>
                    </div>
                    <div className="card-target">
                      <code>{t.target}</code>
                    </div>
                    <div className="card-metrics">
                      <span>{formatMs(t.latest_latency_ms)}</span>
                      <small>{t.protocol} · {t.test_type.toUpperCase()}</small>
                    </div>
                  </button>
                );
              })}
            </div>
          </aside>

          {/* Test Detail & Results Chart */}
          <section className="test-results-panel" aria-label="Test details">
            {activeTest && (
              <>
                <div className="panel">
                  <div className="test-header-row">
                    <div>
                      <h2>{activeTest.name}</h2>
                      <p className="muted">
                        Target: <code>{activeTest.target}</code> · Protocol: {activeTest.protocol} · Interval: {activeTest.interval_seconds}s
                      </p>
                    </div>
                    <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                      <button
                        className="btn btn-primary"
                        onClick={handleExecuteNow}
                        disabled={executing || !activeTest?.enabled || activeTest.execution_owner !== "zabbix"}
                      >
                        {executing ? 'Submitting…' : 'Request Zabbix Run Now'}
                      </button>
                      <span className={`status-badge status-${activeTest.status || 'unknown'}`}>
                        {(activeTest.status || 'unknown').toUpperCase()}
                      </span>
                    </div>
                  </div>

                  {/* Benchmark Comparison */}
                  <div className="benchmark-row">
                    <div className="benchmark-stat">
                      <span>{activeTest.latest_latency_label || 'Probe duration'}</span>
                      <strong>
                        {formatMs(activeTest.latest_latency_ms)}
                      </strong>
                    </div>
                    <div className="benchmark-stat">
                      <span>Performance Objective</span>
                      <strong>{activeTest.target_objective_ms?.toFixed(1) || '—'} ms</strong>
                    </div>
                    <div className="benchmark-stat">
                      <span>Packet Loss</span>
                      <strong style={{ color: (activeTest.metrics?.loss_pct ?? 0) > 0 ? '#dc2626' : '#059669' }}>
                        {activeTest.latest_loss_pct == null ? 'Not measured' : activeTest.latest_loss_pct.toFixed(1) + '%'}
                      </strong>
                    </div>
                    <div className="benchmark-stat">
                      <span>Jitter</span>
                      <strong>{formatMs(activeTest.metrics?.jitter_ms)}</strong>
                    </div>
                  </div>

                  {/* Layered Telemetry: Avaya Voice Assurance or Standard Protocol Waterfall */}
                  {activeTest.test_type === 'voice' ? (
                    <div style={{ marginTop: '16px', paddingTop: '16px', borderTop: '1px solid var(--border-color, #e2e8f0)' }}>
                      {/* Voice Metrics Grid */}
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 130px), 1fr))', gap: '10px', marginBottom: '16px' }}>
                        <div style={{ background: '#fff', padding: '10px 14px', borderRadius: '6px', border: '1px solid #e2e8f0', boxShadow: '0 1px 2px rgba(0,0,0,0.03)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b', textTransform: 'uppercase', fontWeight: 600 }}>Call Outcome</div>
                          <strong style={{ fontSize: '14px', color: runs[0]?.raw_metrics?.call_outcome === 'ANSWERED' ? '#059669' : '#dc2626' }}>
                            {runs[0]?.raw_metrics?.call_outcome || 'Not measured'}
                          </strong>
                        </div>
                        <div style={{ background: '#fff', padding: '10px 14px', borderRadius: '6px', border: '1px solid #e2e8f0', boxShadow: '0 1px 2px rgba(0,0,0,0.03)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b', textTransform: 'uppercase', fontWeight: 600 }}>SIP Status</div>
                          <strong style={{ fontSize: '14px' }}>
                            {runs[0]?.raw_metrics?.sip_status_code ? `SIP ${runs[0].raw_metrics.sip_status_code}` : 'Not measured'}
                          </strong>
                        </div>
                        <div style={{ background: '#fff', padding: '10px 14px', borderRadius: '6px', border: '1px solid #e2e8f0', boxShadow: '0 1px 2px rgba(0,0,0,0.03)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b', textTransform: 'uppercase', fontWeight: 600 }}>Post-Dial Delay (PDD)</div>
                          <strong style={{ fontSize: '14px' }}>
                            {runs[0]?.raw_metrics?.post_dial_delay_ms != null ? `${runs[0].raw_metrics.post_dial_delay_ms.toFixed(1)} ms` : 'Not measured'}
                          </strong>
                        </div>
                        <div style={{ background: '#fff', padding: '10px 14px', borderRadius: '6px', border: '1px solid #e2e8f0', boxShadow: '0 1px 2px rgba(0,0,0,0.03)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b', textTransform: 'uppercase', fontWeight: 600 }}>Media Verification</div>
                          <strong style={{ fontSize: '13px', color: runs[0]?.raw_metrics?.media_verification_level === 'BIDIRECTIONAL' ? '#059669' : '#d97706' }}>
                            {runs[0]?.raw_metrics?.media_verification_level || 'Not measured'}
                          </strong>
                        </div>
                        <div style={{ background: '#fff', padding: '10px 14px', borderRadius: '6px', border: '1px solid #e2e8f0', boxShadow: '0 1px 2px rgba(0,0,0,0.03)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b', textTransform: 'uppercase', fontWeight: 600 }}>ITU-T G.107 MOS</div>
                          <strong style={{ fontSize: '14px', color: runs[0]?.raw_metrics?.estimated_mos ? (runs[0].raw_metrics.estimated_mos >= 4.0 ? '#059669' : '#dc2626') : '#64748b' }}>
                            {runs[0]?.raw_metrics?.estimated_mos != null ? `${runs[0].raw_metrics.estimated_mos} (${runs[0].raw_metrics.mos_rating || 'Good'})` : 'N/A (Strict Guard)'}
                          </strong>
                        </div>
                        <div style={{ background: '#fff', padding: '10px 14px', borderRadius: '6px', border: '1px solid #e2e8f0', boxShadow: '0 1px 2px rgba(0,0,0,0.03)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b', textTransform: 'uppercase', fontWeight: 600 }}>RTP Jitter / Loss</div>
                          <strong style={{ fontSize: '13px' }}>
                            {runs[0]?.raw_metrics?.jitter_ms != null ? `${runs[0].raw_metrics.jitter_ms.toFixed(1)}ms` : 'Not measured'} / {runs[0]?.raw_metrics?.packet_loss_pct != null ? `${runs[0].raw_metrics.packet_loss_pct}%` : 'Not measured'}
                          </strong>
                        </div>
                      </div>

                      {/* Grounded AI Fault Localization Card */}
                      <div style={{ background: runs[0]?.raw_metrics?.root_cause_domain === 'healthy' || !runs[0]?.raw_metrics ? '#f0fdf4' : '#fff1f2', border: `1px solid ${runs[0]?.raw_metrics?.root_cause_domain === 'healthy' || !runs[0]?.raw_metrics ? '#bbf7d0' : '#fecdd3'}`, borderRadius: '6px', padding: '14px', marginBottom: '16px' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                            <span style={{ fontSize: '14px' }}>🤖</span>
                            <span style={{ fontSize: '11px', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: runs[0]?.raw_metrics?.root_cause_domain === 'healthy' || !runs[0]?.raw_metrics ? '#166534' : '#991b1b' }}>
                              AI Multi-Factor Voice Fault Localization
                            </span>
                          </div>
                          <span style={{ fontSize: '11px', padding: '2px 8px', borderRadius: '4px', fontWeight: 600, background: runs[0]?.raw_metrics?.root_cause_domain === 'healthy' || !runs[0]?.raw_metrics ? '#dcfce7' : '#fee2e2', color: runs[0]?.raw_metrics?.root_cause_domain === 'healthy' || !runs[0]?.raw_metrics ? '#166534' : '#991b1b' }}>
                            DOMAIN: {(runs[0]?.raw_metrics?.root_cause_domain || 'Unknown').toUpperCase()}
                          </span>
                        </div>
                        <div style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-muted)', marginBottom: '6px' }}>
                          Was the failure caused by SIP signaling, call routing, endpoint availability, the underlying network, a carrier trunk, or the media path—and what evidence proves it?
                        </div>
                        <p style={{ fontSize: '12px', color: 'var(--text-primary)', lineHeight: 1.5, margin: '0 0 10px 0' }}>
                          {runs[0]?.raw_metrics?.diagnostic_verdict || 'No diagnostic verdict recorded.'}
                        </p>

                        {/* Evidence Checklist Table */}
                        {runs[0]?.raw_metrics?.evidence_checklist && runs[0].raw_metrics.evidence_checklist.length > 0 && (
                          <div style={{ marginTop: '10px' }}>
                            <div style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-muted)', marginBottom: '4px' }}>Grounded Telemetry Evidence Checklist:</div>
                            <table style={{ width: '100%', fontSize: '11px', borderCollapse: 'collapse', background: 'var(--panel-surface)', borderRadius: '4px', overflow: 'hidden', border: '1px solid var(--border-light)' }}>
                              <thead>
                                <tr style={{ background: 'var(--light-slate)', borderBottom: '1px solid var(--border-light)', textAlign: 'left' }}>
                                  <th style={{ padding: '4px 8px', color: 'var(--text-muted)' }}>Layer</th>
                                  <th style={{ padding: '4px 8px', color: 'var(--text-muted)' }}>Observed Metric</th>
                                  <th style={{ padding: '4px 8px', color: 'var(--text-muted)' }}>Measured Value</th>
                                  <th style={{ padding: '4px 8px', color: 'var(--text-muted)' }}>Threshold</th>
                                  <th style={{ padding: '4px 8px', color: 'var(--text-muted)' }}>Finding</th>
                                </tr>
                              </thead>
                              <tbody>
                                {runs[0].raw_metrics.evidence_checklist.map((e: any, idx: number) => (
                                  <tr key={idx} style={{ borderBottom: '1px solid var(--border-light)' }}>
                                    <td style={{ padding: '4px 8px', fontWeight: 500, color: 'var(--text-primary)' }}>{e.layer}</td>
                                    <td style={{ padding: '4px 8px', color: 'var(--text-muted)' }}>{e.metric}</td>
                                    <td style={{ padding: '4px 8px' }}><code>{e.value}</code></td>
                                    <td style={{ padding: '4px 8px', color: 'var(--text-muted)' }}>{e.threshold}</td>
                                    <td style={{ padding: '4px 8px' }}>
                                      <span style={{ color: e.finding === 'NORMAL' || e.finding === 'EXCELLENT' ? '#059669' : '#dc2626', fontWeight: 600 }}>
                                        {e.finding}
                                      </span>
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}

                        {/* Remediation Points */}
                        {runs[0]?.raw_metrics?.remediation_recommendations && runs[0].raw_metrics.remediation_recommendations.length > 0 && (
                          <div style={{ marginTop: '8px', fontSize: '11px', color: 'var(--text-muted)' }}>
                            <strong style={{ color: 'var(--text-primary)' }}>Operational Recommendations:</strong>
                            <ul style={{ margin: '4px 0 0 16px', padding: 0 }}>
                              {runs[0].raw_metrics.remediation_recommendations.map((rem: string, idx: number) => (
                                <li key={idx}>{rem}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>

                      {/* Three-Column Avaya Telemetry Breakdown */}
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 240px), 1fr))', gap: '12px', marginBottom: '16px' }}>
                        {/* 1. Underlying Network Hops */}
                        <div style={{ background: '#f8fafc', padding: '10px 12px', borderRadius: '6px', border: '1px solid #e2e8f0' }}>
                          <div style={{ fontSize: '11px', fontWeight: 600, color: '#475569', marginBottom: '6px' }}>
                            Underlying L3 Network Path Hops
                          </div>
                          <div style={{ fontSize: '11px' }}>
                            {(runs[0]?.raw_metrics?.network_hops || []).map((h: any, idx: number) => (
                              <div key={idx} style={{ display: 'flex', justifyContent: 'space-between', padding: '3px 0', borderBottom: idx < 2 ? '1px solid #f1f5f9' : 'none' }}>
                                <span>{h.position}. <code>{h.ip}</code></span>
                                <span>{formatMs(h.rtt_ms)} · <span style={{ color: h.loss_pct > 0 ? '#dc2626' : '#059669' }}>{h.loss_pct}% loss</span></span>
                              </div>
                            ))}
                          </div>
                        </div>

                        {/* 2. Avaya Zabbix Hardware Health */}
                        <div style={{ background: '#f8fafc', padding: '10px 12px', borderRadius: '6px', border: '1px solid #e2e8f0' }}>
                          <div style={{ fontSize: '11px', fontWeight: 600, color: '#475569', marginBottom: '6px' }}>
                            Avaya Infrastructure & Carrier (Zabbix)
                          </div>
                          <div style={{ fontSize: '11px', lineHeight: 1.6 }}>
                            <div><strong>SBCE (192.0.2.22):</strong> {latestMetrics?.infrastructure?.sbce?.active_sessions ?? '—'} sessions · License {latestMetrics?.infrastructure?.sbce?.license_utilization_pct ?? '—'}% · CPU {latestMetrics?.infrastructure?.sbce?.cpu_utilization_pct ?? '—'}%</div>
                            <div><strong>G450 Gateway (192.0.2.70):</strong> {latestMetrics?.infrastructure?.g450_media_gateway?.dsp_active_channels ?? '—'} DSP channels · Utilization {latestMetrics?.infrastructure?.g450_media_gateway?.dsp_utilization_pct ?? '—'}%</div>
                            <div>
                              <strong>Safaricom SIP:</strong>{' '}
                              <span style={{ color: runs[0]?.raw_metrics?.infrastructure?.communication_manager?.signaling_groups?.Trunk_Grp_1_Safaricom_SIP === 'OUT_OF_SERVICE' ? '#dc2626' : '#059669', fontWeight: 600 }}>
                                {runs[0]?.raw_metrics?.infrastructure?.communication_manager?.signaling_groups?.Trunk_Grp_1_Safaricom_SIP ?? 'Not measured'}
                              </span>
                            </div>
                          </div>
                        </div>

                        {/* 3. SIP Call-Flow Ladder */}
                        <div style={{ background: '#f8fafc', padding: '10px 12px', borderRadius: '6px', border: '1px solid #e2e8f0' }}>
                          <div style={{ fontSize: '11px', fontWeight: 600, color: '#475569', marginBottom: '6px' }}>
                            SIP Call-Flow Ladder Hops
                          </div>
                          <div style={{ fontSize: '11px', maxHeight: '110px', overflowY: 'auto' }}>
                            {(runs[0]?.raw_metrics?.ladder_hops || []).map((hop: any, idx: number) => (
                              <div key={idx} style={{ padding: '2px 0', borderBottom: '1px solid #f1f5f9', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                <span style={{ color: '#2563eb', fontWeight: 500 }}>{hop.message_label}</span> <span style={{ color: '#94a3b8' }}>({hop.source_node} → {hop.target_node})</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      </div>

                      {/* Tempo Distributed Trace Quick-Link */}
                      {runs[0]?.trace_id && (
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', background: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: '6px', padding: '8px 14px' }}>
                          <div style={{ fontSize: '12px', color: '#1e40af' }}>
                            ⚡ <strong>Grafana-Tempo Distributed Trace Available:</strong> Source trace evidence for this run.
                          </div>
                          <AuthenticatedTraceButton traceId={runs[0].trace_id}>
                            Inspect Trace in Tempo ({runs[0].trace_id.slice(0, 8)}…)
                          </AuthenticatedTraceButton>
                        </div>
                      )}
                    </div>
                  ) : (
                    /* Standard Layered Application Assurance & Timing Waterfall */
                    <div style={{ marginTop: '16px', paddingTop: '12px', borderTop: '1px solid var(--border-color, #e2e8f0)' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                        <span style={{ fontSize: '11px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.05em', color: '#64748b' }}>
                          Layered Phase Timings & Protocol Telemetry
                        </span>
                        <span className="status-badge status-healthy" style={{ fontSize: '10px' }}>
                          Agent: {runs[0]?.agent_id || 'Not measured'}
                        </span>
                      </div>

                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 110px), 1fr))', gap: '8px' }}>
                        <div style={{ background: 'var(--bg-subtle, #f8fafc)', padding: '8px 12px', borderRadius: '4px', border: '1px solid var(--border-color, #e2e8f0)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b' }}>DNS Lookup</div>
                          <strong style={{ fontSize: '13px' }}>
                            {phaseMs('dns_lookup_ms')}
                          </strong>
                        </div>
                        <div style={{ background: 'var(--bg-subtle, #f8fafc)', padding: '8px 12px', borderRadius: '4px', border: '1px solid var(--border-color, #e2e8f0)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b' }}>TCP Connect</div>
                          <strong style={{ fontSize: '13px' }}>
                            {phaseMs('tcp_connect_ms')}
                          </strong>
                        </div>
                        <div style={{ background: 'var(--bg-subtle, #f8fafc)', padding: '8px 12px', borderRadius: '4px', border: '1px solid var(--border-color, #e2e8f0)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b' }}>TLS Handshake</div>
                          <strong style={{ fontSize: '13px' }}>
                            {phaseMs('tls_handshake_ms')}
                          </strong>
                        </div>
                        <div style={{ background: 'var(--bg-subtle, #f8fafc)', padding: '8px 12px', borderRadius: '4px', border: '1px solid var(--border-color, #e2e8f0)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b' }}>TTFB</div>
                          <strong style={{ fontSize: '13px' }}>
                            {phaseMs('ttfb_ms')}
                          </strong>
                        </div>
                        <div style={{ background: 'var(--bg-subtle, #f8fafc)', padding: '8px 12px', borderRadius: '4px', border: '1px solid var(--border-color, #e2e8f0)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b' }}>Transfer</div>
                          <strong style={{ fontSize: '13px' }}>
                            {phaseMs('transfer_ms')}
                          </strong>
                        </div>
                        <div style={{ background: 'var(--bg-subtle, #f8fafc)', padding: '8px 12px', borderRadius: '4px', border: '1px solid var(--border-color, #e2e8f0)' }}>
                          <div style={{ fontSize: '10px', color: '#64748b' }}>{runs[0]?.latency_label || 'Probe duration'}</div>
                          <strong style={{ fontSize: '13px', color: 'var(--color-primary, #2563eb)' }}>
                            {formatMs(runs[0]?.latency_ms)}
                          </strong>
                        </div>
                      </div>

                      {runs[0]?.raw_metrics?.resolved_ips && runs[0].raw_metrics.resolved_ips.length > 0 && (
                        <div style={{ marginTop: '8px', fontSize: '11px', color: '#475569' }}>
                          <strong>Resolved IP Addresses:</strong> {runs[0].raw_metrics.resolved_ips.join(', ')}
                          {runs[0].raw_metrics.dnssec_valid && (
                            <span style={{ marginLeft: '12px', color: '#059669', fontWeight: 600 }}>✓ DNSSEC Validated</span>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Time-Series Results Chart Table */}
                <div className="panel">
                  <div className="panel-header">
                    <h3>Measured Duration History ({results.length} Samples)</h3>
                    <span className="muted">Continuous execution timeline</span>
                  </div>

                  {results.some((result) => result.latency_ms != null) ? (
                    <div className="chart-preview-bars">
                      {results.filter((r) => r.latency_ms != null).map((r, i) => {
                        const maxLat = Math.max(...results.map((x) => x.latency_ms ?? 0), 100);
                        const heightPct = Math.max(10, Math.min(100, ((r.latency_ms ?? 0) / maxLat) * 100));
                        const isLoss = (r.loss_pct ?? 0) > 0;
                        return (
                          <div
                            key={i}
                            className={`chart-bar ${isLoss ? 'bar-degraded' : 'bar-normal'}`}
                            style={{ height: `${heightPct}%` }}
                            title={`${new Date(r.timestamp * 1000).toLocaleTimeString()} - ${r.latency_label || 'Duration'}: ${formatMs(r.latency_ms)}`}
                          />
                        );
                      })}
                    </div>
                  ) : (
                    <p className="empty">No source measurements recorded. Configure an external monitoring item to collect evidence.</p>
                  )}

                  {/* Historical Runs Table */}
                  <div style={{ marginTop: '1.5rem' }}>
                    <div className="panel-header">
                      <h4>Verified Execution History</h4>
                      <span className="muted">{runs.length} recorded runs</span>
                    </div>
                    <div className="responsive-table" role="region" aria-label="Synthetic execution history" tabIndex={0}>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Run ID</th>
                            <th>Executed At</th>
                            <th>Measured duration</th>
                            <th>Packet Loss</th>
                            <th>HTTP Status</th>
                            <th>Execution State</th>
                            <th>Distributed Trace</th>
                          </tr>
                        </thead>
                        <tbody>
                          {runs.length > 0 ? (
                            runs.map((r) => (
                              <tr key={r.run_id}>
                                <td><code>{r.run_id}</code></td>
                                <td>{new Date(r.scheduled_at * 1000).toLocaleTimeString()}</td>
                                <td
                                  onClick={() => inspectRun(r)}
                                  style={{ cursor: 'pointer' }}
                                  title="Click to inspect raw evidence and sample distribution"
                                >
                                  <strong style={{ color: '#2563eb' }}>
                                    {r.latency_label || 'Duration'} · {formatMs(r.latency_ms)}
                                  </strong>
                                  <span style={{ fontSize: '10px', color: '#64748b', marginLeft: '4px' }}>🔍</span>
                                </td>
                                <td>
                                  <span style={{ color: (r.packet_loss_pct ?? 0) > 0 ? '#dc2626' : '#059669' }}>
                                    {r.packet_loss_pct == null ? 'Not measured' : r.packet_loss_pct.toFixed(1) + '%'}
                                  </span>
                                </td>
                                <td>{r.http_status ? <code>HTTP {r.http_status}</code> : '—'}</td>
                                <td>
                                  <span className={`status-badge status-${r.status || (r.state === 'succeeded' ? 'healthy' : 'warning')}`}>
                                    {r.status || r.state}
                                  </span>
                                </td>
                                <td>
                                  {r.trace_id ? (
                                    <AuthenticatedTraceButton traceId={r.trace_id}>
                                      <span>⚡</span>
                                      <code>{r.trace_id.slice(0, 8)}…</code>
                                    </AuthenticatedTraceButton>
                                  ) : (
                                    <span style={{ color: '#94a3b8', fontSize: '11px' }}>None</span>
                                  )}
                                </td>
                              </tr>
                            ))
                          ) : (
                            <tr>
                              <td colSpan={7} className="empty-table-cell">
                                Click "Execute Test Now" to initiate the first genuine probe.
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>
              </>
            )}
          </section>
        </div>
      )}

      <EvidenceInspectorModal
        isOpen={isInspectorOpen}
        onClose={() => setIsInspectorOpen(false)}
        evidence={inspectorEvidence}
      />
    </div>
  );
};
