import { answer, direct, holdHook } from './direct';

/** Older than this, a value is history and not "now". The clock of the page decides, also when nothing answers any more. */
export const FRESH_MS = 300000;
export const isFresh = (p: { at: string; good: boolean }, now: number) => p.good && Math.abs(now - Date.parse(p.at)) <= FRESH_MS;
/** The room that a point of the model belongs to. `zone_temp_c` names no room, so it counts only where there is one room. */
export const zoneOf = (zones: { id: string }[], twin: string) => (twin === 'zone_temp_c' ? (zones.length === 1 ? 0 : -1) : zones.findIndex((z) => twin === `${z.id.slice(z.id.indexOf(':') + 1)}.temp_c`));

/** What the office and the site both know: how far the project is, and what the sensors say. */
export interface Live { state: 'off' | 'warming' | 'live' | 'silent' | 'other'; practice: boolean; can_practice: boolean; text: string; age_s: number | null; source?: Source; control?: Control | null; raw: Raw }
/** What the twin server says about the link. last.weather names a point where a reading was used, and none where EnergyPlus got a constant. */
export interface Raw { session?: string | null; points: { point: string; kind: string; twin: string; sent_by?: string[] }[]; last?: { status?: string; why?: string[]; weather?: Record<string, { value: number; point?: string }> }; score?: { points?: Record<string, { compared: number; rmse_of_simulation_alone: number | null }> } }
/** Where the readings come from. sensor: somebody sends them as measured, and this page can not check that. bacnet: the hook on this platform read them and sent them. */
export type Source = 'practice' | 'bacnet' | 'sensor';
/** What became of a turned thermostat. unsure: it may have been taken. replaced: somebody else turned it meanwhile. */
export type Took = 'taken' | 'refused' | 'unsure' | 'replaced';
/** The thermostat that decides now. `silent`: it stopped, and this is what it said last. `writes`: what its calls reach. `wants`: its calls, when no relay is read. */
export interface Control { heat_c: number; cool_c: number; held: boolean; writes: 'practice' | 'relays' | 'nothing'; wants?: { heat: boolean; cool: boolean } | null; silent?: boolean }
export interface Calibration { bills?: number[] | null; model?: number[]; before?: number[]; nmbe?: number; cvrmse?: number; pass?: boolean; practice?: boolean; basis?: string; working?: boolean; error?: string }
export interface Project { id: string; name: string; advanced?: string; site?: string; rooms: number; comfort: { season: string; what: string; count: number; rooms: number }[]; calibration: Calibration; live: Live }
export interface Minute { target: string; measured: number | null; simulated: number | null; warm: boolean }

