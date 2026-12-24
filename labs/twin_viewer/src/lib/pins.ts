import type { HouseBounds } from './geometry';

export type Vec3 = [number, number, number];
export type PinId = 'south' | 'north' | 'floor' | 'zone' | 'outdoor' | 'real';
export type PinSpec = { id: PinId; label: string; valueC: number | null; source?: 'sim' | 'real'; note?: string; muted?: boolean };
export type PinPlace = { anchor: Vec3; tip: Vec3 };

/** Where a pin leaves the house (parts of the half size: east, up, north) and the heading of its outer end. 0 = east, 90 = north, 180 = west. */
const PLACES: Record<Exclude<PinId, 'zone' | 'outdoor'>, { at: Vec3; heading: number; rise: number }> = {
  south: { at: [0.55, 0.35, -1], heading: -62, rise: 0.42 },
  real: { at: [-1, 0, 0], heading: 205, rise: 0.5 },
  north: { at: [-0.45, 0.35, 1], heading: 118, rise: 0.42 },
  floor: { at: [-0.35, -1, -1], heading: -118, rise: 0.3 },
};
const RING = 1.45; // ring radius, in half diagonals of the plan

/**
 * Pins stand on a ring around the house and are fixed to it, so they orbit with it. Every leader leaves its own
 * wall outwards: it can not pass through the house, and no two leaders cross.
 */
export function placePin(id: PinId, b: HouseBounds, wallHeight = 3): PinPlace {
  const [cx, , cz] = b.center;
  const hx = b.size[0] / 2;
  const hz = b.size[2] / 2;
  const ring = RING * Math.hypot(hx, hz);
  const on = (deg: number, y: number): Vec3 => [cx + ring * Math.cos((deg * Math.PI) / 180), y, cz - ring * Math.sin((deg * Math.PI) / 180)];
  if (id === 'zone') return { anchor: [cx, b.minY + wallHeight / 2, cz], tip: [cx, b.maxY + 1.5, cz] };
  if (id === 'outdoor') {
    const foot = on(95, b.minY); // tall, so it stands free above the roof edge between the side panels
    return { anchor: foot, tip: [foot[0], b.minY + wallHeight * 2.1, foot[2]] };
  }
  const p = PLACES[id];
  const mid = b.minY + wallHeight / 2;
  return {
    anchor: [cx + p.at[0] * hx, mid + (p.at[1] * wallHeight) / 2, cz - p.at[2] * hz],
    tip: on(p.heading, b.minY + p.rise * wallHeight * 1.6),
  };
}

/** 1 in front of the house, down to 0 behind it, seen from the camera. A pin above the house is always in front. */
export function nearness(tip: Vec3, center: Vec3, camera: Vec3): number {
  const px = tip[0] - center[0];
  const pz = tip[2] - center[2];
  const cx = camera[0] - center[0];
  const cz = camera[2] - center[2];
  const len = Math.hypot(px, pz) * Math.hypot(cx, cz);
  if (Math.hypot(px, pz) < 0.5 || len < 1e-6) return 1;
  const t = Math.min(1, Math.max(0, ((px * cx + pz * cz) / len + 0.75) / 0.9));
  return t * t * (3 - 2 * t);
}
