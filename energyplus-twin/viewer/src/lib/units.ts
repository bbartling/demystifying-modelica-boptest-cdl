import * as shared from '../../../edge/units.js';

export type UnitMode = 'C' | 'F';

/** The one rule of edge/units.js, which the edge service uses too. CommonJS in a build, a global in a test. */
type Rule = {
  unitOf(text: unknown): '' | UnitMode;
  temperatureUnit(given: { device?: string; reviewed?: string; binding?: string }): { unit: '' | UnitMode; problem: string };
  toC(value: number, unit: UnitMode): number;
  valueProblem(id: string, value_c: number): string;
};
export const Units = ((shared as { default?: Rule }).default ?? (globalThis as unknown as { TemperatureUnits: Rule }).TemperatureUnits) as Rule;

/** The unit of a field sensor. A temperature whose unit is not named, not known or named differently in two places is an error and never shown. */
export function sensorUnit(id: string, device?: string, binding?: string, reviewed?: string): string {
  const given = { device, reviewed, binding };
  if (!/_temp$/.test(id) && !Object.values(given).some((u) => Units.unitOf(u))) return binding || device || '';
  const { unit, problem } = Units.temperatureUnit(given);
  if (problem) throw new Error(problem);
  return unit;
}

/** Texts of the thermostat and the edge service say °C. Shown in the unit of the page; differences in K stay as they are. */
export const inUnit = (text: string, mode: UnitMode) => (mode === 'C' ? text : text.replace(/(-?\d+(?:\.\d+)?) ?°C/g, (_, c) => formatTemp(Number(c), 'F')));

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
  return Units.toC(value, unit);
}

export type Quantity = 'temperature' | 'pressure' | 'power' | 'none';

const PASCALS: [RegExp, number][] = [[/INCH|IN[._ -]?(WC|WG|H2O)/i, 249.089], [/KILOPASCAL|^KPA$/i, 1000], [/PASCAL|^PA$/i, 1]];

export function quantityOf(unit: string | undefined | null): Quantity {
  const u = String(unit ?? '');
  if (Units.unitOf(u)) return 'temperature';
  if (PASCALS.some(([name]) => name.test(u))) return 'pressure';
  return /^K?W$|WATT/i.test(u) ? 'power' : 'none';
}

/** Any temperature to °C, any pressure to Pa, any power to W. Other units pass through. */
export function toSi(value: number, unit: string | undefined | null): number {
  const u = String(unit ?? '');
  const quantity = quantityOf(u);
  if (quantity === 'temperature') return cFromRaw(value, Units.unitOf(u) as UnitMode);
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
  return Units.unitOf(units) === 'F';
}
const isC = (unit: string | null | undefined) => unit === 'degC';
const withUnit = (v: number, digits: number, name: string | null | undefined) => `${v.toFixed(Math.abs(v) >= 100 ? (name === '°F' ? 1 : 0) : digits)}${name && name !== '1' ? ` ${name}` : ''}`;
/** A reading with its unit. Only temperatures change with the mode. */
export const valueText = (v: number | null | undefined, unit: string | null | undefined, mode: UnitMode, digits = 2) =>
  v == null ? '—' : !isC(unit) ? withUnit(v, digits, unit) : mode === 'F' ? withUnit((v * 9) / 5 + 32, digits, '°F') : withUnit(v, digits, '°C');
/** The size of a difference, such as an error. A difference of 1 K is 1.8 °F, without the 32. */
export const spreadText = (v: number | null | undefined, unit: string | null | undefined, mode: UnitMode, digits = 2) =>
  v == null ? '—' : !isC(unit) ? withUnit(v, digits, unit) : mode === 'F' ? withUnit((v * 9) / 5, digits, '°F') : withUnit(v, digits, 'K');
export const changeText = (v: number | null | undefined, unit: string | null | undefined, mode: UnitMode) => `${v != null && v > 0 ? '+' : ''}${spreadText(v, unit, mode)}`;
/** Weather and actuator names of the model end in _c where they are temperatures. */
export const unitOfName = (name: string) => (/_c$/.test(name) ? 'degC' : null);
/** Lines of an axis at round numbers of the unit on screen. at is the place in the unit of the data. */
export function axis(ticks: (low: number, high: number) => number[], low: number, high: number, unit: string | null | undefined, mode: UnitMode): { at: number; text: string }[] {
  if (!isC(unit) || mode === 'C') return ticks(low, high).map((v) => ({ at: v, text: String(v) }));
  return ticks((low * 9) / 5 + 32, (high * 9) / 5 + 32).map((v) => ({ at: ((v - 32) * 5) / 9, text: String(v) }));
}
/** Sentences of the server give differences in K. */
export const inUnits = (text: string, mode: UnitMode) => (mode === 'C' ? text : text.replace(/(-?\d+(?:\.\d+)?) K\b/g, (_, v: string) => `${((Number(v) * 9) / 5).toFixed(1)} °F`));
