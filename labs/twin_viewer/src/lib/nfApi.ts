/**
 * Normal Framework polling — mirrors labs/tutorial10/nf_app/static/twin_points.js (simplified for the viewer).
 * Historical bench reads use GET /api/v1/point/data (GetData RPC, 7-day default retention).
 */

import { emptySignals, type TwinSignals } from './liveTypes';
import { cFromRaw } from './units';

type PointRow = { uuid: string; name: string; latestValue?: Record<string, unknown>; units?: string; protocolId?: string };
type Sample = { value: number; at: number } | null;

const SAMPLE_KEYS = [
  'bop_zone_temp_c',
  'bop_outdoor_temp_c',
  'bop_hp_power_w',
  'bop_floor_heat_w',
  'bop_setpoint_c',
  'bop_heat_setpoint_c',
  'bop_cdl_heating',
  'bop_next_heating',
  'bop_next_cooling',
  'bop_mode',
  'bop_sim_time_h',
  'bop_step_s',
  'bop_running',
  'bop_seq',
] as const;

let clockOffset = 0;
export function noteDate(response: Response): void {
  const at = Date.parse(response.headers.get('Date') || '');
  if (Number.isFinite(at)) clockOffset = at - Date.now();
}
export const nfNow = () => Date.now() + clockOffset;

function parsePoint(p: PointRow): Sample {
  const lv = p.latestValue || {};
  const raw = ['double', 'real', 'int', 'value'].map((k) => lv[k]).find((x) => x !== undefined && x !== null && x !== '');
  const value = Number(raw);
  const at = Date.parse(String(lv.ts || ''));
  if (raw === undefined || !Number.isFinite(value) || !Number.isFinite(at)) return null;
  return { value, at };
}

export type Binding = { site: string; equipment: string; points: Record<string, string> } | null;

export async function readAllPoints(): Promise<PointRow[]> {
  const all: PointRow[] = [];
  const size = 200;
  for (let page = 0; page < 100; page++) {
    const r = await fetch(`/api/v1/point/points?layer=automation&page_size=${size}&page_offset=${page * size}`, {
      cache: 'no-store',
    });
    noteDate(r);
    if (!r.ok) throw new Error(`points HTTP ${r.status}`);
    const body = await r.json();
    const pts: PointRow[] = body.points || [];
    if (page && pts.length && pts[0].uuid === all[0]?.uuid) break;
    all.push(...pts);
    if (pts.length < size) break;
  }
  return all;
}

export function selectPoints(points: PointRow[], binding: Binding): Record<string, Sample> {
  const out: Record<string, Sample> = {};
  const byId = new Map(points.map((p) => [String(p.uuid), p]));
  for (const label of SAMPLE_KEYS) {
    if (binding?.points) {
      const p = byId.get(String(binding.points[label]));
      out[label] = p ? parsePoint(p) : null;
    } else {
      const named = points.filter((p) => p.name === label);
      out[label] = named.length === 1 ? parsePoint(named[0]) : null;
    }
  }
  return out;
}

const STALE_AFTER_S = 120;
const flag = (s: Sample | undefined): boolean | null => (s ? Boolean(s.value) : null);

export function viewFromSelected(selected: Record<string, Sample>, last: TwinSignals | null): TwinSignals {
  const seq = selected.bop_seq;
  if (!seq) {
    if (last) return { ...last, status: 'stale', statusDot: 'warn' };
    return emptySignals('unavailable');
  }
  const age = Math.max(0, (nfNow() - seq.at) / 1000);
  const running = Boolean(selected.bop_running?.value);
  const stopped = selected.bop_running?.value === 0;
  const state = stopped ? 'stopped' : running && age > STALE_AFTER_S ? 'paused' : running ? 'running' : 'simulated';
  const zone = selected.bop_zone_temp_c?.value ?? null;
  const outdoor = selected.bop_outdoor_temp_c?.value ?? null;
  const hpW = selected.bop_hp_power_w?.value ?? selected.bop_floor_heat_w?.value ?? null;
  const sp = selected.bop_heat_setpoint_c?.value ?? selected.bop_setpoint_c?.value ?? null;
  const simH = selected.bop_sim_time_h?.value ?? null;
  const heatOn = selected.bop_cdl_heating?.value;
  return {
    zoneC: zone,
    outdoorC: outdoor,
    setpointC: sp,
    hpKw: hpW !== null && hpW !== undefined ? hpW / 1000 : null,
    heatOn: heatOn === undefined || heatOn === null ? null : Boolean(heatOn),
    callHeat: flag(selected.bop_next_heating),
    callCool: flag(selected.bop_next_cooling),
    cdlMode: selected.bop_mode?.value === 1,
    seq: seq.value,
    simHours: simH,
    stepLabel: simH !== null && simH !== undefined ? `t ${simH.toFixed(2)} h` : '—',
    status: stopped ? 'stopped' : (state as TwinSignals['status']),
    statusDot: state === 'running' ? 'ok' : state === 'paused' ? 'warn' : stopped ? 'off' : 'ok',
    epOverlayHour: simH !== null && simH !== undefined ? Math.floor(simH) % 8760 : null,
    surfByName: new Map(),
  };
}

