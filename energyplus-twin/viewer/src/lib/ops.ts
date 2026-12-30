/**
 * Why is the heating off, and what proves that it is on? One path from the setpoint to the terminal, for the page and for the edge service.
 *
 * Plain functions over what was read. Nothing here asks, writes, arms or leases anything. A step without evidence is `unknown`, never `ok`.
 */
import type { Pin } from './binding';
import { pinProblem } from './binding';
import type { Gate, RelayRead } from './edgeCore';
import { FakeOutputs, Sequence, Thermostat } from './edgeCore';
import { OWN_SLOT, type Role } from './relay';
import type { DevicePoint } from './binding';

export type StepState = 'ok' | 'block' | 'idle' | 'unknown';
export type OpsStep = { id: string; title: string; state: StepState; code: string; text: string; source: string; at: number | null };

/** What the edge service stored in its last minute: edge/service.js, format edge-status/v1. */
export type EdgeStatus = {
  format: string; mode: 'shadow' | 'bench' | 'field'; instance: string; tick: number; tick_at: number; done_at: number; counts: { ticks: number; missed: number };
  setpoints: { heat_c: number; cool_c: number; source: string; text?: string };
  zone: { source: string; name?: string; value_c: number | null; at?: number | null; error?: string; object?: string; device?: string };
  call: Record<Role, boolean>; want: Record<Role, boolean>; on: Record<Role, boolean>;
  steps: Record<Role, Gate[]>; block: Record<Role, Gate | null>;
  relays: ({ kind: string; slot: number | null } & Partial<Record<Role, RelayRead>>) | null;
  /** When the service last switched each output, by the clock of the device. Older services do not say. */
  changed_at?: Partial<Record<Role, number>> | null;
  release?: { state: 'confirmed' | 'pending' | 'unknown' | 'other_holder'; at: number; text: string; ended?: boolean } | null;
  lease_until: number | null; enable: { on: boolean; by?: string }; lockout: string;
  twin: { at: number; ok: boolean | null; error: string } | null;
};

export type PageEvidence = {
  runId: string | null; runText: string; active: boolean; clock: 'live' | 'fast'; controls: boolean; /** Somebody has to press Resume first. */ watching?: boolean; house: boolean; controller: string;
  requested: { heat: number; cool: number }; applied: boolean; band: boolean;
  /** The page's thermostat reads the simulated house, on Normal Framework and on the twin server. */
  simZone: { c: number | null; at: number | null }; stepSeconds: number;
  decidedAt: number | null; call: { heating: boolean; cooling: boolean } | null; error: string;
  armed: boolean; relayMessage: string; relayError: boolean; leased: Record<Role, boolean>; changedAt?: Partial<Record<Role, number | null>>;
};
export type RelayEvidence = { wanted: string; pin?: Pin; point: DevicePoint | null; problem: string; code: string; read: RelayRead | null };
/** The last observation of a separate measurement, however old. `error`: the newest try to read it failed. */
export type FeedbackEvidence = { name: string; value: number | null; at: number | null; error: string; point?: DevicePoint; pin?: Pin };
export type Evidence = {
  now: number; /** The same moment by the clock of the device, which stamps reads, samples and commands. */ deviceNow?: number; host: 'edge' | 'engineering'; page: PageEvidence; edge: EdgeStatus | null; edgeError: string;
  owner: { held: boolean; id?: string; until?: number } | null; // the command that holds the outputs, whoever started it
  relays: Partial<Record<Role, RelayEvidence>>; feedback: Partial<Record<Role, FeedbackEvidence>>;
};
export type Explanation = {
  role: Role; by: 'page' | 'edge'; steps: OpsStep[]; first: OpsStep | null; answer: string;
  /** Five different things that are easily taken for one. */
  chain: { requested: boolean | null; called: boolean | null; leased: boolean | null; confirmed: boolean | null; physical: boolean | null };
  /** The relay of the simulated-house mode is no BACnet object. */ simulated: boolean;
  /** Why the read or the measurement says nothing about now. '' when it does. */ doubt: { read: string; physical: string };
};

