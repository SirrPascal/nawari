import React, { useState, useEffect } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { PersistentIncident } from '../types';

export const IncidentListPage: React.FC = () => {
  const { tenant, authHeader, navigate, triggerAiInvestigation } = useInvestigation();
  const [incidents, setIncidents] = useState<PersistentIncident[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [stateFilter, setStateFilter] = useState('');

  useEffect(() => {
    setLoading(true);
    const params = new URLSearchParams({ limit: '50' });
    if (stateFilter) params.set('state', stateFilter);

    fetch(`/api/v1/incidents?${params.toString()}`, { headers: authHeader })
      .then(async (res) => {
        if (!res.ok) throw new Error(`Incidents fetch failed (${res.status})`);
        return res.json();
      })
      .then((data) => {
        setIncidents(data.incidents || []);
        setError(null);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [tenant, stateFilter, authHeader]);

  return (
    <div className="incident-list-page">
      <div className="page-header">
        <div>
          <p className="eyebrow">Event Detection & Root Cause Analysis</p>
          <h1>Correlated Incidents & Anomalies</h1>
          <p className="muted">
            Continuous multi-layer alert clustering across network topology, endpoint reachability, and infrastructure metrics.
          </p>
        </div>
      </div>

      <div className="table-toolbar">
        <div className="toolbar-filters">
          <select
            className="topbar-select"
            value={stateFilter}
            onChange={(e) => setStateFilter(e.target.value)}
          >
            <option value="">All Incident States</option>
            <option value="investigating">Investigating (Open)</option>
            <option value="mitigated">Mitigated</option>
            <option value="resolved">Resolved</option>
          </select>
        </div>
      </div>

      {loading && (
        <div className="page-loading">
          <div className="spinner" />
          <p>Correlating active incidents…</p>
        </div>
      )}

      {error && (
        <div className="page-error" role="alert">
          <p>{error}</p>
        </div>
      )}

      {!loading && !error && (
        <div className="incidents-container">
          {incidents.length > 0 ? (
            incidents.map((inc) => (
              <div
                key={inc.incident_id}
                className="incident-card"
                onClick={() => navigate('events', 'incidents', inc.incident_id)}
              >
                <div className="incident-card-header">
                  <div className="badges-row">
                    <span className={`severity-badge sev-${inc.severity}`}>
                      SEV-{inc.severity}
                    </span>
                    <span className="domain-pill">{inc.suspected_domain.toUpperCase()}</span>
                    <span className={`status-badge status-${inc.state === 'resolved' ? 'healthy' : 'warning'}`}>
                      {inc.state}
                    </span>
                  </div>
                  <span className="confidence-label">
                    {Math.round(inc.confidence * 100)}% Confidence
                  </span>
                </div>

                <h3 className="incident-card-title">{inc.title}</h3>
                <p className="incident-card-summary">{inc.evidence_summary}</p>

                <div className="incident-card-meta">
                  <span>Root Cause: <strong><code>{inc.root_cause_entity_id || 'Investigating'}</code></strong></span>
                  <span>Impact: <strong>{inc.affected_endpoints.length} endpoints</strong>, <strong>{inc.affected_infrastructure.length} nodes</strong></span>
                  <span>Opened: {new Date(inc.opened_at * 1000).toLocaleString()}</span>
                </div>

                <div className="incident-card-actions" onClick={(e) => e.stopPropagation()}>
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() => navigate('events', 'incidents', inc.incident_id)}
                  >
                    View Dossier & Timeline
                  </button>
                  <button
                    className="btn btn-primary btn-sm"
                    onClick={() => triggerAiInvestigation({ id: inc.incident_id, type: 'incident' })}
                  >
                    ✨ AI Root-Cause Audit
                  </button>
                </div>
              </div>
            ))
          ) : (
            <div className="empty-card">
              <h3>No Active Incidents</h3>
              <p>No operational incidents or correlated anomalies are detected in this environment window.</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
