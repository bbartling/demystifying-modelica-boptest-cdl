import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import type { Face, Model } from './data';

const UP = new THREE.Vector3(0, 1, 0);
/** EnergyPlus has z up and y to the north; the scene has y up and north at -z. */
export const points = (v: number[]) => Array.from({ length: v.length / 3 }, (_, i) => new THREE.Vector3(v[3 * i], v[3 * i + 2], -v[3 * i + 1]));

function normalOf(p: THREE.Vector3[]) {
  const n = new THREE.Vector3();
  p.forEach((a, i) => n.add(new THREE.Vector3().crossVectors(a, p[(i + 1) % p.length])));
  return n.normalize();
}
/** Cuts everything above `top` off a flat outline. */
function below(p: THREE.Vector2[], top: number) {
  const out: THREE.Vector2[] = [];
  p.forEach((a, i) => {
    const b = p[(i + 1) % p.length];
    if (a.y <= top) out.push(a);
    if (a.y <= top !== b.y <= top) out.push(a.clone().lerp(b, (top - a.y) / (b.y - a.y)));
  });
  return out;
}

/** A wall with thickness and real openings for its windows. */
function wall(s: Face, windows: Face[], thick: number, part: number, inside: boolean) {
  const p = points(s.vertices), n = normalOf(p);
  const u = new THREE.Vector3().crossVectors(UP, n);
  if (u.length() < 0.5) return null;
  u.normalize();
  const v = new THREE.Vector3().crossVectors(n, u), o = p[0];
  const flat = (q: THREE.Vector3) => { const d = q.clone().sub(o); return new THREE.Vector2(d.dot(u), d.dot(v)); };
  let edge = p.map(flat);
  const lo = Math.min(...edge.map((e) => e.y)), hi = Math.max(...edge.map((e) => e.y));
  if (part < 1) edge = below(edge, lo + (hi - lo) * part);
  if (edge.length < 3) return null;
  const shape = new THREE.Shape(edge), panes: THREE.BufferGeometry[] = [];
  const place = (depth: number) => new THREE.Matrix4().makeBasis(u, v, n).setPosition(o.clone().addScaledVector(n, depth));
  if (part === 1) for (const w of windows) {
    const hole = points(w.vertices).map(flat);
    shape.holes.push(new THREE.Path(hole));
    panes.push(new THREE.ShapeGeometry(new THREE.Shape(hole)).applyMatrix4(place(-thick / 2)));
  }
  return { solid: new THREE.ExtrudeGeometry(shape, { depth: thick, bevelEnabled: false }).applyMatrix4(place(inside ? -thick / 2 : -thick)), panes, n };
}

/** Where the thermostat of a room hangs: on its widest wall without a window, facing the room. */
export function spotOf(model: Model, zone: string, thick: number) {
  const glazed = new Set(model.windows.map((w) => w.parent?.toUpperCase()));
  let best: { at: THREE.Vector3; into: THREE.Vector3; score: number } | null = null;
  for (const s of model.surfaces) {
    if (s.zone.toUpperCase() !== zone.toUpperCase() || s.type.toLowerCase() !== 'wall') continue;
    const p = points(s.vertices), n = normalOf(p), u = new THREE.Vector3().crossVectors(UP, n);
    if (u.length() < 0.5) continue;
    const along = p.map((q) => q.dot(u.normalize())), wide = Math.max(...along) - Math.min(...along), score = wide * (glazed.has(s.name.toUpperCase()) ? 0.2 : 1);
    if (best && best.score >= score) continue;
    const at = p.reduce((a, q) => a.add(q), new THREE.Vector3()).divideScalar(p.length), into = n.clone().negate();
    at.y = Math.min(...p.map((q) => q.y)) + 0.95;
    best = { at: at.addScaledVector(into, s.boundary?.toLowerCase() === 'surface' ? thick * 0.3 : thick), into, score };
  }
  return best;
}