export const TICK_LATE_MS = 150000;
const WORD = { heat: 'Heating', cool: 'Cooling' } as const;
export function ago(ms: number | null | undefined, now: number): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return 'never';
  const s = Math.round((now - ms) / 1000);
  if (s < -5) return `${-s} s in the future`;
  return s < 120 ? `${Math.max(0, s)} s ago` : s < 7200 ? `${Math.round(s / 60)} min ago` : s < 172800 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
}
const dev = (e: Evidence) => e.deviceNow ?? e.now;

export const FRESH_MS = 150000; // a read or a sample that is older says nothing about now
const AHEAD_MS = 5000; // clocks that differ by less are taken for the same
const SWITCH_MS = 10000; // a contact and a measurement need a moment to follow a command
/** Why an observation proves nothing about the present command, or ''. `since` is when the output was last switched. */
export function doubtOf(at: number | null | undefined, now: number, since: number | null | undefined, commanded: boolean, settle = 0): string {
  if (at === null || at === undefined || !Number.isFinite(at)) return 'it has no time';
  if (at - now > AHEAD_MS) return 'its time is in the future, so a clock is wrong';
  if (now - at > FRESH_MS) return `it is too old, from ${ago(at, now)}`;
  if (since === null || since === undefined) return commanded ? 'nobody knows whether it is from before or after the command' : '';
  return at >= since + settle ? '' : settle && at >= since ? 'it is from the moment of switching' : 'it is from before the output was last switched';
}
const sinceOf = (role: Role, e: Evidence, by: 'page' | 'edge') => (by === 'edge' ? e.edge?.changed_at?.[role] : e.page.changedAt?.[role]);
export const edgeAlive = (s: EdgeStatus | null, now: number) => !!s && now - s.tick_at < TICK_LATE_MS && now - s.tick_at > -TICK_LATE_MS;

/** The edge service is in charge when it is switched on in a mode with outputs and still runs. Otherwise the page is, or nobody. */
export const inCharge = (e: Evidence): 'page' | 'edge' => (e.page.active && e.page.controls && !(edgeAlive(e.edge, dev(e)) && e.edge!.enable.on && e.edge!.mode === 'field') ? 'page' : e.edge ? 'edge' : 'page');

const row = (id: string, title: string, state: StepState, code: string, text: string, source: string, at: number | null = null): OpsStep => ({ id, title, state, code, text, source, at });

