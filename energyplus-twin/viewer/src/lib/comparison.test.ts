import { describe, expect, it } from 'vitest';
import { cell, degrees, difference, isPack, localText, NEUTRAL, NOTHING, paint, PATTERN, residualColor, scales, type ZoneRow } from './comparison';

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
