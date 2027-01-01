import { useEffect, useMemo, useState } from 'react';
import { fetchPointData, type HistoryPoint, layerPoints, nfNow, type RawPoint } from './nfApi';
import { type DevicePoint, pickPoint } from './binding';
import type { PointBinding } from './twinConfig';
import { type Quantity, quantityOf, sensorUnit, toSi } from './units';

/** Newest value of a field sensor in SI (°C, Pa); null when it is missing, older than ten minutes or from the future. `last` is what was seen last, whatever its age, and `failed` tells that the newest try to read did not work. */
export type RealPoint = { value: number | null; last: number | null; failed: boolean; point?: DevicePoint; at: number | null; name: string; quantity: Quantity; unit?: string; error: string; history: RawPoint[] };
export type RealZone = { c: number | null; at: number | null; name: string; error: string; history: HistoryPoint[] };
type Found = { point: DevicePoint; uuid: string; name: string; unit: string };

const KEEP_MS = 6 * 3600000;
const STALE_MS = 10 * 60000;
const AHEAD_MS = 5000;
const EVERY_MS = 20000;
const AGAIN_MS = 10 * 60000; // a unit or a device can change while the page is open
const nothing = (name: string, error: string): RealPoint => ({ value: null, last: null, failed: true, at: null, name, quantity: 'none', error, history: [] });
/** The newest sample of a history in any order, and why its value may not be shown as the present one. */
export function newestOf(history: RawPoint[], now: number): { value: number | null; last: number | null; at: number | null; error: string } {
  const last = history.reduce<RawPoint | null>((a, b) => (a && a.t >= b.t ? a : b), null);
  const error = !last ? 'no value' : now - last.t >= STALE_MS ? 'no new value' : last.t - now > AHEAD_MS ? 'its time is in the future' : '';
  return { value: last && !error ? last.v : null, last: last?.v ?? null, at: last?.t ?? null, error };
}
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
    let listed = 0;
    const found = new Map<string, Found>();
    const seen: Record<string, RealPoint> = {};
    const read = async (b: PointBinding) => {
      const p = found.get(b.id)!;
      const now = nfNow();
      const old = seen[b.id]?.history ?? [];
      const from = old.length ? old[old.length - 1].t + 1000 : now - KEEP_MS;
      const more = await fetchPointData(p.uuid, iso(from), iso(now + AHEAD_MS), true);
      const history = [...old, ...more.map(({ t, v }) => ({ t, v: toSi(v, p.unit) }))].filter((q) => q.t > now - KEEP_MS);
      seen[b.id] = { ...newestOf(history, now), failed: false, point: p.point, name: p.name, quantity: quantityOf(p.unit), unit: p.unit, history };
    };
    const lost = (b: PointBinding, e: Error) => { seen[b.id] = { ...(seen[b.id] ?? nothing(b.real_point, '')), value: null, failed: true, error: e.message }; };
    const look = async () => {
      try {
        const all = Date.now() - listed > AGAIN_MS;
        const missing = wanted.filter((b) => all || !found.has(b.id));
        const list = missing.length ? await layerPoints() : [];
        if (all) listed = Date.now();
        for (const b of missing) {
          try {
            const p = pickPoint(list, b.real_point);
            const unit = sensorUnit(b.id, p.units, b.real_unit, b.pin?.unit);
            const had = found.get(b.id);
            if (had && (had.unit !== unit || had.uuid !== p.uuid)) delete seen[b.id]; // its history has other units or is of another sensor
            found.set(b.id, { point: p, uuid: p.uuid, name: p.name, unit });
          } catch (e) {
            found.delete(b.id);
            seen[b.id] = nothing(b.real_point, (e as Error).message);
          }
        }
        for (const b of wanted) if (found.has(b.id)) await read(b).catch((e: Error) => lost(b, e));
      } catch (e) {
        for (const b of wanted) lost(b, e as Error);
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
