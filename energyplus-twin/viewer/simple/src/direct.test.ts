import { describe, expect, it } from 'vitest';
import { answer, controlOf, holdHook, linkOf, newestPairs } from './direct';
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
    const minutes = [{ target: 't0' }, { target: 't1' }], z = { point: 'a', twin: 'a.temp_c', sensor: 'stale' };
    expect(newestPairs({ minutes, zones: [{ ...z, measured: [20, 21], simulated: [19, null] }, { ...z, measured: [null, null], simulated: [1, 1] }] })).toEqual([{ point: 'a', twin: 'a.temp_c', at: 't0', sensor: 20, model: 19, good: false }]);
  });
  it('says when the office runs another model', () => {
    const s = { on: true, connected: true, state: 'running', text: '', clocks: { last_reading_age_s: 1 }, model: { sha256: 'a' } };
    expect([linkOf(s, 'a').state, linkOf(s, 'b').state, linkOf({ ...s, connected: false }, 'a').state, linkOf({ ...s, on: false }, 'b').state]).toEqual(['live', 'other', 'silent', 'off']);
  });
});
describe('the thermostat of the edge service', () => {
  const status = { mode: 'field', setpoints: { heat_c: 20, cool_c: 24, source: 'operator hold' }, enable: { on: true }, field_outputs: true, call: { heat: true, cool: false }, want: { heat: false, cool: false } };
  it('says that it switches relays only when all of it is on', () => {
    expect(controlOf(status)).toEqual({ heat_c: 20, cool_c: 24, held: true, writes: 'relays', wants: status.want });
    for (const off of [{ mode: 'shadow' }, { enable: { on: false } }, { field_outputs: false }]) expect(controlOf({ ...status, ...off })?.writes).toBe('nothing');
    expect(controlOf({ ...status, mode: 'shadow' })?.wants).toEqual(status.call);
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
