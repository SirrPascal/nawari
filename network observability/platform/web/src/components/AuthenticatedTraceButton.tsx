import { ReactNode, useEffect, useRef, useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { EvidenceDetail, EvidenceInspectorModal } from './EvidenceInspectorModal';

export function AuthenticatedTraceButton({ traceId, children }: { traceId: string; children: ReactNode }) {
  const { authHeader } = useInvestigation();
  const [evidence, setEvidence] = useState<EvidenceDetail | null>(null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  const inspect = async () => {
    controller.current?.abort();
    const request = new AbortController(); controller.current = request;
    setPending(true); setError('');
    try {
      const response = await fetch(`/api/v1/traces/${encodeURIComponent(traceId)}`, { headers: authHeader, signal: request.signal });
      if (!response.ok) throw new Error(`Trace evidence unavailable (${response.status})`);
      const record = await response.json();
      if (!request.signal.aborted) setEvidence({ title: 'Distributed trace evidence', metricName: 'Trace reference', value: traceId,
        sourceSystem: 'Configured trace adapter', quality: 'source evidence', evidenceCategory: 'observed', rawEvidence: record });
    } catch (failure) {
      if (!request.signal.aborted) setError(failure instanceof Error ? failure.message : 'Trace unavailable');
    } finally { if (!request.signal.aborted) setPending(false); }
  };
  return <>
    <button className="btn btn-secondary" onClick={() => void inspect()} disabled={pending}>{pending ? 'Loading trace…' : children}</button>
    {error && <span role="alert">{error}</span>}
    <EvidenceInspectorModal isOpen={evidence !== null} onClose={() => setEvidence(null)} evidence={evidence} />
  </>;
}
