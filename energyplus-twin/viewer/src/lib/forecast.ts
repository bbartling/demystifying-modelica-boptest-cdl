/** One-minute forecasts: types of the server and the arithmetic of the drawing. No value is made up here; a gap stays a gap. */

import { newKey, type TwinServer } from './twinServer';

export type Binding = { point: string; kind: 'observation' | 'command' | 'feedback' | 'forecast'; twin: string | null; unit: string | null; twin_unit: string | null; status: string; why: string; candidates: string[]; object: string | null; node: string | null; zones: string[]; equipment: string[] };
export type Errors = { n: number; mae: number; rmse: number; bias: number; worst: { target: string; error: number }[] };
export type PointScore = { unit: string | null; intervals: number; scored: number; coverage: number | null; not_scored: Record<string, number>; better_than_nothing_changes?: boolean; periods: Record<string, { prediction: Errors | null; simulation_alone: Errors | null; nothing_changes: Errors | null }> };
export type ForecastRow = { claim_condition?: string | null; availability?: string;
  forecast_id: string; created_at: string; title: string; state: 'queued' | 'running' | 'done' | 'failed' | 'cancelled' | 'interrupted'; error: string | null; claim: 'causal' | 'retrospective' | 'conditional'; origin: 'synthetic' | 'recorded';
  trace_id: string; tz: string | null; first_issue_at: string; last_target: string; steps: number; steps_stored: number; targets: string[]; model: { sha256: string; version_id?: string; revision: number | null; weather_sha256: string | null; selector: string }; reference_score?: import('./identity').Score | null;
};
export type Forecast = ForecastRow & { claim_text: string; engine: { version: string; build: string }; config: Record<string, unknown>; bindings: Binding[]; result: null | { score: Record<string, PointScore>; chain: string; wall_s: number; step_ms: Record<string, number>; excluded_readings: Record<string, number>; refused_readings: number; issued: number; withheld?: number; coverage?: number | null } };
export type Row = { k: number; target: string; status: string; predicted: number | null; simulated: number | null; measured: number | null; last_known: number | null; band: number | null; gap: string | null; outside: boolean | null };
export type Series = { forecast_id: string; point: string; unit: string | null; claim: Forecast['claim']; origin: Forecast['origin']; binding: Binding; rows: Row[] };
export type Input = { value?: number; requested?: number | null; used?: number | null; rule: string; point?: string; event?: string; receipt?: string; revision?: number; age_s?: number };
export type Step = { k: number; issue_at: string; cutoff: string; target: string; status: string; why: string[]; chain: string; weather: Record<string, Input>; weather_used: Record<string, number | null>; commands: Record<string, Input>; applied: Record<string, number | null>; predictions: Record<string, { simulated: number | null; correction: number | null; value: number | null; last: number | null; last_event: string | null; last_age_s: number | null }> };
export type Change = { k: number; issue_at: string; twin: string; requested: number | null; used: number | null; actuator: number | null; rule: string };
export type Equipment = { id: string; category: string; name: string; parent?: string | null; serves?: string[] };
export type Graph = { building?: string | null; zones: { id: string; name: string }[]; equipment: Equipment[]; connections: { from: string; to: string }[]; bindings: Binding[] };

/** Starts without an answer yet, by server: what was asked and its key. Kept outside the page, which may be left and opened again. */
const unanswered = new Map<string, { asked: string; key: string }>();

/** Start a forecast. Until the server accepts it, the same request keeps its key, so trying again after a lost answer or a full queue makes no second forecast. */
export async function startForecast(server: Pick<TwinServer, 'url' | 'request'>, body: Record<string, unknown>): Promise<Forecast> {
  const asked = JSON.stringify(body);
  const before = unanswered.get(server.url);
  const mine = before?.asked === asked ? before : { asked, key: newKey() };
  unanswered.set(server.url, mine);
  const accepted = await server.request<Forecast>('/api/forecasts', { body, timeoutMs: 60000, key: mine.key });
  if (unanswered.get(server.url) === mine) unanswered.delete(server.url);
  return accepted;
}

export const CLAIM: Record<Forecast['claim'], string> = { causal: 'Forecast', retrospective: 'Hindsight, no forecast', conditional: 'Assumed weather, no forecast' };
export const STATE: Record<Forecast['state'], string> = { queued: 'Waiting', running: 'Running', done: 'Finished', failed: 'Failed', cancelled: 'Stopped', interrupted: 'Interrupted' };
/** Errors of two forecasts say something about each other only over the same minutes of the same recording. */
export const comparable = (a: ForecastRow, b: ForecastRow | null | undefined) => !!b && a.trace_id === b.trace_id && a.first_issue_at === b.first_issue_at && a.last_target === b.last_target;

export const running = (f: Pick<ForecastRow, 'state'> | null) => f?.state === 'queued' || f?.state === 'running';

/** Milliseconds from UTC to the building's clock at an instant. */
export function offsetAt(t: number, tz: string): number {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-GB', { timeZone: tz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric' }).formatToParts(t).map((x) => [x.type, Number(x.value)]));
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) - Math.floor(t / 60_000) * 60_000;
}