/** From the BACnet point to the terminal: the same for both controllers, from reads that this page made itself. */
function terminal(role: Role, e: Evidence, by: 'page' | 'edge', leased: boolean): OpsStep[] {
  const r = e.relays[role];
  const name = WORD[role].toLowerCase();
  if (e.host === 'engineering') return [row('point', 'Platform point', 'unknown', 'simulation_only', 'This workspace has no field points. It simulates', 'this page')];
  if (!r) return [row('point', 'Platform point', 'block', 'point_missing', `No ${name} output is set in the bindings`, 'bindings')];
  if (!r.point) {
    const known = r.code === 'point_ambiguous' || r.code === 'point_missing' || r.code === 'point_type';
    return [row('point', 'Platform point', known ? 'block' : 'unknown', r.code || 'communication', r.problem || 'Not read yet', 'point list of the platform')];
  }
  const p = r.point;
  const out = [row('point', 'Platform point', 'ok', 'point_ok', `${p.name}, one match for "${r.wanted}"`, 'point list of the platform')];
  const pin = pinProblem(p, r.pin);
  const where = `${p.protocolId} on ${describe(p)}`;
  out.push(row('device', 'Device and object', !pin ? 'ok' : 'block', !pin ? 'device_ok' : r.pin ? 'wrong_device' : 'not_approved', !pin ? `${where}, as reviewed` : r.pin ? `Not the reviewed output: ${pin}` : `${where}. Nobody has confirmed that this is the ${name} output, so it is never written`, 'bindings'));
  const read = r.read;
  if (!read || read.problem) {
    const why = read?.problem || r.problem || 'Not read yet';
    return [...out, row('priority', 'Priority array', read ? 'block' : 'unknown', read?.code || 'communication', why, 'BACnet read'), row('present', 'Present value', 'unknown', 'communication', 'Not known without a read', 'BACnet read')];
  }
  const at = read.at ?? null;
  const doubt = doubtOf(at, dev(e), sinceOf(role, e, by), leased);
  if (doubt) return [...out, row('priority', 'Priority array', 'unknown', 'read_not_current', `The last read says nothing about now: ${doubt}`, 'BACnet read', at), row('present', 'Present value', 'unknown', 'read_not_current', `The last read says nothing about now: ${doubt}`, 'BACnet read', at)];
  const array = read.array ?? [];
  const taken = array.map((v, i) => (v === null ? 0 : i + 1)).filter(Boolean);
  const mine = e.page.leased[role] || !!(edgeAlive(e.edge, dev(e)) && e.edge!.on[role] && e.edge!.mode === 'field');
  const other = taken.filter((s) => !(mine && s === OWN_SLOT));
  out.push(array.length !== 16 ? row('priority', 'Priority array', 'block', 'no_priority_array', 'The object has no priority array of 16 slots, so nobody could see who commands it', 'BACnet read', at)
    : other.length ? row('priority', 'Priority array', 'block', mine && other[0] < OWN_SLOT ? 'higher_priority' : 'slot_occupied', `Slot ${other[0]} holds ${array[other[0] - 1] === 1 ? 'on' : array[other[0] - 1] === 0 ? 'off' : array[other[0] - 1] === 'unreadable' ? 'something that can not be read' : array[other[0] - 1]}. It belongs to somebody else and is never cleared from here`, 'BACnet read', at)
      : row('priority', 'Priority array', 'ok', mine ? 'ours' : 'free', mine ? `Slot ${OWN_SLOT} holds our command, all others are empty` : 'All 16 slots are empty', 'BACnet read', at));
  out.push(read.present === null || read.present === undefined ? row('present', 'Present value', 'unknown', 'no_value', 'The device gave no value', 'BACnet read', at)
    : row('present', 'Present value', read.present === 1 || !mine ? 'ok' : 'block', read.present === 1 ? 'reads_on' : mine ? 'not_confirmed' : 'reads_off', read.present === 1 ? 'Reads on' : mine ? 'Commanded, and still reads off' : 'Reads off', 'BACnet read', at));
  return out;
}
const describe = (p: DevicePoint) => { const a = p.hpldata?.deviceAddress; const id = a?.deviceId || p.attrs?.device_id; return id ? `device ${id}` : a?.mac ? `address ${a.mac}` : 'an unknown device'; };

/** What a separate measurement proves about now. Without a review, a time after the command and a value of on or off it proves nothing. */
function measured(role: Role, e: Evidence, by: 'page' | 'edge', leased: boolean): { is: boolean | null; code: string; doubt: string } {
  const f = e.feedback[role];
  const no = (code: string, doubt: string) => ({ is: null, code, doubt });
  if (!f) return no('no_feedback', 'no separate measurement is mapped');
  if (f.error) return no('feedback_missing', `the last try to read it failed: ${f.error}`);
  if (f.value === null) return no('feedback_missing', 'it gave no value');
  const output = e.relays[role]?.point;
  if (f.point && output && f.point.uuid === output.uuid) return no('feedback_not_separate', 'it is the output itself and no separate measurement');
  const pin = f.point ? pinProblem(f.point, f.pin) : 'where it comes from is not known';
  if (pin) return no('feedback_not_reviewed', `nobody has confirmed what it measures: ${pin}`);
  if (f.value !== 0 && f.value !== 1) return no('feedback_not_binary', `its value ${f.value} is neither on nor off`);
  const doubt = doubtOf(f.at, dev(e), sinceOf(role, e, by), leased, SWITCH_MS);
  return doubt ? no('feedback_not_current', doubt) : { is: f.value === 1, code: '', doubt: '' };
}
export const lastSeen = (f: FeedbackEvidence) => (f.value === null ? 'no value' : f.value === 1 ? 'on' : f.value === 0 ? 'off' : String(f.value));

