/**
 * What a person who brings an edge device into service has to know, from evidence that was read. Pure functions: nothing here asks or writes.
 *
 * The page works for any platform that fills in `Evidence` (ops.ts) and `Links`. It has three modes, and each says what an output is in it:
 *   shadow  the service watches and has nothing to write with
 *   bench   simulated house, simulated relays: calls are real, equipment is not
 *   field   real outputs. Built off in this version; the page can show it and can not switch it on
 */
import type { RelayRead } from './edgeCore';
import { FakeOutputs, Sequence, Thermostat } from './edgeCore';
import { ago, doubtOf, edgeAlive, type EdgeStatus, type Evidence, explain, type OpsStep, type StepState } from './ops';
import { pinProblem } from './binding';
import type { Role } from './relay';

export type Mode = 'shadow' | 'bench' | 'field';
export const MODES: Record<Mode, { name: string; output: string; tone: 'calm' | 'sim' | 'real' }> = {
  shadow: { name: 'Shadow', output: 'It watches and decides. It has nothing to write with.', tone: 'calm' },
  bench: { name: 'Simulated Bench', output: 'It switches simulated relays of a simulated house. No real point is read or written.', tone: 'sim' },
  field: { name: 'Physical Field', output: 'It would switch real equipment.', tone: 'real' },
};
export const modeOf = (s: EdgeStatus | null): Mode | null => (s && s.mode in MODES ? s.mode : null);

export type Health = { at: number; available_mb: number | null; total_mb: number | null; load_1min: number | null; cores: number | null; temperature_c: number | null; process_mb: number | null; state: string; text: string };
export type Status = EdgeStatus & { health?: Health | null; field_outputs?: boolean };
/** When each side last answered this page, by the clock of the browser. null: never. */
export type Links = { platform: { at: number | null; error: string }; simulator: { at: number | null; error: string; where: string } };
export type Tile = { id: string; title: string; state: StepState; value: string; text: string };

const QUIET_MS = 90000;
const LEAST_MB = 120;
const tile = (id: string, title: string, state: StepState, value: string, text: string): Tile => ({ id, title, state, value, text });

/** Six answers that a person needs first. Old evidence is never shown as good. */
export function tiles(e: Evidence, links: Links): Tile[] {
  const s = e.edge as Status | null;
  const device = e.deviceNow ?? e.now;
  const alive = edgeAlive(s, device);
  const link = (id: string, title: string, l: { at: number | null; error: string }, lost: string) => (l.at === null ? tile(id, title, l.error ? 'block' : 'unknown', l.error ? 'no answer' : 'not asked yet', l.error || 'It has not answered this page yet')
    : e.now - l.at > QUIET_MS || l.error ? tile(id, title, 'block', 'silent', `Last answer ${ago(l.at, e.now)}. ${lost}${l.error ? ` (${l.error})` : ''}`) : tile(id, title, 'ok', 'connected', `Answered ${ago(l.at, e.now)}`));
  const out = [link('platform', 'Platform', links.platform, 'This page knows nothing new. Whether the service runs can not be seen from here.')];
  const push = s?.twin;
  const twin = link('simulator', 'Simulation host', links.simulator, 'Control does not need it and goes on.');
  out.push(alive && push && push.ok === false ? tile('simulator', 'Simulation host', 'block', 'not reached by the device', `The device got no answer ${ago(push.at, device)}: ${push.error}. Control does not need it and goes on. Readings of up to an hour are sent later`)
    : { ...twin, text: `${twin.text}, on ${links.simulator.where}${alive && push?.ok ? `. The device reached it ${ago(push.at, device)}` : ''}` });
  out.push(!s ? tile('heartbeat', 'Controller', e.edgeError ? 'unknown' : 'block', 'nothing stored', e.edgeError || 'The edge service has stored nothing yet. Is it installed and scheduled?')
    : alive ? tile('heartbeat', 'Controller', 'ok', ago(s.tick_at, device), `${s.counts.ticks} ${s.counts.ticks === 1 ? 'minute' : 'minutes'} worked, ${s.counts.missed} missed. It needs no browser`)
      : tile('heartbeat', 'Controller', 'block', 'silent', `The last minute was ${ago(s.tick_at, device)}. What it held ends by itself within three minutes`));
  const h = s?.health;
  const old = !alive || !h;
  out.push(old || h.available_mb === null ? tile('memory', 'Memory', 'unknown', 'not known', !h ? 'The service does not report it' : !alive ? 'The service is silent, so its last report is old' : h.text)
    : tile('memory', 'Memory', h.available_mb < LEAST_MB ? 'block' : 'ok', `${h.available_mb} MB free`, `${h.text}${h.total_mb ? ` of ${h.total_mb} MB` : ''}. Nothing is installed below ${LEAST_MB} MB`));
  const busy = h?.load_1min != null && h.cores ? h.load_1min / h.cores : null;
  out.push(old || busy === null ? tile('cpu', 'Processor', 'unknown', 'not known', !h ? 'The service does not report it' : 'No load was read')
    : tile('cpu', 'Processor', busy > 1.5 || (h.temperature_c ?? 0) >= 80 ? 'block' : 'ok', `${Math.round(busy * 100)} % busy`, `Load ${h.load_1min} on ${h.cores} cores${h.temperature_c !== null ? `, ${h.temperature_c} °C` : ''}`));
  out.push(owner(e));
  return out;
}

