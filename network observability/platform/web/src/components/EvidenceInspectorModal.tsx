import React from 'react';

export interface EvidenceDetail {
  title: string;
  metricName: string;
  value: string | number | null;
  unit?: string;
  quality?: string;
  freshnessSec?: number;
  protocol?: string;
  sourceSystem?: string;
  sourceAgentId?: string;
  destination?: string;
  destinationType?: string;
  measuredAt?: number | string;
  distribution?: {
    samples_sent?: number;
    samples_received?: number;
    packet_loss_pct?: number;
    min_ms?: number | null;
    mean_ms?: number | null;
    median_ms?: number | null;
    max_ms?: number | null;
    p95_ms?: number | null;
    std_dev_ms?: number | null;
    raw_samples?: number[];
  };
  evidenceCategory?: 'observed' | 'supported_inference' | 'candidate_hypothesis' | 'inconclusive' | string;
  formulaOrDefinition?: string;
  rawEvidence?: Record<string, any>;
}

interface Props {
  isOpen: boolean;
  onClose: () => void;
  evidence: EvidenceDetail | null;
}

export const EvidenceInspectorModal: React.FC<Props> = ({ isOpen, onClose, evidence }) => {
  if (!isOpen || !evidence) return null;

  const categoryColors: Record<string, { bg: string; text: string; border: string }> = {
    observed: { bg: '#ecfdf5', text: '#065f46', border: '#10b981' },
    supported_inference: { bg: '#eff6ff', text: '#1e40af', border: '#3b82f6' },
    candidate_hypothesis: { bg: '#fffbeb', text: '#92400e', border: '#f59e0b' },
    inconclusive: { bg: '#fef2f2', text: '#991b1b', border: '#ef4444' },
  };

  const cat = evidence.evidenceCategory || 'observed';
  const color = categoryColors[cat] || categoryColors.observed;

  const formattedDate = evidence.measuredAt
    ? typeof evidence.measuredAt === 'number'
      ? new Date(evidence.measuredAt * 1000).toISOString()
      : evidence.measuredAt
    : 'Live / Current sample';

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="Measurement & Evidence Inspector">
      <div
        className="modal-dialog"
        style={{ width: '640px', maxWidth: '95vw', maxHeight: '90vh', overflowY: 'auto' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1rem', borderBottom: '1px solid #e2e8f0', paddingBottom: '0.75rem' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
              <span style={{ fontSize: '1.25rem' }}>🔍</span>
              <h3 style={{ margin: 0, fontSize: '1.15rem' }}>Measurement & Evidence Inspector</h3>
            </div>
            <div style={{ fontSize: '0.85rem', color: '#64748b' }}>
              {evidence.title} · <code style={{ fontSize: '0.8rem' }}>{evidence.metricName}</code>
            </div>
          </div>
          <button
            onClick={onClose}
            className="btn btn-secondary"
            style={{ padding: '0.2rem 0.6rem', fontSize: '0.9rem', cursor: 'pointer' }}
            aria-label="Close inspector"
          >
            ✕
          </button>
        </div>

        {/* Primary Value & Classification Banner */}
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            padding: '1rem',
            background: '#f8fafc',
            borderRadius: '6px',
            border: '1px solid #e2e8f0',
            marginBottom: '1rem',
          }}
        >
          <div>
            <div style={{ fontSize: '0.75rem', textTransform: 'uppercase', color: '#64748b', fontWeight: 600 }}>
              Measured Value
            </div>
            <div style={{ fontSize: '1.8rem', fontWeight: 700, color: '#0f172a' }}>
              {evidence.value !== null && evidence.value !== undefined ? (
                <>
                  {evidence.value} <span style={{ fontSize: '1rem', fontWeight: 400, color: '#64748b' }}>{evidence.unit || ''}</span>
                </>
              ) : (
                <span style={{ color: '#dc2626' }}>Unavailable / Timeout</span>
              )}
            </div>
          </div>

          <div style={{ textAlign: 'right' }}>
            <span
              style={{
                display: 'inline-block',
                padding: '0.35rem 0.75rem',
                borderRadius: '9999px',
                fontSize: '0.8rem',
                fontWeight: 600,
                background: color.bg,
                color: color.text,
                border: `1px solid ${color.border}`,
                textTransform: 'uppercase',
                letterSpacing: '0.04em',
              }}
            >
              Evidence: {cat.replace('_', ' ')}
            </span>
            <div style={{ fontSize: '0.75rem', color: '#64748b', marginTop: '0.3rem' }}>
              Quality: <strong>{evidence.quality || 'measured'}</strong>
              {evidence.freshnessSec !== undefined && ` · ${evidence.freshnessSec}s ago`}
            </div>
          </div>
        </div>

        {/* Provenance & Acquisition Details */}
        <div style={{ marginBottom: '1rem' }}>
          <h4 style={{ margin: '0 0 0.5rem 0', fontSize: '0.9rem', color: '#334155' }}>Provenance & Acquisition Channel</h4>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '0.6rem', fontSize: '0.85rem' }}>
            <div style={{ background: '#f1f5f9', padding: '0.6rem', borderRadius: '4px' }}>
              <span className="muted" style={{ display: 'block', fontSize: '0.75rem' }}>Source System:</span>
              <strong>{evidence.sourceSystem || 'Nawari Observability Engine'}</strong>
            </div>
            <div style={{ background: '#f1f5f9', padding: '0.6rem', borderRadius: '4px' }}>
              <span className="muted" style={{ display: 'block', fontSize: '0.75rem' }}>Source Agent / Collector ID:</span>
              <code>{evidence.sourceAgentId || 'platform-daemon'}</code>
            </div>
            <div style={{ background: '#f1f5f9', padding: '0.6rem', borderRadius: '4px' }}>
              <span className="muted" style={{ display: 'block', fontSize: '0.75rem' }}>Destination Target:</span>
              <code>{evidence.destination || 'Local Interface / Gateway'}</code> {evidence.destinationType ? `(${evidence.destinationType})` : ''}
            </div>
            <div style={{ background: '#f1f5f9', padding: '0.6rem', borderRadius: '4px' }}>
              <span className="muted" style={{ display: 'block', fontSize: '0.75rem' }}>Probe Protocol:</span>
              <strong>{evidence.protocol || 'ICMP Echo (RFC 2681)'}</strong>
            </div>
          </div>
        </div>

        {/* Measurement Distribution (Multi-sample statistics) */}
        {evidence.distribution && (
          <div style={{ marginBottom: '1rem' }}>
            <h4 style={{ margin: '0 0 0.5rem 0', fontSize: '0.9rem', color: '#334155' }}>Statistical Sample Distribution (RFC 2681)</h4>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '0.5rem', marginBottom: '0.6rem', textAlign: 'center' }}>
              <div style={{ background: '#f8fafc', padding: '0.5rem', borderRadius: '4px', border: '1px solid #e2e8f0' }}>
                <small className="muted" style={{ display: 'block', fontSize: '0.7rem' }}>Sent / Recv</small>
                <strong>{evidence.distribution.samples_sent ?? 3} / {evidence.distribution.samples_received ?? 3}</strong>
              </div>
              <div style={{ background: '#f8fafc', padding: '0.5rem', borderRadius: '4px', border: '1px solid #e2e8f0' }}>
                <small className="muted" style={{ display: 'block', fontSize: '0.7rem' }}>Packet Loss</small>
                <strong style={{ color: (evidence.distribution.packet_loss_pct || 0) > 0 ? '#dc2626' : '#16a34a' }}>
                  {evidence.distribution.packet_loss_pct ?? 0}%
                </strong>
              </div>
              <div style={{ background: '#f8fafc', padding: '0.5rem', borderRadius: '4px', border: '1px solid #e2e8f0' }}>
                <small className="muted" style={{ display: 'block', fontSize: '0.7rem' }}>Min / Mean</small>
                <strong>{evidence.distribution.min_ms ?? '-'} / {evidence.distribution.mean_ms ?? '-'} ms</strong>
              </div>
              <div style={{ background: '#f8fafc', padding: '0.5rem', borderRadius: '4px', border: '1px solid #e2e8f0' }}>
                <small className="muted" style={{ display: 'block', fontSize: '0.7rem' }}>Median / p95</small>
                <strong>{evidence.distribution.median_ms ?? '-'} / {evidence.distribution.p95_ms ?? '-'} ms</strong>
              </div>
            </div>
            {evidence.distribution.raw_samples && evidence.distribution.raw_samples.length > 0 && (
              <div style={{ fontSize: '0.8rem', color: '#475569', background: '#f1f5f9', padding: '0.4rem 0.6rem', borderRadius: '4px' }}>
                Raw Sample Sequence (ms): {evidence.distribution.raw_samples.map((s, idx) => (
                  <span key={idx} style={{ marginRight: '0.5rem', fontFamily: 'monospace' }}>[{idx + 1}]: {s}ms</span>
                ))}
              </div>
            )}
          </div>
        )}

        {/* RFC Compliance / Calculation Formula */}
        <div style={{ marginBottom: '1rem', background: '#faf5ff', padding: '0.75rem', borderRadius: '6px', border: '1px solid #e9d5ff', fontSize: '0.85rem' }}>
          <strong style={{ color: '#6b21a8', display: 'block', marginBottom: '0.25rem' }}>
            📐 Measurement Rule & Standards Compliance
          </strong>
          <p style={{ margin: 0, color: '#4c1d95', fontSize: '0.8rem' }}>
            {evidence.formulaOrDefinition ||
              'Measured using monotonic elapsed clock (t_reply - t_send) under RFC 2681. Unresponsive samples are treated strictly as packet loss fraction and never default to 0.0ms or synthesized values.'}
          </p>
        </div>

        {/* Raw Evidence Payload View */}
        {evidence.rawEvidence && Object.keys(evidence.rawEvidence).length > 0 && (
          <div>
            <h4 style={{ margin: '0 0 0.4rem 0', fontSize: '0.85rem', color: '#475569' }}>Diagnostic Audit Details</h4>
            <pre
              style={{
                background: '#0f172a',
                color: '#f8fafc',
                padding: '0.75rem',
                borderRadius: '6px',
                fontSize: '0.75rem',
                overflowX: 'auto',
                maxHeight: '160px',
              }}
            >
              {JSON.stringify(evidence.rawEvidence, null, 2)}
            </pre>
          </div>
        )}

        <div className="modal-actions" style={{ marginTop: '1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <small className="muted" style={{ fontSize: '0.75rem' }}>Observed at: {formattedDate}</small>
          <button onClick={onClose} className="btn btn-primary" style={{ padding: '0.4rem 1rem' }}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
};
export default EvidenceInspectorModal;