/** The surfaces whose temperature the model tells, with the place of each. The points of the small house are named after the side they face. */
export function surfacePoints(model: Model): { name: string; label: string; at: THREE.Vector3 }[] {
  if (model.zones.length !== 1) return [];
  return model.surfaces.flatMap((s) => {
    const p = points(s.vertices), n = normalOf(p), at = p.reduce((a, q) => a.add(q), new THREE.Vector3()).divideScalar(p.length), kind = s.type.toLowerCase();
    const side = Math.abs(n.x) > Math.abs(n.z) ? (n.x > 0 ? 'east' : 'west') : n.z > 0 ? 'south' : 'north';
    if (kind === 'wall') at.y = Math.max(...p.map((q) => q.y));
    return kind === 'wall' ? [{ name: `${side}_wall_in_c`, label: `${side[0].toUpperCase()}${side.slice(1)} wall`, at }] : kind === 'floor' ? [{ name: 'floor_in_c', label: 'Floor', at: at.add(new THREE.Vector3(2.5, 0.05, 2)) }] : kind === 'roof' || kind === 'ceiling' ? [{ name: 'roof_in_c', label: 'Roof', at: at.add(new THREE.Vector3(-2.5, 0.9, -2)) }] : [];
  });
}

/** A level outline: `up` metres thick, standing on its own height plus `lift`. */
function slab(vertices: number[], up: number, lift: number) {
  const p = points(vertices), shape = new THREE.Shape(p.map((q) => new THREE.Vector2(q.x, -q.z)));
  const g = up ? new THREE.ExtrudeGeometry(shape, { depth: up, bevelEnabled: false }) : new THREE.ShapeGeometry(shape);
  return g.rotateX(-Math.PI / 2).translate(0, p[0].y + lift, 0);
}
const join = (g: THREE.BufferGeometry[]) => (g.length ? mergeGeometries(g.map((x) => (x.index ? x.toNonIndexed() : x))) : null);

export interface Side { normal: THREE.Vector3; solid: THREE.BufferGeometry; glass: THREE.BufferGeometry | null }
export interface Shape {
  sides: Side[]; inner: THREE.BufferGeometry | null; base: THREE.BufferGeometry | null; roof: THREE.BufferGeometry | null; around: THREE.BufferGeometry | null;
  rooms: { zone: number; floor: THREE.BufferGeometry; volume: THREE.BufferGeometry; at: THREE.Vector3 }[]; box: THREE.Box3; ground: number; thick: number;
}

/** A spot in the room: the middle of its largest piece of floor, or of the largest triangle of it where the middle lies outside. */
export function inside(floors: number[][]) {
  const flat = (v: number[]) => points(v).map((q) => new THREE.Vector2(q.x, q.z)), area = (v: number[]) => Math.abs(THREE.ShapeUtils.area(flat(v)));
  const v = floors.reduce((a, b) => (area(b) > area(a) ? b : a)), p = flat(v), middle = p.reduce((a, q) => a.add(q), new THREE.Vector2()).divideScalar(p.length);
  const within = p.reduce((odd, a, i) => { const b = p[(i + 1) % p.length]; return a.y > middle.y !== b.y > middle.y && middle.x < ((b.x - a.x) * (middle.y - a.y)) / (b.y - a.y) + a.x ? !odd : odd; }, false);
  if (!within) {
    const size = (t: number[]) => Math.abs(THREE.ShapeUtils.area(t.map((i) => p[i]))), best = THREE.ShapeUtils.triangulateShape(p, []).reduce((a, b) => (size(b) > size(a) ? b : a));
    middle.set(0, 0);
    best.forEach((i) => middle.add(p[i]));
    middle.divideScalar(3);
  }
  return new THREE.Vector3(middle.x, v[2], middle.y);
}

