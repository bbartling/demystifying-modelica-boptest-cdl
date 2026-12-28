import { useCallback, useEffect, useState } from 'react';
import type { Finding } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import './workbench.css';

export type Failure = Error & { report?: { findings?: Finding[] } };

/** One document of the server. Reads again when the path changes or reload() is called. */
export function useDoc<T>(server: TwinServer, path: string | null) {
  const [doc, setDoc] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [status, setStatus] = useState(0);
  const [round, setRound] = useState(0);
  useEffect(() => setDoc(null), [server, path]); // never the document of another run or server
  useEffect(() => {
    if (!path) return;
    let off = false;
    setError('');
    server.request<T>(path, { timeoutMs: 30000 }).then((d) => { if (!off) setDoc(d); }).catch((e) => { if (!off) { setError((e as Error).message); setStatus((e as { status?: number }).status ?? 0); } });
    return () => { off = true; };
  }, [server, path, round]);
  const reload = useCallback(() => setRound((n) => n + 1), []);
  return { doc, error, status, reload };
}

/** Runs one job at a time and keeps its failure. */
export function useJob() {
  const [busy, setBusy] = useState('');
  const [failure, setFailure] = useState<Failure | null>(null);
  const run = useCallback(async (name: string, job: () => Promise<void>) => {
    setBusy(name);
    setFailure(null);
    try {
      await job();
    } catch (e) {
      setFailure(e as Failure);
    }
    setBusy('');
  }, []);
  return { busy, failure, run };
}

const WORD = { error: 'Error', warning: 'Warning', info: 'Note' };

export function Findings({ items, empty }: { items: Finding[]; empty?: string }) {
  if (!items.length) return empty ? <p className="wb-ok">✓ {empty}</p> : null;
  return (
    <ul className="wb-findings">
      {items.map((f, i) => (
        <li key={f.code + i} className={f.severity}>
          <b>{WORD[f.severity]}{f.line ? `, line ${f.line}` : ''}</b> {f.message}
          {f.recommendation && <span>{f.recommendation}</span>}
          {f.source && <small>{f.source}</small>}
        </li>
      ))}
    </ul>
  );
}

export function Problem({ failure, onRetry, retry = 'Retry' }: { failure: Failure | null; onRetry?: () => void; retry?: string }) {
  if (!failure) return null;
  return (
    <div className="wb-problem" role="alert">
      <p>{failure.message}</p>
      <Findings items={failure.report?.findings ?? []} />
      {onRetry && <button type="button" onClick={onRetry}>{retry}</button>}
    </div>
  );
}

export const when = (iso: string) => new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
