import { AuthenticatedTraceButton } from '../components/AuthenticatedTraceButton';
import React, { useState, useEffect } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { IncidentDossier, FaultLocalizationRun } from '../types';

export const IncidentDetailPage: React.FC<{ incidentId: string }> = ({ incidentId }) => {
  const { tenant, authHeader, navigate, triggerAiInvestigation } = useInvestigation();
  const [dossier, setDossier] = useState<IncidentDossier | null>(null);
  const [faultRun, setFaultRun] = useState<FaultLocalizationRun | null>(null);
  const [isLocalizing, setIsLocalizing] = useState(false);
  const [localizationMessage, setLocalizationMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setFaultRun(null);
    Promise.all([
      fetch(`/api/v1/incidents/${encodeURIComponent(incidentId)}`, { headers: authHeader })
        .then(async (res) => (res.ok ? res.json() : null)),
      fetch(`/api/v1/fault-localization/runs?limit=5&incident_id=${encodeURIComponent(incidentId)}`, { headers: authHeader })
        .then(async (res) => (res.ok ? res.json() : null)),
    ])
      .then(([incData, runsData]) => {
        if (!incData) throw new Error('Incident dossier unavailable');
        setDossier(incData);
        if (runsData?.runs && runsData.runs.length > 0) {
          // If run matches this incident, set it
          const matching = runsData.runs.find((r: any) => r.incident_id === incidentId);
          if (matching) setFaultRun(matching);
        }
        setError(null);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [incidentId, tenant, authHeader]);

  const handleRunFaultLocalization = async () => {
    setIsLocalizing(true);
    setLocalizationMessage(null);
    try {
      const res = await fetch('/api/v1/fault-localization/analyze', {
        method: 'POST',
        headers: { ...authHeader, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          incident_id: incidentId,
        }),
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.error || 'Fault localization analysis failed');
      }

      const runData = await res.json();
      setFaultRun(runData);
      setLocalizationMessage('Multi-path fault localization analysis completed successfully.');
    } catch (err: any) {
      setLocalizationMessage(`Fault localization error: ${err.message}`);
    } finally {
      setIsLocalizing(false);
    }
  };

  if (loading) {
    return (
      <div className="page-loading">
        <div className="spinner" />
        <p>Retrieving incident dossier and telemetry observations…</p>
      </div>
    );
  }

  if (error || !dossier) {
    return (
      <div className="page-error">
        <h2>Incident Not Found</h2>
        <p>{error || 'Requested incident record does not exist in the database.'}</p>
        <button className="btn btn-secondary" onClick={() => navigate('events', 'incidents')}>
          Return to Incidents
        </button>
      </div>
    );
  }

  const inc = dossier.incident;

  return (
    <div className="incident-detail-page">
      <div className="detail-header">
        <div className="breadcrumb">
          <button className="link-button" onClick={() => navigate('events', 'incidents')}>
            ← Incidents
          </button>
          <span>/</span>
          <span>{inc.incident_id}</span>
        </div>
        <div className="detail-title-row">
          <div>
            <h1>{inc.title}</h1>
            <div className="badges-row" style={{ marginTop: '0.5rem' }}>
              <span className={`severity-badge sev-${inc.severity}`}>SEV-{inc.severity}</span>
              <span className="domain-pill">{inc.suspected_domain.toUpperCase()}</span>
              <span className={`status-badge status-${inc.state === 'resolved' ? 'healthy' : 'warning'}`}>
                {inc.state.toUpperCase()}
              </span>
              <span className="confidence-pill" style={{ textTransform: 'capitalize' }}>
                Evidence: {inc.evidence_category ? inc.evidence_category.replace(/_/g, ' ') : (inc.confidence >= 0.85 ? 'Supported Inference' : 'Candidate Hypothesis')} ({Math.round(inc.confidence * 100)}%)
              </span>
            </div>
          </div>
          <div className="header-actions">
            <button
              className="btn btn-secondary"
              onClick={handleRunFaultLocalization}
              disabled={isLocalizing}
            >
              {isLocalizing ? 'Analyzing Paths…' : '🎯 Multi-Path Fault Localization'}
            </button>
            <button
              className="btn btn-primary"
              onClick={() => triggerAiInvestigation({ id: inc.incident_id, type: 'incident' })}
            >
              ✨ Run AI Root-Cause Audit
            </button>
          </div>
        </div>
      </div>

      {localizationMessage && (
        <div style={{ padding: '0.75rem', background: '#eff6ff', border: '1px solid #bfdbfe', color: '#1e40af', borderRadius: 4, marginBottom: '1rem' }}>
          {localizationMessage}
        </div>
      )}

      {/* Dossier Summary Cards */}
      <div className="detail-cards-grid">
        <div className="panel">
          <h3>Incident Overview & Impact</h3>
          <dl className="property-list">
            <dt>Suspected entity</dt>
            <dd>
              <strong><code>{inc.root_cause_entity_id || 'Under investigation'}</code></strong>
              {inc.root_cause_entity_id && (
                <button
                  className="link-button"
                  style={{ marginLeft: '0.5rem' }}
                  onClick={() => navigate('devices', 'inventory', inc.root_cause_entity_id!)}
                >
                  Inspect Device
                </button>
              )}
            </dd>

            <dt>Evidence</dt>
            <dd><a href="#incident-evidence">View telemetry and triggers</a></dd>

            <dt>Affected Endpoints</dt>
            <dd><strong>{inc.affected_endpoints.length} endpoints</strong></dd>

            <dt>Affected Infrastructure</dt>
            <dd><strong>{inc.affected_infrastructure.length} network nodes</strong></dd>

            <dt>Opened Time</dt>
            <dd>{new Date(inc.opened_at * 1000).toLocaleString()}</dd>

            <dt>Last Correlation</dt>
            <dd>{new Date(inc.updated_at * 1000).toLocaleString()}</dd>

            <dt>Distributed Trace</dt>
            <dd>
              {inc.trace_id ? (
                <AuthenticatedTraceButton traceId={inc.trace_id}>
                  <span>⚡</span>
                  <code>{inc.trace_id}</code>
                </AuthenticatedTraceButton>
              ) : (
                <span className="muted" style={{ fontStyle: 'italic' }}>No distributed trace recorded</span>
              )}
            </dd>

            {inc.resolved_at && (
              <>
                <dt>Resolved Time</dt>
                <dd>{new Date(inc.resolved_at * 1000).toLocaleString()}</dd>
              </>
            )}
          </dl>
        </div>

        <div className="panel">
          <h3>Evidence Summary</h3>
          <p className="summary-quote">{inc.evidence_summary}</p>
        </div>
      </div>

      {/* Evidence-Based Fault Localization Engine (Cloud-Network-Monitor model) */}
      <section className="panel" style={{ marginTop: '1.5rem' }}>
        <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <h3>Evidence-Based Fault Localization (Cloud-Network-Monitor Model)</h3>
            <span className="muted">Multi-path incidence matrix correlation, healthy counter-evidence exoneration, and ambiguity preservation</span>
          </div>
          <button
            className="btn btn-secondary"
            onClick={handleRunFaultLocalization}
            disabled={isLocalizing}
            style={{ fontSize: '0.85rem' }}
          >
            {isLocalizing ? 'Analyzing Paths…' : '🔄 Refresh Path Localization'}
          </button>
        </div>

        {faultRun ? (
          <div style={{ marginTop: '1rem' }}>
            {/* KPI Cards */}
            <div className="overview-kpi-grid" style={{ marginBottom: '1.5rem' }}>
              <div className="kpi-card">
                <div className="kpi-label">Localization Outcome</div>
                <div className="kpi-value" style={{ fontSize: '1.1rem' }}>
                  <span className={`status-badge ${faultRun.classification === 'nominal_healthy' ? 'status-healthy' : (faultRun.classification === 'dual_hypothesis_ambiguity' ? 'status-warning' : 'status-critical')}`}>
                    {faultRun.classification.replace(/_/g, ' ').toUpperCase()}
                  </span>
                </div>
                <div className="kpi-subtext">Engine Classification</div>
              </div>

              <div className="kpi-card">
                <div className="kpi-label">Measured Paths</div>
                <div className="kpi-value">{faultRun.total_paths}</div>
                <div className="kpi-subtext">Probes Traversed Across Network</div>
              </div>

              <div className="kpi-card">
                <div className="kpi-label">Degraded Paths</div>
                <div className="kpi-value" style={{ color: faultRun.degraded_paths > 0 ? '#dc2626' : '#059669' }}>
                  {faultRun.degraded_paths}
                </div>
                <div className="kpi-subtext">Failing Latency / Loss / Status</div>
              </div>

              <div className="kpi-card">
                <div className="kpi-label">Exonerating Paths</div>
                <div className="kpi-value" style={{ color: '#059669' }}>
                  {faultRun.healthy_paths}
                </div>
                <div className="kpi-subtext">Healthy Counter-Evidence Probes</div>
              </div>
            </div>

            {/* Strict Uncertainty Note Banner if present */}
            {faultRun.uncertainty_note && (
              <div style={{ padding: '0.85rem 1rem', background: '#fffbeb', border: '1px solid #fde68a', color: '#92400e', borderRadius: 6, marginBottom: '1.5rem', display: 'flex', gap: '0.5rem', alignItems: 'flex-start' }}>
                <span style={{ fontSize: '1.2rem', lineHeight: '1' }}>⚠️</span>
                <div>
                  <strong>Strict Uncertainty & Equivalence-Class Notice:</strong>
                  <p style={{ margin: '0.25rem 0 0 0', fontSize: '0.88rem' }}>{faultRun.uncertainty_note}</p>
                </div>
              </div>
            )}

            {/* Candidate Hypotheses Table */}
            <div className="table-card">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Rank</th>
                    <th>Candidate Segment</th>
                    <th>Segment Type</th>
                    <th>Endpoints / Scope</th>
                    <th>Suspicion Score</th>
                    <th>Exoneration Score</th>
                    <th>Net Score</th>
                    <th>Classification</th>
                    <th>Equivalence Ambiguity</th>
                  </tr>
                </thead>
                <tbody>
                  {faultRun.candidate_segments.length > 0 ? (
                    faultRun.candidate_segments.map((cand, idx) => (
                      <tr key={cand.segment_id}>
                        <td><strong>#{idx + 1}</strong></td>
                        <td>
                          <strong>{cand.name}</strong>
                          <div style={{ fontSize: '0.75rem', color: '#64748b' }}>{cand.segment_id}</div>
                        </td>
                        <td>
                          <span className="badge badge-secondary">{cand.segment_type}</span>
                        </td>
                        <td>
                          <code>{cand.source_node}</code> ↔ <code>{cand.target_node}</code>
                        </td>
                        <td>
                          <span style={{ color: '#dc2626', fontWeight: 600 }}>{(cand.suspicion_score ?? 0).toFixed(2)}</span>
                          <div style={{ fontSize: '0.7rem', color: '#64748b' }}>{cand.supporting_failing_paths?.length ?? 0} failing paths</div>
                        </td>
                        <td>
                          <span style={{ color: '#059669', fontWeight: 600 }}>{(cand.exoneration_score ?? 0).toFixed(2)}</span>
                          <div style={{ fontSize: '0.7rem', color: '#64748b' }}>{cand.contradicting_healthy_paths?.length ?? 0} healthy paths</div>
                        </td>
                        <td>
                          <strong>{(cand.net_rank_score ?? 0).toFixed(2)}</strong>
                        </td>
                        <td>
                          <span className={`status-badge ${cand.classification === 'observed' ? 'status-critical' : (cand.classification === 'candidate_hypothesis' ? 'status-warning' : 'status-healthy')}`}>
                            {cand.classification.toUpperCase()}
                          </span>
                        </td>
                        <td>
                          {cand.is_indistinguishable ? (
                            <span className="badge badge-warning">Tied Equivalence Class</span>
                          ) : (
                            <span className="badge badge-neutral">Differentiated</span>
                          )}
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={9} className="empty-table-cell">
                        No candidate fault segments identified. All measured paths nominal.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            <div style={{ marginTop: '1rem', padding: '0.75rem', background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 4 }}>
              <strong>Evidence Summary:</strong>
              <p style={{ margin: '0.25rem 0 0 0', fontSize: '0.88rem', color: '#334155' }}>{faultRun.evidence_summary}</p>
            </div>
          </div>
        ) : (
          <div style={{ textAlign: 'center', padding: '2rem', color: '#64748b' }}>
            <p>No multi-path fault localization analysis has been run for this incident yet.</p>
            <button className="btn btn-primary" onClick={handleRunFaultLocalization} disabled={isLocalizing}>
              {isLocalizing ? 'Analyzing Paths…' : 'Run Multi-Path Fault Localization Analysis'}
            </button>
          </div>
        )}
      </section>

      {/* Event Timeline */}
      <section className="panel">
        <div className="panel-header">
          <h3>Incident Lifecycle Timeline</h3>
          <span className="muted">{dossier.timeline.length} recorded lifecycle transitions</span>
        </div>
        <div className="timeline-container">
          {dossier.timeline.map((item) => (
            <div key={item.event_id} className="timeline-item">
              <div className="timeline-bullet" />
              <div className="timeline-content">
                <div className="timeline-time">
                  {new Date(item.event_time * 1000).toLocaleTimeString()}
                </div>
                <strong>{item.description}</strong>
                <small className="muted">{item.event_type}</small>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Correlated Observations Table */}
      <section className="panel" id="incident-evidence">
        <div className="panel-header">
          <h3>Telemetry & Trigger Observations</h3>
          <span className="muted">{dossier.observations.length} correlated evidence records</span>
        </div>
        <table className="data-table">
          <thead>
            <tr>
              <th>Entity</th>
              <th>Source</th>
              <th>Observation Title</th>
              <th>Severity</th>
              <th>Time</th>
            </tr>
          </thead>
          <tbody>
            {dossier.observations.map((obs) => (
              <tr key={obs.observation_id}>
                <td><code>{obs.entity_id}</code></td>
                <td><span className="badge badge-neutral">{obs.source}</span></td>
                <td><strong>{obs.title}</strong></td>
                <td>
                  <span className={`severity-badge sev-${obs.severity}`}>
                    {obs.severity}
                  </span>
                </td>
                <td>{new Date(obs.observed_at * 1000).toLocaleTimeString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
};
