/** The site page without its small server: packed into an app of an IoT platform, with the building beside it. Readings come straight from the twin server, and the thermostat from the platform. It reads, and its one order is the hold of the thermostat. */
import { runHookOnce } from '../../src/lib/nfHook';
import { readEdge, readHold, readOnly } from '../../src/lib/opsRead';
import { type Control, type Raw, roomSensors, type Took } from './link';

export interface EdgeStatus { mode: string; setpoints?: { heat_c: number; cool_c: number; source?: string }; enable?: { on: boolean }; field_outputs?: boolean; tick_at?: number; twin?: { ok?: boolean | null; accepted?: number; session?: string | null; sender?: string } | null; want?: { heat: boolean; cool: boolean } | null; call?: { heat: boolean; cool: boolean } | null }
interface Row { [key: string]: unknown }
interface Packed { id: string; name: string; model_sha256: string; weather_sha256?: string; calibration: Row; model: Row; days: Record<string, unknown> }
interface Zone { point: string; twin: string; sensor: string; state?: string[]; age_s?: (number | null)[]; measured?: (number | null)[]; simulated?: (number | null)[] }

/** The newest minute of every room that has both, as in serve.py. The server repeats an old reading each minute with its age: its own time counts.
 *  held: the newest decision was withheld. That counts for every room, also for one whose reading is late and whose last pair was fine. */
export function newestPairs(doc: { minutes: { target: string; status?: string }[]; zones: Zone[] }) {
  const held = doc.minutes.at(-1)?.status === 'withheld';
  return doc.zones.flatMap((z) => {
    const both = doc.minutes.map((_, i) => i).filter((i) => (z.measured?.[i] ?? null) !== null && (z.simulated?.[i] ?? null) !== null), fine = both.filter((i) => z.state?.[i] === 'ok');
    const i = (fine.length ? fine : both).at(-1);
    return i === undefined ? [] : [{ point: z.point, twin: z.twin, at: new Date(Date.parse(doc.minutes[i].target) - (fine.length ? 0 : z.age_s?.[i] ?? 0) * 1000).toISOString(), sensor: z.measured![i]!, model: z.simulated![i]!, good: fine.length > 0, held: held || doc.minutes[i].status === 'withheld' }];
  });
}
/** The state of the link in the words of the page, as in serve.py. */
export function linkOf(s: { on: boolean; connected: boolean; state: string; text: string; session?: string | null; clocks: { last_reading_age_s: number | null }; model?: { sha256?: string; weather_sha256?: string }; origin?: string | null; points?: Raw['points'] }, sha: string, weather?: string) {
  const state = !s.on ? 'off' : s.model?.sha256 !== sha || (weather && s.model?.weather_sha256 !== weather) ? 'other' : !s.connected ? 'silent' : ['starting', 'waiting', 'warming'].includes(s.state) ? 'warming' : 'live';
  const practice = s.on && s.origin === 'synthetic';
  return { state, practice, source: practice ? 'practice' as const : 'sensor' as const, can_practice: false, text: s.text, age_s: s.clocks.last_reading_age_s, raw: { ...s, points: s.points ?? [] } };
}

/** The page runs inside of a platform app when its address says so; there the thermostat of the edge service can be asked and turned. */
const onPlatform = () => typeof location !== 'undefined' && /\/apps\//.test(location.pathname);
const SILENT_MS = 180000; // the hook works once a minute
export function controlOf(status: EdgeStatus | null, now = Date.now()): Control | null {
  if (!status?.setpoints || status.mode === 'bench') return null;
  return { heat_c: status.setpoints.heat_c, cool_c: status.setpoints.cool_c, held: !!status.setpoints.source?.startsWith('operator'), silent: !(Math.abs(now - (status.tick_at ?? 0)) <= SILENT_MS), writes: status.mode === 'field' && status.enable?.on && status.field_outputs ? 'relays' : 'nothing', wants: (status.mode === 'field' ? status.want : status.call) ?? null };
}
/** What the answer of the hook and the stored hold say together. kept undefined: it could not be read. An order that nobody answered may still be waiting. */
export const tookOf = (id: string, got: { ok: boolean; unanswered?: boolean }, kept: { id?: string } | null | undefined): Took =>
  (kept?.id === id ? 'taken' : got.ok ? (kept === undefined ? 'taken' : 'replaced') : kept === undefined || got.unanswered ? 'unsure' : 'refused');
