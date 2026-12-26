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

/** One zone setpoint: heat 1 degree below, cool 1 degree above, in the unit on screen. */
export function aroundSetpoint(centerC: number, unit: UnitMode): Setpoints {
  const d = unit === 'F' ? 5 / 9 : 1;
  const c = clamp(centerC, LIMITS.min + d, LIMITS.max - d);
  return { heat: c - d, cool: c + d };
}

export const centerOf = (sp: Setpoints) => (sp.heat + sp.cool) / 2;

/** Half the distance between heat and cool, in the unit on screen. */
export const halfBand = (sp: Setpoints, unit: UnitMode) => ((sp.cool - sp.heat) / 2) * (unit === 'F' ? 1.8 : 1);

/** The setpoint the thermostat acts on now: cool in a cooling call, heat in a heating call, else the middle. */
export function activeSetpoint(sp: { heat: number; cool: number | null }, call: 'heat' | 'cool' | 'none' | null): { label: string; c: number } {
  if (call === 'cool' && sp.cool !== null) return { label: 'Cool SP', c: sp.cool };
  if (call === 'heat' || sp.cool === null) return { label: 'Heat SP', c: sp.heat };
  return { label: 'Zone SP', c: (sp.heat + sp.cool) / 2 };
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
