import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import Commissioning from '../components/ops/Commissioning';
import type { DevicePoint, Pin } from './binding';
import { authorization, type Fault, FAULTS, type Links, modeOf, owner, points, relayTest, sequence, type Status, tiles } from './commissioning';
import type { Evidence } from './ops';

const NOW = 1_800_000_000_000;
const point = (uuid: string, object: string): DevicePoint => ({ uuid, name: `MADE ${uuid}`, protocolId: object, attrs: { device_id: '11' }, hpldata: { deviceAddress: { mac: '0b11', net: 0, adr: '' } } });
const pinned = (uuid: string, object: string) => ({ uuid, object, device: { id: '11' } }) as Pin;
const relay = (uuid: string, object: string) => ({ wanted: `MADE ${uuid}`, pin: pinned(uuid, object), point: point(uuid, object), problem: '', code: '', read: { array: Array(16).fill(null) as (number | null)[], present: 0, slot: null as number | null, at: NOW - 3000 } });
const gate = (id: string, state: 'ok' | 'idle' | 'block' = 'ok', code = 'x', text = `${id} text`) => ({ id, state, code, text });
const status = (more: Partial<Status> = {}): Status => {
  const steps = () => [gate('setpoint'), gate('sensor'), gate('decision', 'ok', 'call'), gate('scheduler'), gate('permission', 'block', 'shadow', 'Shadow mode only watches')];
  return { format: 'edge-status/v1', mode: 'shadow', instance: 'i', tick: 1, tick_at: NOW - 20000, done_at: NOW - 19000, counts: { ticks: 90, missed: 2 }, setpoints: { heat_c: 20, cool_c: 24, source: 'default' }, zone: { source: 'measured', name: 'MADE ZONE', value_c: 19, at: NOW - 30000 },
    call: { heat: true, cool: false }, want: { heat: false, cool: false }, on: { heat: false, cool: false }, steps: { heat: steps(), cool: steps() }, block: { heat: null, cool: null }, relays: null, lease_until: null, enable: { on: false }, lockout: '', twin: { at: NOW - 20000, ok: true, error: '' },
    field_outputs: false, health: { at: NOW - 20000, available_mb: 310, total_mb: 920, load_1min: 0.6, cores: 4, temperature_c: 52, process_mb: 48, state: 'ok', text: '310 MB free' }, ...more };
};
const evidence = (more: Partial<Evidence> = {}): Evidence => ({
  now: NOW, deviceNow: NOW, host: 'edge', edge: status(), edgeError: '', owner: { held: false }, feedback: {}, relays: { heat: relay('h', 'bo.401'), cool: relay('c', 'bo.402') },
  page: { runId: null, runText: 'No run', active: false, clock: 'live', controls: false, house: true, controller: 'CDL', requested: { heat: 20, cool: 24 }, applied: true, band: true, simZone: { c: null, at: null }, stepSeconds: 60, decidedAt: null, call: null, error: '', armed: false, relayMessage: '', relayError: false, leased: { heat: false, cool: false } }, ...more,
});
const LINKS: Links = { platform: { at: NOW - 5000, error: '' }, simulator: { at: NOW - 9000, error: '', where: 'a made host' } };
const by = (e: Evidence, l = LINKS) => Object.fromEntries(tiles(e, l).map((t) => [t.id, t]));

describe('is everything there', () => {
  it('says ok only on fresh evidence', () => {
    expect(tiles(evidence(), LINKS).map((t) => [t.id, t.state])).toEqual([['platform', 'ok'], ['simulator', 'ok'], ['heartbeat', 'ok'], ['memory', 'ok'], ['cpu', 'ok'], ['owner', 'ok']]);
    const never = by(evidence({ edge: null, owner: null }), { platform: { at: null, error: '' }, simulator: { at: null, error: '', where: 'x' } });
    expect(Object.values(never).some((t) => t.state === 'ok')).toBe(false);
  });
  it('an old health report of a silent service is not the health of now', () => {
    const t = by(evidence({ edge: status({ tick_at: NOW - 900000 }) }));
    expect([t.heartbeat.state, t.memory.state, t.cpu.state]).toEqual(['block', 'unknown', 'unknown']);
  });
  it('keeps to 120 MB', () => {
    const with_ = (mb: number | null) => by(evidence({ edge: status({ health: { ...status().health!, available_mb: mb } }) })).memory.state;
    expect([with_(119), with_(120), with_(null)]).toEqual(['block', 'ok', 'unknown']);
  });
  it('a lost simulation host is no fault of the control', () => {
    const lost = by(evidence({ edge: status({ twin: { at: NOW - 20000, ok: false, error: 'fetch failed' } }) }));
    expect([lost.simulator.state, lost.heartbeat.state]).toEqual(['block', 'ok']);
    expect(lost.simulator.text).toMatch(/Control does not need it/);
    expect(by(evidence(), { ...LINKS, platform: { at: NOW - 300000, error: '' } }).platform.state).toBe('block');
  });
  it('names who holds the outputs, and does not claim a foreign command', () => {
    expect(owner(evidence({ owner: { held: true } }))).toMatchObject({ value: 'another program', state: 'block' });
    expect(owner(evidence({ owner: { held: true }, edge: status({ mode: 'field', lease_until: NOW + 90000 }) })).value).toBe('Edge service');
    expect(owner(evidence({ owner: { held: true }, edge: status({ mode: 'field', lease_until: null }) })).value).toBe('another program');
    expect(owner(evidence({ owner: null })).state).toBe('unknown');
    expect(owner(evidence({ edge: status({ mode: 'bench' }) })).value).toMatch(/simulated relays/);
  });
});

