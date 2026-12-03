import React, { useState, useEffect } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { AIDiagnosticReport } from '../types';

export const AIAssistantDrawer: React.FC = () => {
  const { aiDrawerOpen, setAiDrawerOpen, aiTarget, authHeader } = useInvestigation();
  const [loading, setLoading] = useState(false);
  const [report, setReport] = useState<AIDiagnosticReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!aiDrawerOpen || !aiTarget) return;

    setLoading(true);
    setError(null);

    const payload =
      aiTarget.type === 'incident'
        ? { incident_id: aiTarget.id }
        : { entity_id: aiTarget.id, entity_type: aiTarget.type };

    fetch('/api/v1/ai/investigate', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...authHeader,
      },
      body: JSON.stringify(payload),
    })
      .then(async (res) => {
        if (!res.ok) {
          const err = await res.json().catch(() => ({ error: `Failed (${res.status})` }));
          throw new Error(err.error || `HTTP error ${res.status}`);
        }
        return res.json();
      })
      .then((data: AIDiagnosticReport) => {
        setReport(data);
      })
      .catch((err) => {
        setError(err.message);
      })
      .finally(() => {
        setLoading(false);
      });
  }, [aiDrawerOpen, aiTarget, authHeader]);

  if (!aiDrawerOpen) return null;

  return (
    <div className="ai-drawer-overlay" onClick={() => setAiDrawerOpen(false)}>
      <aside className="ai-drawer" onClick={(e) => e.stopPropagation()} aria-label="AI Diagnostics Panel">
        <div className="drawer-header">
          <div className="drawer-title">
            <span className="sparkle-icon">✨</span>
            <div>
              <h3>AI Diagnostic Assistant</h3>
              <small>Grounded Root-Cause Reasoning</small>
            </div>
          </div>
          <button
            className="drawer-close-btn"
            onClick={() => setAiDrawerOpen(false)}
            aria-label="Close AI Assistant"
          >
            ✕
          </button>
        </div>

        <div className="drawer-body">
          {aiTarget && (
            <div className="investigation-target-card">
              <span className="target-label">Target Entity</span>
              <strong>{aiTarget.id}</strong>
              <span className="target-type">Type: {aiTarget.type}</span>
            </div>
          )}

          {loading && (
            <div className="ai-loading-state">
              <div className="spinner" />
              <p>Correlating multi-layer telemetry, topology adjacencies, and diagnostic logs…</p>
            </div>
          )}

          {error && (
            <div className="ai-error-banner" role="alert">
              <strong>Investigation Notice</strong>
              <p>{error}</p>
            </div>
          )}

          {report && !loading && (
            <div className="ai-report-content">
              {/* Primary Diagnostic Hypothesis */}
              <div className="hypothesis-banner">
                <div className="hypothesis-header">
                  <span className="domain-pill">{report.top_hypothesis.fault_domain.toUpperCase()}</span>
                  <span className="confidence-pill">
                    {Math.round(report.top_hypothesis.confidence * 100)}% Confidence
                  </span>
                </div>
                <h4>{report.top_hypothesis.reasoning}</h4>
                {report.top_hypothesis.root_cause_entity && (
                  <p className="root-cause-mention">
                    Localized Root Cause: <strong>{report.top_hypothesis.root_cause_entity}</strong>
                  </p>
                )}
              </div>

              {/* Full Explanation */}
              <div className="report-section">
                <h5>Executive Diagnostic Summary</h5>
                <p className="explanation-text">{report.explanation}</p>
              </div>

              {/* Evidence Citations */}
              <div className="report-section">
                <h5>Evidence Citations ({report.evidence_citations.length})</h5>
                <div className="citations-list">
                  {report.evidence_citations.map((c, i) => (
                    <div key={i} className="citation-item">
                      <div className="citation-layer">{c.layer}</div>
                      <strong>{c.finding}</strong>
                      {c.details && <p className="citation-details">{c.details}</p>}
                    </div>
                  ))}
                </div>
              </div>

              {/* Uncertainty Disclosures */}
              {report.uncertainty_notes.length > 0 && (
                <div className="report-section uncertainty-section">
                  <h5>Uncertainty & Monitoring Limitations</h5>
                  <ul>
                    {report.uncertainty_notes.map((note, i) => (
                      <li key={i}>{note}</li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Recommended Operator Verification Checks */}
              {report.recommended_checks.length > 0 && (
                <div className="report-section">
                  <h5>Recommended Verification Checks</h5>
                  <ol className="checks-list">
                    {report.recommended_checks.map((chk, i) => (
                      <li key={i}>{chk}</li>
                    ))}
                  </ol>
                </div>
              )}

              <div className="report-audit-note">
                <small>
                  Read-only analysis generated at {new Date(report.timestamp * 1000).toLocaleTimeString()}.
                  Zero operational configuration was altered during this investigation.
                </small>
              </div>
            </div>
          )}
        </div>
      </aside>
    </div>
  );
};
