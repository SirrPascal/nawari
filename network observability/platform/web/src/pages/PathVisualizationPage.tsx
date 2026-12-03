import React, { useState, useEffect } from 'react';
import PathView, { DisplayHop } from '../PathView';
import { useInvestigation } from '../context/InvestigationContext';
import { EndpointRecord, PathTestRun, PathComparison } from '../types';

export const PathVisualizationPage: React.FC = () => {
  const { tenant, authHeader, selectedEntityId, triggerAiInvestigation } = useInvestigation();
  const [endpoints, setEndpoints] = useState<EndpointRecord[]>([]);
  const [selectedEndpointId, setSelectedEndpointId] = useState<string>('');
  const [targetDestination, setTargetDestination] = useState<string>('');
  const [pathRuns, setPathRuns] = useState<PathTestRun[]>([]);
  const [pathPolicyCount, setPathPolicyCount] = useState(0);
  const [selectedRunId, setSelectedRunId] = useState<string>('');
  const [displayHops, setDisplayHops] = useState<DisplayHop[]>([]);

  // Execution state
  const [isTracing, setIsTracing] = useState(false);
  const [traceError, setTraceError] = useState<string | null>(null);

  // Comparison state
  const [compareRunA, setCompareRunA] = useState<string>('');
  const [compareRunB, setCompareRunB] = useState<string>('');
  const [comparison, setComparison] = useState<PathComparison | null>(null);
  const [isComparing, setIsComparing] = useState(false);

  const [loading, setLoading] = useState(true);

  // 1. Fetch available endpoints
  useEffect(() => {
    setLoading(true);
    fetch('/api/v1/endpoints', { headers: authHeader })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        const epList: EndpointRecord[] = data?.endpoints || [];
        setEndpoints(epList);
        if (epList.length > 0) setSelectedEndpointId(
          epList.some((endpoint) => endpoint.endpoint_id === selectedEntityId) ? selectedEntityId! : epList[0].endpoint_id
        );
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [tenant, authHeader]);

  // 2. Fetch path runs when selected endpoint changes
  const fetchRunsForEndpoint = (epId: string) => {
    if (!epId) return;
    setPathRuns([]); setSelectedRunId(''); setDisplayHops([]); setComparison(null); setPathPolicyCount(0); setTraceError(null);
    fetch(`/api/v1/endpoints/${encodeURIComponent(epId)}/path-history`, { headers: authHeader })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        const runs: PathTestRun[] = data?.runs || [];
        setPathPolicyCount(data?.source_checks?.length || 0);
        setPathRuns(runs);
        if (runs.length > 0) {
          setSelectedRunId(runs[0].run_id);
          setDisplayHops([]);
          fetchHopsForRun(runs[0].run_id);
        } else {
          setSelectedRunId('');
          setDisplayHops([]);
        }
      })
      .catch(() => {});
  };

  useEffect(() => {
    if (selectedEndpointId) {
      fetchRunsForEndpoint(selectedEndpointId);
    }
  }, [selectedEndpointId, tenant, authHeader]);

  // 3. Fetch hops for a specific run
  const fetchHopsForRun = (runId: string) => {
    if (!runId) return;
    fetch(`/api/v1/path-test-runs/${encodeURIComponent(runId)}/hops`, { headers: authHeader })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data?.hops) {
          setDisplayHops(data.hops);
        }
      })
      .catch(() => {});
  };

  // 4. Run on-demand path probe
  const handleExecuteProbe = async () => {
    if (!selectedEndpointId) return;
    setIsTracing(true);
    setTraceError(null);
    try {
      const res = await fetch(`/api/v1/endpoints/${encodeURIComponent(selectedEndpointId)}/path-tests`, {
        method: 'POST',
        headers: { ...authHeader, 'Content-Type': 'application/json' },
        body: JSON.stringify({ target: targetDestination.trim() || null }),
      });
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.error || 'Path probe execution failed');
      }
      const data = await res.json();
      if (data.path_hops) {
        setDisplayHops(data.path_hops);
      }
      // Refresh run history
      fetchRunsForEndpoint(selectedEndpointId);
    } catch (e: any) {
      setTraceError(e.message);
    } finally {
      setIsTracing(false);
    }
  };

  // 5. Compare runs
  const handleCompareRuns = async () => {
    if (!compareRunA || !compareRunB) return;
    setIsComparing(true);
    try {
      const res = await fetch(
        `/api/v1/endpoints/${encodeURIComponent(selectedEndpointId)}/path-comparison?run_a=${encodeURIComponent(compareRunA)}&run_b=${encodeURIComponent(compareRunB)}`,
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

  const selectedRun = pathRuns.find((r) => r.run_id === selectedRunId);
  const selectedEndpoint = endpoints.find((e) => e.endpoint_id === selectedEndpointId);

  return (
    <div className="path-vis-page">
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1>Network Path Visualization</h1>
          <p className="muted">
            True hop-by-hop traceroute discovery, per-hop latency measurement, and route stability analysis
          </p>
        </div>
        <div>
          <button
            className="btn btn-primary"
            onClick={() => triggerAiInvestigation({ id: selectedEndpointId, type: 'endpoint' })}
            disabled={!selectedEndpointId}
          >
            ✨ AI Path Diagnosis
          </button>
        </div>
      </div>

      {/* Target and Source Selection Control Bar */}
      <div className="panel" style={{ marginBottom: '1.5rem', padding: '1rem' }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem', alignItems: 'flex-end' }}>
          <div>
            <label style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.35rem' }}>
              Source Endpoint Agent
            </label>
            <select
              className="filter-select"
              style={{ width: '100%' }}
              value={selectedEndpointId}
              onChange={(e) => setSelectedEndpointId(e.target.value)}
              disabled={loading || endpoints.length === 0}
            >
              {endpoints.map((ep) => (
                <option key={ep.endpoint_id} value={ep.endpoint_id}>
                  {ep.primary_hostname || ep.display_name} ({ep.os_family} {ep.os_version})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.35rem' }}>
              Target Destination
            </label>
            <input
              type="text"
              className="search-input"
              style={{ width: '100%' }}
              placeholder="Default gateway or approved hostname"
              value={targetDestination}
              onChange={(e) => setTargetDestination(e.target.value)}
            />
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.35rem' }}>
              Historical Test Run
            </label>
            <select
              className="filter-select"
              style={{ width: '100%' }}
              value={selectedRunId}
              onChange={(e) => {
                setSelectedRunId(e.target.value);
                fetchHopsForRun(e.target.value);
              }}
              disabled={pathRuns.length === 0}
            >
              {pathRuns.length > 0 ? (
                pathRuns.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} ({new Date(r.scheduled_at * 1000).toLocaleTimeString()}) - {r.rtt_ms ?? '-'}ms
                  </option>
                ))
              ) : (
                <option value="">No recorded runs</option>
              )}
            </select>
          </div>

          <div>
            <button
              className="btn btn-primary"
              style={{ width: '100%', height: '36px' }}
              onClick={handleExecuteProbe}
              disabled={isTracing || !selectedEndpointId || pathPolicyCount === 0}
            >
              {isTracing ? '⏳ Tracing Route…' : '⚡ Execute Live Path Trace'}
            </button>
          </div>
        </div>

        {traceError && (
          <div style={{ marginTop: '0.75rem', padding: '0.5rem 0.75rem', background: '#fef2f2', border: '1px solid #fecaca', color: '#b91c1c', borderRadius: 4, fontSize: '0.85rem' }}>
            Trace Error: {traceError}
          </div>
        )}
      </div>

      {/* Path Performance Summary Metrics */}
      <div className="overview-kpi-grid" style={{ marginBottom: '1.5rem' }}>
        <div className="kpi-card">
          <div className="kpi-label">Destination hop RTT</div>
          <div className="kpi-value">
            {selectedRun?.rtt_ms != null ? `${selectedRun.rtt_ms} ms` : 'Not measured'}
          </div>
          <div className="kpi-subtext">Round-trip to target</div>
        </div>

        <div className="kpi-card">
          <div className="kpi-label">Observed Hop Positions</div>
          <div className="kpi-value">{displayHops.length}</div>
          <div className="kpi-subtext">Includes unanswered probes</div>
        </div>

        <div className="kpi-card">
          <div className="kpi-label">Target Response</div>
          <div className="kpi-value">
            {selectedRun ? (displayHops.some((hop) => hop.node_type === 'target' && hop.responded) ? 'Reached' : 'No reply') : 'Unknown'}
          </div>
          <div className="kpi-subtext">Traceroute destination observation</div>
        </div>

        <div className="kpi-card">
          <div className="kpi-label">Route Status</div>
          <div className="kpi-value">
            <span className={`status-badge status-${selectedRun?.status || 'warning'}`}>
              {selectedRun?.status || 'Not observed'}
            </span>
          </div>
          <div className="kpi-subtext">
            Source: <strong>{selectedEndpoint?.primary_hostname || 'Endpoint'}</strong>
          </div>
        </div>
      </div>

      {/* Cytoscape Path Visualization Canvas */}
      <div className="panel" style={{ marginBottom: '1.5rem' }}>
        <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <h3>Traceroute path</h3>
            <span className="muted">
              {displayHops.length > 0 ? `${displayHops.length} sequential nodes discovered` : 'No active trace loaded'}
            </span>
          </div>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <span className="badge badge-info">Responded</span>
            <span className="badge badge-warning">No reply</span>
          </div>
        </div>

        <div style={{ marginTop: '1rem' }}>
          {displayHops.length > 0 ? (
            <>
              {selectedRun && <p className="muted">
                {new Date(selectedRun.scheduled_at * 1000).toLocaleString()} · {selectedRun.raw_metrics?.probe_protocol || 'Protocol unverified'} · Destination {selectedRun.raw_metrics?.resolved_target_ip || 'Unknown'}
              </p>}
              <PathView hops={displayHops} sourceNode={selectedEndpoint ? {
                label: selectedEndpoint.primary_hostname,
                ip: selectedRun?.raw_metrics?.source_ip,
                interfaceName: selectedRun?.raw_metrics?.egress_interface,
              } : undefined} />
            </>
          ) : (
            <div style={{ textAlign: 'center', padding: '3rem', color: '#64748b' }}>
              <p>{pathPolicyCount ? 'No retained trace execution is available yet.' : 'No authorized endpoint path policy is configured. No route is claimed as observed.'}</p>
              {pathPolicyCount > 0 && <button className="btn btn-secondary" onClick={handleExecuteProbe} disabled={isTracing}>
                Run approved trace{targetDestination ? ` to ${targetDestination}` : ''}
              </button>}
            </div>
          )}
        </div>
      </div>

      {/* Run-to-Run Comparison Tool */}
      <div className="panel">
        <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h3>Run-to-Run Route & Latency Comparison</h3>
          <span className="muted">Identify added/removed hops, latency spikes, and path divergence</span>
        </div>

        {pathRuns.length >= 2 ? (
          <div style={{ padding: '0.75rem', background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 6, marginBottom: '1rem', display: 'flex', gap: '1rem', alignItems: 'center' }}>
            <span style={{ fontSize: '0.9rem', fontWeight: 600 }}>Compare:</span>
            <select
              className="filter-select"
              value={compareRunA}
              onChange={(e) => setCompareRunA(e.target.value)}
            >
              <option value="">Baseline Run (Run A)</option>
              {pathRuns.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({new Date(r.scheduled_at * 1000).toLocaleTimeString()}) - {r.rtt_ms ?? '-'}ms
                </option>
              ))}
            </select>
            <span>with</span>
            <select
              className="filter-select"
              value={compareRunB}
              onChange={(e) => setCompareRunB(e.target.value)}
            >
              <option value="">Current Run (Run B)</option>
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
              {isComparing ? 'Comparing…' : 'Analyze Differences'}
            </button>
          </div>
        ) : (
          <p className="muted" style={{ padding: '0.5rem 0' }}>
            Run at least two path traces to enable automated run-to-run comparison.
          </p>
        )}

        {comparison && (
          <div style={{ padding: '1rem', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
              <h4 style={{ margin: 0 }}>
                Comparison: <code>{comparison.run_a.run_id}</code> vs <code>{comparison.run_b.run_id}</code>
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
                  <th>Topology State</th>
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
                        <span className="badge badge-warning">Path Shift</span>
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
      </div>
    </div>
  );
};