export async function get<T>(path: string): Promise<T> {
  const own = await direct();
  if (own) return (await answer(own, path)) as T;
  const r = await fetch(`data/${path}`, { signal: AbortSignal.timeout(20000) }), body = await r.json();
  if (!r.ok) throw new Error(body.error || r.statusText);
  return body;
}
export async function send(path: string, body: unknown) {
  if (await direct()) throw new Error('This app comes with its building');
  const r = await fetch(`data/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) throw Object.assign(new Error((await r.json()).error || r.statusText), { status: r.status });
}
/** Turns the thermostat that was shown, or gives it back to its schedule. It decides by itself what the relays do. The link is looked at once more:
 *  an order that waited while a practice link or another building came goes nowhere. */
export async function hold(id: string, setpoints: [number, number] | null, session: string | null): Promise<Took> {
  const now = await get<Live>(`${id}/live`);
  if (!session || now.raw.session !== session || !now.control || now.control.silent) return 'refused';
  if (await direct()) return holdHook(setpoints);
  return send(`${id}/hold`, setpoints).then(() => 'taken', (e) => (e.status === 422 || e.status === 404 ? 'refused' : 'unsure'));
}
/** The last hours of one sensor beside EnergyPlus alone. The corrected prediction would follow a drifting sensor and hide the drift.
 *  null: another link runs by now than the one on the screen, so the curve belongs to that one. */
export async function trend(id: string, point: string, session: string | null): Promise<Minute[] | null> {
  const doc = await get<{ session?: string | null; rows: (Minute & { status?: string })[] }>(`${id}/trend/${encodeURIComponent(point)}`);
  if ((doc.session ?? null) !== session) return null;
  return doc.rows.map((r) => (r.status === 'withheld' ? { ...r, simulated: null } : r)); // EnergyPlus went on with weather that was too old: no comparison
}
/** Shows the curve and keeps it up. A late answer, or one of another link, changes nothing. Returns what ends it. */
export function follow(id: string, point: string, session: string | null, show: (rows: Minute[]) => void, every: number) {
  let alive = true, asked = 0, drawn = 0;
  const read = () => { const mine = ++asked; return trend(id, point, session).then((rows) => { if (alive && rows && mine > drawn) { drawn = mine; show(rows); } }, () => undefined); };
  void read();
  const timer = setInterval(read, every);
  return () => { alive = false; clearInterval(timer); };
}
/** The newest minute of a room that has both: what the sensor says and what EnergyPlus says. held: the twin server withheld its prediction, so the difference says nothing. */
export interface Pair { point: string; twin: string; at: string; sensor: number; model: number; good: boolean; held?: boolean }
/** The newest value of any point of the link: a sensor, a command, or what a relay or a valve reports. comparable: it and EnergyPlus are of the same time. */
export interface Reading { point: string; kind: string; twin: string | null; unit: string | null; value: number | null; age_s: number | null; simulated: number | null; comparable?: boolean; event?: string | null; source?: 'web' | null }
export const roomSensors = (live: { raw: Pick<Raw, 'points'> }) => live.raw.points.filter((p) => p.kind === 'observation' && /(^zone_temp_c|\.temp_c)$/.test(p.twin));

/** How far the model is from the sensor: the mean size of the difference and its direction, in °C. */
export function miss(rows: Minute[]) {
  const d = rows.filter((r) => r.warm && r.measured !== null && r.simulated !== null).map((r) => r.measured! - r.simulated!);
  return d.length ? { count: d.length, size: d.reduce((a, x) => a + Math.abs(x), 0) / d.length, bias: d.reduce((a, x) => a + x, 0) / d.length } : null;
}
export const LIMIT_C = 1.1; // about 2 °F: more than this between sensor and model is worth a look

/** Why there is no comparison now, in words for the page. */
export const heldWhy = (live: Live | null) => { const why = (live?.raw.last?.why ?? []).join(' '); return why.includes('dry_bulb') ? 'Outdoor temperature too old' : why.includes('missed') ? 'Model was late' : 'No comparison now'; };
/** The weather that nobody sent: EnergyPlus got a constant for it. */
export function assumedOf(live: Live | null): string[] {
  const w = live?.raw.last?.weather ?? {}, none = (n: string) => !!w[n] && !w[n].point;
  const direct = none('direct_w_m2'), diffuse = none('diffuse_w_m2');
  return [...(direct && diffuse ? ['no sun'] : direct ? ['no direct sun'] : diffuse ? ['no diffuse sun'] : []), ...(none('relative_humidity_pct') ? ['50% humidity'] : []), ...(none('wind_speed_m_s') ? [none('wind_direction_deg') ? 'a light wind from the north' : 'a light wind'] : none('wind_direction_deg') ? ['wind from the north'] : [])];
}
export const ENOUGH = 30; // minutes of a room that the twin server scored

/** What can be said about the whole building. Now: every room that reports counts, also one without a history. Over time: the last three hours of each room with enough minutes, and that are 80 % of them.
 *  Nothing is said while the model warms up, and no comparison is one while the newest prediction is withheld, whatever was there a minute before. */
export function verdict(live: Live, rooms: Pair[], now: number): { lamp: 'green' | 'amber' | 'red'; text: string; fresh: number; sensors: number; far: number; known: number } {
  const score = live.raw.score?.points ?? {}, sensors = roomSensors(live).length, fresh = rooms.filter((p) => isFresh(p, now)), fair = live.raw.last?.status === 'withheld' ? [] : fresh.filter((p) => !p.held), known = fair.filter((p) => (score[p.point]?.compared ?? 0) >= ENOUGH);
  const nowFar = (p: Pair) => Math.abs(p.sensor - p.model) > LIMIT_C, longFar = (p: Pair) => (score[p.point]?.rmse_of_simulation_alone ?? 0) > LIMIT_C, far = fair.filter((p) => nowFar(p) || (known.includes(p) && longFar(p))).length, n = { fresh: fresh.length, sensors, far, known: known.length };
  if (live.state === 'warming') return { lamp: 'amber', text: 'Warming up', ...n };
  if (rooms.length && !fresh.length) return { lamp: 'red', text: 'No readings now', ...n };
  if (fresh.length && !fair.length) return { lamp: 'amber', text: heldWhy(live), ...n };
  if (fresh.length < 0.8 * sensors) return { lamp: 'amber', text: fresh.length ? `${fresh.length} of ${sensors} rooms report` : 'Not enough readings yet', ...n };
  if (!known.length || known.length < 0.8 * sensors) return { lamp: 'amber', text: 'Not enough readings yet', ...n };
  if (known.filter((p) => nowFar(p) && longFar(p)).length > 0.1 * known.length) return { lamp: 'red', text: 'Drifting', ...n };
  if (far) return { lamp: 'amber', text: sensors > 1 ? `${far} of ${sensors} rooms off` : 'Off right now', ...n };
  return assumedOf(live).length ? { lamp: 'amber', text: 'Close, with assumed weather', ...n } : { lamp: 'green', text: 'In tune', ...n };
}
