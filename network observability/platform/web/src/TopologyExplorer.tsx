import { useEffect, useState } from 'react';
import type { BlastRadius, EndpointTopology, NetworkDevice } from './types';
import PathView from './PathView';

export default function TopologyExplorer({
  endpointId,
  token,
}: {
  endpointId: string;
  token?: string;
}) {
  const [topology, setTopology] = useState<EndpointTopology | null>(null);
  const [devices, setDevices] = useState<NetworkDevice[]>([]);
  const [selectedDevice, setSelectedDevice] = useState<string | null>(null);
  const [blastRadius, setBlastRadius] = useState<BlastRadius | null>(null);
  const [zabbixStatus, setZabbixStatus] = useState<Record<string, any> | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // 1. Fetch endpoint topology
  useEffect(() => {
    if (!endpointId) return;
    const controller = new AbortController();
    setLoading(true);
    fetch(`/api/v1/topology/endpoints/${endpointId}`, {
      signal: controller.signal,
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        setTopology(data);
        setError(null);
      })
      .catch((err) => {
        if (err.name !== 'AbortError') setError(err.message);
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [endpointId, token]);

  // 2. Fetch network infrastructure devices
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/v1/topology/devices?limit=50', {
      signal: controller.signal,
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && data.devices) setDevices(data.devices);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [token]);

  // 3. Fetch blast radius when device selected
  useEffect(() => {
    if (!selectedDevice) {
      setBlastRadius(null);
      return;
    }
    const controller = new AbortController();
    fetch(`/api/v1/topology/blast-radius?device_id=${selectedDevice}`, {
      signal: controller.signal,
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => setBlastRadius(data))
      .catch(() => {});
    return () => controller.abort();
  }, [selectedDevice, token]);

  // 4. Fetch Zabbix sync status
  useEffect(() => {
    fetch('/api/v1/zabbix/status', {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => setZabbixStatus(data))
      .catch(() => {});
  }, [token]);

  const triggerSync = async () => {
    setSyncing(true);
    try {
      const res = await fetch('/api/v1/zabbix/sync', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
      });
      if (res.ok) {
        // Refresh devices and status
        const devRes = await fetch('/api/v1/topology/devices?limit=50', {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        });
        if (devRes.ok) {
          const devData = await devRes.json();
          setDevices(devData.devices || []);
        }
        const stRes = await fetch('/api/v1/zabbix/status', {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        });
        if (stRes.ok) {
          setZabbixStatus(await stRes.json());
        }
      }
    } catch {
      // Ignored
    } finally {
      setSyncing(false);
    }
  };

  return (
    <div className="topology-explorer" style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
      <section className="panel" style={{ background: '#f8fafc', borderLeft: '4px solid #0f766e' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
          <div>
            <h3 style={{ margin: 0, fontSize: '1rem', color: '#0f766e' }}>Zabbix Infrastructure Synchronization</h3>
            <p className="muted" style={{ margin: '0.2rem 0 0 0', fontSize: '0.85rem' }}>
              Endpoint: <code>{zabbixStatus?.zabbix_url || 'http://127.0.0.1:8088/api_jsonrpc.php'}</code> ·{' '}
              Status: <strong>{zabbixStatus?.last_sync?.status || 'idle'}</strong> ·{' '}
              Monitored Devices: <strong>{devices.length}</strong> ·{' '}
              Active Problems: <strong>{zabbixStatus?.last_sync?.problems_mapped ?? 0}</strong>
            </p>
          </div>
          <button
            onClick={triggerSync}
            disabled={syncing}
            style={{
              padding: '0.4rem 0.9rem',
              borderRadius: 4,
              background: '#0f766e',
              color: '#ffffff',
              border: 'none',
              fontWeight: 600,
              cursor: syncing ? 'not-allowed' : 'pointer',
            }}
          >
            {syncing ? 'Synchronizing Zabbix…' : 'Sync Zabbix Inventory'}
          </button>
        </div>
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h2>Network Topology Path</h2>
          <span className="legend">
            ● Proven (Solid) <span>┄ Inferred (Dashed)</span>
          </span>
        </div>
        {loading && <p>Resolving multi-hop network path…</p>}
        {error && <p className="error">{error}</p>}
        {topology && topology.hops && topology.hops.length > 0 ? (
          <>
            <PathView hops={topology.hops} />
            {topology.access_layer && (
              <div style={{ marginTop: '1rem', padding: '0.75rem', background: '#f0fdf4', borderRadius: 6, border: '1px solid #bbf7d0', fontSize: '0.9rem' }}>
                <strong>Access Connection:</strong> Associated with{' '}
                <strong>{topology.access_layer.node}</strong> ({topology.access_layer.role}) via{' '}
                <code>{topology.access_layer.provenance}</code> ({Math.round(topology.access_layer.confidence * 100)}% confidence).
              </div>
            )}
          </>
        ) : (
          !loading && <p className="empty">No multi-hop topology observation available for this endpoint.</p>
        )}
      </section>

      <section className="panel">
        <h2>Infrastructure Blast Radius & Dependency Analysis</h2>
        <p className="muted">
          Select an upstream network device to evaluate which endpoints and business services depend on it if degraded.
        </p>

        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', margin: '0.75rem 0' }}>
          {devices.map((dev) => {
            const isSelected = selectedDevice === dev.device_id;
            let bg = '#ffffff';
            let borderColor = isSelected ? '#0f766e' : '#cbd5e1';
            if (dev.health_status === 'critical') {
              bg = '#fee2e2';
              borderColor = isSelected ? '#b91c1c' : '#f87171';
            } else if (dev.health_status === 'unreachable') {
              bg = '#f3e8ff';
              borderColor = isSelected ? '#7e22ce' : '#c084fc';
            } else if (dev.health_status === 'warning') {
              bg = '#fef3c7';
              borderColor = isSelected ? '#b45309' : '#fcd34d';
            } else if (dev.health_status === 'healthy') {
              bg = '#f0fdf4';
              borderColor = isSelected ? '#15803d' : '#86efac';
            }

            const reason = dev.health_details?.health_reason || '';

            return (
              <button
                key={dev.device_id}
                onClick={() => setSelectedDevice(isSelected ? null : dev.device_id)}
                className={isSelected ? 'active' : ''}
                title={reason ? `Health: ${dev.health_status} — ${reason}` : `Health: ${dev.health_status}`}
                style={{
                  padding: '0.4rem 0.8rem',
                  borderRadius: 4,
                  border: `2px solid ${borderColor}`,
                  background: bg,
                  cursor: 'pointer',
                  textAlign: 'left',
                }}
              >
                <strong>{dev.name}</strong>
                <small style={{ display: 'block', fontSize: '0.75rem', color: '#475569' }}>
                  {dev.device_role} · <span style={{ fontWeight: 600 }}>{dev.health_status.toUpperCase()}</span>
                </small>
              </button>
            );
          })}
        </div>

        {blastRadius && (
          <div style={{ marginTop: '1rem', padding: '1rem', background: '#f8fafc', borderRadius: 6, border: '1px solid #e2e8f0' }}>
            <h3>
              Impact Analysis: {blastRadius.target_device_name} ({blastRadius.target_device_role})
            </h3>
            <p>
              Direct Affected Endpoints: <strong>{blastRadius.direct_affected_endpoint_count}</strong> ·{' '}
              Downstream Devices: <strong>{blastRadius.direct_affected_device_count}</strong>
            </p>

            {blastRadius.affected_endpoints && blastRadius.affected_endpoints.length > 0 ? (
              <div className="table-scroll" style={{ marginTop: '0.5rem' }}>
                <table>
                  <thead>
                    <tr>
                      <th>Endpoint</th>
                      <th>Site</th>
                      <th>Link Type</th>
                      <th>Dependency</th>
                      <th>Confidence</th>
                    </tr>
                  </thead>
                  <tbody>
                    {blastRadius.affected_endpoints.map((ep) => (
                      <tr key={ep.endpoint_id}>
                        <td><strong>{ep.hostname}</strong> ({ep.endpoint_id})</td>
                        <td>{ep.site_id}</td>
                        <td><code>{ep.link_type}</code></td>
                        <td>
                          <span style={{ color: ep.dependency_type === 'confirmed' ? '#0f766e' : '#64748b' }}>
                            {ep.dependency_type}
                          </span>
                        </td>
                        <td>{Math.round(ep.confidence * 100)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="muted">No direct downstream endpoints linked to this device in the current time window.</p>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