/** Who may command the outputs now. */
export function owner(e: Evidence): Tile {
  const s = e.edge;
  const alive = edgeAlive(s, e.deviceNow ?? e.now);
  if (alive && s!.mode === 'bench') return tile('owner', 'Owner of the outputs', 'ok', 'Edge service, simulated relays', 'No real output has an owner because of this');
  if (!e.owner) return tile('owner', 'Owner of the outputs', 'unknown', 'not known', 'The list of commands was not read');
  if (!e.owner.held) return tile('owner', 'Owner of the outputs', 'ok', 'nobody', 'No program of this package holds an output');
  const mine = e.page.leased.heat || e.page.leased.cool;
  const service = alive && s!.mode === 'field' && s!.lease_until !== null;
  const until = e.owner.until ? `. It ends by itself ${new Date(e.owner.until).toLocaleTimeString()}` : '';
  return mine ? tile('owner', 'Owner of the outputs', 'ok', 'this page', `Armed by the person at this page${until}`)
    : service ? tile('owner', 'Owner of the outputs', 'ok', 'Edge service', `It renews its lease every minute${until}`) : tile('owner', 'Owner of the outputs', 'block', 'another program', `Its command is left alone${until}`);
}

export type PointRow = { id: string; what: string; name: string; found: string; reviewed: string; value: string; state: StepState };
/** Each point that the control needs: is it set, found once, reviewed, and does it give a value now? */
export function points(e: Evidence, zone: { name: string; value: number | null; error: string; reviewed: string | null } | null): PointRow[] {
  const device = e.deviceNow ?? e.now;
  const rows: PointRow[] = [zone ? { id: 'zone', what: 'Zone temperature', name: zone.name, found: zone.error && zone.value === null ? zone.error : 'found', reviewed: zone.reviewed ?? 'reviewed', value: zone.value === null ? 'no value' : `${zone.value.toFixed(2)} °C`, state: zone.value === null ? 'block' : zone.reviewed ? 'unknown' : 'ok' }
    : { id: 'zone', what: 'Zone temperature', name: 'not set', found: '', reviewed: '', value: '', state: 'block' }];
  for (const role of ['heat', 'cool'] as const) {
    const r = e.relays[role], what = `${role === 'heat' ? 'Heating' : 'Cooling'} output`;
    if (!r) { rows.push({ id: role, what, name: 'not set', found: '', reviewed: '', value: '', state: 'block' }); continue; }
    const pin = r.point ? pinProblem(r.point, r.pin) : 'not found';
    const doubt = r.read && !r.read.problem ? doubtOf(r.read.at, device, null, false) : r.read?.problem || 'not read';
    rows.push({ id: role, what, name: r.wanted, found: r.point ? `${r.point.protocolId}, one match` : r.problem || 'not found', reviewed: !r.point ? '' : pin ? (r.pin ? pin : 'nobody has confirmed what it switches') : 'reviewed',
      value: doubt ? `not known: ${doubt}` : r.read!.present === 1 ? `on, slot ${r.read!.slot ?? 'none'}` : 'off', state: !r.point ? 'block' : pin || doubt ? 'unknown' : 'ok' });
  }
  for (const role of ['heat', 'cool'] as const) {
    const f = e.feedback[role], what = `${role === 'heat' ? 'Heating' : 'Cooling'} measured apart`;
    rows.push(!f ? { id: `${role}_feedback`, what, name: 'not set', found: '', reviewed: '', value: 'Without it nobody can prove that a contact closed', state: 'unknown' }
      : { id: `${role}_feedback`, what, name: f.name, found: f.point ? `${f.point.protocolId}, one match` : f.error || 'not found', reviewed: f.point && !pinProblem(f.point, f.pin) ? 'reviewed' : 'nobody has confirmed what it measures', value: f.error || (f.value === null ? 'no value' : `${f.value === 1 ? 'on' : f.value === 0 ? 'off' : f.value}, ${ago(f.at, device)}`), state: f.error || f.value === null ? 'block' : 'unknown' });
  }
  return rows;
}