/** `confirmed`: what the device says about its output now. A measurement that contradicts it is a fault. */
function feedback(role: Role, e: Evidence, m: ReturnType<typeof measured>, leased: boolean, confirmed: boolean | null): OpsStep {
  const f = e.feedback[role];
  if (!f) return row('physical', 'Physical feedback', 'unknown', 'no_feedback', 'No separate measurement is mapped. A BACnet value does not prove that a relay contact closed', 'bindings');
  if (m.is === null) return row('physical', 'Physical feedback', 'unknown', m.code, `${f.name} proves nothing about now: ${m.doubt}.${f.value === null ? '' : ` Its last value was ${lastSeen(f)}`}`, f.name, f.at);
  if (leased && confirmed && !m.is) return row('physical', 'Physical feedback', 'block', 'not_proved', `Commanded and reads on, but ${f.name} measures off. Look at the relay, its contact and the wiring`, f.name, f.at);
  if (confirmed === false && m.is) return row('physical', 'Physical feedback', 'block', 'measures_on', `The device reads its output as off, but ${f.name} measures on. Something else drives the equipment, or a contact sticks`, f.name, f.at);
  return row('physical', 'Physical feedback', 'ok', m.is ? 'proved_on' : 'proved_off', `${f.name} measures ${m.is ? 'on' : 'off'}`, f.name, f.at);
}

function pagePath(role: Role, e: Evidence): OpsStep[] {
  const p = e.page;
  const heat = role === 'heat';
  const { requested: sp } = p;
  const src = e.host === 'edge' ? 'this page and the eplus-twin hook' : 'this page';
  const out = [row('setpoint', 'Setpoint', p.active && !p.applied ? 'unknown' : 'ok', p.active && !p.applied ? 'setpoint_pending' : 'setpoint_ok', `Heat to ${sp.heat.toFixed(2)} °C, cool to ${sp.cool.toFixed(2)} °C, ${!p.active ? 'not in use' : p.applied ? 'in use' : 'requested, not in use yet'}`, 'this page', p.applied ? p.decidedAt : null)];
  const stepLate = p.simZone.at !== null && e.now - p.simZone.at > Math.max(TICK_LATE_MS, p.stepSeconds * 2500);
  out.push(!p.active ? row('sensor', 'Selected temperature', 'block', 'no_run', p.runText, 'twin server')
    : !p.house ? row('sensor', 'Selected temperature', 'block', 'other_building', 'The run simulates another building. This thermostat knows the bundled house only', 'twin server')
      : p.simZone.c === null ? row('sensor', 'Selected temperature', 'unknown', 'sensor_missing', 'The simulated house has sent no temperature yet', 'twin server')
        : stepLate && p.clock === 'live' ? row('sensor', 'Selected temperature', 'block', 'sensor_stale', `Simulated zone ${p.simZone.c.toFixed(2)} °C is old: the last step came ${ago(p.simZone.at, e.now)}`, 'simulated house', p.simZone.at)
          : row('sensor', 'Selected temperature', 'ok', 'sensor_ok', `Simulated zone ${p.simZone.c.toFixed(2)} °C. The real sensor is shown beside it and not used here`, 'simulated house', p.simZone.at));
  if (!p.active) {
    out.push(row('decision', 'Thermostat decision', 'block', 'no_run', 'No decision without a run', src));
  } else if (!p.controls) {
    out.push(row('decision', 'Thermostat decision', 'unknown', 'wrong_mode', e.host === 'engineering' && !p.watching ? 'EnergyPlus decides inside the simulation. There is no call to an output' : 'This page only watches the run. Press Resume control to decide again', src));
  } else {
    const called = p.call ? (heat ? p.call.heating : p.call.cooling) : null;
    const old = p.decidedAt === null || e.now - p.decidedAt > TICK_LATE_MS;
    const b = Thermostat.BAND_K;
    const text = heat ? `starts below ${(sp.heat - b).toFixed(2)} °C and stops above ${(sp.heat + b).toFixed(2)} °C` : `starts above ${(sp.cool + b).toFixed(2)} °C and stops below ${(sp.cool - b).toFixed(2)} °C`;
    out.push(p.clock === 'live' && old ? row('decision', 'Thermostat decision', 'block', 'decision_expired', `The last decision came ${ago(p.decidedAt, e.now)} and counts no more${p.error ? `: ${p.error}` : ''}`, src, p.decidedAt)
        : called === null ? row('decision', 'Thermostat decision', 'unknown', 'no_decision', 'No decision yet', src)
          : called ? row('decision', 'Thermostat decision', 'ok', 'call', `Call for ${WORD[role].toLowerCase()}. It ${text}`, src, p.decidedAt)
            : row('decision', 'Thermostat decision', 'idle', 'deadband', `No call. It ${text}`, src, p.decidedAt));
  }
  if (e.host === 'engineering') return out;
  out.push(!p.active || !p.controls ? row('scheduler', 'Scheduler', 'block', 'scheduler_idle', 'The page decides once a minute, only while a run is active and this tab is open', 'this page', p.decidedAt)
    : row('scheduler', 'Scheduler', p.decidedAt !== null && e.now - p.decidedAt < TICK_LATE_MS ? 'ok' : 'block', 'heartbeat', `This browser tab, last minute ${ago(p.decidedAt, e.now)}. It ends when the tab is closed`, 'this page', p.decidedAt));
  out.push(p.clock === 'fast' ? row('permission', 'Output permission', 'block', 'fast_clock', 'Fast clock: a simulated day never drives an output', 'this page')
    : p.armed ? row('permission', 'Output permission', 'ok', 'armed', 'Armed by the person at this page', 'this page')
      : row('permission', 'Output permission', 'block', 'not_armed', p.relayError ? p.relayMessage : 'Simulation only. The outputs are not armed', 'this page'));
  const foreign = e.owner?.held && !p.leased.heat && !p.leased.cool;
  out.push(!e.owner ? row('owner', 'Owner of the outputs', 'unknown', 'owner_unknown', 'The command list was not read', 'platform')
    : foreign ? row('owner', 'Owner of the outputs', 'block', 'other_owner', 'The edge service or another page holds them. It is left alone', 'command list of the platform')
      : row('owner', 'Owner of the outputs', 'ok', p.leased[role] ? 'owner' : 'nobody', p.leased[role] ? `This page, until ${e.owner.until ? new Date(e.owner.until).toLocaleTimeString() : 'the lease ends'}` : 'Nobody holds them', 'command list of the platform'));
  return out;
}

