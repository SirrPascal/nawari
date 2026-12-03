import { useEffect, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';

type Event = {
  event_id: string; ingested_at: number; source_timestamp: number | null; timestamp_quality: string;
  source: string; status: string; title: string; incident_id: string | null;
};
type Log = { record?: Record<string, unknown>; source_timestamp?: string | null; received_at?: string | null; source?: string; id: string; ingested_at: number; severity: string | null; service: string | null; message: string };
type Result = { key: string; failure?: boolean; events?: Event[]; logs?: Log[] };

const formatTime = (time: number) => new Date(time * 1000).toLocaleString();

export function EventExplorerPage() {
  const { authHeader, navigate } = useInvestigation();
  const authorization = authHeader.Authorization;
  const [source, setSource] = useState<'events' | 'logs'>('events');
  const [draft, setDraft] = useState('');
  const [filter, setFilter] = useState('');
  const [result, setResult] = useState<Result>();
  const url = source === 'events' ? '/api/v1/alerts/events?limit=50' :
    `/api/v1/telemetry/scoped-logs?limit=50&service=${encodeURIComponent(filter)}`;
  const key = `${url}:${authorization || ''}`;

  useEffect(() => {
    const controller = new AbortController();
    fetch(url, { headers: authorization ? { Authorization: authorization } : undefined, signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error('Unable to load records');
        return response.json() as Promise<{ events?: Event[]; logs?: Log[] }>;
      })
      .then((data) => { if (!controller.signal.aborted) setResult({ key, ...data }); })
      .catch(() => { if (!controller.signal.aborted) setResult({ key, failure: true }); });
    return () => controller.abort();
  }, [authorization, key, url]);

  const current = result?.key === key ? result : undefined;
  return <div className="page-container">
    <header className="page-header"><h1>Logs &amp; Events</h1></header>
    <section className="panel">
      <form className="assurance-filters" onSubmit={(event) => { event.preventDefault(); setFilter(draft.trim()); }}>
        <label>Source <select value={source} onChange={(event) => setSource(event.target.value === 'logs' ? 'logs' : 'events')}>
          <option value="events">Alert source events</option>
          <option value="logs">Grafana Loki logs</option>
        </select></label>
        {source === 'logs' && <>
          <label>Service <input value={draft} onChange={(event) => setDraft(event.target.value)} maxLength={64} /></label>
          <button className="btn btn-secondary" type="submit">Filter</button>
        </>}
      </form>
      {!current && <p role="status">Loading records…</p>}
      {current?.failure && <p role="alert">{source === 'logs' ? 'Loki logs are unavailable.' : 'Alert source events could not be loaded.'}</p>}
      {current?.events && (current.events.length ? <div className="assurance-table"><table>
        <caption>Latest received alert events</caption>
        <thead><tr><th>Received</th><th>Source time</th><th>Source</th><th>State</th><th>Event</th></tr></thead>
        <tbody>{current.events.map((event) => <tr key={event.event_id}>
          <td>{formatTime(event.ingested_at)}</td>
          <td>{event.source_timestamp ? formatTime(event.source_timestamp) : '—'} · {event.timestamp_quality.replaceAll('_', ' ')}</td>
          <td>{event.source}</td><td>{event.status}</td>
          <th scope="row">{event.incident_id ?
            <button className="btn btn-secondary" onClick={() => navigate('events', 'incidents', event.incident_id)}>{event.title}</button> :
            event.title}</th>
        </tr>)}</tbody>
      </table></div> : <p>No alert source events have been received.</p>)}
      {current?.logs && (current.logs.length ? <div className="assurance-table"><table>
        <caption>Latest logs with tenant labels</caption>
        <thead><tr><th>Loki timestamp</th><th>Source timestamp / receipt</th><th>Service</th><th>Severity</th><th>Log</th></tr></thead>
        <tbody>{current.logs.map((log, index) => <tr key={`${log.id}:${index}`}>
          <td>{formatTime(log.ingested_at)}</td><td>{log.source_timestamp || 'Not supplied'}<br />{log.received_at || 'Not supplied'}</td><td>{log.service || '—'}</td><td>{log.severity || '—'}</td>
          <td><details><summary>View log</summary><pre className="assurance-log">{JSON.stringify(log.record || { message: log.message }, null, 2)}</pre></details></td>
        </tr>)}</tbody>
      </table></div> : <p>No Loki logs matched this scope.</p>)}
    </section>
  </div>;
}
