import { describe, expect, it } from 'vitest';
import { answer, controlOf, holdHook, linkOf, newestPairs, tookOf } from './direct';
import { isFresh, type Live, type Pair, verdict, zoneOf } from './link';
import { inkOn, turn } from './data';

const doc = { id: 'shed', name: 'Shed', model_sha256: 'a', calibration: { pass: true }, model: { zones: [] }, days: { winter: { step_min: 10 } } };
describe('the packed site page', () => {
  it('answers from its own building', async () => {
    const from = { twin: '', doc };
    expect(await answer(from, 'buildings')).toEqual([{ id: 'shed', name: 'Shed' }]);
    expect(await answer(from, 'shed/model')).toEqual({ zones: [], calibration: { pass: true }, can_try: false });
    expect(await answer(from, 'shed/day/winter')).toEqual({ step_min: 10 });
    expect(await answer(from, 'shed/live')).toMatchObject({ state: 'off' });
    await expect(answer(from, 'other/model')).rejects.toThrow();
  });
  it('pairs the newest minute that has both', () => {
    const minutes = [{ target: '2026-01-01T10:00:00Z' }, { target: '2026-01-01T10:01:00Z' }], z = { point: 'a', twin: 'a.temp_c', sensor: 'ok', state: ['ok', 'ok'], age_s: [0, 0] }, same = { point: 'a', twin: 'a.temp_c' };
    expect(newestPairs({ minutes, zones: [{ ...z, measured: [20, 21], simulated: [19, null] }, { ...z, measured: [null, null], simulated: [1, 1] }] })).toEqual([{ ...same, at: '2026-01-01T10:00:00.000Z', sensor: 20, model: 19, good: true }]);
    // the server repeats the last good reading for half an hour: its own time is told, not that of the minute
    expect(newestPairs({ minutes, zones: [{ ...z, state: ['stale', 'stale'], age_s: [540, 600], measured: [20, 20], simulated: [19, 18] }] })).toEqual([{ ...same, at: '2026-01-01T09:51:00.000Z', sensor: 20, model: 18, good: false }]);
  });
  it('says when the office runs another model', () => {
    const s = { on: true, connected: true, state: 'running', text: '', clocks: { last_reading_age_s: 1 }, model: { sha256: 'a' } };
    expect([linkOf(s, 'a').state, linkOf(s, 'b').state, linkOf({ ...s, connected: false }, 'a').state, linkOf({ ...s, on: false }, 'b').state]).toEqual(['live', 'other', 'silent', 'off']);
  });
});
describe('what counts as now', () => {
  const now = Date.parse('2026-01-01T10:00:00Z'), pair = (minutes: number, more = {}): Pair => ({ point: 'a', twin: 'a.temp_c', at: new Date(now - minutes * 60000).toISOString(), sensor: 21, model: 20.5, good: true, ...more });
  it('forgets a reading after five minutes, also when no answer comes any more', () => {
    expect([isFresh(pair(1), now), isFresh(pair(6), now), isFresh(pair(1, { good: false }), now), isFresh(pair(-60), now)]).toEqual([true, false, false, false]);
  });
  it('gives a reading without a room to nobody when there are several', () => {
    const zones = [{ id: 'zone:a' }, { id: 'zone:b' }];
    expect([zoneOf(zones, 'zone_temp_c'), zoneOf(zones.slice(0, 1), 'zone_temp_c'), zoneOf(zones, 'b.temp_c')]).toEqual([-1, 0, 1]);
  });
  it('calls made readings practice and never knows more than it can', () => {
    const s = { on: true, connected: true, state: 'running', text: '', clocks: { last_reading_age_s: 1 }, model: { sha256: 'a', weather_sha256: 'w' } };
    expect([linkOf({ ...s, origin: 'synthetic' }, 'a').practice, linkOf({ ...s, origin: 'recorded' }, 'a').source, linkOf(s, 'a', 'other').state]).toEqual([true, 'sensor', 'other']);
  });
  it('says something about a building only with enough rooms and minutes', () => {
    const live = { raw: { points: Array.from({ length: 10 }, (_, i) => ({ point: `${i}`, kind: 'observation', twin: `${i}.temp_c` })) } } as unknown as Live;
    const rows = (n: number, apart = 0.2, ago = 0) => Array.from({ length: n }, (_, i) => ({ target: new Date(now - (i + ago) * 60000).toISOString(), measured: 20 + apart, simulated: 20, warm: true }));
    const say = (rooms: Pair[], r: ReturnType<typeof rows>) => { const v = verdict(live, rooms, r, now); return [v.lamp, v.text]; }, all = (n: number, far = 0) => Array.from({ length: n }, (_, i) => pair(1, i < far ? { sensor: 24 } : {}));
    expect(say(all(10), rows(60))).toEqual(['green', 'In tune']);
    expect(say(all(1), rows(60))).toEqual(['amber', '1 of 10 rooms report']);
    expect(say(all(10), rows(1))).toEqual(['amber', 'Not enough readings yet']);
    expect(say(all(10), rows(60, 0.2, 30))).toEqual(['amber', 'Not enough readings yet']);
    expect(say([pair(20)], rows(60))).toEqual(['red', 'No readings now']);
    expect(say(all(10, 1), rows(60, 4))).toEqual(['amber', '1 of 10 rooms off']);
    expect(say(all(10, 4), rows(60, 4))).toEqual(['red', 'Drifting']);
  });
});
describe('a turned thermostat', () => {
  it('is only called unchanged when that is known', () => {
    const lost = { ok: false, unanswered: true }, no = { ok: false }, yes = { ok: true };
    expect([tookOf('me', yes, { id: 'me' }), tookOf('me', lost, { id: 'me' }), tookOf('me', no, { id: 'me' })]).toEqual(['taken', 'taken', 'taken']); // stored, whatever the answer said
    expect([tookOf('me', yes, { id: 'other' }), tookOf('me', no, { id: 'other' }), tookOf('me', lost, { id: 'other' }), tookOf('me', no, undefined)]).toEqual(['replaced', 'refused', 'unsure', 'unsure']);
  });
});
describe('the thermostat of the edge service', () => {
  const now = 1e12, status = { tick_at: now - 60000, mode: 'field', setpoints: { heat_c: 20, cool_c: 24, source: 'operator hold' }, enable: { on: true }, field_outputs: true, call: { heat: true, cool: false }, want: { heat: false, cool: false } };
  it('says that it switches relays only when all of it is on', () => {
    expect(controlOf(status, now)).toEqual({ heat_c: 20, cool_c: 24, held: true, silent: false, writes: 'relays', wants: status.want });
    for (const off of [{ mode: 'shadow' }, { enable: { on: false } }, { field_outputs: false }]) expect(controlOf({ ...status, ...off })?.writes).toBe('nothing');
    expect(controlOf({ ...status, mode: 'shadow' })?.wants).toEqual(status.call);
    expect([controlOf(status, now + 300000)?.silent, controlOf({ ...status, tick_at: undefined }, now)?.silent]).toEqual([true, true]);
    expect([controlOf(null), controlOf({ ...status, mode: 'bench' })]).toEqual([null, null]);
  });
  it('is not turned from a page outside of the platform', () => expect(holdHook([20, 24])).rejects.toThrow('no thermostat'));
});
describe('thermostat', () => {
  it('turns by one degree of the screen and keeps the setpoints apart', () => {
    const [low, high] = turn([20, 24], 0, 1, 'F');
    expect([Math.round(low * 1.8 + 32), high]).toEqual([69, 24]);
    const pushed = turn([23.5, 24], 0, 1, 'C');
    expect(pushed[1] - pushed[0]).toBeGreaterThan(1);
    expect(turn([20, 24], 1, -1, 'C')).toEqual([20, 23]);
    expect(turn([29.9, 32], 0, 1, 'C')[0]).toBe(30);
  });
  it('keeps numbers readable on every colour', () => expect([inkOn('#2f7fc1'), inkOn('#f1e9da')]).toEqual(['#ffffff', '#2b2a28']));
});
