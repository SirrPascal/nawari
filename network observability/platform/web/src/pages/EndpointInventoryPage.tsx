import React, { useState, useEffect } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { EndpointRecord } from '../types';

export const EndpointInventoryPage: React.FC = () => {
  const { tenant, site, authHeader, navigate, triggerAiInvestigation } = useInvestigation();
  const [endpoints, setEndpoints] = useState<EndpointRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [lifecycleFilter, setLifecycleFilter] = useState('');

  const [isSyncingHost, setIsSyncingHost] = useState(false);

  const fetchEndpoints = () => {
    setLoading(true);
    const params = new URLSearchParams({ limit: '100' });
    if (site && site !== 'all') params.set('site', site);
    if (lifecycleFilter) params.set('lifecycle', lifecycleFilter);
    if (search) params.set('q', search);

    fetch(`/api/v1/endpoints?${params.toString()}`, { headers: authHeader })
      .then(async (res) => {
        if (!res.ok) throw new Error(`Endpoints fetch failed (${res.status})`);
        return res.json();
      })
      .then((data) => {
        setEndpoints(data.endpoints || []);
        setTotal(data.total || 0);
        setError(null);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    fetchEndpoints();
  }, [tenant, site, lifecycleFilter, search, authHeader]);

  const handleSyncHost = async () => {
    setIsSyncingHost(true);
    try {
      const res = await fetch('/api/v1/endpoints/macbook/reconcile', {
        method: 'POST',
        headers: { ...authHeader, 'Content-Type': 'application/json' },
        body: JSON.stringify({ tenant }),
      });
      if (res.ok) {
        fetchEndpoints();
      }
    } catch {
      // Sync error
    } finally {
      setIsSyncingHost(false);
    }
  };

  return (
    <div className="endpoint-inventory-page">
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <p className="eyebrow">Endpoint Experience</p>
          <h1>Canonical Endpoint Registry</h1>
          <p className="muted">
            Enrolled laptops, desktops, and mobile workstations reporting telemetry through Netdata Child and Nawari collectors.
          </p>
        </div>
        <div>
          <button
            className="btn btn-primary"
            onClick={handleSyncHost}
            disabled={isSyncingHost}
          >
            {isSyncingHost ? '⏳ Syncing Host…' : '💻 Sync Host MacBook'}
          </button>
        </div>
      </div>

      <div className="table-toolbar">
        <div className="toolbar-search">
          <input
            type="text"
            className="text-input"
            placeholder="Search hostname, display name, or serial…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>

        <div className="toolbar-filters">
          <select
            className="topbar-select"
            value={lifecycleFilter}
            onChange={(e) => setLifecycleFilter(e.target.value)}
          >
            <option value="">All Lifecycle States</option>
            <option value="active">Active</option>
            <option value="stale">Stale</option>
            <option value="quarantined">Quarantined</option>
          </select>
        </div>
      </div>

      {loading && (
        <div className="page-loading">
          <div className="spinner" />
          <p>Loading canonical endpoint registry…</p>
        </div>
      )}

      {error && (
        <div className="page-error" role="alert">
          <p>{error}</p>
        </div>
      )}

      {!loading && !error && (
        <div className="table-card">
          <table className="data-table">
            <thead>
              <tr>
                <th>Hostname / Endpoint ID</th>
                <th>OS & Family</th>
                <th>Site Location</th>
                <th>Trust Level</th>
                <th>Lifecycle</th>
                <th>Last Observed</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {endpoints.length > 0 ? (
                endpoints.map((ep) => (
                  <tr key={ep.endpoint_id}>
                    <td>
                      <button
                        className="link-button"
                        onClick={() => navigate('endpoints', 'inventory', ep.endpoint_id)}
                      >
                        <strong>{ep.primary_hostname || ep.display_name}</strong>
                      </button>
                      <br />
                      <small className="muted">{ep.endpoint_id}</small>
                    </td>
                    <td>
                      <span className="os-badge">{ep.os_family}</span>
                    </td>
                    <td>{ep.site_id}</td>
                    <td>
                      <span className="badge badge-info">{ep.trust_level}</span>
                    </td>
                    <td>
                      <span className={`status-badge status-${ep.lifecycle_state === 'active' ? 'healthy' : 'warning'}`}>
                        {ep.lifecycle_state}
                      </span>
                    </td>
                    <td>{new Date(ep.last_seen_at * 1000).toLocaleString()}</td>
                    <td>
                      <div className="actions-cell">
                        <button
                          className="btn btn-secondary btn-sm"
                          onClick={() => navigate('endpoints', 'inventory', ep.endpoint_id)}
                        >
                          Inspect
                        </button>
                        <button
                          className="btn btn-secondary btn-sm"
                          onClick={() => triggerAiInvestigation({ id: ep.endpoint_id, type: 'endpoint' })}
                        >
                          ✨ AI Audit
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={7} className="empty-table-cell">
                    No endpoints match the specified search filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <div className="table-pagination">
            <span>Showing {endpoints.length} of {total} registered endpoints</span>
          </div>
        </div>
      )}
    </div>
  );
};
