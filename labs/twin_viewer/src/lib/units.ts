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

export type Quantity = 'temperature' | 'pressure' | 'power' | 'none';

const PASCALS: [RegExp, number][] = [[/INCH|IN[._ -]?(WC|WG|H2O)/i, 249.089], [/KILOPASCAL|^KPA$/i, 1000], [/PASCAL|^PA$/i, 1]];

export function quantityOf(unit: string | undefined | null): Quantity {
  const u = String(unit ?? '');
  if (/CELSIUS|DEG[-_]?C|^°?C$/i.test(u) || isFahrenheitUnits(u) || /^°?F$/i.test(u)) return 'temperature';
  if (PASCALS.some(([name]) => name.test(u))) return 'pressure';
  return /^K?W$|WATT/i.test(u) ? 'power' : 'none';
}

/** Any temperature to °C, any pressure to Pa, any power to W. Other units pass through. */
export function toSi(value: number, unit: string | undefined | null): number {
  const u = String(unit ?? '');
  const quantity = quantityOf(u);
  if (quantity === 'temperature') return cFromRaw(value, isFahrenheitUnits(u) || /^°?F$/i.test(u) ? 'F' : 'C');
  if (quantity === 'pressure') return value * PASCALS.find(([name]) => name.test(u))![1];
  return quantity === 'power' && /^KW$|KILOWATT/i.test(u) ? value * 1000 : value;
}

/** A value in SI as text. °F on screen goes with inches of water, °C with pascals. */
export function formatSi(value: number | null | undefined, quantity: Quantity, mode: UnitMode): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  if (quantity === 'temperature') return formatTemp(value, mode);
  if (quantity === 'pressure') return mode === 'F' ? `${(value / 249.089).toFixed(2)} in. w.c.` : `${value.toFixed(0)} Pa`;
  if (quantity === 'power') return value < 1 ? 'off' : value < 1000 ? `${Math.round(value)} W` : `${(value / 1000).toFixed(2)} kW`;
  return String(Math.round(value * 100) / 100);
}

/** BACnet / NF unit strings for Fahrenheit (matches twin_bar.js plus common DEG_F). */
export function isFahrenheitUnits(units: string | undefined | null): boolean {
  return /FAHR|DEG[-_]?F/i.test(String(units ?? ''));
}