const TITLES: Record<string, string> = { setpoint: 'Setpoint', sensor: 'Selected temperature', decision: 'Thermostat decision', scheduler: 'Scheduler', permission: 'Output permission', owner: 'Owner of the outputs', terminal: 'Output as the service saw it', timer: 'Equipment protection' };
function edgePath(role: Role, e: Evidence): OpsStep[] {
  const s = e.edge!;
  const when: Record<string, number | null> = { sensor: s.zone.at ?? null };
  const rows = s.steps[role].map((g) => row(g.id, TITLES[g.id] ?? g.id, g.state, g.code, g.text, g.id === 'sensor' ? `${s.zone.source}${s.zone.name ? `, ${s.zone.name}` : ''}` : 'edge service', when[g.id] ?? s.tick_at));
  if (edgeAlive(s, dev(e))) return rows;
  // Everything the service said is history now, so its silence comes first and nothing of it counts as checked.
  return [row('scheduler', 'Scheduler', 'block', 'scheduler_silent', `The edge service last ran ${ago(s.tick_at, dev(e))}. ${!e.owner ? 'Whether a command of it is still held was not read' : e.owner.held ? 'A command is still held on the platform. It ends with its lease' : 'Nobody holds an output now'}`, 'edge service', s.tick_at),
    ...rows.filter((r) => r.id !== 'scheduler').map((r) => ({ ...r, state: 'unknown' as const, text: `${ago(s.tick_at, dev(e))}: ${r.text}` }))];
}

