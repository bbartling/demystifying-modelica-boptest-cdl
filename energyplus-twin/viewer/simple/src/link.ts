import { answer, direct, holdHook } from './direct';

/** What the office and the site both know: how far the project is, and what the sensors say. */
export interface Live { state: 'off' | 'warming' | 'live' | 'silent' | 'other'; practice: boolean; can_practice: boolean; text: string; age_s: number | null; control?: Control | null; raw: { points: { point: string; kind: string; twin: string }[] } }
/** The thermostat that decides now. `writes`: what its calls reach. `wants`: its calls, when no relay is read. */
export interface Control { heat_c: number; cool_c: number; held: boolean; writes: 'practice' | 'relays' | 'nothing'; wants?: { heat: boolean; cool: boolean } | null }
export interface Calibration { bills?: number[] | null; model?: number[]; before?: number[]; nmbe?: number; cvrmse?: number; pass?: boolean; practice?: boolean; working?: boolean; error?: string }
export interface Project { id: string; name: string; advanced?: string; site?: string; rooms: number; comfort: { season: string; what: string; count: number; rooms: number }[]; calibration: Calibration; live: Live }
export interface Minute { target: string; measured: number | null; simulated: number | null; warm: boolean }

export async function get<T>(path: string): Promise<T> {
  const own = await direct();
  if (own) return (await answer(own, path)) as T;
  const r = await fetch(`data/${path}`), body = await r.json();
  if (!r.ok) throw new Error(body.error || r.statusText);
  return body;
}
export async function send(path: string, body: unknown) {
  if (await direct()) throw new Error('This app comes with its building');
  const r = await fetch(`data/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json()).error || r.statusText);
}
/** Turns the real thermostat, or gives it back to its schedule. It decides by itself what the relays do. */
export async function hold(id: string, setpoints: [number, number] | null) {
  if (await direct()) await holdHook(setpoints); else await send(`${id}/hold`, setpoints);
}
/** The last hours of one sensor beside EnergyPlus alone. The corrected prediction would follow a drifting sensor and hide the drift. */
export async function trend(id: string, point: string): Promise<Minute[]> {
  const doc = await get<Record<string, unknown>>(`${id}/trend/${encodeURIComponent(point)}`);
  return (Object.values(doc).find((v) => Array.isArray(v)) ?? []) as Minute[];
}
/** The newest minute of a room that has both: what the sensor says and what EnergyPlus says. */
export interface Pair { point: string; twin: string; at: string; sensor: number; model: number; good: boolean }
/** The newest value of any point of the link: a sensor, a command, or what a relay or a valve reports. */
export interface Reading { point: string; kind: string; twin: string | null; unit: string | null; value: number | null; age_s: number | null; simulated: number | null }
export const roomSensors = (live: Live) => live.raw.points.filter((p) => p.kind === 'observation' && /(^zone_temp_c|\.temp_c)$/.test(p.twin));

/** How far the model is from the sensor: the mean size of the difference and its direction, in °C. */
export function miss(rows: Minute[]) {
  const d = rows.filter((r) => r.warm && r.measured !== null && r.simulated !== null).map((r) => r.measured! - r.simulated!);
  return d.length ? { count: d.length, size: d.reduce((a, x) => a + Math.abs(x), 0) / d.length, bias: d.reduce((a, x) => a + x, 0) / d.length } : null;
}
export const LIMIT_C = 1.1; // about 2 °F: more than this between sensor and model asks for a new calibration
