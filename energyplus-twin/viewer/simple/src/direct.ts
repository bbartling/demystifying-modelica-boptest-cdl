/** The site page without its small server: packed into an app of an IoT platform, with the building beside it. Readings come straight from the twin server. It only reads. */
import { runHookOnce } from '../../src/lib/nfHook';
import { readEdge, readOnly } from '../../src/lib/opsRead';
import type { Control } from './link';

export interface EdgeStatus { mode: string; setpoints?: { heat_c: number; cool_c: number; source?: string }; enable?: { on: boolean }; field_outputs?: boolean; want?: { heat: boolean; cool: boolean } | null; call?: { heat: boolean; cool: boolean } | null }
interface Row { [key: string]: unknown }
interface Packed { id: string; name: string; model_sha256: string; calibration: Row; model: Row; days: Record<string, unknown> }
interface Zone { point: string; twin: string; sensor: string; measured?: (number | null)[]; simulated?: (number | null)[] }

/** The newest minute of every room that has both, as in serve.py. */
export function newestPairs(doc: { minutes: { target: string }[]; zones: Zone[] }) {
  return doc.zones.flatMap((z) => {
    for (let i = doc.minutes.length - 1; i >= 0; i--) {
      const sensor = z.measured?.[i] ?? null, model = z.simulated?.[i] ?? null;
      if (sensor !== null && model !== null) return [{ point: z.point, twin: z.twin, at: doc.minutes[i].target, sensor, model, good: z.sensor === 'ok' }];
    }
    return [];
  });
}
/** The state of the link in the words of the page, as in serve.py. */
export function linkOf(s: { on: boolean; connected: boolean; state: string; text: string; clocks: { last_reading_age_s: number | null }; model?: { sha256?: string } }, sha: string) {
  const state = !s.on ? 'off' : s.model?.sha256 !== sha ? 'other' : !s.connected ? 'silent' : ['starting', 'waiting', 'warming'].includes(s.state) ? 'warming' : 'live';
  return { state, practice: false, can_practice: false, text: s.text, age_s: s.clocks.last_reading_age_s, raw: s };
}

/** The page runs inside of a platform app when its address says so; there the thermostat of the edge service can be asked and turned. */
const onPlatform = () => typeof location !== 'undefined' && /\/apps\//.test(location.pathname);
export function controlOf(status: EdgeStatus | null): Control | null {
  if (!status?.setpoints || status.mode === 'bench') return null;
  return { heat_c: status.setpoints.heat_c, cool_c: status.setpoints.cool_c, held: !!status.setpoints.source?.startsWith('operator'), writes: status.mode === 'field' && status.enable?.on && status.field_outputs ? 'relays' : 'nothing', wants: (status.mode === 'field' ? status.want : status.call) ?? null };
}
export async function holdHook(setpoints: [number, number] | null) {
  if (!onPlatform()) throw new Error('There is no thermostat to turn here');
  const got = await runHookOnce(setpoints ? { action: 'hold', by: 'site page', heat_c: setpoints[0], cool_c: setpoints[1], hours: 2 } : { action: 'resume', by: 'site page' }, undefined, 'edge-twin');
  if (!got.ok) throw new Error(got.error ?? 'The thermostat did not take it');
}

let packed: Promise<{ twin: string; doc: Packed } | null> | null = null;
const json = async (url: string) => { const r = await fetch(url); if (!r.ok) throw Object.assign(new Error(`${r.status} ${r.statusText}`), { status: r.status }); return r.json(); };
/** null: this page has its server, which answers everything. */
export const direct = () => (packed ??= document.querySelector('meta[name="site-source"]')?.getAttribute('content') === 'packed'
  ? Promise.all([json('site.json'), json('building.json')]).then(([s, doc]) => ({ twin: String(s.twin ?? '').replace(/\/+$/, ''), doc })) : Promise.resolve(null));

export async function answer({ twin, doc }: { twin: string; doc: Packed }, path: string): Promise<unknown> {
  const [first, what, more] = path.split('/').map(decodeURIComponent);
  if (first === 'buildings') return [{ id: doc.id, name: doc.name }];
  if (first === doc.id && what === 'model') return { ...doc.model, calibration: doc.calibration, can_try: false };
  if (first === doc.id && what === 'day' && doc.days[more]) return doc.days[more];
  if (first === doc.id && what === 'live') return twin ? { ...linkOf(await json(`${twin}/api/live`), doc.model_sha256), control: onPlatform() ? await readEdge(readOnly()).then((s) => controlOf(s as never), () => null) : null } : { state: 'off', practice: false, can_practice: false, text: '', age_s: null, raw: { points: [] } };
  if (first === doc.id && what === 'now') {
    // 404: a twin server from before this answer; the rooms are still compared
    const off = (e: { status?: number }) => { if (e.status === 409) return null; throw e; };
    const [zones, latest] = await Promise.all([json(`${twin}/api/live/zones?minutes=15`).catch(off), json(`${twin}/api/live/latest`).catch((e) => (e.status === 404 ? null : off(e)))]);
    return { rooms: zones ? newestPairs(zones) : [], points: (latest?.points ?? []).filter((p: { value: number | null; simulated: number | null }) => p.value !== null || p.simulated !== null) };
  }
  if (first === doc.id && what === 'trend') return json(`${twin}/api/live/trend?minutes=180&point=${encodeURIComponent(more)}`);
  throw new Error('This app comes with its building');
}