export async function findBenchPoint(name: string, layer: string): Promise<PointRow | null> {
  const r = await fetch(`/api/v1/point/points?page_size=500&layer=${encodeURIComponent(layer)}`, { cache: 'no-store' });
  noteDate(r);
  if (!r.ok) return null;
  const pts = ((await r.json()).points || []) as PointRow[];
  const hits = pts.filter((p) => p.name === name);
  return hits.length === 1 ? hits[0] : null;
}

/** All points of a layer. The list is large, so a page asks for it once and then picks its points from it. */
export async function layerPoints(layer = BENCH_LAYER_DEFAULT): Promise<PointRow[]> {
  const r = await fetch(`/api/v1/point/points?page_size=500&layer=${encodeURIComponent(layer)}`, { cache: 'no-store' });
  noteDate(r);
  if (!r.ok) throw new Error(`points HTTP ${r.status}`);
  return (await r.json()).points || [];
}

/** One point by name, BACnet object (ai.12) or UUID. */
export function pickPoint(points: PointRow[], wanted: string): PointRow {
  const hits = points.filter((p) => p.uuid === wanted || p.name === wanted || p.protocolId === wanted);
  if (hits.length !== 1) throw new Error(`${hits.length} points match "${wanted}"`);
  return hits[0];
}

export type HistoryPoint = { t: number; c: number };
export type RawPoint = { t: number; v: number };

/** GET /api/v1/point/data in the unit of the point — returns empty array on failure (no fabricated points). */
export async function fetchPointData(uuid: string, fromIso: string, toIso: string): Promise<RawPoint[]> {
  const q = new URLSearchParams({
    uuids: uuid,
    from: fromIso,
    to: toIso,
    count: '500',
  });
  const r = await fetch(`/api/v1/point/data?${q}`, { cache: 'no-store' });
  noteDate(r);
  if (!r.ok) return [];
  const body = await r.json();
  const vec = (body.data || []).find((d: { uuid: string }) => d.uuid === uuid) || body.data?.[0];
  if (!vec?.values?.length) return [];
  return vec.values
    .map((v: { real?: number; double?: number; ts?: string }) => ({ t: Date.parse(v.ts || ''), v: Number(v.real ?? v.double) }))
    .filter((p: RawPoint) => Number.isFinite(p.t) && Number.isFinite(p.v));
}

export async function fetchPointHistory(uuid: string, fromIso: string, toIso: string, unit: 'C' | 'F' = 'C'): Promise<HistoryPoint[]> {
  return (await fetchPointData(uuid, fromIso, toIso)).map(({ t, v }) => ({ t, c: cFromRaw(v, unit) }));
}

/** Match twin_bar.js: bench points live on the `default` BACnet layer unless overridden. */
export const BENCH_LAYER_DEFAULT = 'default';

export function loadBinding(): Binding {
  try {
    const raw = localStorage.getItem('twin_binding');
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function saveBindingFromResult(result: unknown): void {
  const pub = (result as { publication?: { complete?: boolean; kind?: string; site?: string; equipment?: string; acknowledged?: { label: string; uuid: string }[] } })
    ?.publication;
  if (!pub?.complete || pub.kind !== 'sample' || !pub.acknowledged) return;
  const binding = {
    site: pub.site,
    equipment: pub.equipment,
    points: Object.fromEntries(pub.acknowledged.map((a) => [a.label, a.uuid])),
  };
  localStorage.setItem('twin_binding', JSON.stringify(binding));
}