export function explain(role: Role, e: Evidence, by = inCharge(e)): Explanation {
  const first = by === 'edge' && e.edge ? edgePath(role, e) : pagePath(role, e);
  const alive = by === 'edge' ? edgeAlive(e.edge, dev(e)) : e.page.active;
  const called = !alive ? null : by === 'edge' ? e.edge!.call[role] : e.page.call && e.page.decidedAt !== null && e.now - e.page.decidedAt <= TICK_LATE_MS ? (role === 'heat' ? e.page.call.heating : e.page.call.cooling) : null;
  const leased = by === 'edge' ? (alive ? !!e.edge!.relays?.[role]?.holding : false) : e.page.leased[role];
  const simulated = by === 'edge' && e.edge?.mode === 'bench';
  const read = simulated ? e.edge!.relays?.[role] ?? null : e.relays[role]?.read ?? null;
  const wrong = !read ? 'it was not read' : read.problem ? `the read failed: ${read.problem}` : read.present !== 0 && read.present !== 1 ? 'the device gave no value of on or off' : doubtOf(read.at, dev(e), sinceOf(role, e, by), leased);
  const confirmed = e.host === 'engineering' || wrong ? null : read!.present === 1;
  const m = simulated || e.host === 'engineering' ? { is: null, code: '', doubt: 'nothing real is connected' } : measured(role, e, by, leased);
  const physical = m.is;
  const field = simulated ? [] : [...terminal(role, e, by, leased), feedback(role, e, m, leased, confirmed)];
  const steps = [...first, ...(e.host === 'engineering' ? [] : field)];
  const stop = steps.find((s) => s.state === 'block' || s.state === 'idle') ?? null;
  const word = WORD[role];
  // Off is a statement about the device, so it needs a read. Without one only the call is known.
  const unread = e.host === 'edge' && !simulated && confirmed === null;
  const answer = confirmed === false && physical ? `The device reads its ${word.toLowerCase()} output as off, but the measurement at the terminal says on.`
    : confirmed && leased && physical === false ? `${word} is commanded and the device reads it as on, but the measurement at the terminal says off.`
    : confirmed && leased ? `${word} is commanded and ${simulated ? 'the simulated relay' : 'the device'} reads it as on.${physical ? '' : simulated ? ' Nothing real is connected.' : ` Whether the contact closed is not ${e.feedback[role] ? 'proved' : 'measured'}.`}`
    : confirmed ? `${word} reads on, and not because of this controller.`
      : unread ? `${leased ? `${word} is commanded. ` : called ? `${word} is called for. ` : ''}Whether the output is on is not known: ${wrong}.${stop ? ` ${called === null ? 'This controller decides nothing' : called ? 'In the way' : 'No call'}: ${lower(stop.text)}.` : ''}`
      : called && stop ? `${word} is called for and stays off: ${lower(stop.text)}.`
        : stop ? `${word} is off: ${lower(stop.text)}.`
          : called ? `${word} is called for.` : `${word}: not enough evidence. See the steps marked unknown.`;
  return { role, by, steps, first: stop, answer: answer.replace(/\.\.$/, '.'), chain: { requested: called === null ? null : by === 'edge' ? !!e.edge!.want[role] || called : called, called, leased: e.host === 'engineering' ? null : leased, confirmed, physical }, simulated, doubt: { read: e.host === 'engineering' ? '' : wrong, physical: m.doubt } };
}
const lower = (s: string) => (/^[A-Z][a-z]/.test(s) && !/^(EnergyPlus|Slot)/.test(s) ? s[0].toLowerCase() + s.slice(1) : s);

export type Made = { role: Role; zone_c: number; steps: Gate[]; read: { before: RelayRead; during: RelayRead; after: RelayRead }; writes: number };
/** The path with a made temperature and a made relay, in this browser's memory. It is no check of an output. */
export async function simulateCall(role: Role, sp: { heat: number; cool: number }, now = Date.now()): Promise<Made> {
  let t = now;
  const outputs = FakeOutputs.createFakeOutputs({ clock: { now: () => t } });
  const zone_c = role === 'heat' ? sp.heat - Thermostat.BAND_K - 0.5 : sp.cool + Thermostat.BAND_K + 0.5;
  const yes = { ok: true, code: 'made', text: 'Made for this simulation' };
  const id = (await outputs.start(150))!;
  const before = await outputs.read(role);
  const other = role === 'heat' ? 'cool' : 'heat';
  const relays = { [role]: before, [other]: await outputs.read(other) };
  const config = { mode: 'bench', setpoints: { heat_c: sp.heat, cool_c: sp.cool } };
  const seen = Sequence.step(Sequence.fresh(), { now: t, mode: 'bench', zone: { source: 'made', value_c: zone_c, at: t }, enable: yes, approval: yes, authority: yes, scheduler: yes, relays, ownSlot: outputs.slot }, config);
  if (seen.want[role]) await outputs.write(id, role);
  const during = await outputs.read(role);
  t += 1000;
  await outputs.cancel(id);
  return { role, zone_c, steps: seen.steps[role], read: { before, during, after: await outputs.read(role) }, writes: outputs.writes.length };
}
