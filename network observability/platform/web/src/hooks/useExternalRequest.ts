import { useEffect, useState } from 'react';

type RequestState = { request_id: string; state: string; source_run_id?: string | null; error?: string };

/** Observe external-source completion; a queued task is never a measurement. */
export function useExternalRequest(requestId: string, authorization: string | undefined) {
  const [status, setStatus] = useState<RequestState | null>(null);
  useEffect(() => {
    if (!requestId) { setStatus(null); return; }
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    setStatus({ request_id: requestId, state: 'queued' });
    const poll = async () => {
      try {
        const response = await fetch(`/api/v1/execution-requests/${encodeURIComponent(requestId)}`, {
          headers: authorization ? { Authorization: authorization } : {}, signal: controller.signal,
        });
        if (!response.ok) throw new Error(`Source request status unavailable (${response.status})`);
        const result: RequestState = await response.json();
        if (controller.signal.aborted) return;
        setStatus(result);
        if (result.state !== 'queued') return;
      } catch (error) {
        if (controller.signal.aborted) return;
        setStatus({ request_id: requestId, state: 'unknown', error: error instanceof Error ? error.message : 'Status unavailable' });
      }
      if (Date.now() - started < 300_000) timer = setTimeout(poll, 5000);
      else setStatus({ request_id: requestId, state: 'unconfirmed', error: 'No source completion observed within five minutes.' });
    };
    void poll();
    return () => { controller.abort(); if (timer) clearTimeout(timer); };
  }, [requestId, authorization]);
  return status;
}
