export type UnitMode = 'C' | 'F';

export function formatTemp(c: number | null | undefined, mode: UnitMode, digits = 1): string {
  if (c === null || c === undefined || !Number.isFinite(c)) return '—';
  if (mode === 'F') return `${((c * 9) / 5 + 32).toFixed(digits)}°F`;
  return `${c.toFixed(digits)}°C`;
}

export function formatPowerKw(w: number | null | undefined, digits = 2): string {
  if (w === null || w === undefined || !Number.isFinite(w)) return '—';
  return `${(w / 1000).toFixed(digits)} kW`;
}

export function cFromRaw(value: number, unit: 'C' | 'F'): number {
  return unit === 'F' ? ((value - 32) * 5) / 9 : value;
}

/** BACnet / NF unit strings for Fahrenheit (matches twin_bar.js plus common DEG_F). */
export function isFahrenheitUnits(units: string | undefined | null): boolean {
  return /FAHR|DEG[-_]?F/i.test(String(units ?? ''));
}