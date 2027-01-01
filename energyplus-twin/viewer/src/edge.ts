/** What the edge page knows. All of it is stored on the device by the edge service, once a minute: the page reads three records and asks nobody else. */

import { middle } from './data';
import { askHook } from './nf';

export interface LinkPoint { point: string; kind: string; twin: string | null }
export interface EdgeStatus { format: string; mode: string; done_at: number; setpoints: { heat_c: number; cool_c: number }; zone: { value_c: number | null; at?: number; error?: string }; call: { heat: boolean; cool: boolean }; on: { heat: boolean; cool: boolean }; watch_only?: boolean }
/** values: read over BACnet, or from the weather service. twin: the answers of EnergyPlus to the same minute. Times in ms. */
export interface EdgeValues { format: string; at: number; values: Record<string, { value: number; at: number; source?: string }>; twin: { at: number; values: Record<string, number> } | null }
export interface Device { id: string; name: string; rooms: number[] }
export interface Site { devices?: { id: string; name: string; points: string[] }[] }
export interface Seen { status: EdgeStatus | null; values: EdgeValues | null; hold: { heat_c: number; cool_c: number; until: number | null; by?: string } | null }

const STATUS = 'energyplus-twin/edge/status', VALUES = 'energyplus-twin/edge/values', HOLD = 'energyplus-twin/edge/hold', STALE_MS = 300000;
const open = (raw: string | undefined) => (raw ? JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(raw), (c) => c.charCodeAt(0)))) : null);
export async function look(): Promise<Seen> {
  const one = async (key: string) => {
    const r = await fetch(`/api/v1/point/configkeys?keys=${encodeURIComponent(key)}`, { cache: 'no-store', signal: AbortSignal.timeout(10000) });
    if (!r.ok) throw new Error(`Normal Framework answered ${r.status}`);
    return open((await r.json()).values?.[key]);
  };
  const [status, values, held] = await Promise.all([one(STATUS), one(VALUES), one(HOLD)]);
  return { status: status?.format === 'edge-status/v1' ? status : null, values: values?.format === 'edge-values/v1' ? values : null, hold: held?.by ? held : null };
}
/** What the thermostat is set to: the newest order, which the service takes up within a minute, else what it says. */
export const setTo = ({ status, hold: h }: Seen, now: number) => { const p = h && (!h.until || now < h.until) ? h : status?.setpoints; return p ? middle([p.heat_c, p.cool_c]) : null; };
export const hold = (setpoint_c: number) => askHook('thermostat', { action: 'hold', setpoint_c, by: 'thermostat on the page' });

const FAN: LinkPoint = { point: 'fan_relay', kind: 'feedback', twin: null }; // of the device alone: EnergyPlus runs its own fan
const SAME: Record<string, string[]> = { 'weather.dry_bulb_c': ['outdoor_temp_c', 'site.outdoor_temp_c'] };
/** The names that the drawing uses for a point of the link. */
const namesOf = (p: LinkPoint) => [...(p.kind === 'feedback' ? [p.point] : []), ...(p.twin ? [p.twin, ...(SAME[p.twin] ?? [])] : [])];
export function valuesOf(points: LinkPoint[], seen: EdgeValues | null, now: number) {
  const real = new Map<string, number>(), sim = new Map<string, number>(), old = !seen?.twin || now - seen.twin.at > STALE_MS;
  for (const p of [...points, FAN]) {
    const mine = p.kind === 'command' || p.point.startsWith('physics:') ? undefined : seen?.values[p.point], said = old ? undefined : seen!.twin!.values[p.point];
    for (const n of namesOf(p)) {
      if (mine && now - mine.at <= (mine.source === 'web' ? 3600000 : STALE_MS)) real.set(n, mine.value);
      if (typeof said === 'number') sim.set(n, said);
    }
  }
  return { real: (n: string) => real.get(n) ?? null, sim: (n: string) => sim.get(n) ?? null, twin: sim.size > 0 };
}
/** When a sensor answered last. Weather of a web service does not count: it says nothing about the device. */
export const heard = (seen: EdgeValues | null, status: EdgeStatus | null) => Math.max(0, ...Object.values(seen?.values ?? {}).filter((v) => v.source !== 'web').map((v) => v.at), status && !status.zone.error ? status.zone.at ?? 0 : 0);
export const ago = (ms: number) => (ms < 90000 ? `${Math.max(1, Math.round(ms / 1000))} s ago` : ms < 5400000 ? `${Math.round(ms / 60000)} min ago` : 'a while ago');
/** A device with the rooms whose points are on it. */
export function devicesOf(site: Site, zones: { id: string }[], slug: (id: string) => string): Device[] {
  return (site.devices ?? []).map((d) => ({ id: d.id, name: d.name, rooms: zones.flatMap((z, i) => (d.points.some((p) => p === slug(z.id) || p.startsWith(`${slug(z.id)}.`) || (zones.length === 1 && p === 'zone_temp')) ? [i] : [])) }));
}

