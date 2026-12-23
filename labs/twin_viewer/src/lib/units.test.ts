import { describe, expect, it } from 'vitest';
import { cFromRaw, isFahrenheitUnits } from './units';

describe('isFahrenheitUnits', () => {
  it('recognizes NF and BACnet Fahrenheit unit strings', () => {
    expect(isFahrenheitUnits('DEG_F')).toBe(true);
    expect(isFahrenheitUnits('deg-f')).toBe(true);
    expect(isFahrenheitUnits('FAHR')).toBe(true);
    expect(isFahrenheitUnits('degrees-fahrenheit')).toBe(true);
    expect(isFahrenheitUnits('DEG_C')).toBe(false);
    expect(isFahrenheitUnits(undefined)).toBe(false);
  });
});

describe('cFromRaw', () => {
  it('converts bench Fahrenheit to Celsius', () => {
    expect(cFromRaw(70.2, 'F')).toBeCloseTo(21.22, 1);
  });
});