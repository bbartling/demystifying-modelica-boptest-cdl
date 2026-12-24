import { describe, expect, it } from 'vitest';
import { activeSetpoint, aroundSetpoint, centerOf, halfBand, moveSetpoint, stepSetpoint, toUnit } from './setpoints';
import { cFromRaw, formatTemp } from './units';

describe('setpoints', () => {
  it('steps 0.5 °C or 1 °F and lands on round numbers', () => {
    expect(stepSetpoint(21, 1, 'C')).toBe(21.5);
    expect(stepSetpoint(21.2, -1, 'C')).toBe(21);
    expect(toUnit(stepSetpoint(21, 1, 'F'), 'F')).toBeCloseTo(70); // 69.8 -> 70
    expect(toUnit(stepSetpoint(cFromRaw(70, 'F'), 1, 'F'), 'F')).toBeCloseTo(71);
    expect(toUnit(stepSetpoint(cFromRaw(70, 'F'), -1, 'F'), 'F')).toBeCloseTo(69);
  });
  it('keeps heat below cool and inside the case limits', () => {
    expect(moveSetpoint({ heat: 21, cool: 24 }, 'heat', 23.5)).toEqual({ heat: 23.5, cool: 24.5 });
    expect(moveSetpoint({ heat: 21, cool: 24 }, 'cool', 19)).toEqual({ heat: 18, cool: 19 });
    expect(moveSetpoint({ heat: 21, cool: 24 }, 'heat', 5).heat).toBe(16);
    expect(moveSetpoint({ heat: 21, cool: 24 }, 'cool', 99).cool).toBe(30);
    expect(moveSetpoint({ heat: 21, cool: 24 }, 'heat', NaN)).toEqual({ heat: 21, cool: 24 });
  });
  it('puts heat and cool one degree around a single setpoint, in either unit', () => {
    expect(aroundSetpoint(20, 'C')).toEqual({ heat: 19, cool: 21 });
    const f = aroundSetpoint(cFromRaw(70, 'F'), 'F');
    expect(toUnit(f.heat, 'F')).toBeCloseTo(69);
    expect(toUnit(f.cool, 'F')).toBeCloseTo(71);
    expect(halfBand(f, 'F')).toBeCloseTo(1);
    expect(centerOf(aroundSetpoint(5, 'C'))).toBe(17); // heat stays at the 16 °C limit
    expect(centerOf(aroundSetpoint(40, 'C'))).toBe(29);
  });
  it('names the setpoint of the active call', () => {
    const sp = { heat: 19, cool: 21 };
    expect(activeSetpoint(sp, 'cool')).toEqual({ label: 'Cool SP', c: 21 });
    expect(activeSetpoint(sp, 'heat')).toEqual({ label: 'Heat SP', c: 19 });
    expect(activeSetpoint(sp, 'none')).toEqual({ label: 'Zone SP', c: 20 });
    expect(activeSetpoint({ heat: 19, cool: null }, null)).toEqual({ label: 'Heat SP', c: 19 });
  });
  it('shows a DEG_F bench reading in both units', () => {
    expect(formatTemp(cFromRaw(70, 'F'), 'C')).toBe('21.1°C');
    expect(formatTemp(cFromRaw(70, 'F'), 'F')).toBe('70.0°F');
  });
});
