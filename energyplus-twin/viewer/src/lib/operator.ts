/** The operator page without its drawing: the address, the way through the equipment, ages, marks of a minute, and what is missing. */

import type { UnitMode } from './units';
import type { Binding, Change, ForecastRow, Graph, Row } from './forecast';

export const VIEWS = ['watch', 'steps', 'calibrate'] as const;
export type ViewName = (typeof VIEWS)[number];
export type Address = { view: ViewName; forecast: string; minute: number | null; object: string; point: string; reference: string; alert: string };
export const HOME: Address = { view: 'watch', forecast: '', minute: null, object: '', point: '', reference: '', alert: '' };

/** null: the address is not one of this page. */
export function readAddress(hash: string): Address | null {
  const [name, query = ''] = hash.replace(/^#/, '').split('?');
  if (name !== 'operator') return null;
  const q = new URLSearchParams(query);
  const text = (key: string) => (q.get(key) ?? '').slice(0, 300);
  const minute = q.get('minute');
  return {
    view: VIEWS.find((v) => v === q.get('view')) ?? 'watch', forecast: text('forecast'), minute: minute && /^\d{1,8}$/.test(minute) ? Number(minute) : null,
    object: text('object'), point: text('point'), reference: text('reference'), alert: text('alert'),
  };
}

export function writeAddress(a: Address): string {
  const q = new URLSearchParams();
  if (a.view !== 'watch') q.set('view', a.view);
  for (const key of ['forecast', 'object', 'point', 'reference', 'alert'] as const) if (a[key]) q.set(key, a[key]);
  if (a.minute !== null) q.set('minute', String(a.minute));
  return `#operator${q.size ? `?${q}` : ''}`;
}

/** The way walked so far. Coming back to a place that is on it cuts the rest off, so it never goes round in circles. */
export const walked = (trail: string[], id: string): string[] => (trail.includes(id) ? trail.slice(0, trail.indexOf(id) + 1) : [...trail, id]);

const parentsOf = (graph: Graph, id: string): string[] => {
  const items = new Map(graph.equipment.map((e) => [e.id, e])), out = [id];
  for (let at = items.get(id)?.parent; at && !out.includes(at); at = items.get(at)?.parent) out.push(at);
  return out;
};
export const nameOf = (graph: Graph | null, id: string) => graph?.zones.find((z) => z.id === id)?.name ?? graph?.equipment.find((e) => e.id === id)?.name ?? id;
export const knows = (graph: Graph, id: string) => graph.zones.some((z) => z.id === id) || graph.equipment.some((e) => e.id === id);
/** Where a walk begins: the first air system, or the first zone of a building without one. */
export const firstPlace = (graph: Graph) => (graph.equipment.find((e) => e.category === 'air loop') ?? graph.zones[0] ?? graph.equipment[0])?.id ?? '';
/** The place of the drawing that stands for an object: itself, or the drawn equipment it is a part of. */
export const placeOf = (graph: Graph, id: string, drawn: Set<string>) => parentsOf(graph, id).find((p) => drawn.has(p)) ?? '';
/** The air system an object belongs to, by its parents, else one that serves its zone. */
export function loopOf(graph: Graph, id: string): string {
  const loops = graph.equipment.filter((e) => e.category === 'air loop');
  const up = parentsOf(graph, id);
  const zones = graph.zones.some((z) => z.id === id) ? [id] : graph.equipment.find((e) => e.id === id)?.serves ?? [];
  return (loops.find((l) => up.includes(l.id)) ?? loops.find((l) => l.serves?.some((z) => zones.includes(z))) ?? loops[0])?.id ?? '';
}
/** The one zone that an object means, or none when it serves several. */
export function zoneOf(graph: Graph, id: string): string {
  if (graph.zones.some((z) => z.id === id)) return id;
  const serves = graph.equipment.find((e) => e.id === id)?.serves ?? [];
  return serves.length === 1 ? serves[0] : '';
}
/** Forecast points of an object: its own first, then those of its parts. */
export function targetsOf(graph: Graph, id: string, targets: string[]): Binding[] {
  const usable = graph.bindings.filter((b) => b.status === 'ok' && b.object && targets.includes(b.point));
  return [...usable.filter((b) => b.object === id), ...usable.filter((b) => b.object !== id && parentsOf(graph, b.object!).includes(id))];
}

const UNITS: [number, string][] = [[86400, 'day'], [3600, 'hour'], [60, 'minute'], [1, 'second']];
export function duration(seconds: number): string {
  const [size, name] = UNITS.find(([s]) => Math.abs(seconds) >= s * (s === 86400 ? 2 : 1)) ?? UNITS[3];
  const n = Math.floor(Math.abs(seconds) / size);
  return `${n} ${name}${n === 1 ? '' : 's'}`;
}
/** Age of an instant. A clock that runs ahead is said, not hidden as zero. */
export function ageOf(iso: string | null | undefined, now: number): string {
  const seconds = iso ? (now - Date.parse(iso)) / 1000 : NaN;
  return !Number.isFinite(seconds) ? 'time not known' : seconds < -60 ? `${duration(seconds)} ahead of this computer` : `${duration(Math.max(0, seconds))} ago`;
}

export type Told = { value: number | null; unit: string | null; source: 'simulated' | 'measured' | 'command' | 'missing'; point: string | null; ts: string | null; age_s: number | null; quality: string | null; why?: string; needed?: string };
export type Side = Record<'temp_c' | 'humidity_ratio' | 'flow_kg_s', { simulated: Told; measured: Told }>;
export type Neighbour = { id: string; name: string; category: string; via: string };
export type Place = {
  forecast_id: string; minute: number; target: string; status: string; origin: string; equipment: { id: string; name: string; category: string; type: string | null; parts: string[]; serves: string[] };
  upstream: Neighbour[]; downstream: Neighbour[]; entering: Side; leaving: Side; heat: { sensible_w: { simulated: Told; measured: Told }; total_w: { simulated: Told; measured: Told }; what: string | null };
  points: { point: string; label: string | null; simulated: Told; measured: Told }[];
  commands: { point: string; label: string | null; requested: Told; accepted: Told; used: Told; applied: Told; feedback: Told; rule?: string }[];
};
export type Line = { name: string; simulated: Told; measured: Told };

/** Everything known about a place in lines of one kind. A point that is the same as a line above it is not repeated. */
export function linesOf(p: Place): Line[] {
  const sides = (['entering', 'leaving'] as const).flatMap((side) => ([['temp_c', 'temperature'], ['humidity_ratio', 'humidity ratio'], ['flow_kg_s', 'air flow']] as const).map(([key, name]) => ({ name: `${side === 'entering' ? 'Entering' : 'Leaving'} ${name}`, ...p[side][key] })));
  const heat = [{ name: 'Sensible heat', ...p.heat.sensible_w }, { name: 'Total heat', ...p.heat.total_w }];
  const seen = new Set(sides.flatMap((s) => [s.simulated.point, s.measured.point]).filter(Boolean));
  return [...p.points.filter((x) => !seen.has(x.simulated.point ?? x.point) && !seen.has(x.point)).map((x) => ({ name: x.label ?? x.point, simulated: x.simulated, measured: x.measured })), ...sides, ...heat];
}

/** Lines without any value, together where the same thing would supply them. */
export function missingOf(rows: Line[]): { names: string[]; why: string; needed: string }[] {
  const out = new Map<string, { names: string[]; why: string; needed: string }>();
  for (const r of rows) {
    if (r.simulated.source !== 'missing' || r.measured.source !== 'missing') continue;
    const needed = r.measured.needed ?? 'a sensor', key = `${needed}\n${r.measured.why}`;
    if (!out.has(key)) out.set(key, { names: [], why: r.measured.why ?? '', needed });
    out.get(key)!.names.push(r.name);
  }
  return [...out.values()];
}

export type Span = { from: number; to: number; text: string };
const joined = (rows: Row[], text: (r: Row) => string | null): Span[] => {
  const out: Span[] = [];
  for (const r of rows) {
    const t = text(r), last = out.at(-1);
    if (t === null) continue;
    if (last && last.text === t && last.to === r.k - 1) last.to = r.k;
    else out.push({ from: r.k, to: r.k, text: t });
  }
  return out;
};
/** Stretches of minutes in which the server withheld its forecast, and in which no reading could be used. */
export const withheldOf = (rows: Row[]) => joined(rows, (r) => (r.status === 'issued' ? null : r.status));
export const unusableOf = (rows: Row[]) => joined(rows, (r) => r.gap);
/** Stretches in which a command was too old and the model went on without it. Only commands of the same zones count, and all of them where no zone is known. */
export function expiredOf(changes: Change[], bindings: Binding[], zones: string[], last: number): Span[] {
  const near = new Set(bindings.filter((b) => b.kind === 'command' && b.twin && (!zones.length || !b.zones.length || b.zones.some((z) => zones.includes(z)))).map((b) => b.twin));
  const out: Span[] = [], open = new Map<string, Span>();
  for (const c of [...changes].sort((a, b) => a.k - b.k)) {
    const before = open.get(c.twin);
    if (before) { before.to = c.k - 1; open.delete(c.twin); }
    if (near.has(c.twin) && /^older than .* given back/.test(c.rule)) { const s = { from: c.k, to: last, text: c.twin }; open.set(c.twin, s); out.push(s); }
  }
  return out;
}
export const during = (spans: Span[], k: number) => spans.filter((s) => s.from <= k && k <= s.to);

/** The rows of one page that holds the chosen minute. The page stays still while the cursor moves inside it. */
export function pageOf(count: number, index: number, size: number): [number, number] {
  if (!size || size >= count) return [0, count];
  const from = Math.floor(index / size) * size;
  return [from, Math.min(count, from + size)];
}

/** What was compared, in words, with the size of the deviation and what healthy days allow. */
export type Deviation = { kind: string; test: string; sign: number; largest: number; limit: number };
export function deviationOf(e: Deviation, unit: string | null, mode: UnitMode = 'C'): { words: string; size: string; allowed: string } {
  const two = (v: number, sign = false) => `${sign && v > 0 ? '+' : ''}${Number(v.toPrecision(2))}`;
  const gap = (v: number, sign = false) => `${two(unit === 'degC' && mode === 'F' ? (v * 9) / 5 : v, sign)}${unit && unit !== '1' ? ` ${unit !== 'degC' ? unit : mode === 'F' ? '°F' : 'K'}` : ''}`;
  const up = e.sign > 0;
  if (e.kind === 'lag') return { words: `Readings are ${up ? 'late' : 'early'}`, size: `${e.largest} min`, allowed: `${e.limit} min` };
  if (e.kind === 'still') return { words: 'Reading does not move', size: `for ${e.limit} min or more`, allowed: `less than ${e.limit} min without a change` };
  if (e.test === 'for the opening') { // the logarithm of a ratio
    const part = (v: number) => `${two(100 * (Math.exp(v) - 1), true)} %`;
    return { words: `${up ? 'More' : 'Less'} air than the opening of the damper gives`, size: part(e.largest), allowed: `${part(-e.limit)} to ${part(e.limit)}` };
  }
  const words = e.test === 'jump' ? `Moved ${up ? 'up' : 'down'} all at once` : e.test.startsWith('against ') ? `Reads ${up ? 'more' : 'less'} than ${e.test.slice(8)} at a terminal says` : `Reads ${up ? 'more' : 'less'} than on healthy days`;
  return { words, size: gap(e.largest, true), allowed: gap(e.limit) };
}

/** How a deviation ended. Where judging only stopped, nobody knows whether it ended. */
export const reallyEnded = (closed: string) => /^(back inside|the value moved)/.test(closed);

export type NotJudged = { point: string; minutes: number; reasons: { reason: string; minutes: number }[] };
/** What an empty list of alerts is worth: which points were judged for less than half of the day, and why not. */
export function coverageOf(judged: Record<string, number>, lost: NotJudged[] = []): { points: { point: string; share: number; why: string }[]; none: boolean } {
  const points = Object.entries(judged).filter(([, share]) => share < 0.5).sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0]))
    .map(([point, share]) => ({ point, share, why: lost.find((l) => l.point === point)?.reasons[0]?.reason ?? '' }));
  return { points, none: Object.values(judged).every((s) => s === 0) };
}