/** The sequence in the order in which things happen. `where` says who vouches for a link, so that a call is not taken for a closed contact. */
export type Link = { id: string; title: string; state: StepState; text: string; where: string };
const PARTS: [string, string, string[]][] = [
  ['setpoint', 'Setpoint', ['setpoint']], ['decision', 'CDL decision', ['sensor', 'decision']], ['request', 'Requested command', ['scheduler', 'permission', 'owner', 'terminal', 'timer']],
  ['priority', 'Priority array', ['point', 'device', 'priority']], ['present', 'Present value', ['present']], ['physical', 'Independent feedback', ['physical']],
];
const RANK: Record<StepState, number> = { block: 0, idle: 1, unknown: 2, ok: 3 };
export function sequence(role: Role, e: Evidence): Link[] {
  const { steps, simulated, by } = explain(role, e);
  const s = e.edge as Status | null;
  const read = simulated ? s?.relays?.[role] : null;
  const known = new Set(PARTS.flatMap((p) => p[2]));
  return PARTS.map(([id, title, ids]) => {
    const mine: OpsStep[] = steps.filter((s) => ids.includes(s.id) || (id === 'request' && !known.has(s.id)));
    if (!mine.length) return { id, title, state: id !== 'physical' && read && !read.problem ? 'ok' : 'unknown', where: simulated && id !== 'physical' ? 'simulated relay' : '', text: simulated ? sim(id, role, e) : 'Nothing was read' };
    const worst = mine.reduce((a, b) => (RANK[b.state] <= RANK[a.state] ? b : a)); // of equals the last one, which is the nearest to the equipment
    const asked = by === 'edge' && s ? s.want[role] : e.page.leased[role];
    const text = id !== 'request' || worst.state !== 'ok' ? worst.text : asked ? `Asked for${s?.relays?.slot && by === 'edge' ? ` in slot ${s.relays.slot}` : ''}, and nothing stands in the way` : 'Not asked for. Nothing would stand in the way';
    return { id, title, state: worst.state, text, where: worst.source };
  });
}
function sim(id: string, role: Role, e: Evidence): string {
  const r = (e.edge as Status | null)?.relays?.[role];
  if (id === 'physical') return 'Nothing real is connected, so nothing is measured';
  if (!r || r.problem) return 'The simulated relay was not read';
  return id === 'priority' ? `Simulated relay: ${r.slot ? `slot ${r.slot} is in use` : 'all slots are empty'}` : `Simulated relay reads ${r.present === 1 ? 'on' : 'off'}`;
}

// --- the made relay test -------------------------------------------------------------------------
export const FAULTS = {
  none: 'Nothing is wrong', old_sensor: 'The sensor has stopped', other_program: 'Another program holds a stronger slot', no_answer: 'The output does not answer', stuck_off: 'The output accepts the command and stays off',
  open_contact: 'The output reads on, and the contact is open', welded_contact: 'The contact stays closed after the release',
} as const;
export type Fault = keyof typeof FAULTS;
export type TestRow = { id: string; title: string; state: StepState; text: string };
export type TestResult = { role: Role; fault: Fault; passed: boolean; rows: TestRow[]; diagnosis: string; advice: string; writes: number; released: boolean };
const yes = (text: string) => ({ ok: true, code: 'made', text });