describe('the sequence', () => {
  it('keeps the six links apart and in order', () => {
    const s = sequence('heat', evidence());
    expect(s.map((l) => l.title)).toEqual(['Setpoint', 'CDL decision', 'Requested command', 'Priority array', 'Present value', 'Independent feedback']);
    expect(s.map((l) => l.state)).toEqual(['ok', 'ok', 'block', 'ok', 'ok', 'unknown']);
    expect(s[2].text).toMatch(/Shadow mode only watches/);
    expect(s[1].text).toBe('decision text');
  });
  it('shows simulated relays as simulated', () => {
    const made = { name: 'simulated heat relay', array: Object.assign(Array(16).fill(null), { 11: 1 }), slot: 12, present: 1, at: NOW - 1000, holding: true };
    const s = sequence('heat', evidence({ edge: status({ mode: 'bench', relays: { kind: 'simulated relay', slot: 12, heat: made } }) }));
    expect(s[3].text).toMatch(/^Simulated relay: slot 12/);
    expect(s[4].text).toBe('Simulated relay reads on');
    expect([s[3].state, s[4].state]).toEqual(['ok', 'ok']);
    expect(s[5]).toMatchObject({ state: 'unknown', text: expect.stringMatching(/Nothing real/) });
  });
  it('lists what each point lacks', () => {
    const e = evidence(); e.relays.cool!.pin = undefined; delete e.relays.heat;
    const rows = Object.fromEntries(points(e, null).map((r) => [r.id, r]));
    expect([rows.zone.state, rows.heat.state, rows.cool.state, rows.heat_feedback.state]).toEqual(['block', 'block', 'unknown', 'unknown']);
    expect(rows.cool.reviewed).toMatch(/nobody has confirmed/);
  });
});

describe('made relay tests', () => {
  const stops: Record<Fault, string | null> = { none: null, old_sensor: 'decision', other_program: 'request', no_answer: 'request', stuck_off: 'present', open_contact: 'physical', welded_contact: 'release' };
  for (const role of ['heat', 'cool'] as const) for (const fault of Object.keys(FAULTS) as Fault[]) {
    it(`${role}, ${fault}: stops where the fault is and leaves nothing behind`, async () => {
      const r = await relayTest(role, fault, { heat: 20, cool: 24 }, NOW);
      expect(r.rows.find((x) => x.state !== 'ok')?.id ?? null).toBe(stops[fault]);
      expect(r.passed).toBe(fault === 'none');
      expect(r.writes).toBe(['decision', 'request'].includes(stops[fault] ?? '') ? 0 : 1);
      expect(r.released).toBe(true);
      expect(r.diagnosis.length).toBeGreaterThan(30);
      expect(r.advice).not.toBe('');
    });
  }
});

describe('a real output', () => {
  it('stays impossible whatever is proved, because a person at the equipment can not be proved here', async () => {
    const tests = [await relayTest('heat', 'none', { heat: 20, cool: 24 }, NOW), await relayTest('cool', 'none', { heat: 20, cool: 24 }, NOW)];
    const approved = status({ mode: 'field', field_outputs: true, lease_until: NOW + 60000 }); approved.steps.heat[4] = gate('permission', 'ok', 'approved', 'Reviewed');
    const e = evidence({ edge: approved, feedback: { heat: { name: 'a', value: 0, at: NOW, error: '', point: point('i', 'bi.1'), pin: pinned('i', 'bi.1') }, cool: { name: 'b', value: 0, at: NOW, error: '', point: point('j', 'bi.2'), pin: pinned('j', 'bi.2') } } });
    const best = authorization(e, LINKS, tests);
    expect(best.guards.filter((g) => g.ok !== true).map((g) => g.id)).toEqual(['person']);
    expect(best.possible).toBe(false);
  });
  it('a test with a fault, or only one side, does not count', async () => {
    const heat = await relayTest('heat', 'none', { heat: 20, cool: 24 }, NOW);
    const bad = await relayTest('cool', 'stuck_off', { heat: 20, cool: 24 }, NOW);
    expect(authorization(evidence(), LINKS, [heat, bad]).guards.find((g) => g.id === 'tests')!.ok).toBe(false);
  });
  it('today: the build itself has none', () => {
    const g = Object.fromEntries(authorization(evidence(), LINKS, []).guards.map((x) => [x.id, x.ok]));
    expect([g.build, g.mode, g.review]).toEqual([false, false, false]);
    expect(authorization(evidence({ edge: null }), LINKS, []).guards.find((x) => x.id === 'build')!.ok).toBeNull();
  });
});

describe('the page', () => {
  const html = (e: Evidence) => renderToStaticMarkup(createElement(Commissioning, { e, links: LINKS, bindings: [], unit: 'C' as const }));
  it('marks one mode, and the real output can not be pressed', () => {
    for (const [mode, name] of [['shadow', 'Shadow'], ['bench', 'Simulated Bench'], ['field', 'Physical Field']] as const) {
      const text = html(evidence({ edge: status({ mode }) }));
      expect(text.match(/aria-current="true"/g)).toHaveLength(1);
      expect(text).toContain(`${name} · now`);
      expect(text).toMatch(/<button[^>]*disabled=""[^>]*data-testid="physical-test"/);
    }
    expect(modeOf(null)).toBeNull();
    expect(html(evidence({ edge: null, edgeError: 'HTTP 503' }))).toMatch(/The mode is not known[^<]*HTTP 503/);
  });
});