/** What is drawn of one storey, or of all when `level` is null. */
export function build(model: Model, level: number | null): Shape {
  const index = new Map(model.zones.map((z, i) => [z.name.toUpperCase(), i]));
  const mine = model.surfaces.filter((s) => level === null || model.zones[index.get(s.zone.toUpperCase()) ?? -1]?.floor === level);
  const box = new THREE.Box3();
  mine.forEach((s) => points(s.vertices).forEach((p) => box.expandByPoint(p)));
  const size = box.getSize(new THREE.Vector3()), thick = THREE.MathUtils.clamp(Math.max(size.x, size.z) / 220, 0.1, 0.3);
  const openings = new Map<string, Face[]>();
  model.windows.forEach((w) => openings.set(w.parent!.toUpperCase(), [...(openings.get(w.parent!.toUpperCase()) ?? []), w]));
  const sides = new Map<number, { normal: THREE.Vector3; solid: THREE.BufferGeometry[]; glass: THREE.BufferGeometry[] }>();
  const inner: THREE.BufferGeometry[] = [], base: THREE.BufferGeometry[] = [], roof: THREE.BufferGeometry[] = [];
  const floors = new Map<number, number[][]>();
  for (const s of mine) {
    const type = s.type.toLowerCase(), shared = s.boundary?.toLowerCase() === 'surface';
    if (type === 'wall') {
      if (shared && s.boundary_object && s.boundary_object.toUpperCase() < s.name.toUpperCase()) continue; // its other side is drawn
      const w = wall(s, openings.get(s.name.toUpperCase()) ?? [], shared ? thick * 0.6 : thick, shared ? 0.5 : 1, shared);
      if (!w) continue;
      if (shared) { inner.push(w.solid); continue; }
      const key = Math.round(Math.atan2(w.n.z, w.n.x) / (Math.PI / 12));
      const side = sides.get(key) ?? { normal: w.n, solid: [], glass: [] };
      side.solid.push(w.solid);
      side.glass.push(...w.panes);
      sides.set(key, side);
    } else if (type === 'floor') {
      const zone = index.get(s.zone.toUpperCase());
      if (zone !== undefined) floors.set(zone, [...(floors.get(zone) ?? []), s.vertices]);
      base.push(slab(s.vertices, 0.25, -0.27));
    } else if (type === 'roof' && !shared) {
      roof.push(slab(s.vertices, 0.12, 0));
    }
  }
  const height = Math.min(3, (size.y || 3) * 0.9);
  const rooms = [...floors].map(([zone, list]) => ({ zone, floor: join(list.map((v) => slab(v, 0, 0.03)))!, volume: join(list.map((v) => slab(v, height, 0.05)))!, at: inside(list) }));
  const around: THREE.BufferGeometry[] = [];
  let ground = box.min.y;
  if (level === null) for (const s of model.shading) {
    const p = points(s.vertices);
    if (Math.max(...p.map((q) => q.y)) > box.min.y + 0.5) continue; // only what stands below the storey: a shade above it would hide the rooms
    ground = Math.min(ground, ...p.map((q) => q.y));
    const tri = THREE.ShapeUtils.triangulateShape(flatten(p), []);
    const g = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(tri.flat().flatMap((i) => p[i].toArray()), 3));
    g.computeVertexNormals();
    around.push(g);
  }
  return { sides: [...sides.values()].map((s) => ({ normal: s.normal, solid: join(s.solid)!, glass: join(s.glass) })), inner: join(inner), base: join(base), roof: join(roof), around: join(around), rooms, box, ground, thick };
}
function flatten(p: THREE.Vector3[]) {
  const n = normalOf(p), x = new THREE.Vector3().subVectors(p[1], p[0]).normalize(), y = new THREE.Vector3().crossVectors(n, x);
  return p.map((q) => new THREE.Vector2(q.dot(x), q.dot(y)));
}
export const dispose = (s: Shape) => [s.inner, s.base, s.roof, s.around, ...s.sides.flatMap((x) => [x.solid, x.glass]), ...s.rooms.flatMap((r) => [r.floor, r.volume])].forEach((g) => g?.dispose());