/** Setpoint to measured contact and back, on relays that exist only in this browser. The decision is the one of the packaged service. */
export async function relayTest(role: Role, fault: Fault, sp: { heat: number; cool: number }, now = Date.now()): Promise<TestResult> {
  let t = now;
  const outputs = FakeOutputs.createFakeOutputs({ clock: { now: () => t } });
  const other: Role = role === 'heat' ? 'cool' : 'heat';
  const name = role === 'heat' ? 'heating' : 'cooling';
  const zone_c = role === 'heat' ? sp.heat - Thermostat.BAND_K - 0.5 : sp.cool + Thermostat.BAND_K + 0.5;
  const rows: TestRow[] = [];
  const add = (id: string, title: string, good: boolean, text: string) => { rows.push({ id, title, state: good ? 'ok' : 'block', text }); return good; };
  const end = (diagnosis: string, advice: string, released: boolean): TestResult => ({ role, fault, passed: rows.every((r) => r.state === 'ok'), rows, diagnosis, advice, writes: outputs.writes.length, released });
  if (fault === 'other_program') outputs.arrays[role][4] = 0;
  const look = async (which: Role): Promise<RelayRead> => { if (fault === 'no_answer') throw new Error('no answer within the time allowed'); return outputs.read(which); };

  add('setpoint', 'Setpoint', true, `Heat to ${sp.heat.toFixed(1)} °C, cool to ${sp.cool.toFixed(1)} °C`);
  const read = async (which: Role) => look(which).catch((e: Error) => ({ problem: e.message, code: 'communication' }) as unknown as RelayRead);
  const relays = { [role]: await read(role), [other]: await read(other) };
  const id = (await outputs.start(150))!;
  const seen = Sequence.step(Sequence.fresh(), { now: t, mode: 'bench', zone: { source: 'made', value_c: zone_c, at: fault === 'old_sensor' ? t - 3600000 : t }, enable: yes('Made'), approval: yes('Made'), authority: yes('Made'), scheduler: yes('Made'), relays, ownSlot: outputs.slot },
    { mode: 'bench', setpoints: { heat_c: sp.heat, cool_c: sp.cool } });
  const wanted = seen.want[role];
  if (!add('decision', 'CDL decision', seen.call[role], seen.call[role] ? `Made zone ${zone_c.toFixed(1)} °C: ${name} is called for` : (seen.steps[role].find((g) => g.state === 'block') ?? seen.steps[role][0]).text)) return end('The thermostat did not decide, because its temperature is old. Nothing was commanded, which is right.', 'Look whether the sensor still sends, and at the time of its last value.', true);
  if (!add('request', 'Requested command', wanted, wanted ? `Slot ${outputs.slot} is asked for, for 150 s` : (seen.steps[role].find((g) => g.state === 'block') ?? seen.steps[role][0]).text)) {
    return fault === 'other_program' ? end('Another program holds the output in slot 5, which is stronger than ours. The service leaves it alone and commands nothing.', 'Find out which program or person holds slot 5. Do not raise our priority to win against it.', true)
      : end('The output can not be read, so nobody could see whether a command arrives. The service commands nothing.', 'Look at the device, its address and the trunk. Then read the priority array again.', true);
  }
  await outputs.write(id, role);
  t += 1000;
  const during = { ...(await outputs.read(role)), ...(fault === 'stuck_off' ? { present: 0 } : {}) };
  add('priority', 'Priority array', during.array?.[outputs.slot - 1] === 1, during.array?.[outputs.slot - 1] === 1 ? `Slot ${outputs.slot} holds on, all others are empty` : `Slot ${outputs.slot} is empty although the command was accepted`);
  const on = during.present === 1;
  add('present', 'Present value', on, on ? 'Reads on' : 'Reads off');
  const contact = on && fault !== 'open_contact';
  if (on) add('physical', 'Independent feedback', contact, contact ? 'The made contact measures closed' : 'The made contact measures open');
  await outputs.cancel(id);
  t += 11000;
  const after = await outputs.read(role);
  const free = after.array?.every((v) => v === null) ?? false;
  const still = fault === 'welded_contact';
  add('release', 'Release', free && !still, !free ? 'A slot is still in use' : still ? 'All slots are empty and it reads off, but the made contact still measures closed' : 'All slots are empty, it reads off, and the made contact measures open');
  if (!on) return end('The command was accepted and the output did not follow.', 'Look at the output mode of the device (hand, off, auto) and at its reliability flag.', free);
  if (!contact) return end('The controller reads on and the equipment gets no signal. A present value alone would have been taken for success.', 'Look at the relay, its contact and the wiring, with the equipment isolated.', free);
  if (still) return end('The command is gone and the equipment still gets a signal.', 'Isolate the equipment. A contact may be welded, or another path drives it.', free);
  return end('Every link of the chain followed, also back to off.', 'This proves the logic, not the wiring. Nothing real was switched.', free);
}

