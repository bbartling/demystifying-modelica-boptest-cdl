import { useEffect, useState } from 'react';
import type { TwinServer } from '../../lib/twinServer';

export type Storage = { level: 'ok' | 'warning' | 'paused'; why: string[]; used_bytes?: number; free_bytes?: number; budget_bytes?: number | null; readings_taken?: boolean; resume_when: string | null; alerts?: { code: string; text: string; do: string }[] };
const mb = (v: number) => (v >= 1e9 ? `${(v / 1e9).toFixed(1)} GB` : `${Math.round(v / 1e6)} MB`);

/** Room of the live predictions. A pause is told loudly, because the building goes on while its predictions do not. */
export function Room({ s }: { s: Storage }) {
  const size = s.used_bytes === undefined ? '' : `Live predictions use ${mb(s.used_bytes)}${s.budget_bytes ? ` of ${mb(s.budget_bytes)}` : ''}; ${mb(s.free_bytes ?? 0)} are free on the disk.`;
  const soon = (s.alerts ?? []).filter((a) => a.code !== s.level);
  const list = soon.length > 0 && <ul className="wb-warn" role="status" data-testid="live-alerts">{soon.map((a) => <li key={a.code}><b>{a.text.replace(/^./, (c) => c.toUpperCase())}.</b> {a.do}.</li>)}</ul>;
  if (s.level === 'ok') return size || list ? <>{size && <p className="wb-muted" data-testid="live-room" data-level="ok">{size}</p>}{list}</> : null;
  return (
    <><p className="wb-warn" role={s.level === 'paused' ? 'alert' : 'status'} data-testid="live-room" data-level={s.level}>
      <b>{s.level === 'paused' ? 'Live predictions are paused.' : 'Room is getting short.'}</b> {s.why.join('; ').replace(/^./, (c) => c.toUpperCase())}.{s.resume_when && ` They go on by themselves when ${s.resume_when}.`}{s.readings_taken === false && ' Readings are not stored now either.'} Nothing is deleted by itself.
    </p>{list}</>
  );
}

/** The title over stored predictions: while they are paused nothing about them is live. */
export const modeTitle = (title: string, live: boolean, paused: boolean) => (live && paused ? 'Paused: stored predictions, nothing new' : title);

export function LiveRoom({ server, onPaused }: { server: TwinServer; onPaused: (paused: boolean) => void }) {
  const [s, setS] = useState<Storage | null>(null);
  useEffect(() => {
    let off = false;
    const read = () => void server.request<{ on: boolean; storage?: Storage }>('/api/live').then((d) => { if (!off) setS(d.on ? d.storage ?? null : null); }).catch(() => undefined); // an older server has no such field
    read();
    const t = setInterval(read, 60000);
    return () => { off = true; clearInterval(t); };
  }, [server]);
  const paused = s?.level === 'paused';
  useEffect(() => onPaused(paused), [paused, onPaused]);
  return s && <Room s={s} />;
}
