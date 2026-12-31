import { describe, expect, it } from 'vitest';
import { cell, degrees, difference, isPack, localText, lostWords, NEUTRAL, NOTHING, paint, PATTERN, residualColor, scales, verdictOf, type Comparison, type ZoneRow } from './comparison';

const zone = (more: Partial<ZoneRow>): ZoneRow => ({
  id: 'zone:a', name: 'A', point: 'T', sensor: 'ok', why: null, measured: [22], simulated: [20], corrected: [21], residual: [1], state: ['ok'], prediction: ['issued'], age_s: [0], mode: ['free'], late: [], corrected_later: [], states: { ok: 1 }, score: null, ...more,
});

describe('cells', () => {
  it('shows a difference only for a good reading and an issued prediction', () => {
    expect(cell(zone({}), 0, 'residual')).toEqual({ value: 1, state: 'ok' });
    expect(cell(zone({ state: ['stale'], residual: [null] }), 0, 'residual')).toEqual({ value: null, state: 'stale' });
    expect(cell(zone({ prediction: ['withheld'], corrected: [null], residual: [null] }), 0, 'residual')).toEqual({ value: null, state: 'withheld' });
    expect(cell(zone({ prediction: ['withheld'], corrected: [null] }), 0, 'corrected').state).toBe('withheld');
    expect(cell(zone({}), 7, 'simulated')).toEqual({ value: null, state: 'none' });
  });
  it('gives every special state a pattern of its own', () => {
    const own = (['ok', 'stale', 'imputed', 'missing', 'bad', 'out_of_range', 'unmapped', 'unavailable', 'withheld'] as const).map((s) => PATTERN[s]);
    expect(new Set(own).size).toBe(own.length);
  });
});

describe('scales', () => {
  it('is the same for all three temperatures and leaves out what is no ordinary reading', () => {
    const s = scales([zone({ measured: [90, 22.2], simulated: [20.1, 20], corrected: [21, 21], residual: [null, 1.2], state: ['out_of_range', 'ok'], prediction: ['issued', 'issued'] })]);
    expect(s).toEqual({ temperature: [20, 22.5], residual: 1.5 });
    expect(paint({ value: 90, state: 'out_of_range' }, 'measured', s).color).toBe(NOTHING);
  });
  it('has a scale without any value', () => expect(scales([zone({ measured: [null], simulated: [null], corrected: [null], residual: [null], state: ['missing'] })])).toEqual({ temperature: [18, 26], residual: 0.5 }));
  it('puts grey at zero and the same strength on both sides', () => {
    expect(residualColor(0, 2)).toBe(NEUTRAL);
    expect(residualColor(2, 2)).not.toBe(residualColor(-2, 2));
    expect(residualColor(5, 2)).toBe(residualColor(2, 2));
  });
});

describe('text', () => {
  it('converts a difference without an offset', () => {
    expect([degrees(20, 'F'), difference(1, 'F'), difference(-1, 'C'), difference(null, 'C'), difference(-0.001, 'C'), difference(0.001, 'C')]).toEqual(['68.0 °F', '+1.80 °F', '-1.00 K', '—', '0.00 K', '0.00 K']);
  });
  it('tells the two hours of the clock change apart', () => {
    expect(localText('2026-11-01T01:30-05:00')).not.toBe(localText('2026-11-01T01:30-06:00'));
  });
});

describe('files', () => {
  const pack = { format: 'twin-comparison-file/v1', comparison: { format: 'twin-zone-comparison/v1', minutes: [{}], zones: [zone({})] }, geometry: { surfaces: [], zones: [] } };
  it('reads only a file that fits together', () => {
    expect(isPack(pack)).toBe(true);
    expect(isPack({ ...pack, comparison: { ...pack.comparison, minutes: [{}, {}] } })).toBe(false);
    for (const bad of [null, 1, {}, { ...pack, format: 'x' }, { ...pack, geometry: {} }]) expect(isPack(bad)).toBe(false);
  });
});

describe('what is not scored', () => {
  const policy = { alignment: '', revision: '', fair: '', not_scored: { warming: 'EnergyPlus was still warming up', withdrawn: 'the reading was withdrawn' }, warm_after_minutes: 720 };
  const score = (scored: number, not_scored: Record<string, number>) => ({ minutes: 40, scored, coverage: scored / 40, not_scored, corrected: null, simulated: null, nothing_changes: null });
  const doc = (mode: Comparison['mode'], ...rows: ReturnType<typeof score>[]) => ({ mode, policy, zones: rows.map((all) => zone({ score: { all, modes: {} } })) }) as unknown as Comparison;
  it('names every reason with its minutes, most first', () => {
    expect(lostWords(score(0, { withdrawn: 1, warming: 38, other: 2 }), { policy })).toBe('38 min: EnergyPlus was still warming up. 2 min: other. 1 min: the reading was withdrawn');
    expect(lostWords(null, { policy })).toBe('');
  });
  it('says that there is no accuracy yet', () => {
    expect(verdictOf(doc('live', score(0, { warming: 40 })))).toMatch(/No accuracy yet.*720 minutes/);
    expect(verdictOf(doc('live', score(0, { withheld: 40 })))).toMatch(/no minute could be scored/);
    expect(verdictOf(doc('live', score(30, { provisional: 5 })))).toMatch(/newest 5 minutes are provisional/);
    expect(verdictOf(doc('replay', score(0, {})))).toBe('');
  });
});
