import { describe, expect, it } from 'vitest';
import { bars, percent, readNumber, sensorPath, show, verdict, withChange, worst, type CaseRow } from './physics';

const number = { type: 'number' as const, low: 0, high: 1, low_exclusive: true };

describe('changes', () => {
  it('replaces a change of the same setting and drops one that changes nothing', () => {
    const one = withChange([], { id: 'timestep', value: 6 }, 4);
    expect(withChange(one, { id: 'timestep', value: 10 }, 4)).toEqual([{ id: 'timestep', value: 10 }]);
    expect(withChange(one, { id: 'timestep', value: 4 }, 4)).toEqual([]);
    expect(withChange([{ id: 'conduction', value: 'A' }], { id: 'conduction', value: 'ctf' }, 'CTF')).toEqual([]);
  });
  it('keeps the same setting of two zones apart', () => {
    const a = withChange([], { id: 'ach', name: 'A', value: 1 }, 0.3);
    expect(withChange(a, { id: 'ach', name: 'B', value: 1 }, 0.3)).toHaveLength(2);
  });
});

describe('numbers', () => {
  it('respects every limit', () => {
    expect(readNumber('0', number)).toEqual({ error: 'Must be above 0.' });
    expect(readNumber('0,5', number)).toEqual({ value: 0.5 });
    expect(readNumber('2', number)).toHaveProperty('error');
    expect(readNumber('', number)).toHaveProperty('error');
    expect(readNumber('1.5', { ...number, type: 'integer', high: 9 })).toEqual({ error: 'Enter a whole number.' });
  });
  it('shows nested answers as text', () => {
    expect(show({ live_per_hour: 60, none: [] })).toBe('live per hour: 60 · none: none');
    expect(show(0)).toBe('0');
    expect(show(null)).toBe('–');
  });
});

describe('percent', () => {
  it('has no minus zero', () => {
    expect([percent(-0.001), percent(0.006), percent(-1.5), percent(null)]).toEqual(['0.00 %', '+0.01 %', '−1.50 %', '–']);
  });
});

describe('results', () => {
  const spread = (rmse: number) => ({ max: 1, mae: 1, rmse, bias: -2 });
  it('takes the worst zone and leaves out cases without a result', () => {
    const done = { name: 'a', state: 'done', blocked: [], runtime_s: 3, difference: { zone_temperature_k: { A: spread(0.1), B: spread(0.4) } } } as unknown as CaseRow;
    expect(bars([done, { name: 'b', state: 'blocked', blocked: ['x'] }])).toEqual([{ name: 'a', difference: 0.4, seconds: 3 }]);
    expect(worst({ A: spread(1) }, 'bias')).toBe(2);
    expect(worst(undefined, 'max')).toBeNull();
  });
});

describe('answers', () => {
  it('leaves empty sensor fields out, so they stay unknown', () => {
    expect(sensorPath('Zone A', { location: 'wall', height_m: '1,5', delay_s: ' ', node: 'x' })).toBe('/api/model/physics/sensor?zone=Zone+A&location=wall&height_m=1.5');
  });
  it('does not turn unknown into no', () => {
    expect(verdict({ applies: null, valid: null }).text).toBe('Unknown');
    expect(verdict({ applies: false, valid: null }).text).toBe('Not in this model');
    expect(verdict({ applies: true, valid: false })).toEqual({ text: 'Incomplete', tone: 'bad' });
  });
});