/** The time as the building reads it, whatever the time zone of the browser. */
export const clock = (iso: string, tz: string | null | undefined) => new Date(iso).toLocaleString('en-GB', { timeZone: tz || 'UTC', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) + (tz ? '' : ' UTC');

/** Lines for an SVG path. A missing value or a missing minute begins a new line, so a gap is never bridged. */
export function lines(rows: { target: string; v: number | null }[], x: (t: number) => number, y: (v: number) => number): string {
  let d = '';
  let before: number | null = null;
  for (const r of rows) {
    const t = Date.parse(r.target);
    if (r.v == null) { before = null; continue; }
    d += `${before != null && t - before <= 60_000 ? 'L' : 'M'}${x(t).toFixed(1)} ${y(r.v).toFixed(1)}`;
    before = t;
  }
  return d;
}

/** The area between two curves, in pieces where both exist. */
export function band(rows: { target: string; low: number | null; high: number | null }[], x: (t: number) => number, y: (v: number) => number): string {
  const pieces: { t: number; low: number; high: number }[][] = [];
  let open = false;
  for (const r of rows) {
    if (r.low == null || r.high == null) { open = false; continue; }
    if (!open) pieces.push([]);
    open = true;
    pieces[pieces.length - 1].push({ t: Date.parse(r.target), low: r.low, high: r.high });
  }
  return pieces.map((p) => `M${p.map((q) => `${x(q.t).toFixed(1)} ${y(q.high).toFixed(1)}`).join('L')}L${[...p].reverse().map((q) => `${x(q.t).toFixed(1)} ${y(q.low).toFixed(1)}`).join('L')}Z`).join('');
}

/** Round numbers for an axis, about n of them. */
export function ticks(low: number, high: number, n = 4): number[] {
  const raw = (high - low) / n || 1;
  const size = 10 ** Math.floor(Math.log10(raw));
  const step = ([1, 2, 5, 10].find((m) => m * size >= raw) ?? 10) * size;
  const out = [];
  for (let v = Math.ceil(low / step) * step; v <= high + step * 1e-9; v += step) out.push(Number(v.toPrecision(12)));
  return out;
}

export type Place = { id: string; name: string; category: string; column: number; row: number; kind: 'unit' | 'terminal' | 'zone' };

/** Columns for the shared unit, the terminals and the zones of one air loop, from the graph alone. Any number of zones. */
export function layout(graph: Graph, loop: string): { places: Place[]; links: [string, string][]; columns: number } {
  const items = new Map(graph.equipment.map((e) => [e.id, e]));
  const rootOf = (e: Equipment) => {
    let at: Equipment = e;
    while (at.parent && items.has(at.parent)) at = items.get(at.parent)!;
    return at.id;
  };
  const own = graph.equipment.filter((e) => e.id !== loop && rootOf(e) === loop);
  const parts = own.filter((e) => /coil$|^fan$|outdoor air mixer/.test(e.category));
  const inner = new Set(parts.map((e) => e.id));
  const next = new Map(graph.connections.filter((c) => inner.has(c.from) && inner.has(c.to)).map((c) => [c.from, c.to]));
  const reached = new Set(next.values());
  const chain: string[] = [];
  for (const start of parts.filter((e) => !reached.has(e.id))) for (let at: string | undefined = start.id; at && !chain.includes(at); at = next.get(at)) chain.push(at);
  const served = new Set(items.get(loop)?.serves ?? []);
  const zones = graph.zones.filter((z) => served.has(z.id));
  const places: Place[] = chain.map((id, i) => ({ id, name: items.get(id)!.name, category: items.get(id)!.category, column: i, row: (zones.length - 1) / 2, kind: 'unit' }));
  const links: [string, string][] = chain.slice(1).map((id, i) => [chain[i], id]);
  zones.forEach((z, row) => {
    const t = graph.equipment.find((e) => e.category === 'air terminal' && e.serves?.includes(z.id));
    if (t) {
      places.push({ id: t.id, name: t.name, category: t.category, column: chain.length, row, kind: 'terminal' });
      if (chain.length) links.push([chain[chain.length - 1], t.id]);
      links.push([t.id, z.id]);
    }
    places.push({ id: z.id, name: z.name, category: 'zone', column: chain.length + 1, row, kind: 'zone' });
  });
  return { places, links, columns: chain.length + 2 };
}

/** Points of a place, also those of parts inside it that are not drawn by themselves (the reheat coil of a terminal). */
export function pointsOf(graph: Graph, id: string, drawn: Set<string>): Binding[] {
  const items = new Map(graph.equipment.map((e) => [e.id, e]));
  return graph.bindings.filter((b) => {
    if (b.status !== 'ok' || !b.object) return false;
    let at: string | null | undefined = b.object;
    while (at && !drawn.has(at)) at = items.get(at)?.parent;
    return at === id;
  });
}
