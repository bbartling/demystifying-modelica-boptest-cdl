import { describe, expect, it } from 'vitest';
import { bars, percent, readNumber, selectionText, sensorPath, show, verdict, withChange, worst, type CaseRow } from './physics';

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

describe('which output stands for a sensor', () => {
  const border = 'Room Air Zone Transition Height';
  const layer = (name: string, operator: string) => ({ variable: `Room Air Zone ${name} Subzone Temperature`, key: 'Zone A', layer: name.toLowerCase(), use_when: { signal: border, operator, value: 1.7 } });
  const base = { height_m: 1.7, at_boundary: 'unknown', if_missing: 'unknown', depends_on: [{ variable: border, key: 'Zone A', unit: 'm' }], when_mixed: null };
  it('says the rule of a zone with layers and never one of them as the answer', () => {
    const lines = selectionText({ ...base, kind: 'by_transition_height', candidates: [layer('Occupied', '>'), layer('Mixed', '<')], when_mixed: { signal: 'Room Air Zone Is Mixed Status', operator: '==', value: 1, variable: 'Room Air Zone Mixed Subzone Temperature', key: 'Zone A' } });
    expect(lines).toEqual(['Room Air Zone Mixed Subzone Temperature, while Room Air Zone Is Mixed Status is 1.', `Room Air Zone Occupied Subzone Temperature, otherwise while ${border} > 1.7.`,
      `Room Air Zone Mixed Subzone Temperature, otherwise while ${border} < 1.7.`, `Unknown at the border and when a value is missing. Record in every step: ${border}.`]);
  });
  it('lists what can not be decided, and says nothing for one fixed output', () => {
    expect(selectionText({ ...base, kind: 'unknown', candidates: [layer('Jet', '>')] })[0]).toContain('nothing decides');
    expect([selectionText(undefined), selectionText({ ...base, kind: 'fixed', candidates: [layer('Mixed', '<')] })]).toEqual([[], []]);
  });
});
