import { useEffect, useState } from 'react';
import { fetchPointHistory, findPoint, type HistoryPoint, nfNow } from './nfApi';

export type RealZone = { c: number | null; at: number | null; name: string; error: string; history: HistoryPoint[] };
const EMPTY: RealZone = { c: null, at: null, name: '', error: '', history: [] };
const KEEP_MS = 6 * 3600000;
const STALE_MS = 10 * 60000;

/** The field sensor from Normal Framework: found once, then only its newest history is read. */
export function useRealZone(wanted: string, forced: 'C' | 'F' | ''): RealZone {
  const [zone, setZone] = useState<RealZone>(EMPTY);
  useEffect(() => {
    if (!wanted) return;
    let off = false;
    let timer = 0;
    let point: { uuid: string; name: string; unit: 'C' | 'F' } | null = null;
    let history: HistoryPoint[] = [];
    const look = async () => {
      try {
        if (!point) {
          const p = await findPoint(wanted);
          point = { uuid: p.uuid, name: p.name, unit: forced || (/FAHRENHEIT/i.test(p.units || '') ? 'F' : 'C') };
        }
        const now = nfNow();
        const from = history.length ? history[history.length - 1].t + 1000 : now - KEEP_MS;
        const more = await fetchPointHistory(point.uuid, new Date(from).toISOString(), new Date(now + 5000).toISOString(), point.unit);
        history = [...history, ...more].filter((p) => p.t > now - KEEP_MS);
        const last = history[history.length - 1];
        const fresh = last && now - last.t < STALE_MS;
        if (!off) setZone({ c: fresh ? last.c : null, at: last?.t ?? null, name: point.name, error: fresh ? '' : 'no new value', history });
      } catch (e) {
        if (!off) setZone((z) => ({ ...z, c: null, error: String((e as Error).message) }));
      }
      if (!off) timer = window.setTimeout(look, 20000);
    };
    void look();
    return () => {
      off = true;
      clearTimeout(timer);
    };
  }, [wanted, forced]);
  return zone;
}