/** Which earlier fits have looked at the held back bills. */
export const seenWords = (seen: { how: string; same_values?: boolean }[]) =>
  seen.length ? `${seen.every((s) => s.same_values !== false) ? 'These held back bills' : 'Bills of the days that are held back'} were ${[...new Set(seen.map((s) => s.how))].join(' and ')} before, so they prove less.` : '';

export type Reference = { reference_id: string; warning?: string | null; title: string; checked_by_note: string; created_at: string; model: { sha256: string }; weather: string; forecasts: { forecast_id: string; first_issue_at: string; trace_sha256: string }[] };
/** References that may judge a forecast, and the reason for each that may not. The server decides in the end. */
export function referencesFor(all: Reference[], f: Pick<ForecastRow, 'forecast_id' | 'model'>): { usable: Reference[]; refused: { reference: Reference; why: string }[] } {
  const usable: Reference[] = [], refused: { reference: Reference; why: string }[] = [];
  for (const r of all) {
    const why = r.model.sha256 !== f.model.sha256 ? 'it was learned with another model' : r.forecasts.some((x) => x.forecast_id === f.forecast_id) ? 'this day is one of its healthy days, and a day can not judge itself' : '';
    if (why) refused.push({ reference: r, why });
    else usable.push(r);
  }
  return { usable, refused };
}
export const healthyChoices = (all: ForecastRow[], f: ForecastRow) => all.filter((x) => x.state === 'done' && x.forecast_id !== f.forecast_id && x.model.sha256 === f.model.sha256);

