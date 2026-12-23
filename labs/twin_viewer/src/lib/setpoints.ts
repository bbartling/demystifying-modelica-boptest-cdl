import type { UnitMode } from './units';

export type Setpoints = { heat: number; cool: number };

/** Case limits of the hook: setback (16 °C) <= heat < cool. The gap is one hysteresis band on either side. */
export const LIMITS = { min: 16, max: 30, gap: 1 };

const clamp = (x: number, low: number, high: number) => Math.min(high, Math.max(low, x));

/** Move one setpoint. The other one is pushed along when the gap would close, like on a wall thermostat. */
export function moveSetpoint(sp: Setpoints, which: keyof Setpoints, valueC: number): Setpoints {
  if (!Number.isFinite(valueC)) return sp;
  const { min, max, gap } = LIMITS;
  if (which === 'heat') {
    const heat = clamp(valueC, min, max - gap);
    return { heat, cool: Math.max(sp.cool, heat + gap) };
  }
  const cool = clamp(valueC, min + gap, max);
  return { heat: Math.min(sp.heat, cool - gap), cool };
}

export const toUnit = (c: number, unit: UnitMode) => (unit === 'F' ? (c * 9) / 5 + 32 : c);
export const fromUnit = (x: number, unit: UnitMode) => (unit === 'F' ? ((x - 32) * 5) / 9 : x);

/** Next button position: 0.5 °C or 1 °F, landing on round numbers in the unit on screen. */
export function stepSetpoint(c: number, direction: 1 | -1, unit: UnitMode): number {
  const step = unit === 'F' ? 1 : 0.5;
  const n = toUnit(c, unit) / step;
  const next = direction > 0 ? Math.floor(n + 1e-6) + 1 : Math.ceil(n - 1e-6) - 1;
  return fromUnit(next * step, unit);
}
