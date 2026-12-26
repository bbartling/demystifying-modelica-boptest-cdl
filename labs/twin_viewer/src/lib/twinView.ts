import type { Decision } from './controllers';
import type { PinSpec } from './pins';
import type { Sample } from './twinServer';

export type Call = 'heat' | 'cool' | 'none';

/** The thermostat's call. Without a platform thermostat it is what the unit of the model does. */
export function callOf(d: Decision, s: Sample | null): Call | null {
  if (d.call) return d.call.heating ? 'heat' : d.call.cooling ? 'cool' : 'none';
  if (!s) return null;
  return (s.heating_power_w ?? 0) > 1 ? 'heat' : (s.cooling_power_w ?? 0) > 1 ? 'cool' : 'none';
}

/**
 * Temperatures for the faces of the drawing. The solved box has one flat roof; the drawn house has a gable, so its
 * ceiling shows the inside and its roof and gables the outside of that roof.
 */
export function surfacesOf(s: Sample | null): Map<string, number> {
  const out = new Map<string, number>();
  const put = (names: string[], point: string) => {
    const c = s?.[point];
    if (c !== null && c !== undefined) names.forEach((n) => out.set(n, c));
  };
  put(['SOUTHWALL', 'SOUTHWINDOW'], 'south_wall_in_c');
  put(['NORTHWALL', 'NORTHDOOR'], 'north_wall_in_c');
  put(['EASTWALL'], 'east_wall_in_c');
  put(['WESTWALL'], 'west_wall_in_c');
  put(['FLOOR'], 'floor_in_c');
  put(['CEILING', 'ATTICFLOOR'], 'roof_in_c');
  put(['ROOFNORTH', 'ROOFSOUTH', 'GABLEEAST', 'GABLEWEST'], 'roof_out_c');
  return out;
}

export function pinsOf(s: Sample | null, real: { c: number | null; label: string } | null, outdoorLabel = 'Outdoor'): PinSpec[] {
  const sim = (id: PinSpec['id'], label: string, point: string): PinSpec => ({ id, label, valueC: s?.[point] ?? null });
  return [
    sim('zone', 'Zone', 'zone_temp_c'),
    sim('south', 'South wall', 'south_wall_out_c'),
    sim('north', 'North wall', 'north_wall_out_c'),
    sim('floor', 'Floor', 'floor_in_c'),
    sim('outdoor', outdoorLabel, 'outdoor_temp_c'),
    ...(real ? [{ id: 'real', label: real.label, valueC: real.c, source: 'real' } as PinSpec] : []),
  ];
}

/** Real minus simulated, as a temperature difference in the unit on screen. */
export function residual(realC: number | null, simC: number | null, unit: 'C' | 'F'): number | null {
  return realC === null || simC === null ? null : (realC - simC) * (unit === 'F' ? 1.8 : 1);
}
export const signed = (x: number | null, digits = 1) => (x === null ? '—' : `${x < -0.05 ? '−' : x > 0.05 ? '+' : ''}${Math.abs(x).toFixed(digits)}`);
export const duration = (s: number | null) => (s === null ? '—' : s >= 5400 ? `${(s / 3600).toFixed(1)} h` : s >= 90 ? `${Math.round(s / 60)} min` : `${Math.round(s)} s`);