// --- what stands before a real output -----------------------------------------------------------
export type Guard = { id: string; title: string; ok: boolean | null; text: string };
/** Every condition of a real output, each on its own evidence. `possible` stays false while one of them is not proved. */
export function authorization(e: Evidence, links: Links, tests: TestResult[]): { possible: boolean; guards: Guard[] } {
  const s = e.edge as Status | null;
  const all = Object.fromEntries(tiles(e, links).map((x) => [x.id, x]));
  const pins = (['heat', 'cool'] as const).map((r) => e.relays[r]).map((r) => !!r?.point && !pinProblem(r.point, r.pin));
  const apart = (['heat', 'cool'] as const).map((r) => e.feedback[r]).map((f) => !!f?.point && !pinProblem(f.point, f.pin));
  const approval = s?.steps?.heat?.find((g) => g.id === 'permission');
  const passed = (['heat', 'cool'] as const).every((r) => tests.some((x) => x.role === r && x.fault === 'none' && x.passed));
  const g = (id: string, title: string, ok: boolean | null, text: string): Guard => ({ id, title, ok, text });
  const guards = [
    g('build', 'The installed program has real outputs', s?.field_outputs === true ? true : s?.field_outputs === false ? false : null, s?.field_outputs === true ? 'This program was built with them' : s?.field_outputs === false ? 'They are switched off in the code of this version. No setting changes that' : 'The service does not say'),
    g('mode', 'Physical Field mode is configured', s ? s.mode === 'field' : null, s ? `It runs in ${MODES[s.mode]?.name ?? s.mode} mode` : 'Nothing is stored'),
    g('review', 'A person reviewed outputs, sensor and end date', s?.mode === 'field' ? approval?.code === 'approved' : false, s?.mode === 'field' ? approval?.text ?? 'Not known' : 'No review is in force outside of Physical Field mode'),
    g('points', 'Both outputs are the reviewed objects', pins.every(Boolean), pins.every(Boolean) ? 'Address and object are as reviewed' : 'At least one is not found or not reviewed'),
    g('feedback', 'Each output has a separate, reviewed measurement', apart.every(Boolean), apart.every(Boolean) ? 'Mapped and reviewed' : 'Without it a closed contact can not be proved'),
    g('health', 'Controller, platform and memory are in order', ['platform', 'heartbeat', 'memory'].every((k) => all[k].state === 'ok') ? true : ['platform', 'heartbeat', 'memory'].some((k) => all[k].state === 'block') ? false : null, ['platform', 'heartbeat', 'memory'].filter((k) => all[k].state !== 'ok').map((k) => `${all[k].title}: ${all[k].value}`).join('; ') || 'All three answer'),
    g('owner', 'Nobody else holds the outputs', all.owner.state === 'ok' ? true : all.owner.state === 'block' ? false : null, `Now: ${all.owner.value}`),
    g('tests', 'Both made relay tests passed on this page', passed, passed ? 'Heating and cooling' : 'Run them above'),
    g('person', 'A person stands at the isolated equipment', null, 'This page can not know that. It is part of the review'),
  ];
  return { possible: guards.every((x) => x.ok === true), guards };
}
