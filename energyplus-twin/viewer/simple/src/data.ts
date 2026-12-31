export interface Face { name: string; type: string; zone: string; vertices: number[]; boundary?: string; boundary_object?: string; parent?: string }
export interface Zone { id: string; name: string; floor: number; floor_area_m2: number }
export interface Part { id: string; name: string; category: string; bypass?: boolean; zones?: string[] }
export interface Link { from: string; to: string; section: string; points: { temp_c?: string; flow_kg_s?: string } }
export interface Network { id: string; name: string; medium: string; parts: Part[]; links: Link[] }
export interface Model {
  id: string; name: string; advanced?: string; place: { latitude: number; longitude: number }; north: number;
  calibration?: { pass?: boolean; practice?: boolean };
  zones: Zone[]; surfaces: Face[]; windows: Face[]; shading: { vertices: number[] }[]; networks: Network[]; alone: Part[];
}
export interface Day { date: string; step_min: number; series: Record<string, (number | null)[]> }
export type Season = 'winter' | 'summer';
export type Unit = 'F' | 'C';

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
export const COLD = '#2f7fc1', MILD = '#f1e9da', HOT = '#e2622b';
export interface Range { low: number; high: number }
export const tint = (c: number | null, r: Range) => {
  if (c === null) return '#c9c7c1';
  const x = (c - r.low) / (r.high - r.low);
  return x < 0.5 ? mix(COLD, MILD, x * 2) : mix(MILD, HOT, x * 2 - 1);
};
/** The colours span what the rooms do on this day, but never less than 4 °C: small differences must not look like big ones. */
export function rangeOf(day: Day | null, zones: Zone[]): Range {
  const all = zones.flatMap((z) => { const p = roomPoints(day, z).temp; return p ? day!.series[p].filter((v): v is number => v !== null) : []; }).sort((a, b) => a - b);
  if (!all.length) return { low: 18, high: 26 };
  const lo = all[Math.floor(all.length * 0.02)], hi = all[Math.floor(all.length * 0.98)], pad = Math.max(0, 4 - (hi - lo)) / 2;
  return { low: Math.floor(lo - pad), high: Math.ceil(hi + pad) };
}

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

const get = async (path: string) => {
  const r = await fetch(path);
  const body = await r.json();
  if (!r.ok) throw new Error(body.error || r.statusText);
  return { status: r.status, body };
};
export const loadBuildings = async () => (await get('data/buildings')).body as { id: string; name: string }[];
export const loadModel = async (id: string) => (await get(`data/${id}/model`)).body as Model;
export async function loadDay(id: string, season: Season, onProgress: (pct: number) => void, alive: () => boolean): Promise<Day | null> {
  while (alive()) {
    const { status, body } = await get(`data/${id}/day/${season}`);
    if (status === 200) return body as Day;
    onProgress(body.progress);
    await new Promise((r) => setTimeout(r, 1000));
  }
  return null;
}