const some = () => Math.random().toString(36).slice(2, 10);
/** Which browser asks. The platform does not tell the page who signed in. */
const me = () => { const own = localStorage.getItem('simple-me') ?? some().slice(0, 4); localStorage.setItem('simple-me', own); return `site page ${own}`; };
export async function holdHook(setpoints: [number, number] | null): Promise<Took> {
  if (!onPlatform()) throw new Error('There is no thermostat to turn here');
  const id = `${Date.now().toString(36)}-${some()}`, by = me();
  const got = await runHookOnce(setpoints ? { action: 'hold', by, hold_id: id, heat_c: setpoints[0], cool_c: setpoints[1], hours: 2 } : { action: 'resume', by, hold_id: id }).catch(() => ({ ok: false, unanswered: true }));
  const kept = await readHold(readOnly()).catch(() => undefined);
  return tookOf(id, got, kept);
}

let packed: Promise<{ twin: string; doc: Packed } | null> | null = null;
/** The room temperatures on the screen are those that the edge service here read: in this very session, and for a quarter of an hour nobody else sent one.
 *  A room of somebody else, or one reading without a sender, and nobody can tell what is shown: then it is a linked sensor, and no thermostat stands beside it. */
export const fromHere = (link: { practice: boolean; raw: Pick<Raw, 'session' | 'points'> }, edge: EdgeStatus | null, control: Control | null) => {
  const me = edge?.twin?.sender, rooms = roomSensors(link).filter((p) => p.sent_by?.length);
  return !link.practice && !!control && !control.silent && !!edge?.twin?.ok && !!me && !!link.raw.session && edge.twin.session === link.raw.session && rooms.length > 0 && rooms.every((p) => p.sent_by!.every((who) => who === me));
};
const json = async (url: string) => { const r = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(20000) }); if (!r.ok) throw Object.assign(new Error(`${r.status} ${r.statusText}`), { status: r.status }); return r.json(); };
/** null: this page has its server, which answers everything. */
export const direct = () => (packed ??= document.querySelector('meta[name="site-source"]')?.getAttribute('content') === 'packed'
  ? Promise.all([json('site.json'), json('building.json')]).then(([s, doc]) => ({ twin: String(s.twin ?? '').replace(/\/+$/, ''), doc })) : Promise.resolve(null));

export async function answer({ twin, doc }: { twin: string; doc: Packed }, path: string): Promise<unknown> {
  const [first, what, more] = path.split('/').map(decodeURIComponent);
  if (first === 'buildings') return [{ id: doc.id, name: doc.name }];
  if (first === doc.id && what === 'model') return { ...doc.model, calibration: doc.calibration, can_try: false };
  if (first === doc.id && what === 'day' && doc.days[more]) return doc.days[more];
  if (first === doc.id && what === 'live' && twin) {
    const [link, edge] = await Promise.all([json(`${twin}/api/live?score_minutes=180`).then((s) => linkOf(s, doc.model_sha256, doc.weather_sha256)), onPlatform() ? readEdge(readOnly()).then((s) => s as unknown as EdgeStatus | null, () => null) : null]), control = controlOf(edge), here = fromHere(link, edge, control);
    // made readings, or those of somebody else, never stand beside the thermostat of this building: it could be turned by what they show
    return { ...link, control: here || (control?.silent && !link.practice) ? control : null, source: here ? 'bacnet' : link.source };
  }
  if (first === doc.id && what === 'live') return { state: 'off', practice: false, can_practice: false, text: '', age_s: null, raw: { points: [] } };
  if (first === doc.id && what === 'now') {
    const off = (e: { status?: number }) => { if (e.status === 409) return null; throw e; };
    const [zones, latest] = await Promise.all([json(`${twin}/api/live/zones?minutes=15`).catch(off), json(`${twin}/api/live/latest`).catch(off)]);
    if (!zones || !latest || zones.session !== latest.session) return { session: null, rooms: [], points: [] };
    return { session: zones.session, rooms: newestPairs(zones), points: latest.points.filter((p: { value: number | null; simulated: number | null }) => p.value !== null || p.simulated !== null) };
  }
  if (first === doc.id && what === 'trend') return json(`${twin}/api/live/trend?minutes=180&point=${encodeURIComponent(more)}`);
  throw new Error('This app comes with its building');
}
