import { describe, expect, it } from 'vitest';
import { ticks } from './forecast';
import { deviationOf } from './operator';
import { axis, changeText, inUnits, spreadText, unitOfName, valueText } from './units';

describe('temperatures in the unit on screen', () => {
  it('adds the 32 to a reading and never to a difference', () => {
    expect(valueText(23.5, 'degC', 'F')).toBe('74.30 °F');
    expect(valueText(23.5, 'degC', 'C')).toBe('23.50 °C');
    expect(valueText(40, 'degC', 'F')).toBe('104.0 °F');
    expect(changeText(1, 'degC', 'F')).toBe('+1.80 °F');
    expect(changeText(-1, 'degC', 'C')).toBe('-1.00 K');
    expect(spreadText(0, 'degC', 'F')).toBe('0.00 °F');
  });
  it('leaves other units and missing values alone', () => {
    for (const mode of ['C', 'F'] as const) {
      expect(valueText(0.246, 'kg/s', mode, 3)).toBe('0.246 kg/s');
      expect(valueText(0.5, '1', mode)).toBe('0.50');
      expect(valueText(150, 'W', mode)).toBe('150 W');
      expect(valueText(null, 'degC', mode)).toBe('—');
      expect(changeText(undefined, 'degC', mode)).toBe('—');
    }
  });
  it('puts the lines of an axis at round numbers of the unit on screen, in the right place', () => {
    const f = axis(ticks, 20, 25, 'degC', 'F');
    expect(f.map((t) => t.text)).toEqual(['70', '75']);
    expect(f[0].at).toBeCloseTo((70 - 32) / 1.8);
    expect(f[1].at).toBeCloseTo((75 - 32) / 1.8);
    expect(axis(ticks, 0, 1, 'kg/s', 'F')).toEqual(axis(ticks, 0, 1, 'kg/s', 'C'));
  });
  it('turns the size of an alert and what healthy days allow', () => {
    const e = { kind: 'level', test: 'level', sign: 1, largest: 1, limit: 0.5 };
    expect(deviationOf(e, 'degC', 'F')).toMatchObject({ size: '+1.8 °F', allowed: '0.9 °F' });
    expect(deviationOf(e, 'degC')).toMatchObject({ size: '+1 K', allowed: '0.5 K' });
    expect(deviationOf(e, 'kg/s', 'F').size).toBe('+1 kg/s');
  });
  it('turns the differences in a sentence of the server', () => {
    expect(inUnits('The reading changed by 1.0 K from one minute to the next.', 'F')).toBe('The reading changed by 1.8 °F from one minute to the next.');
    expect(inUnits('changed by 1.0 K', 'C')).toBe('changed by 1.0 K');
    expect(inUnits('in 5 Kitchens', 'F')).toBe('in 5 Kitchens');
  });
  it('knows a temperature by the name in the model', () => {
    expect([unitOfName('zone_b.cooling_setpoint_c'), unitOfName('dry_bulb_c'), unitOfName('ahu.enable')]).toEqual(['degC', 'degC', null]);
  });
});