/** What the page says about the connection. After a loss the old values stay until somebody asks for new ones. */
export type Link = { state: 'first' | 'ok' | 'lost' | 'back' | 'refused'; at: number | null; error: string };
export type Beat = { ok: true; now: number } | { ok: false; status: number; error: string };
export function linkAfter(link: Link, beat: Beat): Link {
  if (beat.ok) return link.at !== null && (link.state === 'lost' || link.state === 'back') ? { ...link, state: 'back', error: '' } : { state: 'ok', at: beat.now, error: '' };
  if (beat.status === 401 || beat.status === 403) return { state: 'refused', at: null, error: beat.error };
  return { ...link, state: 'lost', error: beat.error };
}

/** The page of this viewer on which a next call of the server is done. */
export function pageForCall(call: string): 'import' | 'calibrate' | null {
  return /\/api\/model\/(imports\/[^/]+\/verify)/.test(call) ? null : /\/api\/model\/(imports|candidates)/.test(call) ? 'import' : /\/api\/calibration\//.test(call) ? 'calibrate' : null;
}

export type BillRecord = { meter: string; fuel: string; start: string; end: string; value: number; unit: string; estimated: boolean };
const FUEL: Record<string, string> = { electricity: 'electricity', electric: 'electricity', gas: 'natural_gas', 'natural gas': 'natural_gas', natural_gas: 'natural_gas' };
/** Bills as lines of text: meter, fuel, first day, day of the next reading, value, unit and perhaps "estimated". A line that can not be read stops everything. */
export function readBills(text: string): BillRecord[] {
  const out: BillRecord[] = [];
  text.split(/\r?\n/).forEach((line, i) => {
    if (!line.trim() || (i === 0 && /^\s*meter\b/i.test(line))) return;
    const cells = line.split(line.includes('\t') ? '\t' : line.includes(';') ? ';' : ',').map((c) => c.trim());
    const bad = (why: string) => { throw new Error(`Line ${i + 1}: ${why}`); };
    if (cells.length < 6 || cells.length > 7) bad('write meter, fuel, from, to, value, unit and, if so, estimated');
    const [meter, fuel, start, end, value, unit, estimated = ''] = cells;
    if (!FUEL[fuel.toLowerCase()]) bad(`the fuel is electricity or gas, not “${fuel}”`);
    if (![start, end].every((d) => /^\d{4}-\d\d-\d\d$/.test(d))) bad('write days as 2026-01-31');
    if (!value || !Number.isFinite(Number(value))) bad(`“${value}” is no number; write a point for decimals and no separators`);
    if (estimated && !/^(yes|no|true|false|estimated|0|1)$/i.test(estimated)) bad(`“${estimated}” does not say whether the reading was estimated`);
    out.push({ meter, fuel: FUEL[fuel.toLowerCase()], start, end, value: Number(value), unit, estimated: /^(yes|true|estimated|1)$/i.test(estimated) });
  });
  if (!out.length) throw new Error('There is no bill in this text.');
  return out;
}
