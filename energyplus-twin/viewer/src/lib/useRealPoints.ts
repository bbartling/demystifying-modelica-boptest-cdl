import { useEffect, useMemo, useState } from 'react';
import { fetchPointData, type HistoryPoint, layerPoints, nfNow, type RawPoint } from './nfApi';
import { pickPoint } from './binding';
import type { PointBinding } from './twinConfig';
import { type Quantity, quantityOf, toSi } from './units';

/** Newest value of a field sensor in SI (°C, Pa); null when it is missing or older than ten minutes. */
export type RealPoint = { value: number | null; at: number | null; name: string; quantity: Quantity; unit?: string; error: string; history: RawPoint[] };
export type RealZone = { c: number | null; at: number | null; name: string; error: string; history: HistoryPoint[] };
type Found = { uuid: string; name: string; unit: string };

const KEEP_MS = 6 * 3600000;
const STALE_MS = 10 * 60000;
const EVERY_MS = 20000;
const nothing = (name: string, error: string): RealPoint => ({ value: null, at: null, name, quantity: 'none', error, history: [] });
const iso = (t: number) => new Date(t).toISOString();

/** Field sensors from Normal Framework: found once in one list, then only the newest history of each is read. */
export function useRealPoints(bindings: PointBinding[]): Record<string, RealPoint> {
  const [points, setPoints] = useState<Record<string, RealPoint>>({});
  const key = JSON.stringify(bindings);
  useEffect(() => {
    const wanted = JSON.parse(key) as PointBinding[];
    if (!wanted.length) return;
    let off = false;
    let timer = 0;
    const found = new Map<string, Found>();
    const seen: Record<string, RealPoint> = {};
    const read = async (b: PointBinding) => {
      const p = found.get(b.id)!;
      const now = nfNow();
      const old = seen[b.id]?.history ?? [];
      const from = old.length ? old[old.length - 1].t + 1000 : now - KEEP_MS;
      const more = await fetchPointData(p.uuid, iso(from), iso(now + 5000));
      const history = [...old, ...more.map(({ t, v }) => ({ t, v: toSi(v, p.unit) }))].filter((q) => q.t > now - KEEP_MS);
      const last = history[history.length - 1];
      const fresh = last && now - last.t < STALE_MS;
      seen[b.id] = { value: fresh ? last.v : null, at: last?.t ?? null, name: p.name, quantity: quantityOf(p.unit), unit: p.unit, error: fresh ? '' : 'no new value', history };
    };
    const look = async () => {
      try {
        const missing = wanted.filter((b) => !found.has(b.id));
        const list = missing.length ? await layerPoints() : [];
        for (const b of missing) {
          try {
            const p = pickPoint(list, b.real_point);
            found.set(b.id, { uuid: p.uuid, name: p.name, unit: b.real_unit || p.units || '' });
          } catch (e) {
            seen[b.id] = nothing(b.real_point, (e as Error).message);
          }
        }
        for (const b of wanted) if (found.has(b.id)) await read(b);
      } catch (e) {
        for (const b of wanted) seen[b.id] = { ...(seen[b.id] ?? nothing(b.real_point, '')), value: null, error: (e as Error).message };
      }
      if (off) return;
      setPoints({ ...seen });
      timer = window.setTimeout(look, EVERY_MS);
    };
    void look();
    return () => {
      off = true;
      clearTimeout(timer);
    };
  }, [key]);
  return points;
}

/** The zone sensor in the shape of the thermostat panel. */
export function useZoneOf(p: RealPoint | undefined): RealZone {
  return useMemo(() => ({ c: p?.value ?? null, at: p?.at ?? null, name: p?.name ?? '', error: p?.error ?? '', history: (p?.history ?? []).map(({ t, v }) => ({ t, c: v })) }), [p]);
}
