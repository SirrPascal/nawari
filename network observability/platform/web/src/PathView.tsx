import './PathView.css';

export interface DisplayHop {
  node?: string;
  kind?: string;
  rtt_ms?: number | null;
  hop_ip?: string | null;
  hostname?: string | null;
  responded?: boolean;
  node_type?: string;
  hop_position?: number;
  entity_id?: string;
  role?: string;
  health?: string;
  relationship_class?: string;
  predicate?: string;
  confidence?: number;
  provenance?: string;
  probe_protocol?: string;
  attributes?: Record<string, unknown>;
  [key: string]: any;
}

type PathSource = { label: string; ip?: string; interfaceName?: string; kind?: string };

export default function PathView({ hops, sourceNode }: { hops: DisplayHop[]; sourceNode?: PathSource }) {
  if (!hops.length) return <p className="empty">No path observation is available for this selection.</p>;
  const isMeasured = hops.some((hop) => hop.hop_position != null || hop.hop_ip != null);
  const path: DisplayHop[] = sourceNode && hops[0].node_type !== 'endpoint'
    ? [{ node: sourceNode.label, hop_ip: sourceNode.ip, node_type: 'endpoint' }, ...hops]
    : hops;
  return <div className="path-sequence">
    <ol aria-label={isMeasured ? 'Traceroute observations in hop order' : 'Topology evidence in path order'}>
      {path.map((hop, index) => {
        const origin = hop.node_type === 'endpoint' || hop.kind === 'endpoint';
        const position = hop.hop_position ?? index + (sourceNode ? 0 : 1);
        const unanswered = !origin && (hop.responded === false || hop.node === '*' || hop.node_type === 'nonresponsive');
        const title = origin ? 'Source endpoint' : isMeasured ? 'Hop ' + position : hop.role || hop.kind || 'Topology node';
        const hostname = origin ? hop.node : hop.hostname && hop.hostname !== hop.hop_ip ? hop.hostname : !isMeasured ? hop.node : null;
        const rtt = !origin && !unanswered && typeof hop.rtt_ms === 'number' ? hop.rtt_ms + ' ms' : null;
        return <li key={index} className={unanswered ? 'path-missing' : ''}>
          <article className="path-hop">
            <h4>{title}</h4>
            {unanswered ? <p>No reply</p> : <dl>
              {hostname && <><dt>Hostname</dt><dd>{hostname}</dd></>}
              {hop.hop_ip && <><dt>IP address</dt><dd><code>{hop.hop_ip}</code></dd></>}
              {origin && <><dt>Egress interface</dt><dd>{sourceNode?.interfaceName || 'Unknown'}</dd></>}
              {!origin && isMeasured && <><dt>Traceroute hop RTT</dt><dd>{rtt || 'Not measured'}</dd></>}
            </dl>}
            {!origin && (hop.probe_protocol || hop.provenance || hop.relationship_class) &&
              <details><summary>Evidence</summary><dl>
                {hop.probe_protocol && <><dt>Probe protocol</dt><dd>{hop.probe_protocol}</dd></>}
                {hop.provenance && <><dt>Provenance</dt><dd>{hop.provenance}</dd></>}
                {hop.relationship_class && <><dt>Relationship</dt><dd>{hop.relationship_class.replaceAll('_', ' ')}</dd></>}
              </dl></details>}
          </article>
        </li>;
      })}
    </ol>
    {isMeasured && <p className="muted">Each hop RTT is measured from the source. Connectors show probe order. A missing reply leaves the hop unidentified.</p>}
  </div>;
}
