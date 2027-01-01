export interface Face { name: string; type: string; zone: string; vertices: number[]; boundary?: string; boundary_object?: string; parent?: string }
export interface Zone { id: string; name: string; floor: number; floor_area_m2: number; hold?: [number | null, number | null] | null }
export interface Part { id: string; name: string; category: string; object?: string | null; bypass?: boolean; whole?: boolean; zones?: string[]; also_in?: string[] | null }
export interface Link { from: string; to: string; section: string; by?: string; points: { temp_c?: string; flow_kg_s?: string } }
export interface Network { id: string; name: string; medium: string; parts: Part[]; links: Link[] }
export interface Model {
  name: string; sha256: string; place: { latitude: number | null; longitude: number | null }; north: number;
  zones: Zone[]; surfaces: Face[]; windows: Face[]; shading: { vertices: number[] }[]; networks: Network[]; alone: Part[]; not_drawn?: { name: string; object: string }[]; days?: { winter: string; summer: string };
}
export interface Day { date: string; step_min: number; series: Record<string, (number | null)[]> }
export type Unit = 'F' | 'C';
/** What a day is called. A model of a part of the year has days of its own in it, and they are named by their date. */
export const dayName = (model: Model | null, season: 'winter' | 'summer') => {
  const d = model?.days?.[season];
  return !d || d.endsWith(season === 'winter' ? '-01-15' : '-07-15') ? (season === 'winter' ? 'Winter' : 'Summer') : new Date(`${d}T12:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
};

/** A value of the day at minute t, straight between two readings. */
export function at(day: Day | null, name: string | undefined, t: number): number | null {
  const s = name && day?.series[name];
  if (!s) return null;
  const x = Math.min(s.length - 1, Math.max(0, t / day!.step_min));
  const a = s[Math.floor(x)], b = s[Math.ceil(x)];
  return a === null || b === null ? (a ?? b) : a + (b - a) * (x - Math.floor(x));
}
export const first = (day: Day | null, ...names: string[]) => names.find((n) => day?.series[n]);
export const slug = (id: string) => id.slice(id.indexOf(':') + 1);

/** The points of a room. The small house has one room, and its points have no prefix. */
export function roomPoints(day: Day | null, zone: Zone) {
  const s = slug(zone.id);
  return {
    temp: first(day, `${s}.temp_c`, 'zone_temp_c'),
    low: first(day, `${s}.heating_setpoint_sensed_c`, `${s}.heating_setpoint_c`, 'heating_setpoint_c'),
    high: first(day, `${s}.cooling_setpoint_sensed_c`, `${s}.cooling_setpoint_c`, 'cooling_setpoint_c'),
    heat: first(day, `${s}.heating_rate_w`, 'heating_power_w'),
    cool: first(day, `${s}.cooling_rate_w`, 'cooling_power_w'),
  };
}

/** "Level1:MeetingRoomEast2" -> "Meeting Room East 2" */
export const plain = (name: string) => {
  const spaced = name.slice(name.lastIndexOf(':') + 1).replace(/_/g, ' ').replace(/([a-z])([A-Z0-9])/g, '$1 $2').replace(/\s+/g, ' ').trim();
  return spaced === spaced.toUpperCase() ? spaced.toLowerCase().replace(/\b[a-z]/g, (c) => c.toUpperCase()) : spaced;
};

/** A long name keeps its beginning and its end: rooms of one kind differ at the end. */
export const brief = (name: string, most: number) => (name.length <= most ? name : `${name.slice(0, Math.ceil(most * 0.5)).trimEnd()}…${name.slice(name.length - Math.floor(most * 0.5) + 1).trimStart()}`);

export const degrees = (c: number | null, unit: Unit, digits = 0) => (c === null ? '–' : `${(unit === 'F' ? c * 1.8 + 32 : c).toFixed(digits).replace(/^-0$/, '0')}°`);
export const power = (w: number | null) => (w === null ? '–' : Math.abs(w) >= 950 ? `${(w / 1000).toFixed(Math.abs(w) < 9500 ? 1 : 0)} kW` : `${Math.round(w)} W`);
export const clock = (t: number) => {
  const m = Math.floor(t) % 1440, h = Math.floor(m / 60);
  return `${h % 12 || 12}:${String(m % 60).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
};

type RGB = [number, number, number];
const rgb = (hex: string): RGB => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as RGB;
export const mix = (a: string, b: string, x: number) => {
  const p = rgb(a), q = rgb(b), k = Math.min(1, Math.max(0, x));
  return `#${p.map((v, i) => Math.round(v + (q[i] - v) * k).toString(16).padStart(2, '0')).join('')}`;
};
const COLD = '#2f7fc1', MILD = '#f1e9da', HOT = '#e2622b';
export interface Range { low: number; high: number }
export const tint = (c: number | null, r: Range) => {
  if (c === null) return '#c9c7c1';
  const x = ((c - r.low) / (r.high - r.low)) * 2 - 1; // a comfortable room stays plain: the colour comes with the distance
  return mix(MILD, x < 0 ? COLD : HOT, Math.abs(x) ** 1.6);
};
/** Ink that can be read on such a colour. */
export const inkOn = (hex: string) => { const [r, g, b] = rgb(hex); return 0.299 * r + 0.587 * g + 0.114 * b < 150 ? '#ffffff' : '#2b2a28'; };
/** The same colours on every page and day: blue is a cold room, orange a hot one. */
export const ROOMS: Range = { low: 18, high: 26 };

/** Where the sun is, in degrees: height above the horizon, and direction from north over east. Clock time is taken as solar time. */
export function sun(date: string, t: number, latitude: number) {
  const n = (Date.parse(date) - Date.parse(`${date.slice(0, 4)}-01-01`)) / 86400000 + 1, r = Math.PI / 180;
  const d = -23.44 * Math.cos(((n + 10) * 2 * Math.PI) / 365) * r, h = (t / 4 - 180) * r, l = latitude * r;
  const up = Math.asin(Math.sin(l) * Math.sin(d) + Math.cos(l) * Math.cos(d) * Math.cos(h));
  const dir = Math.atan2(-Math.cos(d) * Math.sin(h), Math.sin(d) * Math.cos(l) - Math.cos(d) * Math.sin(l) * Math.cos(h));
  return { height: up / r, direction: (dir / r + 360) % 360 };
}
export const sky = (height: number) => (height < -2 ? mix('#141c30', '#b98a80', (height + 12) / 10) : mix('#b98a80', '#e4ebea', (height + 2) / 14));
export const isDark = (height: number) => height < -3;

/** A thermostat shows one setpoint: the middle between heating and cooling. */
export const middle = (pair: readonly [number, number]) => (pair[0] + pair[1]) / 2;
export const around = (setpoint: number, deadband: number): [number, number] => [setpoint - deadband / 2, setpoint + deadband / 2];
const shown = (x: number) => Number(x.toFixed(0)); // as degrees() writes it, so that every press changes the number
/** One press of an arrow: a whole degree of the unit on the screen. */
export const step = (c: number, by: 1 | -1, unit: Unit) => Math.min(30, Math.max(13, unit === 'F' ? (shown(c * 1.8 + 32) + by - 32) / 1.8 : shown(c) + by));
